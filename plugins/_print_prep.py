"""
plugins/_print_prep.py - getting a 3D model ready for the user's printer.

A helper of printer_control (the leading underscore: the plugin loader skips
it). It needs to be in the same plugins/ folder as printer_control.py.

    find_models(query)      the user's 3D files (Downloads, Desktop, Documents,
                            3D Objects, the folder set in the printer settings)
    find_slicer()           Bambu Studio or OrcaSlicer, wherever it is installed
    prepare(path, printer)  a printable .gcode.3mf and what it will take

A file sliced already (.gcode.3mf, or a .3mf project with G-code in it) is
used as it is - after checking it was sliced for this printer. Anything else
(.stl, .obj, .step, an unsliced .3mf) is sliced by the user's own slicer with
the slicer's own profile for THEIR printer, nozzle and loaded filament, found
by what the printer reports - nothing here names a model or a material.

The slicer's command line does not follow a profile's "inherits" by itself
(found 2026-11-21: a P2S sliced with a 200x200 bed, the generic two-line start
G-code and no filament density). So every profile is resolved here - parents
and "include" templates merged, child last - and handed over complete.
"""
from __future__ import annotations

import ast
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

MODEL_EXTS = (".stl", ".3mf", ".obj", ".step", ".stp")
SLICE_TIMEOUT = 600          # s: a big model on a slow PC
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", "appdata", "$recycle.bin", "venv", ".venv",
              "site-packages", "cache", ".cache", "library"}


class PrepError(Exception):
    """Worded for the user (the assistant says it in their language)."""


# ── where the user's files are ───────────────────────────────────────────────

def _known_folders() -> list[Path]:
    """The user's own folders, by the system's own record of them (renamed,
    moved to OneDrive, or in another language - never guessed from a name)."""
    out: list[Path] = []
    if sys.platform == "win32":
        try:
            import ctypes
            import uuid
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD),
                            ("d4", ctypes.c_ubyte * 8)]

            def known(gid: str) -> Path | None:
                u = uuid.UUID(gid)
                g = GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))
                p = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) != 0:
                    return None
                try:
                    return Path(p.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(p)
            for gid in ("374DE290-123F-4565-9164-39C4925E467B",     # Downloads
                        "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",     # Desktop
                        "FDD39AD0-238F-46AF-ADB4-6C85480369C7",     # Documents
                        "31C0DD25-9439-4F12-BF41-7FF4EDA38722"):    # 3D Objects
                try:
                    p = known(gid)
                except Exception:
                    p = None
                if p is not None:
                    out.append(p)
        except Exception:
            pass
    elif sys.platform.startswith("linux"):
        for key in ("DOWNLOAD", "DESKTOP", "DOCUMENTS"):
            try:
                r = subprocess.run(["xdg-user-dir", key], capture_output=True, text=True, timeout=3)
                if r.returncode == 0 and r.stdout.strip():
                    out.append(Path(r.stdout.strip()))
            except Exception:
                pass
    home = Path.home()
    if not out:
        out = [home / "Downloads", home / "Desktop", home / "Documents"]
    seen, uniq = set(), []
    for p in out:
        k = str(p).lower()
        if k not in seen and p.is_dir() and p != home:
            seen.add(k)
            uniq.append(p)
    return uniq


def model_folders() -> list[Path]:
    """The folder the user chose in the printer settings first, then theirs."""
    first: list[Path] = []
    try:
        from memory.config_manager import get_plugin_config
        chosen = str(get_plugin_config("printer").get("models_folder") or "").strip()
        if chosen and Path(chosen).expanduser().is_dir():
            first.append(Path(chosen).expanduser())
    except Exception:
        pass
    return first + [p for p in _known_folders() if all(p != f for f in first)]


def is_model(path: Path) -> bool:
    return path.suffix.lower() in MODEL_EXTS


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[\W_]+", str(text or "").casefold()) if w]


def find_models(query: str = "", limit: int = 30, depth: int = 3, budget: int = 40000) -> list[Path]:
    """The user's 3D files, newest first. `query`: words of the name (any
    order, any language); empty: all of them. A full path is taken as it is."""
    q = str(query or "").strip().strip('"')
    if q:
        direct = Path(q).expanduser()
        if direct.is_file() and is_model(direct):
            return [direct]
    want = _words(q)
    found: list[tuple[float, Path]] = []
    seen = 0
    ours = str(_work_dir()).lower()                         # the copies sliced here are not the user's
    for root in model_folders():
        base = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            seen += len(filenames) + len(dirnames)
            if seen > budget:
                break
            d = Path(dirpath)
            if str(d).lower().startswith(ours):
                dirnames[:] = []
                continue
            if len(d.parts) - base >= depth:
                dirnames[:] = []
            dirnames[:] = [n for n in dirnames if n.casefold() not in _SKIP_DIRS and not n.startswith(".")]
            for name in filenames:
                p = d / name
                if not is_model(p):
                    continue
                if want:
                    have = set(_words(p.stem.replace(".gcode", "")))
                    if not all(any(h.startswith(w) or w in h for h in have) for w in want):
                        continue
                try:
                    found.append((p.stat().st_mtime, p))
                except OSError:
                    pass
    found.sort(key=lambda t: -t[0])
    uniq, keys = [], set()
    for _t, p in found:
        k = str(p).lower()
        if k not in keys:
            keys.add(k)
            uniq.append(p)
    return uniq[:limit]


def display_name(path: Path | str) -> str:
    name = Path(str(path)).name
    for ext in (".gcode.3mf",) + MODEL_EXTS:
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return Path(name).stem


# ── the slicer ───────────────────────────────────────────────────────────────

@dataclass
class Slicer:
    exe: Path
    kind: str                        # "BambuStudio" | "OrcaSlicer"
    profiles: list[Path]             # folders with <Vendor>.json + <Vendor>/


def _slicer_spots() -> list[tuple[str, Path, list[Path]]]:
    """(kind, executable, profile roots) wherever the two slicers install."""
    spots: list[tuple[str, Path, list[Path]]] = []
    home = Path.home()
    names = {"BambuStudio": ("bambu-studio", "BambuStudio", "Bambu Studio"),
             "OrcaSlicer": ("orca-slicer", "OrcaSlicer", "OrcaSlicer")}
    for kind, (exe_name, app_name, folder) in names.items():
        user_sys = []
        if sys.platform == "win32":
            appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
            user_sys = [appdata / kind / "system"]
            for base in filter(None, (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"),
                                      os.environ.get("ProgramFiles(x86)"),
                                      str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"))):
                exe = Path(base) / folder / f"{exe_name}.exe"
                spots.append((kind, exe, user_sys + [exe.parent / "resources" / "profiles"]))
        elif sys.platform == "darwin":
            user_sys = [home / "Library" / "Application Support" / kind / "system"]
            for apps in (Path("/Applications"), home / "Applications"):
                app = apps / f"{app_name}.app"
                spots.append((kind, app / "Contents" / "MacOS" / app_name,
                              user_sys + [app / "Contents" / "Resources" / "profiles"]))
        else:
            user_sys = [home / ".config" / kind / "system"]
            for cand in (exe_name, app_name):
                w = shutil.which(cand)
                if w:
                    exe = Path(w).resolve()
                    spots.append((kind, exe, user_sys + [exe.parent / "resources" / "profiles",
                                                         exe.parent.parent / "share" / kind / "profiles",
                                                         exe.parent.parent / "resources" / "profiles"]))
    return spots


def find_slicer() -> Slicer | None:
    """The user's slicer. A path set in the printer settings ("slicer") wins."""
    chosen = ""
    try:
        from memory.config_manager import get_plugin_config
        chosen = str(get_plugin_config("printer").get("slicer") or "").strip().strip('"')
    except Exception:
        pass
    spots = _slicer_spots()
    if chosen:
        exe = Path(chosen).expanduser()
        if exe.is_dir():
            exe = next((p for p in exe.iterdir() if p.is_file() and p.stem.lower().replace(" ", "-")
                        in ("bambu-studio", "bambustudio", "orca-slicer", "orcaslicer")), exe)
        kind = "OrcaSlicer" if "orca" in exe.name.lower() else "BambuStudio"
        roots = [r for k, _e, rs in spots if k == kind for r in rs[:1]]
        roots += [exe.parent / "resources" / "profiles", exe.parent.parent / "Resources" / "profiles"]
        if exe.is_file():
            return Slicer(exe, kind, [r for r in roots if r.is_dir()])
    for kind, exe, roots in spots:
        if exe.is_file():
            ok = [r for r in dict.fromkeys(roots) if r.is_dir()]
            if ok:
                return Slicer(exe, kind, ok)
    return None


# ── profiles ─────────────────────────────────────────────────────────────────

def _version(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4])


def _as_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.strip().startswith("["):
        try:
            return list(ast.literal_eval(v))
        except Exception:
            return []
    return [v] if v else []


def _first(v, default=""):
    lst = _as_list(v)
    return lst[0] if lst else default


class Profiles:
    """One vendor's profiles from the newest copy the slicer has (the one it
    downloaded into the user's folder, or the one it was installed with)."""

    def __init__(self, slicer: Slicer, brand: str):
        self.vendor, root = self._vendor(slicer, brand)
        self.by_name: dict[str, dict] = {}
        for f in glob.glob(str(root / self.vendor / "**" / "*.json"), recursive=True):
            try:
                d = json.loads(Path(f).read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(d, dict) and d.get("name"):
                self.by_name.setdefault(str(d["name"]), d)
        self._flat: dict[str, dict] = {}

    @staticmethod
    def _vendor(slicer: Slicer, brand: str) -> tuple[str, Path]:
        b = re.sub(r"[^a-z0-9]", "", str(brand or "").lower())
        best: tuple | None = None
        for root in slicer.profiles:
            for vj in root.glob("*.json"):
                try:
                    d = json.loads(vj.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not (root / vj.stem).is_dir() or not isinstance(d, dict):
                    continue
                # the folder's own name ("BBL") or the vendor's ("Bambulab", "Creality")
                names = re.sub(r"[^a-z0-9]", "", (vj.stem + " " + str(d.get("name") or "")).lower())
                if b and b in names:
                    key = (_version(d.get("version")), root)
                    if best is None or key[0] > best[0]:
                        best = (key[0], vj.stem, root)
        if best is None:
            raise PrepError(f"your slicer has no profiles for {brand or 'this'} printers")
        return best[1], best[2]

    def flat(self, name: str, _depth: int = 0) -> dict:
        """The profile with everything it inherits and includes, merged."""
        if name in self._flat:
            return self._flat[name]
        d = self.by_name.get(name)
        if d is None or _depth > 20:
            raise PrepError(f"the slicer profile '{name}' is missing")
        out: dict = {}
        if d.get("inherits"):
            out.update(self.flat(str(d["inherits"]), _depth + 1))
        for inc in _as_list(d.get("include")):
            part = self.flat(str(inc), _depth + 1)
            out.update({k: v for k, v in part.items()
                        if k not in ("name", "instantiation", "type", "from", "setting_id", "inherits", "include")})
        out.update({k: v for k, v in d.items() if k not in ("inherits", "include")})
        self._flat[name] = out
        return out

    def of_type(self, kind: str) -> list[dict]:
        return [d for d in self.by_name.values() if d.get("type") == kind]

    # the printer
    def machine_model(self, model: str) -> dict:
        """The vendor's printer model for what the user typed ("P2S", "x1
        carbon", "Bambu Lab A1 mini")."""
        models = self.of_type("machine_model")
        if not models:
            raise PrepError("the slicer lists no printers for this brand")
        norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
        want = norm(model)
        if not want:
            raise PrepError("the printer's model is not set - add it (for example P1S or X1C) "
                            "in the printer settings")
        exact = [m for m in models if norm(m["name"]) == want]
        if exact:
            return exact[0]
        ends = [m for m in models if len(want) >= 2 and norm(m["name"]).endswith(want)]
        if ends:                                           # "P2S" -> "Bambu Lab P2S"
            return min(ends, key=lambda m: len(m["name"]))
        for m in models:
            if norm(m.get("model_id")) == want:
                return m
        # the short name people use: "X1C" for "X1 Carbon" (the first word, then initials)
        vendor_words = {norm(w) for w in os.path.commonprefix([m["name"] for m in models]).split()}
        for m in models:
            words = [w for w in re.split(r"[\s_-]+", m["name"]) if norm(w) and norm(w) not in vendor_words]
            if len(words) >= 2 and norm(words[0]) + "".join(norm(w)[0] for w in words[1:]) == want:
                return m
        scored = sorted(((difflib.SequenceMatcher(None, want, norm(m["name"])[-len(want) - 4:]).ratio(), m)
                         for m in models), key=lambda t: -t[0])
        if scored and scored[0][0] >= 0.75:
            return scored[0][1]
        raise PrepError(f"the slicer has no printer called '{model}' - check the model in the printer settings")

    def machine(self, printer_model: str, nozzle: str) -> dict:
        cands = [d for d in self.of_type("machine")
                 if str(d.get("instantiation", "true")).lower() == "true"
                 and self.flat(d["name"]).get("printer_model") == printer_model]
        if not cands:
            raise PrepError(f"the slicer has no profile for the {printer_model}")
        want = str(nozzle or "0.4")
        for d in cands:
            if str(_first(self.flat(d["name"]).get("nozzle_diameter"))) == want:
                return self.flat(d["name"])
        for d in cands:
            if str(_first(self.flat(d["name"]).get("nozzle_diameter"))) == "0.4":
                return self.flat(d["name"])
        return self.flat(cands[0]["name"])

    def process(self, machine: dict) -> dict:
        name = str(machine.get("default_print_profile") or "")
        if name in self.by_name:
            return self.flat(name)
        fits = [d for d in self.of_type("process") if machine["name"] in _as_list(d.get("compatible_printers"))]
        if not fits:
            raise PrepError("the slicer has no print settings for this printer")
        fits.sort(key=lambda d: ("standard" not in d["name"].lower(), d["name"]))
        return self.flat(fits[0]["name"])

    def project_process(self, machine: dict, project: dict) -> dict:
        """The print settings of a downloaded project, moved onto THIS
        printer - what the slicer's window does when a project made for
        another printer is opened: this printer's preset of the same quality
        (same name, else same layer height), plus every setting the creator
        changed (the project lists them in different_settings_to_system:
        supports, walls, infill...). Found 2026-11-21: 9 of 11 downloaded
        projects wanted supports, and a plain preset prints them without."""
        mname = machine["name"]
        fits = [d for d in self.of_type("process")
                if str(d.get("instantiation", "true")).lower() == "true"
                and mname in _as_list(self.flat(d["name"]).get("compatible_printers"))]
        base_name = str(project.get("print_settings_id") or "")
        quality = re.sub(r"\s*@.*$", "", base_name).strip().lower()      # "0.12mm high quality"
        layer = str(_first(project.get("layer_height")) or "")
        chosen = None
        for d in fits:                                                    # the same preset, this printer
            if quality and re.sub(r"\s*@.*$", "", d["name"]).strip().lower() == quality:
                chosen = d
                break
        if chosen is None and layer:
            same = [d for d in fits if str(self.flat(d["name"]).get("layer_height")) == layer]
            words = set(quality.split())
            same.sort(key=lambda d: (-len(words & set(d["name"].lower().split())), len(d["name"])))
            chosen = same[0] if same else None
        out = dict(self.flat(chosen["name"]) if chosen else self.process(machine))
        changed = _as_list(project.get("different_settings_to_system"))
        keys = [k for k in str(changed[0] if changed else "").split(";") if k.strip()]
        for k in keys:
            if k in project and k not in ("compatible_printers", "inherits", "name", "print_settings_id"):
                out[k] = project[k]
        if layer and chosen is None:
            out["layer_height"] = project.get("layer_height")
        return out

    def filament(self, machine: dict, info_idx: str = "", ftype: str = "") -> dict:
        """The profile for the filament in the printer: by the id the printer
        reads off the spool, else by its type, else the printer's default."""
        mname = machine["name"]
        fits = [d for d in self.of_type("filament")
                if str(d.get("instantiation", "true")).lower() == "true"
                and mname in _as_list(self.flat(d["name"]).get("compatible_printers"))]
        if info_idx:
            hit = [d for d in fits if self.flat(d["name"]).get("filament_id") == info_idx]
            if hit:
                return self.flat(hit[0]["name"])
        defaults = [str(x) for x in _as_list(machine.get("default_filament_profile"))]
        if ftype:
            t = ftype.strip().upper()
            same = [d for d in fits if str(_first(self.flat(d["name"]).get("filament_type"))).upper() == t]
            if same:
                same.sort(key=lambda d: (d["name"] not in defaults, "generic" not in d["name"].lower(),
                                         d["name"]))
                return self.flat(same[0]["name"])
        for n in defaults:
            if n in self.by_name:
                return self.flat(n)
        if fits:
            return self.flat(fits[0]["name"])
        raise PrepError("the slicer has no filament settings for this printer")


# ── a print job ──────────────────────────────────────────────────────────────

@dataclass
class PrintJob:
    source: Path                     # what the user chose
    file: Path                       # the .gcode.3mf that goes to the printer
    name: str
    plate: int = 1
    minutes: int | None = None
    grams: float | None = None
    filaments: list[dict] = field(default_factory=list)   # [{"type","color","idx"}] in slicer order
    sliced_here: bool = False
    printer_model: str = ""
    made: float = field(default_factory=time.time)
    footprint: tuple | None = None    # (width, depth) mm of the first layer
    height: float | None = None       # mm
    layers: int | None = None
    supports: bool | None = None
    picture: bytes = b""              # the slicer's render of the plate (PNG)

    def summary(self) -> str:
        bits = []
        if self.minutes:
            h, m = divmod(int(self.minutes), 60)
            bits.append(f"about {h} h {m} min" if h else f"about {m} min")
        if self.grams:
            g = f"{self.grams:.1f}" if self.grams < 10 else f"{self.grams:.0f}"
            bits.append(f"{g} g of {self.filaments[0]['type'] if self.filaments else 'filament'}")
        return ", ".join(bits)


def _gcode_plates(z: zipfile.ZipFile) -> list[int]:
    return sorted(int(m.group(1)) for n in z.namelist()
                  if (m := re.fullmatch(r"Metadata/plate_(\d+)\.gcode", n)))


def read_job(path: Path, source: Path | None = None, plate: int | None = None) -> PrintJob:
    """What a sliced file will print: the plate, time, weight, filaments."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise PrepError(f"the file could not be read ({type(e).__name__})")
    with z:
        plates = _gcode_plates(z)
        if not plates:
            raise PrepError("the file has no sliced plate in it")
        plate = plate if plate in plates else plates[0]
        job = PrintJob(source=source or path, file=path, name=display_name(source or path), plate=plate)
        try:
            info = z.read("Metadata/slice_info.config").decode("utf-8", "replace")
        except KeyError:
            info = ""
        for block in re.findall(r"<plate>(.*?)</plate>", info, re.S):
            meta = dict(re.findall(r'<metadata key="([^"]+)" value="([^"]*)"', block))
            if str(meta.get("index")) != str(plate):
                continue
            if meta.get("outside") == "true":
                raise PrepError("the model does not fit on the printer's plate")
            if meta.get("support_used") in ("true", "false"):
                job.supports = meta["support_used"] == "true"
            try:
                job.minutes = round(float(meta.get("prediction") or 0) / 60) or None
            except ValueError:
                pass
            try:
                job.grams = float(meta.get("weight") or 0) or None
            except ValueError:
                pass
            for f in re.findall(r"<filament ([^>]*)/>", block):
                a = dict(re.findall(r'(\w+)="([^"]*)"', f))
                job.filaments.append({"id": a.get("id", ""), "type": a.get("type", ""),
                                      "color": a.get("color", ""), "idx": a.get("tray_info_idx", "")})
        try:
            cfg = json.loads(z.read("Metadata/project_settings.config"))
            job.printer_model = str(cfg.get("printer_model") or "")
        except Exception:
            pass
        # what it looks like and how big it is - for the assistant's own look at it
        try:
            box = json.loads(z.read(f"Metadata/plate_{plate}.json")).get("bbox_all") or []
            if len(box) == 4:
                job.footprint = (round(box[2] - box[0]), round(box[3] - box[1]))
        except Exception:
            pass
        try:
            with z.open(f"Metadata/plate_{plate}.gcode") as g:
                head = g.read(4096).decode("utf-8", "replace")
            m = re.search(r"max_z_height:\s*([\d.]+)", head)
            job.height = float(m.group(1)) if m else None
            m = re.search(r"total layer number:\s*(\d+)", head)
            job.layers = int(m.group(1)) if m else None
        except Exception:
            pass
        try:
            job.picture = z.read(f"Metadata/plate_{plate}.png")
        except KeyError:
            pass
    return job


def _stamp_model_id(path: Path, model_id: str) -> None:
    """The slicer's command line leaves the printer's model id empty; its own
    window fills it in. Put it there, as a file from the window would have."""
    if not model_id:
        return
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "Metadata/slice_info.config":
                data = data.replace(b'key="printer_model_id" value=""',
                                    f'key="printer_model_id" value="{model_id}"'.encode())
            dst.writestr(item, data)
    os.replace(tmp, path)


def _work_dir() -> Path:
    try:
        from core.paths import data_dir
        d = Path(data_dir()) / "printing"
    except Exception:
        d = Path(tempfile.gettempdir()) / "assistant-printing"
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*"):                                 # a day's worth is plenty
        try:
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink()
        except OSError:
            pass
    return d


_slice_lock = threading.Lock()


def prepare(path: Path | str, printer: dict, progress=None) -> PrintJob:
    """A printable job for `path` on this printer.

    `printer`: {"brand", "model", "nozzle", "filament": {"type","idx"}} (what
    the printer reports; printer_control builds it). `progress(text)` hears
    the stage ("slicing")."""
    src = Path(str(path)).expanduser()
    if not src.is_file():
        raise PrepError(f"the file '{src.name}' is not there any more")
    if not is_model(src):
        raise PrepError("that is not a 3D model file (STL, 3MF, OBJ or STEP)")

    # Sliced already: print it as it is - if it was sliced for this printer.
    if src.suffix.lower() == ".3mf":
        try:
            with zipfile.ZipFile(src) as z:
                sliced = bool(_gcode_plates(z))
        except (zipfile.BadZipFile, OSError):
            raise PrepError("the 3MF file could not be read")
        if sliced:
            job = read_job(src)
            want = str(printer.get("model") or "")
            norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
            if job.printer_model and want and not norm(job.printer_model).endswith(norm(want)):
                raise PrepError(f"this file was sliced for a {job.printer_model}, not your printer - "
                                f"slice it again for your printer, or give me the model file")
            return job

    slicer = find_slicer()
    if slicer is None:
        raise PrepError("to print a model file it has to be sliced first, and no slicer is installed - "
                        "install Bambu Studio or OrcaSlicer (free), or give me a file sliced already (.gcode.3mf)")
    if progress:
        progress("slicing")
    profiles = Profiles(slicer, printer.get("brand") or "bambu")
    model = profiles.machine_model(printer.get("model") or "")
    machine = profiles.machine(model["name"], printer.get("nozzle") or "")
    project = {}
    if src.suffix.lower() == ".3mf":                # a downloaded project keeps its creator's settings
        try:
            with zipfile.ZipFile(src) as z:
                project = json.loads(z.read("Metadata/project_settings.config"))
        except (KeyError, ValueError, zipfile.BadZipFile, OSError):
            project = {}
    process = profiles.project_process(machine, project) if project else profiles.process(machine)
    fil = printer.get("filament") or {}
    filament = profiles.filament(machine, fil.get("idx") or "", fil.get("type") or "")

    work = _work_dir()
    settings_id = hashlib.sha1(json.dumps(process, sort_keys=True, default=str).encode()).hexdigest()
    key = hashlib.sha1(f"{src}|{src.stat().st_mtime}|{machine['name']}|{filament['name']}|{settings_id}"
                       f"|{fil.get('color') or ''}"
                       .encode()).hexdigest()[:10]
    out = work / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', display_name(src))[:40]}-{key}.gcode.3mf"
    if out.is_file():                                       # sliced the same way a moment ago
        job = read_job(out, source=src)
        job.sliced_here = True
        return job
    settings = []
    colour = str(fil.get("color") or "")
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", colour):     # the spool's own colour: the preview looks like the print
        filament = {**filament, "filament_colour": [colour.upper()]}
    for name, prof in (("machine", machine), ("process", process), ("filament", filament)):
        p = work / f"{key}-{name}.json"
        p.write_text(json.dumps({**prof, "from": "system"}, ensure_ascii=False), encoding="utf-8")
        settings.append(p)
    bed = str(model.get("default_bed_type") or "")

    def slice_with(arrange: str):
        cmd = [str(slicer.exe), "--arrange", arrange, "--orient", "0"]
        if bed:
            cmd += ["--curr-bed-type", bed]
        cmd += ["--load-settings", f"{settings[0]};{settings[1]}", "--load-filaments", str(settings[2]),
                "--slice", "1", "--export-3mf", str(out), str(src)]
        return subprocess.run(cmd, capture_output=True, timeout=SLICE_TIMEOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                              cwd=str(slicer.exe.parent))
    # A project keeps its creator's placement (re-arranged, supports can land
    # off the plate: found 2026-11-21); loose models are centred. A project
    # laid out for a bigger plate than this one is arranged as a second try.
    tries = ["0", "1"] if project else ["1"]
    r = None
    with _slice_lock:
        try:
            for arrange in tries:
                r = slice_with(arrange)
                if out.is_file():
                    break
        except subprocess.TimeoutExpired:
            raise PrepError("slicing took too long - the model may be too detailed")
        except OSError as e:
            raise PrepError(f"the slicer could not be started ({type(e).__name__})")
        finally:
            for p in settings:
                try:
                    p.unlink()
                except OSError:
                    pass
    if not out.is_file():
        tail = ((r.stderr or r.stdout or b"") if r is not None else b"").decode("utf-8", "replace")             .strip().splitlines()[-1:] or [""]
        print(f"[Printer] slicer exit {r.returncode if r is not None else '?'}: {tail[0][:200]}")
        raise PrepError("the slicer could not slice this model (it may be broken, empty, or too big for the plate)")
    try:
        _stamp_model_id(out, str(model.get("model_id") or ""))
    except Exception as e:
        print(f"[Printer] model id not stamped: {e}")
    job = read_job(out, source=src)
    job.sliced_here = True
    return job


def _rgb(hexcolor: str) -> tuple | None:
    h = str(hexcolor or "").lstrip("#")[:6]
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else None
    except ValueError:
        return None


def pick_filament(loaded: list[dict], material: str = "") -> dict:
    """The spool to slice for: the one the user named by material ("PETG"),
    else the one feeding now / the first loaded. {} when none is reported."""
    if material:
        m = material.strip().casefold()
        for test in (lambda t: t == m, lambda t: t.startswith(m), lambda t: m in t):
            hit = [s for s in loaded if test(str(s.get("type") or "").casefold())]
            if hit:
                return hit[0]
        raise PrepError(f"no {material} is loaded in the printer")
    return loaded[0] if loaded else {}


def choose_slots(job: PrintJob, loaded: list[dict]) -> list[dict]:
    """For each filament the job uses, the loaded spool that gives it: the same
    spool id, else the same material in the nearest colour. [] when the
    printer reports no spools (it prints from whatever is in it)."""
    if not loaded or not job.filaments:
        return []
    out = []
    for f in job.filaments:
        same = [s for s in loaded if f.get("idx") and s.get("idx") == f["idx"]] or \
               [s for s in loaded if str(s.get("type") or "").upper() == str(f.get("type") or "").upper()]
        if not same:
            raise PrepError(f"the model needs {f.get('type') or 'a filament'} and none is loaded in the printer")
        want = _rgb(f.get("color"))
        if want and len(same) > 1:
            same.sort(key=lambda s: sum((a - b) ** 2 for a, b in zip(_rgb(s.get("color")) or (999,) * 3, want)))
        out.append(same[0])
    return out


def remote_name(job: PrintJob) -> str:
    """The name on the printer's storage: plain letters (its screen and its
    FTP server are not trusted with more)."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", job.name).strip("._") or "print"
    return f"{base[:48]}.gcode.3mf"


def md5_upper(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()

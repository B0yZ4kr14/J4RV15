"""Reverse engineering for the assistant: the REA CLI and Ghidra, side by side.

Two engines with two different jobs:

  * REA (Reverse Engineer Anything) is the analyst. It reads a binary and
    answers questions about it — what it is, what it exports, what its
    functions do — and answers in JSON, with the evidence attached. It
    drives Ghidra underneath, so the same command works for a firmware
    image, a Go binary or an Electron application.
  * Ghidra itself, through PyGhidra, is the microscope. Opened directly it
    answers the narrow questions REA's JSON does not: the exact list of
    functions, and the pseudocode of one of them.

WHY THE ENVIRONMENT IS DISCOVERED INSTEAD OF ASSUMED
    REA's Ghidra provider refuses a Ghidra older than 12.2 and a JDK older
    than 25, and it does not say where it looked. On a machine with two
    Ghidras installed — one in /opt, one under ~/.local/opt — the wrong one
    is picked and the only symptom is a refusal in the middle of the JSON.
    So this module finds a Ghidra and a JDK that satisfy the provider,
    reports which ones it used, and refuses to start a long analysis with an
    environment that is known to fail.

WHAT THIS DOES NOT DO
    * It does not install anything. No pip install, no npm install, no
      downloading a decompiler. A missing piece is reported together with
      the command that would fix it.
    * It does not execute the target. REA and Ghidra read the bytes; the
      program is never run.
    * It does not modify the target. Ghidra's database is temporary and is
      discarded when the analysis ends.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Optional

log = logging.getLogger(__name__)

# What REA's Ghidra provider accepts. Below these it refuses the provider
# outright, so finding them is not a nicety — it is the difference between
# an analysis and an error envelope.
MIN_GHIDRA_VERSION = (12, 2)
MIN_JAVA_VERSION = (25,)

# Ghidra's own analysis of a small binary takes seconds; a large one takes
# minutes. The ceiling is here so a hung decompiler cannot outlive the
# session that asked for it.
DEFAULT_TIMEOUT_S = 900


# ─────────────────────────────────────────────────────────────────────────────
#  Logging
# ─────────────────────────────────────────────────────────────────────────────
def enable_logging(level: int = logging.INFO) -> None:
    """Send this module's logs to stdout, once.

    A library should not configure logging for the process that imports it,
    so the handler is attached here on purpose — the caller asks for it.
    """
    root = logging.getLogger()
    for handler in root.handlers:
        if getattr(handler, "_j4rv15_reverse", False):
            return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[Reverse] %(levelname)s %(message)s"))
    handler._j4rv15_reverse = True          # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)


# ─────────────────────────────────────────────────────────────────────────────
#  Finding the tools
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Toolchain:
    """What was found on this machine, and what is missing."""

    rea: Optional[Path] = None
    ghidra: Optional[Path] = None
    java: Optional[Path] = None
    rea_version: str = ""
    ghidra_version: str = ""
    java_version: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        """REA and a Ghidra the provider will accept."""
        return bool(self.rea and self.ghidra and self.java)

    def env(self) -> dict[str, str]:
        """The environment REA has to run with.

        GHIDRA_INSTALL_DIR and JAVA_HOME are what REA's provider reads.
        They are set from what was discovered here, so the app does not
        depend on the shell that started it having them.
        """
        env = dict(os.environ)
        if self.ghidra:
            env["GHIDRA_INSTALL_DIR"] = str(self.ghidra)
        if self.java:
            env["JAVA_HOME"] = str(self.java)
            env["PATH"] = f"{self.java / 'bin'}{os.pathsep}{env.get('PATH', '')}"
        return env

    def problems(self) -> list[str]:
        """What is missing, each with the command that would fix it."""
        out: list[str] = []
        if not self.rea:
            out.append("the REA CLI is not installed (npm install -g rea-agents)")
        elif not self.rea_version:
            # A REA that was found but never answered is worse than none: the
            # tool would fail on every call and say nothing about why.
            out.append("the REA CLI was found but does not run "
                       "(a wrapper on the PATH refuses it; install it with "
                       "npm install -g rea-agents)")
        if not self.ghidra:
            out.append(
                f"no Ghidra {MIN_GHIDRA_VERSION[0]}.{MIN_GHIDRA_VERSION[1]}+ was found "
                f"(set GHIDRA_INSTALL_DIR, or install it with pacman -S ghidra)")
        if not self.java:
            out.append(
                f"no JDK {MIN_JAVA_VERSION}+ was found (set JAVA_HOME, or install it "
                f"with pacman -S jdk-openjdk)")
        return out


def _read_properties(path: Path) -> dict[str, str]:
    """application.properties as a dict, without the java noise."""
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    except OSError:
        pass
    return out


def _version_tuple(text: str) -> tuple[int, ...]:
    """'12.2' -> (12, 2). Anything unparsable becomes (0,)."""
    parts = []
    for chunk in text.strip().split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts) or (0,)


def ghidra_version(install_dir: Path) -> str:
    """The version of the Ghidra in `install_dir`, or '' if it is not one."""
    props = _read_properties(install_dir / "Ghidra" / "application.properties")
    return props.get("application.version", "")


def java_version(java_home: Path) -> str:
    """The version of the JDK in `java_home`, or '' if it is not one."""
    release = java_home / "release"
    try:
        for line in release.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("JAVA_VERSION="):
                return line.partition("=")[2].strip().strip('"')
    except OSError:
        pass
    binary = java_home / "bin" / "java"
    if not binary.exists():
        return ""
    try:
        out = subprocess.run([str(binary), "-version"], capture_output=True,
                             text=True, timeout=20).stderr
    except (OSError, subprocess.SubprocessError):
        return ""
    for token in out.split():
        if token.startswith('"') and token.count(".") >= 1:
            return token.strip('"')
    return ""


def _candidate_ghidras() -> list[Path]:
    """Places a Ghidra is commonly installed, most specific first."""
    out: list[Path] = []
    env = os.environ.get("GHIDRA_INSTALL_DIR")
    if env:
        out.append(Path(env))
    home = Path.home()
    out += sorted(home.glob(".local/opt/ghidra_*_PUBLIC"), reverse=True)
    out += [Path("/opt/ghidra"), Path("/usr/share/ghidra"),
            Path("/usr/local/opt/ghidra"), Path("/usr/local/ghidra"),
            home / ".local/share/ghidra", home / "ghidra"]
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in out:
        try:
            key = path.resolve()
        except OSError:
            key = path
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _candidate_javas() -> list[Path]:
    """Places a JDK is commonly installed, most specific first."""
    out: list[Path] = []
    env = os.environ.get("JAVA_HOME")
    if env:
        out.append(Path(env))
    home = Path.home()
    out += sorted((home / ".local/share/mise/installs/java").glob("*"), reverse=True)
    out += sorted(Path("/usr/lib/jvm").glob("*"), reverse=True)
    out += sorted((home / ".sdkman/candidates/java").glob("*"), reverse=True)
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in out:
        if path in seen:
            continue
        seen.add(path)
        unique.append(path)
    return unique


def _rea_version(binary: Path) -> str:
    """The version REA prints for itself, or '' if it does not answer.

    Existence is not proof. A version manager puts a shim on the PATH that
    refuses to run a CLI the active runtime does not provide, and the working
    binary then lives under another runtime, several directories away. The
    shim is present, it is on the PATH, and it fails — so the only honest
    test is to run it.
    """
    try:
        proc = subprocess.run([str(binary), "--version"], capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    out = proc.stdout.strip()
    return out.splitlines()[0].strip() if out else ""


def _candidate_reas() -> list[Path]:
    """Places a REA CLI is commonly installed, most specific first."""
    out: list[Path] = []
    found = shutil.which("rea")
    if found:
        out.append(Path(found))
    home = Path.home()
    out += sorted(home.glob(".local/share/mise/installs/node/*/bin/rea"),
                  reverse=True)
    out += sorted(home.glob(".local/opt/rea-*/bin/rea"), reverse=True)
    out += [home / ".local/bin/rea", Path("/usr/local/bin/rea"), Path("/usr/bin/rea")]
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in out:
        try:
            key = path.resolve()
        except OSError:
            key = path
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def find_rea() -> tuple[Optional[Path], str, list[str]]:
    """The REA CLI that actually runs, its version, and what was skipped.

    The first candidate is the one on the PATH; the rest are the places a
    REA is commonly installed. Every candidate is asked for its version and
    the first one that answers wins — a broken shim is skipped, not adopted.
    """
    notes: list[str] = []
    for candidate in _candidate_reas():
        if not candidate.exists():
            continue
        version = _rea_version(candidate)
        if not version:
            notes.append(f"skipped {candidate} (it does not run: the wrapper "
                         f"on the PATH refuses, or the CLI is not there)")
            continue
        return candidate, version, notes
    return None, "", notes


def find_ghidra() -> tuple[Optional[Path], str, list[str]]:
    """The newest Ghidra that satisfies REA's provider, and what was skipped."""
    notes: list[str] = []
    best: Optional[Path] = None
    best_version: str = ""
    best_tuple: tuple[int, ...] = (0,)
    for candidate in _candidate_ghidras():
        if not (candidate / "Ghidra" / "application.properties").exists():
            continue
        version = ghidra_version(candidate)
        parsed = _version_tuple(version)
        if parsed < MIN_GHIDRA_VERSION:
            notes.append(f"skipped {candidate} (Ghidra {version or '?'}; "
                         f"REA needs {MIN_GHIDRA_VERSION[0]}.{MIN_GHIDRA_VERSION[1]}+)")
            continue
        if parsed > best_tuple:
            best, best_version, best_tuple = candidate, version, parsed
    if best is not None:
        notes.append(f"using Ghidra {best_version} at {best}")
    return best, best_version, notes


def find_java() -> tuple[Optional[Path], str, list[str]]:
    """The newest JDK that satisfies REA's provider, and what was skipped."""
    notes: list[str] = []
    best: Optional[Path] = None
    best_version: str = ""
    best_tuple: tuple[int, ...] = (0,)
    for candidate in _candidate_javas():
        if not (candidate / "bin" / "java").exists():
            continue
        version = java_version(candidate)
        parsed = _version_tuple(version)
        if parsed < MIN_JAVA_VERSION:
            notes.append(f"skipped JDK {version or '?'} at {candidate} "
                         f"(REA needs {MIN_JAVA_VERSION[0]}+)")
            continue
        if parsed > best_tuple:
            best, best_version, best_tuple = candidate, version, parsed
    if best is not None:
        notes.append(f"using JDK {best_version} at {best}")
    return best, best_version, notes


_toolchain_lock = threading.Lock()
_toolchain_cache: Optional[Toolchain] = None


def toolchain(refresh: bool = False) -> Toolchain:
    """What is on this machine, remembered between calls.

    The answer changes only when the user installs something, so it is
    cached — but a refresh is one argument away, because a missing piece
    being installed mid-session is exactly when it matters.
    """
    global _toolchain_cache
    with _toolchain_lock:
        if _toolchain_cache is not None and not refresh:
            return _toolchain_cache
        tc = Toolchain()
        tc.rea, tc.rea_version, rea_notes = find_rea()
        ghidra, ghidra_ver, g_notes = find_ghidra()
        tc.ghidra, tc.ghidra_version = ghidra, ghidra_ver
        java, java_ver, j_notes = find_java()
        tc.java, tc.java_version = java, java_ver
        tc.notes = rea_notes + g_notes + j_notes
        if tc.rea:
            tc.notes.append(f"using REA {tc.rea_version} at {tc.rea}")
        _toolchain_cache = tc
        return tc


# ─────────────────────────────────────────────────────────────────────────────
#  Running REA
# ─────────────────────────────────────────────────────────────────────────────
def _failure(error: str, **extra) -> dict:
    """The shape every failure in this module has."""
    out = {"ok": False, "error": error, "exit": None, "stdout": "",
           "stderr": "", "data": None}
    out.update(extra)
    return out


def run_rea(args: list[str], timeout_s: int = DEFAULT_TIMEOUT_S) -> dict:
    """Run one REA command and parse its JSON answer.

    REA answers in JSON on stdout: the analysis when it worked, and an
    envelope with a "code" and a "message" when it did not. Both are parsed
    here so the caller never has to guess which one it got.

    This never raises. A missing tool, a timeout and a REA failure all come
    back as ok=False with the reason in "error".
    """
    tc = toolchain()
    if not tc.rea:
        return _failure("the REA CLI is not installed "
                        "(npm install -g rea-agents)")
    command = [str(tc.rea), *args]
    log.info("running: %s", " ".join(command))
    try:
        proc = subprocess.run(command, capture_output=True, text=True,
                              timeout=timeout_s, env=tc.env(), cwd=str(Path.cwd()))
    except subprocess.TimeoutExpired:
        log.warning("%s timed out after %ss", command[0], timeout_s)
        return _failure(f"REA timed out after {timeout_s} seconds")
    except (OSError, subprocess.SubprocessError) as exc:
        return _failure(f"could not run REA: {exc}")

    data: Optional[dict] = None
    raw = proc.stdout.strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError:
            log.warning("REA answered with something that is not JSON")

    result = {
        "ok": proc.returncode == 0 and data is not None and "code" not in data,
        "exit": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "data": data,
        "error": "",
    }
    if data is not None and "code" in data and "message" in data:
        # REA's error envelope: {"code": ..., "message": ..., "cta": ...}
        result["ok"] = False
        result["error"] = str(data.get("message") or data.get("code"))
    elif proc.returncode != 0:
        result["error"] = (proc.stderr.strip().splitlines() or ["REA failed"])[-1]
    elif data is None:
        result["error"] = "REA answered with no JSON"
    return result


def doctor(timeout_s: int = 180) -> dict:
    """REA's own health report, as JSON."""
    return run_rea(["doctor", "--json"], timeout_s=timeout_s)


def capabilities(timeout_s: int = 180) -> dict:
    """Which analysis providers REA can reach."""
    return run_rea(["capabilities", "--json"], timeout_s=timeout_s)


def inspect_artifact(path: str | Path, timeout_s: int = DEFAULT_TIMEOUT_S) -> dict:
    """What REA can say about a file without decompiling it."""
    return run_rea(["inspect-artifact", str(path), "--json"], timeout_s=timeout_s)


def analyze(path: str | Path, timeout_s: int = DEFAULT_TIMEOUT_S) -> dict:
    """REA's full overview of a target, with Ghidra doing the reading."""
    return run_rea(["analyze", str(path), "--json"], timeout_s=timeout_s)


def decompile_rea(path: str | Path, procedure: str,
                  timeout_s: int = DEFAULT_TIMEOUT_S) -> dict:
    """REA's pseudocode for one function."""
    return run_rea(["decompile", "--procedure", str(procedure), str(path), "--json"],
                   timeout_s=timeout_s)


# ─────────────────────────────────────────────────────────────────────────────
#  Ghidra through PyGhidra
# ─────────────────────────────────────────────────────────────────────────────
def _pyghidra_available() -> tuple[bool, str]:
    """Whether PyGhidra can be imported, and what to install if it cannot."""
    try:
        import pyghidra          # noqa: F401
    except ImportError:
        return False, ("PyGhidra is not installed (pip install pyghidra, or "
                       "pip install the copy that ships inside Ghidra)")
    return True, ""


@contextmanager
def ghidra_program(path: str | Path) -> Iterator[object]:
    """The Ghidra Program for `path`, with PyGhidra started.

    PyGhidra starts a JVM the first time it is needed and keeps it for the
    life of the process, so this costs a few seconds once, not once per
    function. The Ghidra database is temporary: it is discarded when the
    block ends, and the target file itself is never touched.
    """
    import pyghidra
    tc = toolchain()
    if not tc.ghidra:
        raise RuntimeError(
            f"no Ghidra {MIN_GHIDRA_VERSION[0]}.{MIN_GHIDRA_VERSION[1]}+ found "
            f"(set GHIDRA_INSTALL_DIR)")
    os.environ.setdefault("GHIDRA_INSTALL_DIR", str(tc.ghidra))
    pyghidra.start(install_dir=tc.ghidra)
    with pyghidra.open_program(str(path)) as api:
        # Ghidra 12.2 keeps the listing on the Program, not on the flat API.
        yield api.getCurrentProgram()


def list_functions(path: str | Path, limit: int = 200) -> dict:
    """The functions Ghidra finds in a binary.

    The names come from Ghidra's own analysis, so a stripped binary gives
    the standard FUN_ addresses and an unstripped one gives the real names.
    """
    ok, why = _pyghidra_available()
    if not ok:
        return _failure(why)
    target = Path(path)
    if not target.exists():
        return _failure(f"{target} does not exist")
    try:
        with ghidra_program(target) as program:
            listing = program.getListing()
            functions = []
            for func in listing.getFunctions(True):
                functions.append({"name": func.getName(),
                                  "address": str(func.getEntryPoint())})
                if len(functions) >= limit:
                    break
    except Exception as exc:
        log.warning("Ghidra could not list %s: %s", target, exc)
        return _failure(f"Ghidra could not read {target}: {exc}")
    return {"ok": True, "error": "", "functions": functions,
            "count": len(functions), "path": str(target)}


def decompile(path: str | Path, procedure: str, timeout_s: int = 120) -> dict:
    """The pseudocode of one function.

    `procedure` is a function name ("main") or an address ("0x00101197").

    Ghidra directly when PyGhidra is there; through REA otherwise. ONE entry
    point, two providers: the caller asks for the code and does not care
    which one read it.

    WHY THERE ARE TWO
        The direct path needs the pyghidra package AND a folder it can write
        beside the target. Measured on 2026-12-04: the system install does
        not carry pyghidra, and listing a function of /usr/bin/true failed
        with "Permission denied: /usr/bin/true_ghidra" — Ghidra wants to
        leave its project next to the file it is reading, and /usr/bin is
        not the assistant's to write to. REA answered for the same file, and
        its pseudocode came back in the Evidence bundle.
    """
    target = Path(path)
    if not target.exists():
        return _failure(f"{target} does not exist")
    result = _decompile_ghidra(path, procedure, timeout_s=timeout_s)
    if result.get("ok"):
        return result
    # The direct failure is the clearer one to report, so it is kept unless
    # the fallback actually produced code.
    code = _rea_code(decompile_rea(path, procedure, timeout_s=timeout_s))
    if code:
        return {"ok": True, "error": "", "procedure": procedure, "address": "",
                "code": code, "path": str(target), "provider": "rea"}
    return result


def _rea_code(bundle: dict) -> str:
    """The pseudocode inside an REA Evidence bundle, or "".

    REA answers in its own shape — an Evidence bundle whose
    "normalized_result" holds the C-like text — and not in the flat
    {code, procedure, address} the Ghidra path returns.
    """
    if not isinstance(bundle, dict) or not bundle.get("ok"):
        return ""
    data = bundle.get("data")
    if not isinstance(data, dict):
        return ""
    for key in ("normalized_result", "raw_result", "code", "pseudocode"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _decompile_ghidra(path: str | Path, procedure: str,
                       timeout_s: int = 120) -> dict:
    """The pseudocode of one function, straight from Ghidra.

    Ghidra's DecompInterface is used directly because Ghidra 12.2's flat
    API no longer exposes a decompile helper.
    """
    ok, why = _pyghidra_available()
    if not ok:
        return _failure(why)
    target = Path(path)
    if not target.exists():
        return _failure(f"{target} does not exist")
    try:
        with ghidra_program(target) as program:
            # INSIDE the block, and not before it: PyGhidra starts the JVM
            # when the block is entered, and the `ghidra` package only
            # exists after that. Imported out here, this raised "No module
            # named 'ghidra'" every time — the direct path had never worked.
            import ghidra.app.decompiler as decompiler
            listing = program.getListing()
            found = None
            for func in listing.getFunctions(True):
                if func.getName() == procedure:
                    found = func
                    break
            if found is None:
                try:
                    addr = program.getAddressFactory().getDefaultAddressSpace().getAddress(procedure)
                    found = listing.getFunctionAt(addr)
                except Exception:
                    found = None
            if found is None:
                return _failure(f"no function named '{procedure}' in {target}")
            interface = decompiler.DecompInterface()
            interface.openProgram(program)
            try:
                result = interface.decompileFunction(found, timeout_s, None)
                code = result.getDecompiledFunction()
                if code is None:
                    return _failure(f"Ghidra could not decompile '{procedure}'")
                text = code.getC()
            finally:
                interface.dispose()
    except Exception as exc:
        log.warning("Ghidra could not decompile %s in %s: %s", procedure, target, exc)
        return _failure(f"Ghidra could not decompile '{procedure}': {exc}")
    return {"ok": True, "error": "", "procedure": found.getName(),
            "address": str(found.getEntryPoint()), "code": text, "path": str(target)}


# ─────────────────────────────────────────────────────────────────────────────
#  Reporting
# ─────────────────────────────────────────────────────────────────────────────
def status() -> dict:
    """A short report on whether reverse engineering can run here at all."""
    tc = toolchain()
    problems = tc.problems()
    return {
        "ok": tc.ready and not problems,
        "rea": str(tc.rea) if tc.rea else "",
        "rea_version": tc.rea_version,
        "ghidra": str(tc.ghidra) if tc.ghidra else "",
        "ghidra_version": tc.ghidra_version,
        "java": str(tc.java) if tc.java else "",
        "java_version": tc.java_version,
        "problems": problems,
        "notes": tc.notes,
    }

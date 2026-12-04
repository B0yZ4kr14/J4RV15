"""
plugins/_printer_core.py — shared 3D-printer connectivity layer for the JARVIS
printer plugin suite.

The leading underscore matters: core/plugin_loader.py SKIPS files starting with
"_", so this is treated as a shared helper, never loaded as a plugin. It will
not appear in the Plugin Manager, and that is correct — but it MUST be
downloaded alongside printer_control.py, in the same plugins/ folder, or that
plugin cannot load. The real plugins import from it:

    from plugins._printer_core import get_active_backend, PrinterStatus

Design goal — support ALL Bambu + ALL network-capable Creality by PROTOCOL
FAMILY, not per-model code:

  • Bambu Lab       -> local MQTT (mqtts://<ip>:8883, user 'bblp',
                       password = 8-digit access code, topics keyed by serial).
                       One backend covers EVERY Bambu model (A1 … P2S … H2D).
  • Creality/Klipper-> Moonraker HTTP (http://<ip>:7125). One backend covers
                       K1/K2/Ender-3 V3 KE and any Klipper host. (Stubbed for a
                       later phase — the interface is here so plugins can be
                       written against it now.)

Credentials live ONLY in config/api_keys.json (never in code, never hard-coded).
Nothing here is proprietary — these are the printers' documented local endpoints.

Third-party dependency: `paho-mqtt` (for Bambu). It is imported lazily inside
connect() so a missing install can never stop this module from importing or the
plugin from loading — the user just gets a friendly "please install" message.

    pip install paho-mqtt
"""
from __future__ import annotations

import json
import socket
import ssl
import threading
import time
import uuid
from dataclasses import dataclass, field

from memory.config_manager import get_plugin_config, save_plugin_config

# Shared config namespace, so that if more printer plugins are ever added a user
# still enters their connection details only once. As of today the suite is one
# plugin — printer_control — and this file is its only companion.
# Values are entered through the generic plugin-settings UI — the
# plugins declare PLUGIN_SETTINGS with this same "namespace", so one form drives
# all of them. Stored at config/api_keys.json > plugin_config > "printer".
PRINTER_NS = "printer"

# When the stored IP doesn't answer (the router gave the printer another
# address), the whole /24 is asked for the printer's port: _ip_scan_candidates.


def get_active_printer() -> dict | None:
    """The configured printer, or None if the user hasn't filled it in yet.

    Returns a normalised dict:
        {"brand": "bambu", "model": "P2S", "ip": "192.168.1.50",
         "access_code": "12345678", "serial": "01P00A..."}
    Credentials come straight from config (entered via the settings UI) — never
    logged, never embedded in code.
    """
    cfg = get_plugin_config(PRINTER_NS)
    ip = (cfg.get("ip") or "").strip()
    if not ip:
        return None
    return {
        "brand":       (cfg.get("brand") or "bambu").strip().lower(),
        "model":       (cfg.get("model") or "").strip(),
        "ip":          ip,
        "access_code": (cfg.get("access_code") or "").strip(),
        "serial":      (cfg.get("serial") or "").strip(),
    }


def save_printer(brand: str, model: str, ip: str, access_code: str = "",
                 serial: str = "") -> None:
    """Convenience writer (the settings UI can also write the namespace directly
    via config_manager.save_plugin_config)."""
    save_plugin_config(PRINTER_NS, {
        "brand":       (brand or "").strip().lower(),
        "model":       (model or "").strip(),
        "ip":          (ip or "").strip(),
        "access_code": (access_code or "").strip(),
        "serial":      (serial or "").strip(),
    })


# ─────────────────────────────────────────────────────────────────────────────
# Status model — a printer-agnostic snapshot the plugins and Gemini read from.
# Every field is Optional so a backend fills in only what it actually knows.
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class PrinterStatus:
    state:          str          = "unknown"   # printing|paused|idle|finished|failed|offline|unknown
    progress:       float | None = None        # 0..100
    layer:          int   | None = None
    total_layers:   int   | None = None
    remaining_min:  int   | None = None
    nozzle_temp:    float | None = None
    nozzle_target:  float | None = None
    bed_temp:       float | None = None
    bed_target:     float | None = None
    chamber_temp:   float | None = None
    file_name:      str   | None = None
    error_code:     str   | None = None        # non-empty => printer is reporting an error
    raw:            dict         = field(default_factory=dict)

    @property
    def busy(self) -> bool:
        return self.state in ("printing", "paused")

    @property
    def live_error(self) -> str | None:
        """An error that matters NOW: one on a print that is running or held.
        After a print ends the printer keeps its last code - a cancelled print
        leaves 0300-400C and the state FAILED (found 2026-11-21) - and it
        takes a new print all the same, as the maker's own app shows."""
        return self.error_code if self.busy else None

    @staticmethod
    def code_text(code) -> str:
        """The printer's error number the way its screen and wiki write it."""
        try:
            h = f"{int(code):08X}"
            return f"{h[:4]}-{h[4:]}"
        except (TypeError, ValueError):
            return str(code)

    def one_line(self) -> str:
        """A compact English summary; JARVIS re-speaks it in the user's language."""
        if self.state == "offline":
            return "The printer is offline or unreachable."
        bits = [f"state={self.state}"]
        if self.progress is not None:
            bits.append(f"{self.progress:.0f}% done")
        if self.layer is not None and self.total_layers:
            bits.append(f"layer {self.layer}/{self.total_layers}")
        if self.remaining_min is not None:
            bits.append(f"~{self.remaining_min} min left")
        if self.nozzle_temp is not None:
            bits.append(f"nozzle {self.nozzle_temp:.0f}°C")
        if self.bed_temp is not None:
            bits.append(f"bed {self.bed_temp:.0f}°C")
        if self.chamber_temp is not None:
            bits.append(f"chamber {self.chamber_temp:.0f}°C")
        if self.file_name:
            bits.append(f'file "{self.file_name}"')
        if self.live_error:
            bits.append(f"ERROR {self.code_text(self.live_error)}")
        elif self.error_code:
            bits.append(f"the last print ended with code {self.code_text(self.error_code)} "
                        "(ready for a new print)")
        return ", ".join(bits)


# ─────────────────────────────────────────────────────────────────────────────
# Abstract backend — the single interface every protocol implements. Plugins
# only ever touch these methods; they never know if it's Bambu or Klipper.
# ─────────────────────────────────────────────────────────────────────────────
class PrinterBackend:
    brand = "generic"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def connect(self, timeout: float = 8.0) -> bool:
        raise NotImplementedError

    def disconnect(self) -> None:
        pass

    @property
    def connected(self) -> bool:
        return False

    def get_status(self) -> PrinterStatus:
        raise NotImplementedError

    def pause(self)  -> bool: raise NotImplementedError
    def resume(self) -> bool: raise NotImplementedError
    def stop(self)   -> bool: raise NotImplementedError
    def set_light(self, on: bool) -> bool: raise NotImplementedError

    # Extended control (full voice control). Each protocol implements these in
    # its own dialect; the plugins only ever call these semantic methods.
    def set_temperature(self, target: str, celsius: int) -> bool:
        """target: 'nozzle' or 'bed'. celsius 0 = heater off."""
        raise NotImplementedError

    def set_fan(self, on: bool, percent: int = 100) -> bool:
        raise NotImplementedError

    def set_speed(self, level: int) -> bool:
        """level 1=silent, 2=standard, 3=sport, 4=ludicrous."""
        raise NotImplementedError

    def home(self) -> bool:
        raise NotImplementedError

    def gcode(self, line: str) -> bool:
        """Escape hatch — send a raw G-code line."""
        raise NotImplementedError

    def camera_feed(self) -> "CameraFeed":
        """The printer's own camera as a stream of JPEG frames. Raises a
        PrinterError whose text says why when there is none to open."""
        raise PrinterError("this printer has no camera I know how to open.")

    # Printing a file (plugins/_print_prep.py makes the file).
    def describe_hardware(self) -> dict:
        """What the slicer must know: {"nozzle": "0.4", "filaments": [...]}
        where each filament is {"type","color","idx","slot"} as loaded."""
        return {"nozzle": "", "filaments": []}

    def upload(self, local_path, remote_name: str, progress=None) -> None:
        raise PrinterError("sending files to this printer is not supported yet.")

    def start_print(self, remote_name: str, job, slots: list | None = None) -> bool:
        raise PrinterError("starting prints on this printer is not supported yet.")


# ─────────────────────────────────────────────────────────────────────────────
# Bambu Lab — local MQTT. Covers every Bambu model.
# ─────────────────────────────────────────────────────────────────────────────
class BambuBackend(PrinterBackend):
    brand = "bambu"

    _GCODE_STATE = {
        "RUNNING":  "printing",
        "PAUSE":    "paused",
        "IDLE":     "idle",
        "FINISH":   "finished",
        "FAILED":   "failed",
        "PREPARE":  "printing",
        "SLICING":  "printing",
    }

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self._client = None
        self._connected = False
        self._report: dict = {}                 # merged partial reports from the printer
        self._lock = threading.Lock()
        self._got_data = threading.Event()

    # -- topics --
    @property
    def _serial(self) -> str:
        return (self.cfg.get("serial") or "").strip()

    @property
    def _topic_report(self)  -> str: return f"device/{self._serial}/report"
    @property
    def _topic_request(self) -> str: return f"device/{self._serial}/request"

    @staticmethod
    def _seq() -> str:
        return uuid.uuid4().hex[:8]

    def connect(self, timeout: float = 8.0) -> bool:
        ip   = (self.cfg.get("ip") or "").strip()
        code = (self.cfg.get("access_code") or "").strip()
        if not ip or not code or not self._serial:
            raise PrinterConfigError(
                "Bambu needs IP, 8-digit access code, and serial number "
                "(set them in the printer settings panel)."
            )

        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            raise PrinterDependencyError(
                "the 'paho-mqtt' package is not installed — run: pip install paho-mqtt"
            )

        # paho 2.x requires an explicit callback-API version; fall back for 1.x.
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)  # type: ignore[attr-defined]
        except (AttributeError, TypeError):
            client = mqtt.Client()

        client.username_pw_set("bblp", code)
        # Bambu presents a self-signed certificate on the local broker.
        client.tls_set(cert_reqs=ssl.CERT_NONE)
        client.tls_insecure_set(True)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect

        self._client = client
        self._got_data.clear()
        try:
            client.connect(ip, 8883, keepalive=60)
        except Exception as e:
            self._client = None
            raise PrinterConnectionError(f"could not reach the printer at {ip}: {e}")
        client.loop_start()

        # Wait for the first full status snapshot (pushall reply).
        self._got_data.wait(timeout=timeout)
        return self._connected

    def disconnect(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
        self._client = None
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    # -- paho callbacks --
    def _on_connect(self, client, userdata, flags, rc, *args):
        if rc == 0:
            self._connected = True
            client.subscribe(self._topic_report)
            self._request_full_status()
        else:
            self._connected = False

    def _on_disconnect(self, client, userdata, rc, *args):
        self._connected = False

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            return
        # Bambu sends partial updates; merge the "print" section so we keep a
        # complete picture even when a message carries only a few changed keys.
        with self._lock:
            for section, body in payload.items():
                if isinstance(body, dict):
                    self._report.setdefault(section, {}).update(body)
                else:
                    self._report[section] = body
        self._got_data.set()

    # -- commands --
    def _publish(self, obj: dict, qos: int = 0) -> bool:
        if self._client is None or not self._connected:
            return False
        try:
            # Compact: newer firmware (P2S, H2) refuses JSON with spaces in it.
            self._client.publish(self._topic_request, json.dumps(obj, separators=(",", ":")), qos=qos)
            return True
        except Exception:
            return False

    # -- printing a file --
    @staticmethod
    def _slot(tray: dict, ams_id, slot_id) -> dict | None:
        ftype = str(tray.get("tray_type") or "").strip()
        if not ftype:
            return None                                     # an empty slot reports only its id
        color = str(tray.get("tray_color") or "")[:6]
        return {"type": ftype, "color": f"#{color}" if color else "", "idx": str(tray.get("tray_info_idx") or ""),
                "ams_id": ams_id, "slot_id": slot_id}

    def describe_hardware(self) -> dict:
        """The nozzle and every loaded spool, as the printer reports them:
        AMS slots ("ams"), and the external spool ("vt_tray", or "vir_slot"
        on newer firmware). The spool in use comes first."""
        with self._lock:
            p = json.loads(json.dumps(self._report.get("print", {})))
            dev = json.loads(json.dumps(self._report.get("device", {}) or p.get("device", {}) or {}))
        nozzle = str(p.get("nozzle_diameter") or "")
        if not nozzle:
            info = ((dev.get("nozzle") or {}).get("info") or []) if isinstance(dev, dict) else []
            if info and isinstance(info[0], dict):
                nozzle = str(info[0].get("diameter") or "")
        slots: list[dict] = []
        ams = p.get("ams") or {}
        for unit in (ams.get("ams") or []) if isinstance(ams, dict) else []:
            try:
                aid = int(unit.get("id"))
            except (TypeError, ValueError):
                continue
            for tray in unit.get("tray") or []:
                try:
                    s = self._slot(tray, aid, int(tray.get("id")))
                except (TypeError, ValueError):
                    s = None
                if s:
                    slots.append(s)
        ext = [p.get("vt_tray")] if isinstance(p.get("vt_tray"), dict) else list(p.get("vir_slot") or [])
        for i, tray in enumerate(t for t in ext if isinstance(t, dict)):
            s = self._slot(tray, 255, i)
            if s:
                s["external"] = True
                slots.append(s)
        now = str((ams or {}).get("tray_now") or "") if isinstance(ams, dict) else ""
        if now.isdigit() and int(now) < 254:                # the spool feeding now goes first
            n = int(now)
            in_use = lambda s: not s.get("external") and (s["ams_id"] * 4 + s["slot_id"] == n
                                                          or (s["ams_id"] >= 128 and s["ams_id"] == n))
            slots.sort(key=lambda s: not in_use(s))
        try:
            nozzle = f"{float(nozzle):g}" if nozzle else ""
        except ValueError:
            pass
        return {"nozzle": nozzle, "filaments": slots}

    def upload(self, local_path, remote_name: str, progress=None) -> None:
        """The file onto the printer, the way Bambu Studio sends it: into the
        printer's internal memory over its file channel (:6000) when it has
        one and no card in - P2S, H2 - else onto its card or USB stick over
        FTPS. start_print then names the right place."""
        ip = (self.cfg.get("ip") or "").strip()
        code = (self.cfg.get("access_code") or "").strip()
        with self._lock:
            has_card = self._report.get("print", {}).get("sdcard")
        tunnel_err = None
        if has_card is not True:
            try:
                t = _Tunnel(ip, code)
            except (OSError, ssl.SSLError, PrinterError) as e:
                t, tunnel_err = None, e                  # an older printer: no such channel
            if t is not None:
                try:
                    if "emmc" in t.storages():
                        t.upload(local_path, remote_name, "emmc", progress)
                        self._stored_in = {remote_name: "emmc"}
                        return
                except (OSError, ssl.SSLError) as e:
                    raise PrinterConnectionError(f"the file could not be sent to the printer ({type(e).__name__})")
                finally:
                    t.close()
        self._ftps_upload(local_path, remote_name, progress)
        self._stored_in = {remote_name: "ftp"}

    def _ftps_upload(self, local_path, remote_name: str, progress=None) -> None:
        """Onto the printer's card or USB stick, over FTPS (implicit TLS on
        990, the same user and access code as MQTT)."""
        import ftplib
        import os as _os
        ip = (self.cfg.get("ip") or "").strip()
        code = (self.cfg.get("access_code") or "").strip()
        size = _os.path.getsize(local_path)
        sent = [0]

        def tick(block):
            sent[0] += len(block)
            if progress:
                try:
                    progress(sent[0], size)
                except Exception:
                    pass
        ftp = _ImplicitFTPS()
        try:
            ftp.connect(ip, 990, timeout=20)
            ftp.login("bblp", code)
            ftp.prot_p()
            with open(local_path, "rb") as f:
                try:
                    ftp.storbinary(f"STOR {remote_name}", f, blocksize=65536, callback=tick)
                except (ssl.SSLError, OSError, EOFError) as e:
                    # Some printers drop the data channel without a clean TLS
                    # goodbye after the last byte: judge by what arrived.
                    if sent[0] < size:
                        raise
                    print(f"[Printer] upload ended uncleanly after all bytes ({type(e).__name__}); checking size")
            try:
                there = ftp.size(remote_name)
            except Exception:
                there = None
            if there is not None and int(there) != size:
                raise PrinterConnectionError("the file did not arrive whole on the printer - try again.")
        except ftplib.error_perm as e:
            code = str(e)[:3]
            if code in ("553", "550", "552"):
                with self._lock:
                    has_card = self._report.get("print", {}).get("sdcard")
                if has_card is False:
                    # Files sent over the network go to the printer's
                    # removable storage (a USB stick or a memory card,
                    # depending on the model) - with none in it there is
                    # nowhere to put them (found on a P2S, 2026-11-21).
                    raise PrinterConnectionError(
                        "the printer has no USB stick or memory card in it, so it cannot take files over "
                        "the network - put one in the printer and try again")
                raise PrinterConnectionError("the printer could not store the file - its USB stick or "
                                             "memory card may be full or write-protected")
            raise PrinterConnectionError(f"the printer refused the file ({str(e)[:60]})")
        except PrinterError:
            raise
        except (OSError, EOFError, ftplib.Error) as e:
            raise PrinterConnectionError(
                f"the file could not be sent to the printer ({type(e).__name__}). On Bambu printers "
                "'LAN Only' and 'Developer Mode' must be on in the printer's network settings.")
        finally:
            try:
                ftp.quit()
            except Exception:
                try:
                    ftp.close()
                except Exception:
                    pass

    def start_print(self, remote_name: str, job, slots: list | None = None) -> bool:
        """Print plate `job.plate` of the uploaded file. `slots`: for each of
        the job's filaments, the loaded spool to use (describe_hardware's
        dicts); none or external: the external spool."""
        import hashlib
        h = hashlib.md5()
        with open(job.file, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        ams = [s for s in (slots or []) if s and not s.get("external")]
        use_ams = bool(ams) and len(ams) == len(slots or [])
        if use_ams:
            mapping = [s["ams_id"] * 4 + s["slot_id"] if s["ams_id"] < 128 else s["ams_id"] for s in ams]
            mapping2 = [{"ams_id": s["ams_id"], "slot_id": s["slot_id"]} for s in ams]
        else:
            mapping, mapping2 = [-1], [{"ams_id": 255, "slot_id": 0}]
        name = str(job.name or remote_name)[:60]
        import random
        internal = (getattr(self, "_stored_in", {}) or {}).get(remote_name) == "emmc"
        return self._publish({"print": {
            "sequence_id": str(random.randint(20000, 29999)),   # the range Bambu Studio uses
            "command": "project_file",
            "param": f"Metadata/plate_{int(job.plate)}.gcode",
            # internal memory is found by name; a card or stick by its FTP path
            "url": f"brtc://emmc/{remote_name}" if internal else f"ftp:///{remote_name}",
            "file": remote_name,
            "md5": "from_sd_card" if internal else h.hexdigest().upper(),
            "project_id": "0", "profile_id": "0", "task_id": "0", "subtask_id": "0",
            "subtask_name": name,
            "cfg": "0",
            "bed_type": "auto",
            "bed_leveling": True, "bed_levelling": True, "auto_bed_leveling": 0,
            "flow_cali": False, "extrude_cali_flag": 0, "extrude_cali_manual_mode": 0,
            "vibration_cali": False,
            "layer_inspect": True,
            "timelapse": False,
            "use_ams": use_ams,
            "ams_mapping": mapping,
            "ams_mapping2": mapping2,
        }}, qos=1)

    def refresh(self) -> None:
        """Ask the printer for its full report now (it otherwise sends changes)."""
        self._request_full_status()

    def _request_full_status(self) -> bool:
        return self._publish({"pushing": {"sequence_id": self._seq(),
                                          "command": "pushall"}})

    def pause(self) -> bool:
        return self._publish({"print": {"sequence_id": self._seq(), "command": "pause"}})

    def resume(self) -> bool:
        return self._publish({"print": {"sequence_id": self._seq(), "command": "resume"}})

    def stop(self) -> bool:
        return self._publish({"print": {"sequence_id": self._seq(), "command": "stop"}})

    def set_light(self, on: bool) -> bool:
        return self._publish({"system": {
            "sequence_id": self._seq(),
            "command": "ledctrl",
            "led_node": "chamber_light",
            "led_mode": "on" if on else "off",
            "led_on_time": 500, "led_off_time": 500,
            "loop_times": 0, "interval_time": 0,
        }})

    def gcode(self, line: str) -> bool:
        return self._publish({"print": {"sequence_id": self._seq(),
                                        "command": "gcode_line",
                                        "param": f"{line}\n"}})

    def set_temperature(self, target: str, celsius: int) -> bool:
        t = max(0, int(celsius))
        if target == "nozzle":
            return self.gcode(f"M104 S{t}")
        if target == "bed":
            return self.gcode(f"M140 S{t}")
        return False

    def set_fan(self, on: bool, percent: int = 100) -> bool:
        # Part-cooling fan (index P1 on Bambu). 0-100% mapped to 0-255.
        if not on:
            return self.gcode("M106 P1 S0")
        v = max(0, min(255, round(int(percent) * 255 / 100)))
        return self.gcode(f"M106 P1 S{v}")

    def set_speed(self, level: int) -> bool:
        lvl = int(level)
        if lvl not in (1, 2, 3, 4):
            return False
        return self._publish({"print": {"sequence_id": self._seq(),
                                        "command": "print_speed",
                                        "param": str(lvl)}})

    def home(self) -> bool:
        return self.gcode("G28")

    # -- camera --
    def light_is_on(self) -> bool | None:
        """Chamber light as last reported, or None if the printer never said."""
        with self._lock:
            lights = self._report.get("print", {}).get("lights_report")
        for node in lights if isinstance(lights, list) else []:
            if isinstance(node, dict) and node.get("node") == "chamber_light":
                return str(node.get("mode", "")).lower() == "on"
        return None

    def camera_feed(self) -> "CameraFeed":
        """Bambu has two camera dialects, and the printer says which it speaks:
        models that report an `ipcam.rtsp_url` (X1, H2, P2 series) serve RTSP
        over TLS on :322; the rest (P1, A1) serve bare JPEGs over TLS on :6000."""
        with self._lock:
            cam = dict(self._report.get("print", {}).get("ipcam") or {})
        ip   = (self.cfg.get("ip") or "").strip()
        code = (self.cfg.get("access_code") or "").strip()
        if str(cam.get("ipcam_dev", "1")) == "0":
            raise PrinterError("the printer reports that it has no camera.")
        url = str(cam.get("rtsp_url") or "").strip()
        if url.lower() == "disable":
            raise PrinterError(
                "the printer's LAN live view is switched off — turn on "
                "'LAN Only Liveview' in the printer's own settings, then ask again.")
        if url.lower().startswith("rtsp"):
            # The printer reports the URL without credentials; the password is
            # the same access code as MQTT. Never log the result.
            scheme, rest = url.split("://", 1)
            rest = rest.split("@", 1)[-1]
            return RtspFeed(f"{scheme}://bblp:{code}@{rest}")
        return BambuJpegFeed(ip, code)

    # -- status --
    def get_status(self) -> PrinterStatus:
        if not self._connected:
            return PrinterStatus(state="offline")
        with self._lock:
            p = dict(self._report.get("print", {}))

        def _f(key):
            v = p.get(key)
            return float(v) if isinstance(v, (int, float)) else None

        def _i(key):
            v = p.get(key)
            return int(v) if isinstance(v, (int, float)) else None

        gcode_state = str(p.get("gcode_state", "")).upper()
        err = p.get("print_error")
        error_code = str(err) if isinstance(err, int) and err != 0 else None

        return PrinterStatus(
            state         = self._GCODE_STATE.get(gcode_state, "idle" if not gcode_state else "unknown"),
            progress      = _f("mc_percent"),
            layer         = _i("layer_num"),
            total_layers  = _i("total_layer_num"),
            remaining_min = _i("mc_remaining_time"),
            nozzle_temp   = _f("nozzle_temper"),
            nozzle_target = _f("nozzle_target_temper"),
            bed_temp      = _f("bed_temper"),
            bed_target    = _f("bed_target_temper"),
            chamber_temp  = _f("chamber_temper"),
            file_name     = p.get("subtask_name") or p.get("gcode_file") or None,
            error_code    = error_code,
            raw           = p,
        )


class _Tunnel:
    """The printer's own file channel on TLS port 6000 - how Bambu Studio
    sends a print to printers that keep files in internal memory ("emmc":
    P2S, H2 series), with no USB stick or card needed. Frames: a 16-byte
    little-endian header (payload length, magic, frame counter, 0) and a
    payload; JSON control messages, a file chunk as JSON + "\\n\\n" + bytes.
    Wire format as documented by the open-bamboo-networking project
    (reverse-engineered on a P2S)."""

    LOGIN, CTRL = 0x0101013F, 0x0102013F           # client -> printer
    MT_JSON, MT_SETUP = 12289, 12291
    CMD_UPLOAD, CMD_ABILITY = 5, 7

    def __init__(self, ip: str, code: str, timeout: float = 10.0):
        import random
        self._seq = random.randint(1, 1 << 20)
        self._rx = b""
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE                  # the printer's own certificate
        raw = socket.create_connection((ip, 6000), timeout=timeout)
        self.sock = ctx.wrap_socket(raw)
        self.sock.settimeout(timeout)
        self._send(self.LOGIN, b"bblp".ljust(8, b"\0") + code.encode("ascii", "ignore")[:8].ljust(8, b"\0"))
        if self._frame()[0] & 0xFFFF != 0x013F:
            raise PrinterConnectionError("the printer did not accept the access code on its file channel")
        self._json({"sequence": 0, "mtype": self.MT_SETUP,
                    "req": {"t_av": 1, "mtype": self.MT_JSON, "peer_t": 3, "pid": uuid.uuid4().hex,
                            "ver": "02.07.00.55"}})
        for _ in range(8):
            body = self._reply()
            if body.get("mtype") == self.MT_SETUP:
                if body.get("result") not in (0, None):
                    raise PrinterConnectionError(f"the printer's file channel refused (result {body.get('result')})")
                break

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass

    # frames
    def _send(self, magic: int, payload: bytes) -> None:
        import struct
        self._seq += 1
        self.sock.sendall(struct.pack("<IIII", len(payload), magic, self._seq & 0xFFFFFFFF, 0) + payload)

    def _read(self, n: int) -> bytes:
        while len(self._rx) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise PrinterConnectionError("the printer closed its file channel")
            self._rx += chunk
        out, self._rx = self._rx[:n], self._rx[n:]
        return out

    def _frame(self) -> tuple[int, bytes]:
        import struct
        size, magic, _seq, _r = struct.unpack("<IIII", self._read(16))
        if size > 16 * 1024 * 1024:
            raise PrinterConnectionError("the printer's file channel sent nonsense")
        return magic, self._read(size)

    def _json(self, obj: dict, tail: bytes = b"") -> None:
        body = json.dumps(obj, separators=(",", ":")).encode()
        self._send(self.CTRL, body + (b"\n\n" + tail if tail else b""))

    def _reply(self) -> dict:
        _magic, payload = self._frame()
        text = payload.split(b"\n\n", 1)[0]
        try:
            return json.loads(text.decode("utf-8", "replace"))
        except ValueError:
            return {}

    def _ask(self, cmd: int, seq: int, tries: int = 32) -> dict:
        for _ in range(tries):
            body = self._reply()
            if body.get("cmdtype") == cmd and body.get("sequence") == seq:
                return body
        raise PrinterConnectionError("the printer did not answer on its file channel")

    # what it offers, and a file into it
    def storages(self) -> list[str]:
        seq = self._seq_json()
        self._json({"mtype": self.MT_JSON, "cmdtype": self.CMD_ABILITY, "sequence": seq,
                    "req": {"api_version": 3, "peer": "studio", "peer_t": 3}})
        rep = self._ask(self.CMD_ABILITY, seq).get("reply") or {}
        for key in ("upload_storage", "storage", "storage_list", "storages"):
            if isinstance(rep.get(key), list):
                return [str(s) for s in rep[key]]
        return []

    @staticmethod
    def _seq_json() -> int:
        import random
        return random.randint(1000, 60000)

    def upload(self, local_path, name: str, storage: str = "emmc", progress=None) -> None:
        import hashlib
        import os as _os
        total = _os.path.getsize(local_path)
        seq = self._seq_json()
        self._json({"mtype": self.MT_JSON, "cmdtype": self.CMD_UPLOAD, "sequence": seq,
                    "req": {"path": name, "storage": storage, "total": total, "type": "model"}})
        rep = self._ask(self.CMD_UPLOAD, seq)
        if rep.get("result") not in (1, 19):
            raise PrinterConnectionError(self._why(rep.get("result")))
        r = rep.get("reply") or {}
        chunk = max(1, min(65536, int(r.get("chunk_size") or 255))) * 1024
        md5 = hashlib.md5()
        sent = 0
        with open(local_path, "rb") as f:
            frag = 0
            while sent < total:
                data = f.read(chunk)
                md5.update(data)
                req = {"offset": sent, "size": len(data)}
                if sent + len(data) >= total:
                    req["file_md5"] = md5.hexdigest()
                # all chunks back to back: waiting for each answer breaks the
                # printer's pipeline (-9203 on a P2S)
                self._json({"mtype": self.MT_JSON, "cmdtype": self.CMD_UPLOAD, "sequence": seq,
                            "frag_id": frag, "req": req}, tail=data)
                sent += len(data)
                frag += 1
                if progress:
                    try:
                        progress(sent, total)
                    except Exception:
                        pass
        self.sock.settimeout(120)
        for _ in range(64):
            rep = self._ask(self.CMD_UPLOAD, seq)
            res = rep.get("result")
            if res in (0, 19):
                return
            if res != 1:
                raise PrinterConnectionError(self._why(res))
        raise PrinterConnectionError("the printer never confirmed the file")

    @staticmethod
    def _why(res) -> str:
        return {17: "the printer's storage is not available",
                20: "the printer's storage is full",
                5: "the printer is busy with another file - try again in a moment",
                }.get(res, f"the printer refused the file (code {res})")


import ftplib as _ftplib


class _ImplicitFTPS(_ftplib.FTP_TLS):
    """FTPS the way Bambu printers speak it: TLS from the first byte (port
    990), no server name sent (a printer on a local address refuses SNI), a
    self-signed certificate, and the data channel reusing the control
    channel's TLS session (the printer insists)."""

    def __init__(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        super().__init__(context=ctx)

    def connect(self, host="", port=990, timeout=20, source_address=None):
        self.host, self.port, self.timeout = host, port, timeout
        raw = socket.create_connection((host, port), timeout)
        self.af = raw.family
        self.sock = self.context.wrap_socket(raw)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = _ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, session=self.sock.session)
        return conn, size


# ─────────────────────────────────────────────────────────────────────────────
# Creality / Klipper — Moonraker HTTP. Interface only for now; the concrete
# implementation lands in a later phase (developed against a virtual Klipper).
# ─────────────────────────────────────────────────────────────────────────────
class KlipperBackend(PrinterBackend):
    brand = "creality"

    def connect(self, timeout: float = 8.0) -> bool:
        raise PrinterConnectionError(
            "Creality/Klipper support is coming in a later phase — "
            "only Bambu Lab is wired up for now."
        )

    def get_status(self) -> PrinterStatus:
        return PrinterStatus(state="offline")

    def camera_feed(self) -> "CameraFeed":
        """Moonraker lists the host's webcams, so ask it first; fall back to
        the address stock Creality firmware serves its camera on. Needs no
        control connection, which is why the camera works before the rest of
        this backend does."""
        ip = (self.cfg.get("ip") or "").strip()
        if not ip:
            raise PrinterConfigError("no printer address is set.")
        import requests
        base = f"http://{ip}"
        try:
            r = requests.get(f"{base}:7125/server/webcams/list", timeout=4)
            cams = (r.json().get("result") or {}).get("webcams") or []
        except Exception:
            cams = []
        for cam in cams:
            if cam.get("enabled") is False:
                continue
            service = str(cam.get("service") or "").lower()
            stream, snap = cam.get("stream_url") or "", cam.get("snapshot_url") or ""
            absolute = lambda u: u if "://" in u else base + ("" if u.startswith("/") else "/") + u
            if stream and service.startswith("mjpeg"):
                return MjpegFeed(absolute(stream))
            if snap:
                return SnapshotFeed(absolute(snap))
        return MjpegFeed(f"{base}:8080/?action=stream")


# ─────────────────────────────────────────────────────────────────────────────
# Camera feeds — each turns one camera dialect into an iterator of JPEG bytes,
# so whatever shows them never learns which printer it is looking at.
# ─────────────────────────────────────────────────────────────────────────────
_CAM_MAX_WIDTH = 1280     # a 1080p frame is downscaled; the HUD is never wider


class CameraFeed:
    def open(self) -> None:
        """Connect, or raise PrinterConnectionError / PrinterDependencyError."""
        raise NotImplementedError

    def frames(self, max_fps: float = 20.0):
        """Yield JPEG bytes until the source ends or close() is called. Sources
        that can't go faster than `max_fps` are free to ignore it."""
        raise NotImplementedError

    def close(self) -> None:
        pass


def _jpeg(frame) -> bytes | None:
    import cv2
    h, w = frame.shape[:2]
    if w > _CAM_MAX_WIDTH:
        frame = cv2.resize(frame, (_CAM_MAX_WIDTH, round(h * _CAM_MAX_WIDTH / w)),
                           interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ok else None


class RtspFeed(CameraFeed):
    """RTSP(S) through OpenCV's bundled FFmpeg. Every frame is read as it
    arrives — a reader that falls behind watches the past — but only as many
    as `max_fps` allows are re-encoded and handed on."""

    def __init__(self, url: str):
        self._url = url
        self._cap = None

    def open(self) -> None:
        try:
            import cv2
        except ImportError:
            raise PrinterDependencyError(
                "the 'opencv-python' package is not installed — run: pip install opencv-python")
        try:
            cap = cv2.VideoCapture(self._url, cv2.CAP_FFMPEG,
                                   [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 10000,
                                    cv2.CAP_PROP_READ_TIMEOUT_MSEC, 8000])
        except TypeError:           # OpenCV older than 4.6 takes no params
            cap = cv2.VideoCapture(self._url, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            cap.release()
            raise PrinterConnectionError("the camera stream did not open.")
        self._cap = cap

    def frames(self, max_fps: float = 20.0):
        cap, gap, due = self._cap, 1.0 / max_fps, 0.0
        while cap is not None and cap.isOpened():
            ok, frame = cap.read()
            if not ok or frame is None:
                return
            now = time.time()
            if now < due:
                continue
            due = now + gap
            img = _jpeg(frame)
            if img:
                yield img

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
        self._cap = None


class BambuJpegFeed(CameraFeed):
    """Bambu P1 / A1: TLS to :6000, an 80-byte login, then each frame is a
    16-byte header (payload length in the first three bytes, little-endian)
    followed by one complete JPEG."""

    def __init__(self, ip: str, code: str):
        self._ip, self._code = ip, code
        self._sock = None

    def open(self) -> None:
        import struct
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE          # self-signed, like the MQTT broker
        try:
            raw = socket.create_connection((self._ip, 6000), timeout=8)
            self._sock = ctx.wrap_socket(raw, server_hostname=self._ip)
            self._sock.sendall(struct.pack("<IIII", 0x40, 0x3000, 0, 0)
                               + b"bblp".ljust(32, b"\0")
                               + self._code.encode("ascii", "ignore").ljust(32, b"\0"))
        except Exception as e:
            self.close()
            raise PrinterConnectionError(f"the camera did not answer: {e}")

    def _read(self, n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    def frames(self, max_fps: float = 20.0):
        try:
            while self._sock is not None:
                head = self._read(16)
                if head is None:
                    return
                size = int.from_bytes(head[0:3], "little")
                body = self._read(size) if 0 < size < 8_000_000 else None
                if body is None:
                    return
                if body[:2] == b"\xff\xd8":
                    yield body
                elif size < 64:
                    return          # a short non-image reply is a refusal
        except (OSError, ValueError):
            return

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
        self._sock = None


class MjpegFeed(CameraFeed):
    """multipart/x-mixed-replace over HTTP (mjpg-streamer, crowsnest, most
    Klipper and OctoPrint cameras): cut the byte stream at JPEG markers."""

    def __init__(self, url: str):
        self._url = url
        self._resp = None

    def open(self) -> None:
        import requests
        try:
            self._resp = requests.get(self._url, stream=True, timeout=(5, 10))
            self._resp.raise_for_status()
        except Exception as e:
            self.close()
            raise PrinterConnectionError(f"the camera did not answer: {e}")

    def frames(self, max_fps: float = 20.0):
        buf = b""
        try:
            for chunk in self._resp.iter_content(chunk_size=32768):
                buf += chunk
                while True:
                    start = buf.find(b"\xff\xd8")
                    end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                    if end < 0:
                        break
                    yield buf[start:end + 2]
                    buf = buf[end + 2:]
                if len(buf) > 8_000_000:
                    buf = b""
        except Exception:
            return

    def close(self) -> None:
        if self._resp is not None:
            try:
                self._resp.close()
            except Exception:
                pass
        self._resp = None


class SnapshotFeed(CameraFeed):
    """Cameras that only offer single pictures (WebRTC-only streamers expose
    a snapshot URL too): poll it a few times a second."""

    def __init__(self, url: str, fps: float = 4.0):
        self._url, self._gap = url, 1.0 / fps
        self._open = False

    def _grab(self) -> bytes | None:
        import requests
        r = requests.get(self._url, timeout=5)
        return r.content if r.ok and r.content[:2] == b"\xff\xd8" else None

    def open(self) -> None:
        try:
            if self._grab() is None:
                raise ValueError("no picture came back")
        except Exception as e:
            raise PrinterConnectionError(f"the camera did not answer: {e}")
        self._open = True

    def frames(self, max_fps: float = 20.0):
        while self._open:
            t = time.time()
            try:
                img = self._grab()
            except Exception:
                return
            if img:
                yield img
            time.sleep(max(0.0, self._gap - (time.time() - t)))

    def close(self) -> None:
        self._open = False


def open_camera(player=None) -> tuple["CameraFeed", PrinterBackend | None]:
    """An OPENED camera feed for the configured printer, plus the connected
    control backend when there is one (for status readouts and the light).
    Raises a PrinterError subclass, worded for the user, on failure."""
    cfg = get_active_printer()
    if not cfg:
        raise PrinterConfigError(
            "no printer is set up yet — open the printer settings panel and add one.")
    if cfg["brand"] in ("creality", "klipper"):
        backend, feed = None, build_backend(cfg).camera_feed()
    else:
        backend = get_active_backend(player=player)
        feed = backend.camera_feed()
    feed.open()
    return feed, backend


# ─────────────────────────────────────────────────────────────────────────────
# Errors — plugins catch these to turn them into friendly spoken strings.
# ─────────────────────────────────────────────────────────────────────────────
class PrinterError(Exception):            pass
class PrinterConfigError(PrinterError):   pass      # missing/invalid settings
class PrinterConnectionError(PrinterError): pass    # network/handshake failure
class PrinterDependencyError(PrinterError): pass    # a python package isn't installed


# ─────────────────────────────────────────────────────────────────────────────
# Factory + connection cache. An MQTT link is worth keeping alive between voice
# commands, so we cache one connected backend per (brand, ip, serial) identity.
# ─────────────────────────────────────────────────────────────────────────────
_BACKENDS = {
    "bambu":    BambuBackend,
    "creality": KlipperBackend,
    "klipper":  KlipperBackend,
}

_active_backend: PrinterBackend | None = None
_active_key: tuple | None = None
_active_lock = threading.Lock()


def _key(cfg: dict) -> tuple:
    return (cfg.get("brand", ""), cfg.get("ip", ""), cfg.get("serial", ""))


def build_backend(cfg: dict) -> PrinterBackend:
    """Create (but do not connect) the right backend for a printer config."""
    brand = (cfg.get("brand") or "").strip().lower()
    cls = _BACKENDS.get(brand)
    if cls is None:
        raise PrinterConfigError(
            f"unknown printer brand '{brand}' — supported: bambu, creality/klipper."
        )
    return cls(cfg)


def _probe_port(cfg: dict, timeout: float = 1.5) -> bool:
    """Fast TCP reachability check for the printer's control port, so IP scanning
    doesn't hang on dead addresses. Bambu = 8883 (MQTT/TLS), Klipper = 7125."""
    ip = (cfg.get("ip") or "").strip()
    if not ip:
        return False
    brand = (cfg.get("brand") or "bambu").strip().lower()
    port = 7125 if brand in ("creality", "klipper") else 8883
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except Exception:
        return False


def _connect_cfg(cfg: dict, timeout: float = 8.0, probe_timeout: float = 2.0) -> PrinterBackend:
    """Build + connect a backend for exactly this cfg (port-probed first so an
    unreachable address fails fast). Returns a connected backend or raises."""
    if not _probe_port(cfg, probe_timeout):
        raise PrinterConnectionError(f"no response from {cfg.get('ip')}")
    backend = build_backend(cfg)
    try:
        ok = backend.connect(timeout=timeout)
    except PrinterError:
        backend.disconnect()
        raise
    if not ok:
        backend.disconnect()
        raise PrinterConnectionError(
            "connected to the printer but no status arrived — "
            "check the access code and that the printer is powered on."
        )
    return backend


def _ip_scan_candidates(ip: str, port: int = 8883, timeout: float = 0.8) -> list[str]:
    """The addresses on the same /24 where something answers on the printer's
    control port, nearest to the stored one first (it just failed, so it is
    left out). The router may have given the printer any address (found
    2026-11-21: .107, outside the old .100-.106 guess), so all 254 are asked
    at once - about a second. Empty if `ip` isn't a plain IPv4 we can vary.
    Whether an answer IS this printer is decided by connecting (its serial)."""
    parts = (ip or "").split(".")
    if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return []
    prefix, stored_last = ".".join(parts[:3]), int(parts[3])
    from concurrent.futures import ThreadPoolExecutor

    def answers(n: int) -> int | None:
        try:
            with socket.create_connection((f"{prefix}.{n}", port), timeout=timeout):
                return n
        except OSError:
            return None
    with ThreadPoolExecutor(max_workers=64) as pool:
        found = [n for n in pool.map(answers, [n for n in range(1, 255) if n != stored_last]) if n]
    found.sort(key=lambda n: abs(n - stored_last))
    return [f"{prefix}.{n}" for n in found]


def _announce_retry(player) -> None:
    """One-time spoken heads-up while we scan (JARVIS phrases it in the user's
    language, e.g. 'tekrar deniyorum efendim'). Safe no-op without a player."""
    if player is None:
        return
    fn = getattr(player, "request_say", None)
    if callable(fn):
        try:
            fn("You couldn't reach the 3D printer at its usual address. Tell the "
               "user briefly that you're trying again on nearby addresses. Keep it "
               "to one short sentence.")
        except Exception:
            pass


def get_active_backend(reconnect: bool = False, player=None) -> PrinterBackend:
    """Return a CONNECTED backend for the active printer, reusing a live link
    when possible. If the stored IP doesn't answer, look for it across
    the same /24 (the printer may have booted late onto a different DHCP address),
    announcing the retry once via `player`. A found address is saved so the next
    command connects straight away. Raises a PrinterError subclass on failure.
    """
    cfg = get_active_printer()
    if not cfg:
        raise PrinterConfigError(
            "no printer is set up yet — open the printer settings panel and add one."
        )

    global _active_backend, _active_key
    with _active_lock:
        want = _key(cfg)
        if (not reconnect and _active_backend is not None
                and _active_key == want and _active_backend.connected):
            return _active_backend

        # Drop any stale/other connection before opening a fresh one.
        if _active_backend is not None:
            _active_backend.disconnect()
            _active_backend = None
            _active_key = None

        # 1) Try the stored address.
        try:
            backend = _connect_cfg(cfg)
        except PrinterConnectionError as first_err:
            # 2) It didn't answer — look across the local network and use the
            #    first that connects. Config/dependency errors are NOT scanned.
            candidates = _ip_scan_candidates(
                cfg.get("ip", ""), port=7125 if cfg.get("brand") in ("creality", "klipper") else 8883)
            if not candidates:
                raise
            _announce_retry(player)
            backend = None
            refused = ""
            for cand in candidates:
                try:
                    backend = _connect_cfg({**cfg, "ip": cand},
                                           timeout=6.0, probe_timeout=1.5)
                except PrinterError:
                    backend = None
                    refused = refused or cand
                    continue
                cfg = {**cfg, "ip": cand}
                try:
                    save_plugin_config(PRINTER_NS, {"ip": cand})   # remember it
                except Exception:
                    pass
                break
            if backend is None and refused:
                # Something speaks the printer's language there and would not
                # let us in: it is the printer, with a new access code (it
                # changes when LAN mode is switched on - found 2026-11-21).
                raise PrinterConnectionError(
                    f"a printer answers at {refused} (not at {cfg.get('ip')}), but it "
                    "did not accept the access code - check the address and access code in the printer "
                    "settings (the code changes when LAN mode is switched on)")
            if backend is None:
                raise first_err

        _active_backend = backend
        _active_key = _key(cfg)
        return backend

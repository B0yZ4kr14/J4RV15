"""
gods_eye.py — God's Eye (Ojo de Dios): 3D Tactical Geospatial Reconnaissance & OSINT Intelligence Plugin for JARVIS.

Unites CesiumJS 3D Photorealistic Viewport with Shadowbroker multi-domain OSINT telemetry:
- Spy satellite orbital tracking (KH-11 Keyhole, Cosmos, Yaogan, ISS)
- Military & VIP flights transponder tracking (ADS-B via adsb.lol / Shadowbroker)
- Traffic cameras (CCTV) & ALPR surveillance nodes
- GPS jamming & electronic warfare degradation zones
- Multi-spectral tactical vision: NORMAL, FLIR (Thermal IR), NVG (Night Vision), CRT Terminal, Anime, Noir, Snow
- Cockpit intercept mode: 3D chase camera tracking real-time aircraft
- Real-time command bridge to God's Eye View service via HTTP/SSE and Qt WebEngine
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import subprocess
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from PyQt6 import sip
except ImportError:
    sip = None

try:
    from plugins import _shadowbroker_core as sb
    from plugins import _planet_view as pv
except ImportError:
    import _shadowbroker_core as sb  # type: ignore
    import _planet_view as pv  # type: ignore

gv = None

def _get_gv():
    global gv
    if gv is None:
        try:
            from plugins import _gods_eye_view as _mod
            gv = _mod
        except Exception:
            try:
                import _gods_eye_view as _mod
                gv = _mod
            except Exception:
                gv = None
    return gv

_NS = "gods_eye"
BASE_DIR = Path(__file__).resolve().parent.parent
# The reports are WRITTEN, so they go where the user can write — beside the
# code in a source tree, under the XDG data directory in a system package,
# where /usr/lib belongs to root and cannot be written to.
try:
    from core.paths import data_dir as _data_dir
    OUT_DIR = _data_dir() / "reports" / "gods_eye"
except Exception:
    OUT_DIR = BASE_DIR / "reports" / "gods_eye"
_GEV_DIR = BASE_DIR / "services" / "gods-eye-view"
_GEV_PROC: Optional[subprocess.Popen] = None


def _is_gev_running() -> bool:
    try:
        req = urllib.request.Request("http://localhost:4173/", headers={"User-Agent": "JARVIS"})
        with urllib.request.urlopen(req, timeout=0.8) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ensure_gev_service() -> bool:
    global _GEV_PROC
    if _is_gev_running():
        return True
    if not (_GEV_DIR / "package.json").exists():
        return False
    try:
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cmd = ["npx.cmd" if sys.platform == "win32" else "npx", "vite", "--port", "4173"]
        _GEV_PROC = subprocess.Popen(
            cmd,
            cwd=str(_GEV_DIR),
            creationflags=flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        for _ in range(15):
            time.sleep(0.3)
            if _is_gev_running():
                return True
    except Exception as exc:
        print(f"[gods_eye] Could not start gods-eye-view: {exc}")
    return _is_gev_running()


def _dispatch_to_gev(action: str, args: Optional[dict] = None) -> bool:
    """Dispatches a tactical action to the God's Eye View service via HTTP API and Qt WebView."""
    args = args or {}
    dispatched = False

    # 1. Dispatch via HTTP to local GEV Vite/Node service (pushes to all browser & web views via SSE)
    try:
        url = "http://localhost:4173/api/jarvis/command"
        payload = json.dumps({"action": action, "args": args}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "JARVIS"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=0.8) as resp:
            if resp.status == 200:
                dispatched = True
    except Exception:
        pass

    # 2. Also dispatch directly via Qt WebEngine if HUD widget is open
    def qt_dispatch():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            try:
                if sip and sip.isdeleted(v._view):
                    return False
                if hasattr(v._view, "dispatch_gev_action"):
                    v._view.dispatch_gev_action(action, args)
                    return True
            except Exception:
                pass
        return False

    pv._on_gui_thread(qt_dispatch)
    return dispatched


_ENGINE = sb.ShadowbrokerEngine()


# ─────────────────────────────────────────────────────────────────────────────
# Helper Utilities
# ─────────────────────────────────────────────────────────────────────────────

def _clean_str(s: Any) -> str:
    if not s:
        return ""
    txt = str(s).strip().lower()
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def _setting(key: str, default: Any = None) -> Any:
    """One of this plugin's settings.

    The settings live in api_keys.json, and the config manager is the only
    thing that reads that file — it knows where the file is (beside the code
    in a source tree, under the XDG configuration directory in a system
    package) and it holds the lock every writer uses.

    (This used to look for `core.settings`, which does not exist, and then
    read api_keys.json itself; the ImportError was swallowed, so the first
    branch never ran and the file was read behind the manager's back.)
    """
    try:
        from memory.config_manager import get_plugin_setting
        val = get_plugin_setting(_NS, key)
        if val is not None and val != "":
            return val
    except Exception:
        pass
    try:
        from memory.config_manager import load_api_keys
        cfg = load_api_keys() or {}
        sect = cfg.get(_NS) or cfg.get("plugin_settings", {}).get(_NS, {})
        if key in sect and sect[key] is not None and sect[key] != "":
            return sect[key]
    except Exception:
        pass
    return default


def _accent() -> str:
    try:
        cfg = json.loads((BASE_DIR / "config" / "api_keys.json").read_text(encoding="utf-8"))
        colour = str(cfg.get("ui_color") or "")
        if re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
            return colour
    except Exception:
        pass
    return "#38d6ff"


def _log(player, text: str) -> None:
    try:
        print(f"[gods_eye] {text}")
        if player and hasattr(player, "write_log"):
            player.write_log(f"JARVIS: {text}")
    except Exception:
        pass


def _outcome():
    try:
        from core import outcome
        return outcome
    except Exception:
        return None


def _done(**facts) -> str:
    o = _outcome()
    clean = {k: v for k, v in facts.items() if v is not None and v is not False and v != ""}
    return o.done(_NS, **clean) if o else json.dumps({"status": "done", **clean}, ensure_ascii=False)


def _failed(reason: str, **facts) -> str:
    o = _outcome()
    clean = {k: v for k, v in facts.items() if v is not None and v is not False and v != ""}
    return o.failed(_NS, reason, **clean) if o else f"status=failed reason={reason}"


# ─────────────────────────────────────────────────────────────────────────────
# Geocoding
# ─────────────────────────────────────────────────────────────────────────────

_KNOWN_PLACES = {
    "austin": (30.2747, -97.7404, "Austin, Texas (Capitol)"),
    "washington": (38.8977, -77.0365, "Washington, D.C. (White House)"),
    "pentagon": (38.8719, -77.0563, "The Pentagon, Virginia"),
    "new york": (40.7580, -73.9855, "New York (Times Square)"),
    "london": (51.5074, -0.1278, "London, United Kingdom"),
    "tokyo": (35.6762, 139.6503, "Tokyo, Japan"),
    "paris": (48.8566, 2.3522, "Paris, France"),
    "madrid": (40.4168, -3.7038, "Madrid, España"),
    "bogota": (4.7110, -74.0721, "Bogotá, Colombia"),
    "lima": (-12.0464, -77.0428, "Lima, Perú"),
    "buenos aires": (-34.6037, -58.3816, "Buenos Aires, Argentina"),
    "mexico": (19.4326, -99.1332, "Ciudad de México, México"),
    "santiago": (-33.4489, -70.6693, "Santiago, Chile"),
    "berlin": (52.5200, 13.4050, "Berlín, Alemania"),
    "moscow": (55.7558, 37.6173, "Moscú, Rusia"),
    "beijing": (39.9042, 116.4074, "Pekín, China"),
    "area 51": (37.2431, -115.7930, "Groom Lake (Area 51), Nevada")
}


def _resolve_place(query: Optional[str]) -> Tuple[float, float, str]:
    if not query or not str(query).strip():
        return 30.2747, -97.7404, "Austin, Texas"
    q_str = str(query).strip()
    q_lower = q_str.lower()
    for k, val in _KNOWN_PLACES.items():
        if k in q_lower:
            return val

    # Direct coordinates lat, lon
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*$", q_str)
    if m:
        return float(m.group(1)), float(m.group(2)), f"{float(m.group(1)):.4f}, {float(m.group(2)):.4f}"

    # OpenStreetMap Nominatim
    try:
        enc = urllib.parse.quote(q_str)
        url = f"https://nominatim.openstreetmap.org/search?q={enc}&format=json&limit=1"
        req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-GodsEye/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data and len(data) > 0:
                item = data[0]
                return float(item["lat"]), float(item["lon"]), item.get("display_name", q_str)[:50]
    except Exception:
        pass
    return 30.2747, -97.7404, q_str


# ─────────────────────────────────────────────────────────────────────────────
# Actions
# ─────────────────────────────────────────────────────────────────────────────

def _action_open(parameters: dict, player) -> str:
    target = parameters.get("place") or parameters.get("location") or parameters.get("target")
    lat, lon, name = _resolve_place(target)
    alt = float(parameters.get("altitude_m") or 1400.0)
    mode = str(parameters.get("mode") or _setting("default_mode", "normal")).lower()
    full_requested = bool(parameters.get("full") or parameters.get("web") or parameters.get("official"))

    is_live = _ensure_gev_service()

    if full_requested or str(parameters.get("target") or "").lower() == "browser":
        import webbrowser
        webbrowser.open("http://localhost:4173/")
        _log(player, "God's Eye View: Launching official full console in browser (http://localhost:4173).")
        return _done(view="gods_eye_full", url="http://localhost:4173/", status="launched")

    def job():
        v = _get_gv()
        if not v:
            return False
        widget = v.ensure_view(player, _ENGINE, _accent(), use_official=is_live)
        if widget:
            widget.fly_to(lat, lon, alt, location_name=name)
            if mode in ("normal", "flir", "nvg", "crt"):
                widget.set_mode(mode)
        return bool(widget)

    pv._on_gui_thread(job)
    _dispatch_to_gev("fly_to_location", {"query": name, "location": name, "rangeM": alt})
    _log(player, f"Ojo de Dios desplegado sobre {name} (ALT: {alt:.0f}m, MODO: {mode.upper()}).")
    return _done(
        view="gods_eye",
        status="active",
        target=name,
        lat=round(lat, 4),
        lon=round(lon, 4),
        alt_m=round(alt, 0),
        mode=mode.upper(),
        official_service="http://localhost:4173" if is_live else "standalone",
        note="Consola táctica 3D Ojo de Dios desplegada y lista para comandos."
    )


def _action_launch_full(parameters: dict, player) -> str:
    _ensure_gev_service()
    import webbrowser
    webbrowser.open("http://localhost:4173/")
    _log(player, "Ojo de Dios: Abriendo consola completa en navegador (http://localhost:4173).")
    return _done(
        service="gods_eye_view",
        url="http://localhost:4173/",
        engine="God's Eye View (Controlado por JARVIS)",
        status="running"
    )


def _action_fly_to(parameters: dict, player) -> str:
    target = parameters.get("place") or parameters.get("location") or parameters.get("target")
    lat, lon, name = _resolve_place(target)
    alt = float(parameters.get("altitude_m") or 1400.0)

    # Dispatch to GEV service
    _dispatch_to_gev("fly_to_location", {"query": name, "location": name, "rangeM": alt})

    # Dispatch to HUD view
    def update_view():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            v._view.fly_to(lat, lon, alt)
    pv._on_gui_thread(update_view)

    _log(player, f"Ojo de Dios: Posicionando cámara orbital sobre {name} (altitud: {alt:.0f}m).")
    return _done(
        target=name,
        lat=round(lat, 4),
        lon=round(lon, 4),
        alt_m=round(alt, 0),
        status=f"Cámara orbital posicionada sobre {name}"
    )


def _action_mode(parameters: dict, player) -> str:
    raw_mode = _clean_str(parameters.get("mode") or "normal")

    if any(k in raw_mode for k in ("term", "flir", "calor", "infrar")):
        gev_style = "thermal"
        widget_mode = "flir"
    elif any(k in raw_mode for k in ("noct", "nvg", "noche", "verd", "surv")):
        gev_style = "surveillance"
        widget_mode = "nvg"
    elif any(k in raw_mode for k in ("crt", "ret", "term", "hack", "vint")):
        gev_style = "retro"
        widget_mode = "crt"
    elif "anim" in raw_mode:
        gev_style = "anime"
        widget_mode = "normal"
    elif "noir" in raw_mode or "negro" in raw_mode:
        gev_style = "noir"
        widget_mode = "normal"
    elif "snow" in raw_mode or "niev" in raw_mode:
        gev_style = "snow"
        widget_mode = "normal"
    else:
        gev_style = "normal"
        widget_mode = "normal"

    _dispatch_to_gev("set_visual_style", {"style": gev_style})

    def set_m():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            v._view.set_mode(widget_mode)
    pv._on_gui_thread(set_m)

    _log(player, f"Ojo de Dios: Filtro óptico táctico cambiado a {gev_style.upper()}.")
    return _done(visual_mode=gev_style.upper(), status=f"Filtro óptico táctico activado: {gev_style.upper()}")


def _action_cockpit(parameters: dict, player) -> str:
    raw_action = str(parameters.get("cockpit_action") or parameters.get("command") or "enter").strip().lower()
    if raw_action in ("exit", "salir", "desactivar", "off"):
        cockpit_act = "exit"
    elif raw_action in ("next", "siguiente"):
        cockpit_act = "next"
    elif raw_action in ("toggle", "alternar", "cambiar"):
        cockpit_act = "toggle"
    else:
        cockpit_act = "enter"

    # Select nearest aircraft first when entering
    if cockpit_act in ("enter", "toggle"):
        _dispatch_to_gev("select_nearest_aircraft", {})

    _dispatch_to_gev("control_cockpit", {"action": cockpit_act})

    def job():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            v._view.toggle_cockpit()
            return True
        return False
    pv._on_gui_thread(job)

    _log(player, f"Ojo de Dios: Modo cabina de interceptor ('{cockpit_act}').")
    return _done(cockpit_mode=cockpit_act, status="Modo cabina de interceptor activado" if cockpit_act != "exit" else "Modo cabina desactivado")


def _action_zoom(parameters: dict, player) -> str:
    direction = str(parameters.get("direction") or "in").strip().lower()
    zoom_in = direction in ("in", "acercar", "cerca")
    _dispatch_to_gev("adjust_camera_zoom", {"direction": "in" if zoom_in else "out", "amount": "medium"})
    _log(player, f"Ojo de Dios: Cámara {'acercada' if zoom_in else 'alejada'}.")
    return _done(zoom="in" if zoom_in else "out", status=f"Cámara {'acercada' if zoom_in else 'alejada'}")


def _action_globe(parameters: dict, player) -> str:
    _dispatch_to_gev("zoom_to_globe", {})
    def update_view():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            v._view.fly_to(20.0, 0.0, 22000000.0)
    pv._on_gui_thread(update_view)
    _log(player, "Ojo de Dios: Vista orbital del globo terráqueo activada.")
    return _done(view="globe", status="Vista orbital completa del planeta Tierra activada")


def _action_layer(parameters: dict, player) -> str:
    raw_layer = _clean_str(parameters.get("layer") or "")
    enabled = parameters.get("enabled")
    if enabled is None:
        enabled = True
    else:
        enabled = bool(enabled)

    if any(k in raw_layer for k in ("satel", "orbita")):
        layer_id = "satellites"
    elif any(k in raw_layer for k in ("milit", "combate")):
        layer_id = "military"
    elif any(k in raw_layer for k in ("vuel", "avion", "flight")):
        layer_id = "flights"
    elif any(k in raw_layer for k in ("sism", "terrem", "quake")):
        layer_id = "earthquakes"
    elif any(k in raw_layer for k in ("camar", "cctv")):
        layer_id = "cctv"
    elif any(k in raw_layer for k in ("trafic", "traffic")):
        layer_id = "traffic"
    elif any(k in raw_layer for k in ("barco", "buque", "vessel", "ais")):
        layer_id = "ais-live-vessels"
    elif any(k in raw_layer for k in ("cable", "submarin")):
        layer_id = "telegeography-submarine-cables"
    elif any(k in raw_layer for k in ("fuego", "incend", "fire")):
        layer_id = "fire-perimeters"
    elif any(k in raw_layer for k in ("clima", "weath", "nub")):
        layer_id = "weather"
    elif any(k in raw_layer for k in ("alpr", "matr", "paten")):
        layer_id = "alpr-cameras"
    else:
        layer_id = raw_layer or "flights"

    _dispatch_to_gev("set_layer_visibility", {"layerId": layer_id, "enabled": enabled})
    if layer_id == "cctv" and enabled:
        _dispatch_to_gev("set_panel_open", {"panel": "cctv-panel", "open": True})
        _dispatch_to_gev("control_cctv", {"action": "nearest"})
    _log(player, f"Ojo de Dios: Capa '{layer_id}' {'activada' if enabled else 'desactivada'}.")
    return _done(layer=layer_id, enabled=enabled, status=f"Capa '{layer_id}' {'activada' if enabled else 'desactivada'}")


def _action_nearest_aircraft(parameters: dict, player) -> str:
    _dispatch_to_gev("select_nearest_aircraft", {})
    _log(player, "Ojo de Dios: Seleccionando la aeronave más cercana en el radar.")
    return _done(action="nearest_aircraft", status="Aeronave más cercana seleccionada y enfocada en el radar 3D")


def _action_track(parameters: dict, player) -> str:
    target = str(parameters.get("target") or parameters.get("query") or "").strip()
    if target:
        _dispatch_to_gev("track_entity", {"query": target})
        _log(player, f"Ojo de Dios: Seguimiento fijado en '{target}'.")
        return _done(tracked_target=target, status=f"Seguimiento fijado en {target}")
    else:
        _dispatch_to_gev("select_nearest_aircraft", {})
        _log(player, "Ojo de Dios: Seguimiento fijado en la aeronave más cercana.")
        return _done(tracked_target="nearest", status="Aeronave más cercana fijada para seguimiento")


def _action_stop_tracking(parameters: dict, player) -> str:
    _dispatch_to_gev("stop_tracking", {})
    _log(player, "Ojo de Dios: Seguimiento de objetivo detenido. Cámara libre.")
    return _done(tracking="stopped", status="Seguimiento detenido. Control de cámara liberado.")


def _action_detect(parameters: dict, player) -> str:
    enabled = parameters.get("enabled")
    if enabled is not None:
        _dispatch_to_gev("set_detection", {"enabled": bool(enabled)})
    else:
        _dispatch_to_gev("set_detection", {})
    def job():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            v._view.toggle_detection()
            return True
        return False
    pv._on_gui_thread(job)
    _log(player, "Ojo de Dios: Retículas y mallas de detección táctica actualizadas.")
    return _done(detection_mesh="toggled", status="Retículas y mallas de detección táctica actualizadas")


def _action_hud(parameters: dict, player) -> str:
    visible = parameters.get("enabled")
    if visible is not None:
        _dispatch_to_gev("set_hud", {"visible": bool(visible)})
    else:
        _dispatch_to_gev("set_hud", {})
    def job():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            v._view.toggle_hud()
            return True
        return False
    pv._on_gui_thread(job)
    _log(player, "Ojo de Dios: Telemetría HUD actualizada.")
    return _done(hud_telemetry="toggled", status="HUD de telemetría militar actualizado")


def _action_military_flights(parameters: dict, player) -> str:
    target = parameters.get("place") or parameters.get("location")
    lat, lon, name = _resolve_place(target)
    radius_nm = float(parameters.get("radius_nm") or 350.0)
    flights = _ENGINE.military_flights(lat, lon, radius_nm)

    _dispatch_to_gev("set_layer_visibility", {"layerId": "military", "enabled": True})
    _dispatch_to_gev("fly_to_location", {"query": name, "location": name, "rangeM": 3500.0})

    def update_view():
        v = _get_gv()
        if v:
            widget = v.ensure_view(player, _ENGINE, _accent())
            if widget:
                widget.fly_to(lat, lon, 3500.0)
    pv._on_gui_thread(update_view)

    mil_count = sum(1 for f in flights if f.get("military"))
    samples = [f"{f['callsign']} ({f['type']}) a {f['alt_m']}m" for f in flights[:5]]
    _log(player, f"Ojo de Dios: {len(flights)} aeronaves rastreadas cerca de {name} ({mil_count} militares/tácticas).")

    return _done(
        target=name,
        aircraft_tracked=len(flights),
        military_units=mil_count,
        contacts="; ".join(samples) if samples else "No hay transpondedores militares activos en el radio inmediato",
        scope_radius_nm=radius_nm,
        status=f"Rastreo militar activo sobre {name}: {mil_count} unidades identificadas"
    )


def _action_satellites(parameters: dict, player) -> str:
    lat, lon, name = _resolve_place(parameters.get("place"))
    sats = _ENGINE.spy_satellites(lat, lon)
    samples = [f"{s['name']} (ALT: {s['alt_km']} km, {s['type']})" for s in sats[:4]]

    _dispatch_to_gev("set_layer_visibility", {"layerId": "satellites", "enabled": True})

    def update_view():
        v = _get_gv()
        if v:
            widget = v.ensure_view(player, _ENGINE, _accent())
            if widget:
                widget.fly_to(lat, lon, 25000.0, heading=0, pitch=-80)
    pv._on_gui_thread(update_view)

    _log(player, f"Ojo de Dios: Rastreo orbital activo ({len(sats)} satélites espía sobre {name}).")
    return _done(
        satellites_tracked=len(sats),
        active_orbits="; ".join(samples),
        source="CelesTrak Military / Optical Recon Registry",
        status=f"{len(sats)} satélites de reconocimiento en órbita calculados"
    )


def _action_cctv(parameters: dict, player) -> str:
    target = parameters.get("place") or parameters.get("location") or parameters.get("target") or parameters.get("city")
    v = _get_gv()
    current_view = getattr(v, "_view", None) if v else None
    if not target and current_view and getattr(current_view, "lat", None):
        lat, lon = current_view.lat, current_view.lon
        name = getattr(current_view, "location_name", None) or f"{lat:.4f}, {lon:.4f}"
    else:
        lat, lon, name = _resolve_place(target)

    cameras = _ENGINE.traffic_cameras(lat, lon, radius_km=50.0)
    samples = [f"{c['name']} [{c['status']}]" for c in cameras[:4]]

    is_live = _ensure_gev_service()
    _dispatch_to_gev("set_layer_visibility", {"layerId": "cctv", "enabled": True})
    _dispatch_to_gev("set_panel_open", {"panel": "cctv-panel", "open": True})
    _dispatch_to_gev("control_cctv", {"action": "nearest"})
    _dispatch_to_gev("fly_to_location", {"query": name, "location": name, "rangeM": 950.0})

    def update_view():
        if v:
            widget = v.ensure_view(player, _ENGINE, _accent(), use_official=is_live)
            if widget:
                widget.fly_to(lat, lon, 950.0, heading=0, pitch=-35, location_name=name)
                widget.show()
                widget.raise_()
    pv._on_gui_thread(update_view)

    _log(player, f"Ojo de Dios: {len(cameras)} cámaras CCTV/ALPR activadas y mapeadas en {name}.")
    return _done(
        target=name,
        cameras_detected=len(cameras),
        streams="; ".join(samples) if samples else "Nodos de vigilancia CCTV en sincronización",
        layer="cctv",
        panel="cctv-panel",
        status=f"{len(cameras)} cámaras de tráfico y vigilancia en línea en {name}"
    )


def _action_gps_jamming(parameters: dict, player) -> str:
    zones = _ENGINE.gps_jamming_zones()
    active = [f"{z['region']} ({z['severity']})" for z in zones]
    _dispatch_to_gev("set_layer_visibility", {"layerId": "gps-jamming", "enabled": True})
    _log(player, f"Ojo de Dios: {len(zones)} sectores con interferencia de GPS detectados.")
    return _done(
        jamming_zones_count=len(zones),
        high_severity_zones="; ".join(active),
        telemetry="Alertas de integridad ADS-B NACp y avisos de guerra electrónica",
        status=f"{len(zones)} zonas de spoofing e interferencia GPS identificadas"
    )


def _action_recon(parameters: dict, player) -> str:
    target = str(parameters.get("query") or parameters.get("ip") or parameters.get("target") or "").strip()
    if not target:
        return _failed("No se proporcionó dirección IP, dominio o hostname para reconocimiento.")
    data = _ENGINE.recon_target(target)
    geo = data.get("geo") or {}
    _log(player, f"Ojo de Dios Recon: Analizado objetivo {target} ({geo.get('country', 'Desconocido')}).")
    return _done(
        query=target,
        resolved_ip=data.get("resolved_ip"),
        location=f"{geo.get('city')}, {geo.get('country')}" if geo.get("city") else "Desconocido",
        isp=geo.get("isp"),
        organization=geo.get("org"),
        asn=geo.get("as"),
        threat_status=data.get("threat"),
        status=f"Reconocimiento OSINT completado para {target}"
    )


def _action_scan_threats(parameters: dict, player) -> str:
    lat, lon, name = _resolve_place(parameters.get("place"))
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_mil = pool.submit(_ENGINE.military_flights, lat, lon, 400.0)
        f_sat = pool.submit(_ENGINE.spy_satellites, lat, lon)
        f_jam = pool.submit(_ENGINE.gps_jamming_zones)
        mil = f_mil.result()
        sats = f_sat.result()
        jam = f_jam.result()

    _dispatch_to_gev("fly_to_location", {"query": name, "location": name, "rangeM": 2200.0})

    def update_view():
        v = _get_gv()
        if v:
            widget = v.ensure_view(player, _ENGINE, _accent())
            if widget:
                widget.fly_to(lat, lon, 2200.0)
    pv._on_gui_thread(update_view)

    mil_units = sum(1 for m in mil if m.get("military"))
    _log(player, f"Ojo de Dios: Escaneo de amenazas multidominio completado para {name}.")
    return _done(
        sector=name,
        tactical_aircraft=f"{len(mil)} total ({mil_units} militares/tácticos)",
        spy_satellites_overhead=len(sats),
        gps_jamming_sectors=len(jam),
        threat_level="ELEVADO" if mil_units > 2 else "NOMINAL",
        status=f"Escaneo de amenazas completado en {name}: nivel {'ELEVADO' if mil_units > 2 else 'NOMINAL'}"
    )


def _action_earthquakes(parameters: dict, player) -> str:
    min_mag = float(parameters.get("min_mag") or 3.0)
    quakes = _ENGINE.earthquakes(min_mag=min_mag)
    samples = [f"M{q['mag']} en {q['place']}" for q in quakes[:4]]
    _dispatch_to_gev("set_layer_visibility", {"layerId": "earthquakes", "enabled": True})
    _log(player, f"Ojo de Dios: Rastreo sísmico global ({len(quakes)} eventos tectónicos).")
    return _done(
        earthquakes_tracked=len(quakes),
        recent_shocks="; ".join(samples) if samples else "Sin eventos sísmicos por encima del umbral",
        source="Red Sísmica Global USGS",
        status=f"{len(quakes)} sismos recientes mapeados"
    )


def _action_close(parameters: dict, player) -> str:
    def job():
        v = _get_gv()
        if v and getattr(v, "_view", None) is not None:
            try:
                if sip and sip.isdeleted(v._view):
                    return False
            except Exception:
                pass
            v._view.close_view()
            return True
        return False
    closed = pv._on_gui_thread(job)
    _log(player, "Ojo de Dios: Visor táctico cerrado.")
    return _done(closed="gods_eye" if closed else "nothing was open", status="Visor Ojo de Dios cerrado")


def _action_status(parameters: dict, player) -> str:
    alive = _ENGINE.is_backend_alive()
    gev_running = _is_gev_running()
    view_active = False
    v = _get_gv()
    if v and getattr(v, "_view", None) is not None:
        try:
            view_active = bool(v._view.isVisible())
        except Exception:
            pass
    return _done(
        plugin="gods_eye",
        gev_service="online (http://localhost:4173)" if gev_running else "instalado (listo para iniciar)",
        shadowbroker_backend="conectado (http://localhost:8000)" if alive else "autónomo (feeds OSINT directos)",
        cesium_3d_engine="activo (WebGL 3D Tiles)",
        view_active=view_active,
        status="Sistemas de Ojo de Dios operativos"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Plugin Interface
# ─────────────────────────────────────────────────────────────────────────────

_ACTIONS = {
    # Opening & Navigation
    "open": _action_open,
    "focus": _action_open,
    "abrir": _action_open,
    "iniciar": _action_open,
    "launch_full": _action_launch_full,
    "web": _action_launch_full,
    "browser": _action_launch_full,
    "navegador": _action_launch_full,
    "official": _action_launch_full,
    "fly_to": _action_fly_to,
    "fly": _action_fly_to,
    "vuela": _action_fly_to,
    "volar": _action_fly_to,
    "ir": _action_fly_to,
    "viajar": _action_fly_to,
    "centrar": _action_fly_to,
    "mover": _action_fly_to,

    # Optics / Visual Modes
    "mode": _action_mode,
    "modo": _action_mode,
    "vision": _action_mode,
    "visión": _action_mode,
    "filtro": _action_mode,
    "estilo": _action_mode,
    "termica": lambda p, pl: _action_mode({"mode": "thermal"}, pl),
    "térmica": lambda p, pl: _action_mode({"mode": "thermal"}, pl),
    "flir": lambda p, pl: _action_mode({"mode": "thermal"}, pl),
    "nocturna": lambda p, pl: _action_mode({"mode": "surveillance"}, pl),
    "nvg": lambda p, pl: _action_mode({"mode": "surveillance"}, pl),
    "crt": lambda p, pl: _action_mode({"mode": "retro"}, pl),
    "retro": lambda p, pl: _action_mode({"mode": "retro"}, pl),

    # Cockpit / Interceptor Chase
    "cockpit": _action_cockpit,
    "cabina": _action_cockpit,
    "caza": _action_cockpit,
    "chase": _action_cockpit,
    "perseguir": _action_cockpit,

    # Camera Zoom & Globe
    "zoom": _action_zoom,
    "acercar": lambda p, pl: _action_zoom({"direction": "in"}, pl),
    "alejar": lambda p, pl: _action_zoom({"direction": "out"}, pl),
    "globe": _action_globe,
    "globo": _action_globe,
    "planeta": _action_globe,
    "tierra": _action_globe,

    # Layers & Telemetry Overlays
    "layer": _action_layer,
    "capa": _action_layer,
    "capas": _action_layer,
    "detect": _action_detect,
    "deteccion": _action_detect,
    "detección": _action_detect,
    "reticulas": _action_detect,
    "retículas": _action_detect,
    "hud": _action_hud,
    "telemetria": _action_hud,
    "telemetría": _action_hud,

    # Tracking & Aircraft Selection
    "nearest_aircraft": _action_nearest_aircraft,
    "nearest": _action_nearest_aircraft,
    "avion_cercano": _action_nearest_aircraft,
    "track": _action_track,
    "seguir": _action_track,
    "rastrear": _action_track,
    "stop_tracking": _action_stop_tracking,
    "detener_rastreo": _action_stop_tracking,
    "dejar_de_seguir": _action_stop_tracking,

    # Live Intelligence & OSINT Layers
    "earthquakes": _action_earthquakes,
    "quakes": _action_earthquakes,
    "sismos": _action_earthquakes,
    "terremotos": _action_earthquakes,
    "military_flights": _action_military_flights,
    "flights": _action_military_flights,
    "militar": _action_military_flights,
    "militares": _action_military_flights,
    "satellites": _action_satellites,
    "satelites": _action_satellites,
    "satélites": _action_satellites,
    "cctv": _action_cctv,
    "cameras": _action_cctv,
    "camaras": _action_cctv,
    "cámaras": _action_cctv,
    "camara": _action_cctv,
    "cámara": _action_cctv,
    "pon_la_camara": _action_cctv,
    "pon_la_cámara": _action_cctv,
    "pon_camara": _action_cctv,
    "pon_cámara": _action_cctv,
    "ver_camaras": _action_cctv,
    "ver_cámaras": _action_cctv,
    "ver_camara": _action_cctv,
    "ver_cámara": _action_cctv,
    "abrir_camaras": _action_cctv,
    "abrir_cámaras": _action_cctv,
    "mostrar_camaras": _action_cctv,
    "mostrar_cámaras": _action_cctv,
    "gps_jamming": _action_gps_jamming,
    "jamming": _action_gps_jamming,
    "guerra_electronica": _action_gps_jamming,
    "recon": _action_recon,
    "osint": _action_recon,
    "scan_threats": _action_scan_threats,
    "threats": _action_scan_threats,
    "amenazas": _action_scan_threats,

    # Lifecycle & Status
    "close": _action_close,
    "cerrar": _action_close,
    "ocultar": _action_close,
    "status": _action_status,
    "estado": _action_status
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    parameters = parameters if isinstance(parameters, dict) else {}
    action = _clean_str(parameters.get("action") or "open")

    if action not in _ACTIONS:
        import difflib
        matches = difflib.get_close_matches(action, list(_ACTIONS.keys()), n=1, cutoff=0.6)
        action = matches[0] if matches else "open"

    try:
        handler = _ACTIONS.get(action, _action_open)
        return handler(parameters, player)
    except Exception as exc:
        _log(player, f"Ojo de Dios: acción '{action}' falló: {exc}")
        return _failed(f"God's Eye error: {exc}")


PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "👁️  GOD'S EYE // OJO DE DIOS",
    "fields": [
        {"key": "default_location", "label": "Ubicación inicial predeterminada (Ciudad o Lat, Lon)",
         "type": "text", "placeholder": "Austin, Texas   o   30.2747, -97.7404"},
        {"key": "default_mode", "label": "Modo óptico predeterminado", "type": "choice",
         "options": ["normal", "thermal", "surveillance", "retro"], "default": "normal"},
        {"key": "shadowbroker_url", "label": "URL del Backend Shadowbroker (Docker)",
         "type": "text", "placeholder": "http://localhost:8000"},
        {"key": "cesium_token", "label": "Token de Cesium ion (Opcional, para Google 3D Tiles)",
         "type": "text", "placeholder": "eyJhbGciOiJIUzI1NiIs..."}
    ]
}


PLUGIN = {
    "guarded": True,
    "name": "gods_eye",
    "description": (
        "God's Eye (Ojo de Dios) — Plataforma táctica de reconocimiento geoespacial 3D y telemetría OSINT global. "
        "Permite desplegar y manipular un globo 3D interactivo completamente por voz en español: volar a cualquier "
        "ciudad o coordenadas del planeta, alternar modos de visión óptica (visión térmica/FLIR, visión nocturna/NVG, "
        "pantalla retro CRT, normal), entrar al modo cabina de persecución de aeronaves (cockpit), hacer zoom in/out, "
        "ver el globo terráqueo completo, activar/desactivar capas de datos (satélites espía, vuelos militares, aviones comerciales, "
        "sismos/terremotos, cámaras de tráfico CCTV, buques AIS, cables submarinos), seleccionar y rastrear aeronaves cercanas, "
        "activar retículas de detección táctica y HUD de telemetría militar. "
        "Usa esta herramienta cuando el usuario pida en español o cualquier idioma: "
        "'abre ojo de dios', 'pon la cámara', 'muestra las cámaras', 'cámaras de tráfico', 'cctv', 'vigilancia', "
        "'activa visión térmica', 'pon visión nocturna', 'entra en modo cabina', 'vuela a París', "
        "'acerca la cámara', 'aleja el zoom', 'muestra los satélites', 'rastrea vuelos militares', 'activa capa sismos', "
        "'sigue al avión más cercano', 'vista del globo', 'cierra ojo de dios', etc. "
        "IMPORTANTE: Cuando el usuario pida 'pon la cámara', 'muestra las cámaras', 'cámaras', 'cctv' o 'vigilancia', "
        "utiliza esta herramienta con action='cctv' para abrir y visualizar las cámaras de tráfico y vigilancia en Ojo de Dios, "
        "NO uses screen_process salvo que especifiquen explícitamente su cámara web física."
    ),
    "brief": "Ojo de Dios 3D: reconocimiento táctico, satélites, vuelos, cámaras CCTV, visión térmica/nocturna y cabina.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": [
                    "open", "fly_to", "mode", "cockpit", "zoom", "globe",
                    "layer", "nearest_aircraft", "track", "stop_tracking",
                    "detect", "hud", "satellites", "military_flights",
                    "cctv", "earthquakes", "gps_jamming", "recon",
                    "scan_threats", "status", "close"
                ],
                "description": (
                    "Acción táctica a ejecutar: "
                    "'open' (abrir el visor 3D en HUD o navegador); "
                    "'cctv' (activar y visualizar cámaras de tráfico y vigilancia urbana, abrir panel de cámaras / CCTV - usa esta para 'pon la cámara', 'cámaras', 'ver cámaras'); "
                    "'fly_to' (volar y centrar la cámara en una ciudad, país o coordenadas); "
                    "'mode' (cambiar filtro visual: normal, thermal/flir, surveillance/nvg, retro/crt, anime, noir, snow); "
                    "'cockpit' (entrar, salir o alternar modo cabina de persecución de cazas/aeronaves); "
                    "'zoom' (acercar 'in' o alejar 'out' la cámara); "
                    "'globe' (vista orbital completa del globo terráqueo); "
                    "'layer' (activar o desactivar capas: satellites, military, flights, earthquakes, cctv, traffic, vessels, weather); "
                    "'nearest_aircraft' (seleccionar y enfocar el avión más próximo); "
                    "'track' (fijar y seguir un avión o satélite específico); "
                    "'stop_tracking' (detener el seguimiento de entidad); "
                    "'detect' (activar o desactivar mallas y retículas de detección de objetivos); "
                    "'hud' (activar o desactivar el HUD táctico de telemetría militar); "
                    "'satellites' (calcular órbitas y posiciones de satélites espía); "
                    "'military_flights' (rastrear vuelos militares y de combate); "
                    "'earthquakes' (monitorear sismos y actividad tectónica global); "
                    "'gps_jamming' (reportar zonas de interferencia y guerra electrónica GPS); "
                    "'recon' (análisis OSINT de una dirección IP o dominio); "
                    "'scan_threats' (escaneo táctico multidominio integral de una región); "
                    "'close' (cerrar el visor 3D)."
                )
            },
            "place": {
                "type": "STRING",
                "description": "Nombre de ciudad, país, monumento o coordenadas lat,lon a donde volar o escanear (ej: 'París', 'Tokio', 'Washington', 'Madrid', 'Roma')."
            },
            "mode": {
                "type": "STRING",
                "enum": ["normal", "thermal", "surveillance", "retro", "anime", "noir", "snow", "flir", "nvg", "crt"],
                "description": "Filtro óptico para 'mode': 'thermal'/'flir' (visión térmica infrarroja), 'surveillance'/'nvg' (visión nocturna verde), 'retro'/'crt' (monitor fósforo terminal), 'normal' (color natural), 'anime', 'noir', 'snow'."
            },
            "direction": {
                "type": "STRING",
                "enum": ["in", "out"],
                "description": "Dirección para 'zoom': 'in' (acercar cámara) o 'out' (alejar cámara)."
            },
            "cockpit_action": {
                "type": "STRING",
                "enum": ["enter", "exit", "toggle", "next"],
                "description": "Acción para 'cockpit': 'enter' (entrar a cabina), 'exit' (salir), 'toggle' (alternar), 'next' (siguiente aeronave)."
            },
            "layer": {
                "type": "STRING",
                "description": "Nombre de la capa para 'layer': 'satellites', 'military', 'flights', 'earthquakes', 'cctv', 'traffic', 'vessels', 'weather', 'cables', 'fires'."
            },
            "enabled": {
                "type": "BOOLEAN",
                "description": "Estado para 'layer', 'detect' o 'hud': true para encender/mostrar, false para apagar/ocultar."
            },
            "target": {
                "type": "STRING",
                "description": "Identificador o término de búsqueda para 'track' o 'recon' (callsign de vuelo, satélite, o IP/dominio)."
            },
            "altitude_m": {
                "type": "NUMBER",
                "description": "Altitud en metros para 'open' o 'fly_to' (ej: 800 para calle, 3500 para ciudad, 25000 para orbital)."
            }
        },
        "required": []
    },
    "run": run
}

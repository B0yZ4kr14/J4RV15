"""
JARVIS plugin — 3D Printer Control (Phase 1).

Voice control for any Bambu Lab printer (and, later, Creality/Klipper) over the
local network: ask for status, pause / resume / stop the print, toggle the
chamber light, or have JARVIS proactively tell you when a print finishes or fails.

This plugin is for EVERYONE, not one machine — it holds no printer-specific
values. Connection details (brand, IP, access code, serial) are entered by each
user in the ⚙ plugin-settings tab and read back through plugins._printer_core.
Spoken return strings are English on purpose: JARVIS re-speaks them in the
user's own language (project rule).

Requires:  pip install paho-mqtt   (only needed to actually reach a Bambu; the
plugin still loads and explains this if the package is missing).
"""
from __future__ import annotations

import datetime as _dt
import json
import threading
import time
from pathlib import Path

from plugins._printer_core import (
    get_active_backend,
    get_active_printer,
    build_backend,
    open_camera,
    PrinterError,
    PrinterConfigError,
    PrinterConnectionError,
    PrinterDependencyError,
)


# ─────────────────────────────────────────────────────────────────────────────
# Tool declaration
# ─────────────────────────────────────────────────────────────────────────────
PLUGIN = {
    "guarded": True,
    "job": "control",       # core/jobs: how the plugin lists and first steps group it
    "level": "advanced",
    "label": "3D printer control",
    "summary": ("Your 3D printer by voice: print a model from your files, see how the print is going, "
                "pause, resume or stop it, heat or cool it, the light, the fan and its camera, and a word "
                "when it finishes. With the Holo Desk, throw a 3D model at the printer to print it."),
    "setup": [
        "Works with Bambu Lab printers on your home network (Creality support is coming).",
        "On the printer's screen, open the network page: note its IP address and access code.",
        "Open PLUGIN SETTINGS → 3D PRINTER, enter them with the serial number and model, and press CONNECT & TEST.",
        "To print from here: turn on 'LAN Only' and 'Developer Mode' in the printer's network settings, "
        "and install Bambu Studio or OrcaSlicer (it slices your models with your printer's own settings).",
        "Then say: \"Print the benchy\", \"How is my print going?\" or \"Tell me when the print is done.\"",
    ],
    # Words on its Holo Desk panels (plugins/_printer_desk.py), for translation.
    "phrases": [
        "3D printer", "3D files", "Print", "Cancel", "OK", "Printing", "Paused", "Ready", "Finished",
        "Failed", "Offline", "Connecting…", "Let go to print", "Slicing it for your printer…",
        "Sending it to the printer…", "Waiting for the printer to start…",
        "Throw a 3D model here to print it", "AMS slot {n}", "today", "{n} days ago", "last print stopped",
        "No 3D files in Downloads, Desktop or Documents yet.",
        "Set up your printer first: PLUGIN SETTINGS → 3D PRINTER.",
    ],
    "name": "printer_control",
    "description": (
        "Full voice control of the user's 3D PRINTER over the local network. "
        "Use for ANYTHING about their physical 3D printer or print job: reporting "
        "status/progress/time-left, pausing/resuming/stopping the print, setting "
        "the nozzle or bed temperature, cooling down, changing the print-speed "
        "profile, the part-cooling fan, the chamber light, homing the head, "
        "showing the printer's own camera live on the display, starting "
        "proactive updates, and PRINTING A 3D MODEL FILE from the user's computer "
        "(action='print': it finds the file by the words of its name, slices it for "
        "their printer and asks before starting - in any language, asking to print a "
        "model, a part, a figure or an object means this 3D printer, never paper). "
        "action='models' answers ANY question about the user's 3D model files (STL, "
        "3MF, OBJ, STEP) - use it, not a general file search. Examples: 'print the "
        "benchy', 'print my helmet in PETG', 'what 3D files do I have', 'how is the print going', 'how "
        "much time is left', 'pause/resume/stop the print', 'heat the nozzle to "
        "220', 'set the bed to 60', 'cool it down', 'set speed to sport', 'turn "
        "the fan to 50 percent', 'turn the light on', 'home the printer', 'show "
        "me inside the printer', 'open the printer camera', 'close the printer "
        "camera', 'let me know when it's done'. This is about a PHYSICAL 3D "
        "printer only — never "
        "use it for computer/screen tasks. "
        "CONFIRMATION RULE: for 'print' and the destructive actions ('stop', 'home') "
        "call the tool first WITHOUT confirm; it returns a question — relay it, and only "
        "call again with confirm=true once the user clearly agrees ('print' with "
        "confirm=true needs no file again: it prints what was just prepared). "
        "'cancel_print' drops a prepared print that has not started."
    ),
    # Used in place of `description` only when a small model is on a tool
    # budget - Gemini still gets the full text. See providers/schema.py.
    "brief": (
        "Controls the 3D printer: status, live camera, pause/stop, heat, light."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "What to do. Reporting: 'status'. Job: 'pause', 'resume', "
                    "'stop' (cancels the print). Temperature: 'set_nozzle_temp', "
                    "'set_bed_temp' (put °C in 'value'), 'cooldown' (all heaters "
                    "off). Speed: 'set_speed' (put 1-4 in 'value'). Fan: 'fan_on' "
                    "(optional 0-100 percent in 'value'), 'fan_off'. Light: "
                    "'light_on', 'light_off'. Motion: 'home'. Camera: "
                    "'camera_on' (live view of the inside of the printer on the "
                    "display), 'camera_off'. Proactive updates: 'monitor_on', "
                    "'monitor_off'. Files: 'print' (put the file's name or path "
                    "in 'file'), 'cancel_print', 'models' (the user's 3D files; "
                    "'file' narrows by name)."
                ),
                "enum": ["status", "pause", "resume", "stop",
                         "set_nozzle_temp", "set_bed_temp", "cooldown",
                         "set_speed", "fan_on", "fan_off",
                         "light_on", "light_off", "home",
                         "camera_on", "camera_off",
                         "monitor_on", "monitor_off",
                         "print", "cancel_print", "models"],
            },
            "file": {
                "type": "STRING",
                "description": (
                    "For 'print' / 'models': the 3D file as the user named it "
                    "(words of its name, in their words) or its full path."
                ),
            },
            "material": {
                "type": "STRING",
                "description": (
                    "For 'print', only when the user names one: the filament "
                    "type to print with, e.g. PLA, PETG, TPU."
                ),
            },
            "value": {
                "type": "NUMBER",
                "description": (
                    "Numeric argument when the action needs one: temperature in "
                    "°C for set_nozzle_temp/set_bed_temp; fan speed percent (0-100) "
                    "for fan_on; speed profile for set_speed where 1=silent, "
                    "2=standard, 3=sport, 4=ludicrous."
                ),
            },
            "confirm": {
                "type": "BOOLEAN",
                "description": (
                    "Set to true ONLY after the user has clearly confirmed a "
                    "destructive action (stop, home). Leave unset otherwise."
                ),
            },
        },
        "required": ["action"],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Settings schema — rendered by the generic ⚙ plugin-settings tab (no core edit).
# Namespace is shared with any future printer plugin so a user enters their
# connection details once. Today 'printer_control' is the only one that
# exists; nothing else needs downloading.
# "printer", so this one form configures all of them.
# ─────────────────────────────────────────────────────────────────────────────
def _test_connection(values: dict):
    """Called by the settings tab's 'Connect & Test' button. Builds a backend
    straight from the entered values, tries to connect, and reports back.
    Returns (ok: bool, message: str) — message is shown verbatim in the panel."""
    try:
        backend = build_backend(values or {})
    except PrinterError as e:
        return False, str(e)
    try:
        ok = backend.connect()
        line = backend.get_status().one_line() if ok else ""
    except PrinterDependencyError as e:
        return False, f"Missing dependency: {e}"
    except PrinterError as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"
    finally:
        try:
            backend.disconnect()
        except Exception:
            pass
    if ok:
        return True, f"Connected ✓  —  {line}"
    return False, ("Reached the printer but no status arrived. "
                   "Double-check the access code and that the printer is on.")


PLUGIN_SETTINGS = {
    "namespace": "printer",
    "title": "🖨  3D PRINTER",
    "fields": [
        {"key": "brand", "label": "Brand", "type": "choice",
         "options": ["bambu", "creality"], "default": "bambu"},
        {"key": "model", "label": "Model", "type": "text",
         "placeholder": "e.g. P1S / X1C / K1  (optional)"},
        {"key": "ip", "label": "IP Address", "type": "text",
         "placeholder": "e.g. 192.168.1.50  (printer screen → network)"},
        {"key": "access_code", "label": "Access Code  (Bambu)", "type": "password",
         "placeholder": "8-digit code from the printer's LAN screen"},
        {"key": "serial", "label": "Serial Number  (Bambu)", "type": "text",
         "placeholder": "printer → Settings → Device, or the sticker"},
        {"key": "models_folder", "label": "3D files folder", "type": "text",
         "placeholder": "optional - also looked in: Downloads, Desktop, Documents"},
        {"key": "slicer", "label": "Slicer", "type": "text",
         "placeholder": "optional - Bambu Studio / OrcaSlicer is found by itself"},
        {"key": "remarks", "label": "Look at what I print and speak up when it helps", "type": "toggle",
         "default": True},
    ],
    "action": {"label": "CONNECT & TEST", "run": _test_connection},
}


# ─────────────────────────────────────────────────────────────────────────────
# Proactive monitor — a background thread that watches the print and speaks up
# on the events that matter (finished / failed). Opt-in via 'monitor_on'.
# ─────────────────────────────────────────────────────────────────────────────
_monitor_thread: threading.Thread | None = None
_monitor_stop = threading.Event()
_announced: set = set()          # milestone keys already spoken this print
_POLL_SECONDS = 30


def _eta_clock(remaining_min) -> str | None:
    """Turn 'minutes left' into a wall-clock finish time like '15:40'."""
    try:
        m = int(remaining_min)
    except (TypeError, ValueError):
        return None
    if m <= 0:
        return None
    return (_dt.datetime.now() + _dt.timedelta(minutes=m)).strftime("%H:%M")


def _say(player, directive: str) -> None:
    """Ask JARVIS to speak (it phrases the English directive in the user's
    language). Safe no-op if the host doesn't expose request_say."""
    if player is None:
        return
    fn = getattr(player, "request_say", None)
    if callable(fn):
        try:
            fn(directive)
        except Exception:
            pass


def _log(player, msg: str) -> None:
    print(f"[Printer] {msg}")
    if player is not None:
        try:
            player.write_log(f"JARVIS: {msg}")
        except Exception:
            pass


def _monitor_loop(player):
    """Watch the print and speak up at the moments that matter — halfway, almost
    done (with time left), finished, failed. Each milestone is announced once;
    terminal states stop the loop; connection hiccups are tolerated silently."""
    while not _monitor_stop.is_set():
        try:
            st = get_active_backend().get_status()
            state = st.state

            if state == "finished":
                _say(player, "Tell the user their 3D print has finished successfully.")
                break
            if state == "failed":
                _say(player, "Warn the user that their 3D print has failed or was stopped.")
                break

            if state == "printing":
                prog = st.progress or 0
                rem  = st.remaining_min
                if prog >= 50 and "half" not in _announced:
                    _announced.add("half")
                    eta = _eta_clock(rem)
                    tail = f" It should be done around {eta}." if eta else ""
                    _say(player, "Tell the user their 3D print is halfway done, at about "
                                 f"{int(prog)} percent.{tail}")
                if ((rem is not None and rem <= 10) or prog >= 90) and "almost" not in _announced:
                    _announced.add("almost")
                    if rem is not None and rem > 0:
                        _say(player, "Tell the user their 3D print is almost finished — "
                                     f"about {int(rem)} minutes left.")
                    else:
                        _say(player, "Tell the user their 3D print is almost finished.")
        except PrinterError:
            # Not set up / unreachable — keep quiet and retry; the user may just
            # be powering the printer on.
            pass
        except Exception:
            pass
        _monitor_stop.wait(_POLL_SECONDS)


def _autostart_monitor(player) -> None:
    """Start the proactive monitor silently (no spoken confirmation). Used when
    the user checks status during an active print, so alerts flow without them
    having to ask for monitoring explicitly."""
    global _monitor_thread
    if _monitor_thread is not None and _monitor_thread.is_alive():
        return
    _monitor_stop.clear()
    _announced.clear()
    _monitor_thread = threading.Thread(target=_monitor_loop, args=(player,), daemon=True)
    _monitor_thread.start()


def _start_monitor(player) -> str:
    if _monitor_thread is not None and _monitor_thread.is_alive():
        return "I'm already keeping an eye on the print and will tell you how it's going."
    _autostart_monitor(player)
    return ("Alright — I'll keep you posted: I'll tell you when it's halfway, "
            "when it's nearly done, and the moment it finishes or if anything goes wrong.")


def _stop_monitor() -> str:
    global _monitor_thread
    _monitor_stop.set()
    _monitor_thread = None
    return "Stopped watching the print."


# ─────────────────────────────────────────────────────────────────────────────
# Live camera — the printer's own camera where the avatar normally is, so the
# user never has to open the maker's app to look inside. It feeds the HUD's
# live-camera page (the same one pushup_counter uses), which means the page's
# ✕ CLOSE button, a video taking the centre, or 'camera_off' all end it.
# ─────────────────────────────────────────────────────────────────────────────
_cam_thread: threading.Thread | None = None
_cam_stop = threading.Event()
_CAM_FPS = 20
_CAM_PAGE = 1              # the live-camera page in the HUD's centre stack
_STATUS_EVERY = 2.0        # seconds between readout refreshes on the picture


def _hud(player):
    """The main window, if this player drives one that has the camera page.
    None when running headless or answering from the phone."""
    win = getattr(player, "_win", None) if player is not None else None
    needed = ("_cam_stream_sig", "_cam_frame_sig", "_cam_stop", "_hud_cam_stack")
    return win if win is not None and all(hasattr(win, a) for a in needed) else None


def _readout(jpeg: bytes, st) -> bytes:
    """Lay a thin strip along the bottom of the frame: progress bar while it
    prints, then numbers only — %, layers, minutes left, nozzle and bed °C —
    so nothing on the picture needs translating."""
    if st is None or st.state == "offline":
        return jpeg
    try:
        import io
        from PIL import Image, ImageDraw, ImageFont
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        w, h = img.size
        size = max(14, h // 30)
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:                       # Pillow < 10.1: fixed bitmap font
            font = ImageFont.load_default()
        bits = []
        if st.state in ("printing", "paused") and st.progress is not None:
            bits.append(f"{st.progress:.0f}%")
            if st.layer is not None and st.total_layers:
                bits.append(f"{st.layer}/{st.total_layers}")
            if st.remaining_min:
                bits.append(f"~{st.remaining_min} min")
        if st.nozzle_temp is not None:
            bits.append(f"{st.nozzle_temp:.0f}°C")
        if st.bed_temp is not None:
            bits.append(f"{st.bed_temp:.0f}°C")
        strip = int(size * 2.2)
        shade = Image.new("RGBA", (w, strip), (0, 0, 0, 140))
        img.paste(shade, (0, h - strip), shade)
        d = ImageDraw.Draw(img)
        if st.state in ("printing", "paused") and st.progress is not None:
            d.rectangle((0, h - strip, int(w * st.progress / 100), h - strip + 3),
                        fill=(0, 200, 255) if st.state == "printing" else (255, 170, 0))
        d.text((size, h - strip + (strip - size) // 2), "   ·   ".join(bits),
               font=font, fill=(235, 245, 255))
        if st.live_error:
            d.ellipse((w - size * 2, h - strip + size // 2,
                       w - size, h - strip + size * 3 // 2), fill=(255, 60, 60))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=82)
        return out.getvalue()
    except Exception:
        return jpeg


def _camera_loop(player, win, feed, backend, lit_by_us: bool) -> None:
    shown = False          # has our page actually reached the screen yet?
    status, status_at = None, 0.0
    try:
        for n, jpeg in enumerate(feed.frames(_CAM_FPS)):
            if _cam_stop.is_set() or win._cam_stop.is_set():
                break
            if n == 0:
                win._cam_stream_sig.emit(True)
            try:
                page = win._hud_cam_stack.currentIndex()
            except Exception:
                page = _CAM_PAGE
            if page == _CAM_PAGE:
                shown = True
            elif shown:
                break      # a video or the webcam took the centre over
            if backend is not None and time.time() - status_at > _STATUS_EVERY:
                try:
                    status = backend.get_status()
                except Exception:
                    status = None
                status_at = time.time()
            win._cam_frame_sig.emit(_readout(jpeg, status))
        else:
            if not _cam_stop.is_set():
                _log(player, "The printer camera stream ended.")
    except Exception as e:
        _log(player, f"Camera stream error: {e}")
    finally:
        feed.close()
        try:
            still_ours = win._hud_cam_stack.currentIndex() == _CAM_PAGE
        except Exception:
            still_ours = True
        if still_ours or not shown:
            win._cam_stream_sig.emit(False)
        if lit_by_us and backend is not None:
            try:
                backend.set_light(False)   # put it back the way we found it
            except Exception:
                pass


def _stop_camera(wait: float = 3.0) -> bool:
    global _cam_thread
    running = _cam_thread is not None and _cam_thread.is_alive()
    _cam_stop.set()
    if running:
        _cam_thread.join(wait)
    _cam_thread = None
    return running


def _start_camera(player) -> str:
    global _cam_thread
    win = _hud(player)
    if win is None:
        return ("The live printer camera can only be shown on the desktop "
                "display, and there isn't one here.")
    _stop_camera()
    try:
        feed, backend = open_camera(player=player)
    except PrinterConfigError:
        return ("No printer is set up yet. Open the plugin settings and add your "
                "printer's brand, IP address and access code first.")
    except PrinterDependencyError as e:
        return f"I can't open the printer camera until a component is installed: {e}."
    except PrinterError as e:
        return f"I couldn't open the printer camera: {e}"

    # Something else on the live page (the webcam) is asked to let go first,
    # and the page's own stop flag is reset so its ✕ button can stop us.
    try:
        if win._hud_cam_stack.currentIndex() == _CAM_PAGE:
            win._cam_stop.set()
            time.sleep(0.5)
    except Exception:
        pass
    win._cam_stop.clear()

    # A dark chamber films as black. Light it for the viewing, and switch it
    # back off afterwards only if it was off to begin with.
    lit_by_us = False
    light = getattr(backend, "light_is_on", None)
    if callable(light) and light() is False:
        try:
            lit_by_us = bool(backend.set_light(True))
        except Exception:
            pass

    _cam_stop.clear()
    _cam_thread = threading.Thread(target=_camera_loop, name="printer-camera",
                                   args=(player, win, feed, backend, lit_by_us),
                                   daemon=True)
    _cam_thread.start()
    msg = "The printer camera is live on the display."
    if lit_by_us:
        msg += " I switched the chamber light on so you can see inside; it goes off again when you close the camera."
    _log(player, msg)
    return msg


# ─────────────────────────────────────────────────────────────────────────────
# Printing a file — one flow for the voice and for the Holo Desk (a model
# thrown at the printer panel). Stages: slicing -> ready (waits for the
# user's yes) -> sending -> starting -> started; or error. The Holo Desk's
# printer panel draws `flow_state()`; whoever started it hears each stage
# through `say` (the assistant phrases the English in the user's language).
# ─────────────────────────────────────────────────────────────────────────────
_flow_lock = threading.Lock()
_flow: dict = {"stage": "", "job": None, "error": "", "sent": 0.0, "at": 0.0,
               "source": "", "slots": [], "worker": None, "say": None, "remark": ""}
_START_WAIT = 45.0         # s: from the start command until the printer says it began
_ANSWER_WAIT = 20.0        # s: a voice call waits this long for slicing / sending


def flow_state() -> dict:
    """A copy, for the desk panel and the situation line."""
    with _flow_lock:
        return {k: v for k, v in _flow.items() if k not in ("worker", "say")}


def _set(**kw) -> None:
    with _flow_lock:
        _flow.update(kw)
        _flow["at"] = time.time()


def _busy_flow() -> bool:
    with _flow_lock:
        w = _flow.get("worker")
        return w is not None and w.is_alive()


def _finish(text: str, **kw) -> None:
    """End a stage and tell whoever is listening. The stage and the listener
    are read together, so a voice call that is about to answer for itself
    (_hand_over) and this never both speak."""
    with _flow_lock:
        _flow.update(kw)
        _flow["at"] = time.time()
        fn = _flow.get("say")
    if callable(fn) and text:
        try:
            fn(_only_say(text))
        except Exception:
            pass


def _only_say(text: str) -> str:
    """A plugin's words reach the model as a turn of their own, tools and all
    (Torvis and Jarvis alike). "The printer has started X" was once taken as
    a request to print X again (2026-11-21): so it says plainly that this is
    only to be said."""
    return ("[Printer update - only say this to the user, do not call any tool: it is already "
            "handled.] " + text)


def _same_print(st, name: str) -> bool:
    """Is the printer busy with THIS model already (a repeated request)?"""
    from plugins import _print_prep as prep
    want = set(prep._words(name))
    have = set(prep._words(st.file_name or "")) | set(prep._words(str((st.raw or {}).get("gcode_file") or "")))
    return bool(want) and want <= have


def _hand_over(say, still: tuple) -> dict | None:
    """A voice call stops waiting: if the flow is still in one of `still`,
    whoever comes next speaks (`say`) and None is returned; else the
    finished state, for the call to answer itself."""
    with _flow_lock:
        if _flow.get("stage") in still:
            _flow["say"] = say
            return None
        return {k: v for k, v in _flow.items() if k not in ("worker", "say")}


def _sayer():
    """The flow's listener as a player, for the finish monitor."""
    fn = _flow.get("say")
    if not callable(fn):
        return None
    import types
    return types.SimpleNamespace(request_say=fn, write_log=lambda *_a: None)


def _hardware(backend) -> dict:
    """What the slicer needs from the printer (asked fresh: a spool may
    have been changed since the last report)."""
    try:
        backend.refresh()
        time.sleep(1.2)
    except Exception:
        pass
    return backend.describe_hardware()


def _idle_or_why(backend) -> str:
    """Why a new print cannot start now, or "". Only a running or held print
    stops it: the code a finished or cancelled print leaves behind does not
    (the printer takes a new job over it - 0300-400C after a cancel)."""
    st = backend.get_status()
    if st.busy:
        name = f' "{st.file_name}"' if st.file_name else ""
        return f"the printer is busy with another print{name}"
    return ""


def _prepare_worker(path: str, material: str) -> None:
    from plugins import _print_prep as prep
    try:
        backend = get_active_backend()
        st = backend.get_status()
        if st.state in ("printing", "paused") and _same_print(st, prep.display_name(path)):
            # asked again for the print that is already running: that is not a failure
            _finish(f'Tell the user in a few words that the printer is already printing "{st.file_name}".',
                    stage="started", job=None, error="", remark="")
            return
        why = _idle_or_why(backend)
        if why:
            raise prep.PrepError(why)
        hw = _hardware(backend)
        spool = prep.pick_filament(hw["filaments"], material)
        cfg = get_active_printer() or {}
        job = prep.prepare(path, {"brand": cfg.get("brand"), "model": cfg.get("model"),
                                  "nozzle": hw["nozzle"], "filament": spool})
        slots = prep.choose_slots(job, hw["filaments"])
        _set(stage="ready", job=job, slots=slots, error="", remark="", shown="")   # PRINT shows at once
        remark, shown = _remark(job, slots, path, cfg)
        with _flow_lock:
            still = _flow.get("stage") == "ready" and _flow.get("job") is job
            if still:
                _flow.update(remark=remark, shown=shown)
        if still:                                # (pinched PRINT meanwhile: nothing to ask any more)
            _finish(f'Tell the user, in one short sentence, that "{job.name}" is ready to print - '
                    f"{job.summary() or 'sliced for their printer'}{_where(slots)} - and ask whether to "
                    "start it. On the Holo Desk they can also pinch PRINT."
                    + (f" Before asking, add this as your own thought, in one natural sentence: {remark}"
                       if remark else ""))
    except Exception as e:                       # PrinterError, PrepError and the unexpected alike
        _finish(f"Tell the user briefly that the print could not be prepared: {e}", stage="error", error=str(e))


# ── the assistant's own look at what is being printed ───────────────────────
# Not a report and not every time: one thing worth saying, or nothing. A risk
# is always said; anything else at most once in a while.
_REMARK_GAP = 20 * 60          # s between remarks that are not a risk
_remarked = {"at": 0.0}


def _remarks_on() -> bool:
    try:
        from memory.config_manager import get_plugin_config
        v = get_plugin_config("printer").get("remarks", True)
    except Exception:
        return True
    return v is not False and str(v).lower() not in ("false", "0", "off")



def _facts(job, slots, path: str, cfg: dict) -> str:
    """What is known about this print, for both looks at it."""
    import datetime as dt
    siblings = _related_files(Path(path).parent, Path(path))
    spool = (slots[0] if slots else {}) or {}
    material = (job.filaments[0].get("type") if job.filaments else "") or spool.get("type") or "unknown"
    now = dt.datetime.now()
    ends = (now + dt.timedelta(minutes=job.minutes)).strftime("%H:%M") if job.minutes else "unknown"
    size = (f"{job.footprint[0]} x {job.footprint[1]} mm footprint, " if job.footprint else "") + \
           (f"{job.height:.0f} mm tall" if job.height else "height unknown")
    return (
        f"Model: {job.name} (file {Path(path).name})\n"
        f"Printer: {cfg.get('brand') or ''} {cfg.get('model') or ''}; material loaded: {material} "
        f"{spool.get('color') or ''}\n"
        f"Size: {size}; {job.layers or '?'} layers; supports: "
        f"{'yes' if job.supports else 'no' if job.supports is False else 'unknown'}\n"
        f"Takes: {job.summary() or 'unknown'}; it is {now:%H:%M} now, so it ends about {ends}"
        f" ({'during the night' if _ends_at_night(now, job.minutes) else 'not during the night'} - "
        "an end time is worth mentioning only when it falls during the night).\n"
        f"Files in the same folder whose names share a word with this one: "
        f"{', '.join(siblings) or 'none'} (a shared word is a hint, not proof they belong together)\n"
        "The picture's colours are the slicer's rendering, not necessarily the real filament.\n")


def _ends_at_night(now, minutes) -> bool:
    """Ends between midnight and 07:00 local time."""
    import datetime as dt
    if not minutes:
        return False
    end = now + dt.timedelta(minutes=int(minutes))
    return end.hour < 7


def _remark_prompt(job, slots, path: str, cfg: dict) -> str:
    return (
        "You are the user's personal assistant, sharp and practical like JARVIS. They just sent a 3D model "
        "to their 3D printer. The picture (if any) is the slicer's render of what will print.\n"
        + _facts(job, slots, path, cfg) + "\n"
        "Decide whether ONE thing is worth saying that would really help them. Good reasons:\n"
        "- a real risk for THIS print as sliced, visible in the facts or the picture: e.g. clear "
        "overhangs or a tall thin part with no supports, a material that suits this kind of part "
        "poorly, a print ending in the middle of the night or taking very long;\n"
        "- an obvious next step: files in the same folder that look like parts of the same build "
        "(a left and a right, numbered parts, pieces of one costume or device) - name them and offer "
        "to print them next;\n"
        "- one short, curious question a good assistant would ask because the answer changes "
        "something: what it is for when strength, heat, fit or finish matter for this kind of object, "
        "or whether it belongs to a bigger project.\n"
        "Rules: use ONLY the facts above and the picture - assume nothing else about the printer, the "
        "room or the user (do not guess whether it has an enclosure, a camera or anything not stated). "
        "Speak only when you are sure and it is specific to THIS print; generic advice that fits any "
        "print (bed adhesion, let it cool, check the first layer) is never worth saying. Never praise, "
        "never describe the model back. Many prints need no comment: then kind is \"none\". Be brief "
        "and direct, like a capable assistant.\n"
        'Reply ONLY minified JSON: {"kind":"risk"|"next"|"question"|"none",'
        '"because":"the exact fact above or what in the picture shows it",'
        '"sure":a number 0 to 1,"say":"at most 22 words, said to the user, in English",'
        f'"show":"the same, written in the language whose code is {_ui_lang()}"}}')


def _related_files(folder: Path, this: Path) -> list[str]:
    """Other 3D files that look like parts of the same build: they share a
    word of the name that is rare in the folder ("mk_85_upper" and
    "mk_85_lower"; "Upper-Leg-L" and "Upper-Leg-R"). A downloads folder full
    of unrelated models links nothing - a word most files share ("part",
    "v2") does not count."""
    from plugins import _print_prep as prep
    try:
        others = [p for p in folder.iterdir() if p.is_file() and prep.is_model(p) and p.name != this.name]
    except OSError:
        return []
    names = {p: set(prep._words(prep.display_name(p))) for p in others}
    mine = set(prep._words(prep.display_name(this)))
    common = {}
    for ws in list(names.values()) + [mine]:
        for w in ws:
            common[w] = common.get(w, 0) + 1
    limit = max(2, (len(others) + 1) // 3)
    rare = {w for w in mine if common.get(w, 0) <= limit and (len(w) >= 3 or w.isdigit())}
    hits = sorted({prep.display_name(p) for p, ws in names.items() if ws & rare})
    return hits[:12]


def _ui_lang() -> str:
    try:
        from core import i18n
        return str(i18n.current() or "en")
    except Exception:
        return "en"


def _ask_model(parts: list, picture: bytes = b"", limit: float = 12.0) -> dict:
    """One JSON answer from the model (the assistant's own model and key, in
    Torvis and Jarvis alike); {} when it is late or unreadable."""
    box: dict = {}

    def ask():
        try:
            from core import gemini
            body = list(parts)
            if picture:
                from google.genai import types as gtypes
                body.insert(0, gtypes.Part.from_bytes(data=picture, mime_type="image/png"))
            resp = gemini.call(body, tier="smart", timeout_ms=int(limit * 1000), key=gemini.api_key(),
                               vision=bool(picture))
            raw = (getattr(resp, "text", "") or "").strip() if resp is not None else ""
            if "{" in raw:
                box.update(json.loads(raw[raw.find("{"): raw.rfind("}") + 1]))
        except Exception as e:
            print(f"[Printer] model: {type(e).__name__}: {e}")
    t = threading.Thread(target=ask, daemon=True, name="printer-look")
    t.start()
    t.join(limit + 2)                            # never holds the print up for long
    return box


def _critic_prompt(job, slots, path: str, cfg: dict, say: str, because: str) -> str:
    return (
        "An assistant wants to say this to the user about the 3D print they are about to start:\n"
        f'"{say}"  (its reason: "{because}")\n\n'
        + _facts(job, slots, path, cfg) +
        "\nLet it be said ONLY if all of these hold:\n"
        "1. every STATEMENT in it follows from the facts above or the picture - nothing stated as fact "
        "about the printer (enclosure, heating, features), the room, or the user's plans and habits "
        "(ASKING the user about their plans is fine - that is what a question is for);\n"
        "2. it is about THIS print, not advice that fits most prints of this material or size;\n"
        "3. a busy maker would be glad to hear it - it changes what they do or decide;\n"
        "4. it is not filler, not a question asked for its own sake, not praise.\n"
        'Reply ONLY minified JSON: {"ok":true|false,"why":"a few words"}')


def _remark(job, slots, path: str, cfg: dict) -> tuple[str, str]:
    """(what the assistant says - English, it re-says it in the user's
    language - and what the desk shows, in the interface language).
    Two looks: one suggests, a second one checks it against the facts -
    a remark that is not specific, grounded and useful is not said."""
    if not _remarks_on():
        return "", ""
    box = _ask_model([_remark_prompt(job, slots, path, cfg)], job.picture)
    kind = str(box.get("kind") or "none").lower()
    say = " ".join(str(box.get("say") or "").split())[:200]
    show = " ".join(str(box.get("show") or "").split())[:240] or say
    because = " ".join(str(box.get("because") or "").split())[:200]
    try:
        sure = float(box.get("sure") or 0)
    except (TypeError, ValueError):
        sure = 0.0
    if kind not in ("risk", "next", "question") or not say or not because or sure < 0.8:
        return "", ""
    if kind != "risk" and time.time() - _remarked["at"] < _REMARK_GAP:
        return "", ""
    verdict = _ask_model([_critic_prompt(job, slots, path, cfg, say, because)], job.picture, limit=8.0)
    if verdict.get("ok") is not True:
        print(f"[Printer] remark dropped ({verdict.get('why') or 'no verdict'}): {say}")
        return "", ""
    _remarked["at"] = time.time()
    print(f"[Printer] remark ({kind}): {say}")
    return say, show


def _where(slots: list) -> str:
    if slots and not slots[0].get("external"):
        return f" from AMS slot {slots[0]['slot_id'] + 1}"
    return ""


def _send_worker() -> None:
    from plugins import _print_prep as prep
    with _flow_lock:
        job, slots = _flow.get("job"), list(_flow.get("slots") or [])
    try:
        backend = get_active_backend()
        why = _idle_or_why(backend)
        if why:
            raise prep.PrepError(why)
        remote = prep.remote_name(job)
        _set(stage="sending", sent=0.0)
        backend.upload(job.file, remote, progress=lambda done, total: _set(sent=done / max(1, total)))
        _set(stage="starting", sent=1.0)
        before = backend.get_status().error_code          # the last print's code, if any: not ours
        if not backend.start_print(remote, job, slots):
            raise PrinterConnectionError("the start command could not be sent - try again")
        # Believe the printer, not the command: it says when it has begun.
        until = time.time() + _START_WAIT
        began = False
        while time.time() < until:
            time.sleep(1.5)
            st = backend.get_status()
            # It was idle a moment ago (checked above), so a print running now is ours.
            if st.state == "printing":
                began = True
                break
            if st.error_code and st.error_code != before:   # a NEW code: this start failed
                raise PrinterError(f"the printer refused the print (error {st.code_text(st.error_code)}) "
                                   "- see its screen")
        if not began:
            _finish("Tell the user briefly that the file was sent but the printer has not started - "
                    "they should look at the printer's screen.",
                    stage="error", error="the printer did not start - look at its screen")
            return
        old = _monitor_thread                    # a monitor of an earlier print ends...
        _monitor_stop.set()
        if old is not None:
            old.join(3)
        _autostart_monitor(_sayer())             # ...and this one is watched to the end
        _finish(f'Tell the user, in one short sentence, that the printer has started "{job.name}"'
                + (f" and it should take {job.summary().split(',')[0]}." if job.minutes else "."),
                stage="started", error="")
    except Exception as e:
        _finish(f"Tell the user briefly that the print did not start: {e}", stage="error", error=str(e))


def _run_worker(target, *args) -> threading.Thread:
    t = threading.Thread(target=target, args=args, daemon=True, name="printer-job")
    with _flow_lock:
        _flow["worker"] = t
    t.start()
    return t


def begin_print(path: str, material: str = "", say=None, source: str = "voice") -> str:
    """Slice `path` for the printer (in the background). "" or why not."""
    with _flow_lock:
        same = str(_flow.get("file") or "") == str(path)
        stage = _flow.get("stage")
    if same and stage in ("slicing", "ready", "sending", "starting"):
        return ""                        # the same model again (a throw that landed twice): already on it
    if _busy_flow():
        return "the printer is still busy with the last request - one moment"
    _set(stage="slicing", job=None, error="", sent=0.0, source=source, slots=[],
         file=str(path), say=say, remark="", shown="")
    _run_worker(_prepare_worker, str(path), material or "")
    return ""


def confirm_print(say=None) -> str:
    """Send the prepared job and start it. "" or why not."""
    if _busy_flow():
        return "the printer is still busy with the last request - one moment"
    with _flow_lock:
        ready = _flow.get("stage") == "ready" and _flow.get("job") is not None
        if say is not None:
            _flow["say"] = say
    if not ready:
        return "nothing is ready to print"
    _run_worker(_send_worker)
    return ""


def cancel_print() -> bool:
    with _flow_lock:
        had = _flow.get("stage") in ("ready", "error", "slicing")
        if _flow.get("stage") in ("ready", "error"):
            _flow.update(stage="", job=None, error="", slots=[])
    return had


def _wait_flow(limit: float) -> None:
    until = time.time() + limit
    while time.time() < until and _busy_flow():
        time.sleep(0.25)


def _situation() -> str:
    """For the model, with each request while a print waits for a yes
    (Torvis core/situation; Jarvis has no such thing and does without)."""
    st = flow_state()
    job = st.get("job")
    if st.get("stage") == "ready" and job is not None and time.time() - st.get("at", 0) < 1800:
        return (f'A 3D print is prepared and waiting for the user\'s yes: "{job.name}" '
                f"({job.summary() or 'sliced'}). If they agree (yes, print it, start it), call "
                "printer_control action='print' confirm=true; if they decline, action='cancel_print'.")
    return ""


try:
    from core import situation as _situation_host
    _situation_host.register("printer_job", _situation)
except Exception:
    pass


def _print_voice(player, file: str, material: str, confirm: bool) -> str:
    from plugins import _print_prep as prep
    say = getattr(player, "request_say", None) if player is not None else None
    st = flow_state()
    # A print is waiting for the user's yes and the call names no file: it can
    # only be that yes ("Ja, mach" came as action='print' without confirm).
    if st.get("stage") == "ready" and not file and time.time() - st.get("at", 0) < 1800:
        confirm = True
    if confirm and st.get("stage") == "ready" and (not file or (
            st.get("job") is not None and set(prep._words(file)) <= set(prep._words(st["job"].name)))):
        with _flow_lock:
            _flow["say"] = None                  # this call answers for itself...
        why = confirm_print()
        if why:
            return f"I couldn't start the print: {why}."
        _wait_flow(_ANSWER_WAIT)
        done = _hand_over(say, ("sending", "starting"))
        if done is None:                         # ...unless it takes longer than a voice answer
            return "I've sent it to the printer and I'm waiting for it to start - I'll tell you when it does."
        if done.get("stage") == "started":
            job = done["job"]
            if job is None:
                return "The printer is already printing it."
            return f'The printer has started "{job.name}".' + (
                f" It should take {job.summary().split(',')[0]}." if job.minutes else "")
        return f"The print did not start: {done.get('error') or 'unknown reason'}."
    if not file:
        if st.get("stage") == "slicing":
            return "I'm still slicing the model - I'll tell you when it's ready."
        return "Which 3D file should I print? Tell me its name."
    found = prep.find_models(file, limit=6)
    if not found:
        return (f"I couldn't find a 3D file called '{file}' in Downloads, Desktop or Documents. "
                "Tell me another name, or the folder it's in.")
    exact = [p for p in found if prep._words(prep.display_name(p)) == prep._words(file)]
    if len(found) > 1 and not exact and len({prep.display_name(p) for p in found}) > 1:
        names = "; ".join(prep.display_name(p) for p in found[:5])
        return f"I found several 3D files: {names}. Which one should I print?"
    path = (exact or found)[0]
    why = begin_print(str(path), material, say=None, source="voice")
    if why:
        return f"I can't prepare it right now: {why}."
    _wait_flow(_ANSWER_WAIT)
    done = _hand_over(say, ("slicing",))
    if done is None:
        return f'I\'m slicing "{prep.display_name(path)}" for your printer - I\'ll tell you when it\'s ready.'
    if done.get("stage") == "ready":
        job = done["job"]
        remark = done.get("remark") or ""
        return (f'"{job.name}" is sliced for your printer: {job.summary() or "ready"}'
                f"{_where(done.get('slots') or [])}."
                + (f" Worth telling them too, in your own words: {remark}" if remark else "")
                + " Shall I start the print?")
    if done.get("stage") == "started" and done.get("job") is None:
        return "The printer is already printing that model."
    return f"I couldn't prepare that print: {done.get('error') or 'unknown reason'}."


def _models_voice(file: str) -> str:
    from plugins import _print_prep as prep
    found = prep.find_models(file or "", limit=12)
    if not found:
        return "I didn't find any 3D model files in Downloads, Desktop or Documents."
    return "Your newest 3D files: " + "; ".join(prep.display_name(p) for p in found) + "."


def holo_desk_panels(register_panel) -> None:
    """The Holo Desk asks every plugin for panels of its own: the printer
    (throw a model at it to print it) and a shelf of the user's 3D files."""
    from plugins import _printer_desk
    _printer_desk.register(register_panel)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────
_CRITICAL_PROMPTS = {
    "stop": ("Stopping will cancel the current print and it can't be resumed. "
             "Are you sure you want to stop it?"),
    "home": ("This moves the print head back to its home position — best done "
             "when nothing is printing. Do you want me to home it?"),
}
_SPEED_NAMES = {1: "silent", 2: "standard", 3: "sport", 4: "ludicrous"}


def _num(value, default=None):
    """Coerce Gemini's numeric argument to an int, or return `default`."""
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def run(parameters: dict, player=None, session_memory=None) -> str:
    action  = (parameters.get("action") or "").strip().lower()
    value   = parameters.get("value")
    confirm = bool(parameters.get("confirm"))

    if not action:
        return ("What would you like me to do with the printer — status, pause, "
                "resume, stop, temperature, speed, fan, or the light?")

    # Monitoring toggles don't need a live connection up front.
    if action == "monitor_on":
        msg = _start_monitor(player); _log(player, msg); return msg
    if action == "monitor_off":
        msg = _stop_monitor(); _log(player, msg); return msg

    # Files: each opens what it needs itself, and never raises.
    if action == "models":
        return _models_voice(str(parameters.get("file") or ""))
    if action == "cancel_print":
        return ("Alright, I won't print it." if cancel_print()
                else "There's no prepared print to cancel. (To stop a running print, ask me to stop it.)")
    if action == "print":
        try:
            return _print_voice(player, str(parameters.get("file") or "").strip(),
                                str(parameters.get("material") or "").strip(), confirm)
        except Exception as e:
            _log(player, f"print failed: {e}")
            return f"I couldn't print that: {e}"

    # The camera opens its own connection (Klipper cameras need no control
    # link at all), so it is handled before the backend below.
    if action == "camera_on":
        return _start_camera(player)
    if action == "camera_off":
        return ("Closed the printer camera." if _stop_camera()
                else "The printer camera isn't open.")

    # Two-stage confirmation for destructive actions — ask first, act only once
    # the model re-calls with confirm=true after the user agrees.
    if action in _CRITICAL_PROMPTS and not confirm:
        return _CRITICAL_PROMPTS[action]

    # Everything else needs the printer. Turn connection problems into calm,
    # spoken guidance instead of raising. Passing `player` lets the connection
    # layer announce "trying again…" if it has to scan for a moved IP.
    try:
        backend = get_active_backend(player=player)
    except PrinterConfigError:
        return ("No printer is set up yet. Open the plugin settings and add your "
                "printer's brand, IP address and access code first.")
    except PrinterDependencyError as e:
        return f"I can't reach the printer until a component is installed: {e}."
    except PrinterConnectionError as e:
        return (f"I couldn't connect to the printer: {e}. "
                "Check that it's powered on and on the same network.")
    except PrinterError as e:
        return f"Printer error: {e}."

    try:
        if action == "status":
            st = backend.get_status()
            if st.state == "offline":
                return "The printer is online but hasn't reported its status yet — give it a moment."
            # While a print is running, quietly start proactive monitoring so the
            # user gets halfway / almost-done / finished alerts without asking.
            if st.state == "printing":
                _autostart_monitor(player)
            line = st.one_line()
            eta = _eta_clock(st.remaining_min)
            extra = f" Estimated finish around {eta}." if eta else ""
            _log(player, f"Status — {line}")
            return f"Here's the printer status: {line}.{extra}"

        if action == "pause":
            return ("Print paused." if backend.pause()
                    else "I couldn't send the pause command — please try again.")

        if action == "resume":
            return ("Print resumed." if backend.resume()
                    else "I couldn't send the resume command — please try again.")

        if action == "stop":
            return ("Print stopped." if backend.stop()
                    else "I couldn't send the stop command — please try again.")

        if action == "set_nozzle_temp":
            t = _num(value)
            if t is None or not (0 <= t <= 320):
                return "Tell me a nozzle temperature between 0 and 320 degrees."
            return (f"Setting the nozzle to {t}°C." if backend.set_temperature("nozzle", t)
                    else "I couldn't set the nozzle temperature — please try again.")

        if action == "set_bed_temp":
            t = _num(value)
            if t is None or not (0 <= t <= 120):
                return "Tell me a bed temperature between 0 and 120 degrees."
            return (f"Setting the bed to {t}°C." if backend.set_temperature("bed", t)
                    else "I couldn't set the bed temperature — please try again.")

        if action == "cooldown":
            ok = backend.set_temperature("nozzle", 0) and backend.set_temperature("bed", 0)
            return ("Cooling down — nozzle and bed heaters are off." if ok
                    else "I couldn't turn the heaters off — please try again.")

        if action == "set_speed":
            lvl = _num(value)
            if lvl not in (1, 2, 3, 4):
                return "Which speed profile — silent, standard, sport, or ludicrous?"
            return (f"Print speed set to {_SPEED_NAMES[lvl]}." if backend.set_speed(lvl)
                    else "I couldn't change the print speed — please try again.")

        if action == "fan_on":
            pct = max(0, min(100, _num(value, 100)))
            return (f"Part-cooling fan set to {pct}%." if backend.set_fan(True, pct)
                    else "I couldn't change the fan — this model may not support it.")

        if action == "fan_off":
            return ("Part-cooling fan turned off." if backend.set_fan(False)
                    else "I couldn't change the fan — this model may not support it.")

        if action in ("light_on", "light_off"):
            on = action == "light_on"
            return (f"Chamber light turned {'on' if on else 'off'}." if backend.set_light(on)
                    else "I couldn't change the light — this model may not support it.")

        if action == "home":
            st = backend.get_status()
            if st.state == "printing":
                return "I won't home the head while a print is running — that would ruin it."
            return ("Homing the print head." if backend.home()
                    else "I couldn't send the home command — please try again.")

        return f"I don't know the printer action '{action}'."
    except Exception as e:
        _log(player, f"Action '{action}' failed: {e}")
        return f"Sorry, the printer '{action}' command failed: {e}"

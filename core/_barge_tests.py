"""core/_barge_tests.py — the interruption by voice, and the screen that sets it.

Run: python core/_barge_tests.py

THE PROBLEM
    `barge_in.mode` was in the readme — "auto", "on", "off" — and main.py read
    it (main.py:_barge_allowed). But there was NO WAY TO WRITE IT: the writer
    existed in memory/config_manager.py and NOTHING called it, and no screen
    offered the choice either. So the value in the file was always "auto", and
    the two modes the readme promised could not happen.

    A setting nobody can write is not a setting: it is a line in a readme.

WHAT IS MEASURED HERE
  * the setting has a writer of its own, and it goes through
    memory/config_manager.py — the only writer of the settings;
  * a mode nobody knows collapses to "auto", the way every other setting in
    that file does (save_voice, save_media_resolution, save_hud_style);
  * the CONTROLS drawer carries the choice, shows the mode in force, and a
    tap moves it on and writes it;
  * the mode MEANS something: "off" never lets a voice stop the assistant,
    "on" always does, and "auto" waits until the room has been heard;
  * the change counts at once: the assistant does not go on using the old
    mode for five seconds after the screen moved it.

Nothing here touches the real settings: the config file is redirected to a
temporary one for the length of the test. The window is built with Qt's
offscreen platform, so no display is needed and the desktop is untouched.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


from memory import config_manager as CM  # noqa: E402

# ── a temporary settings file, so the real one is never touched ─────────────
_tmp = Path(tempfile.mkdtemp(prefix="j4rv15-barge-"))
_real_dir, _real_file = CM.CONFIG_DIR, CM.CONFIG_FILE
CM.CONFIG_DIR = _tmp
CM.CONFIG_FILE = _tmp / "api_keys.json"


class FakeUI:
    """The bits of the interface the barge-in code asks for."""

    muted = False

    def __init__(self):
        self.on_barge_in_mode = None
        self.lines = []

    def write_log(self, text):
        self.lines.append(text)


try:
    # ── the writer ──────────────────────────────────────────────────────────
    check("the setting has a writer of its own",
          hasattr(CM, "save_barge_in_mode"),
          "memory/config_manager.py has no save_barge_in_mode()")
    check("the three modes are named",
          getattr(CM, "BARGE_IN_MODES", ()) == ("auto", "on", "off"),
          str(getattr(CM, "BARGE_IN_MODES", None)))

    if hasattr(CM, "save_barge_in_mode"):
        CM.save_barge_in_mode("on")
        check("the mode is written", CM.get_barge_in()["mode"] == "on",
              CM.get_barge_in()["mode"])
        CM.save_barge_in_mode("off")
        check("it is written again", CM.get_barge_in()["mode"] == "off",
              CM.get_barge_in()["mode"])
        CM.save_barge_in_mode("banana")
        check("a mode nobody knows collapses to the default",
              CM.get_barge_in()["mode"] == "auto", CM.get_barge_in()["mode"])
        CM.save_barge_in_mode("ON")
        check("the mode is stored the way it is read",
              CM.get_barge_in()["mode"] == "on", CM.get_barge_in()["mode"])
        CM.save_barge_in_mode("  on  ")
        check("a mode with spaces around it is still the mode",
              CM.get_barge_in()["mode"] == "on", CM.get_barge_in()["mode"])

        # The section has two settings. Writing one must not erase the other.
        CM.save_barge_in(record=True)
        CM.save_barge_in_mode("auto")
        check("the other setting in the section survives",
              CM.get_barge_in().get("record") is True, str(CM.get_barge_in()))

    # ── the cycle the button walks ──────────────────────────────────────────
    check("the cycle is somewhere to compute",
          hasattr(CM, "next_barge_in_mode"),
          "memory/config_manager.py has no next_barge_in_mode()")
    if hasattr(CM, "next_barge_in_mode"):
        nxt = CM.next_barge_in_mode
        check("auto goes to on", nxt("auto") == "on", nxt("auto"))
        check("on goes to off", nxt("on") == "off", nxt("on"))
        check("off goes back to auto", nxt("off") == "auto", nxt("off"))
        check("a mode nobody knows starts at auto", nxt("banana") == "auto",
              nxt("banana"))

    # ── the screen ──────────────────────────────────────────────────────────
    win = None
    try:
        from core.qt.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from gui.window import MainWindow
        win = MainWindow(str(ROOT / "core" / "face_model.obj"))
    except Exception as e:
        check("the window can be built", False, f"{type(e).__name__}: {e}")

    if win is not None:
        check("the drawer carries the choice", hasattr(win, "_barge_btn"),
              "the CONTROLS drawer has no button for it")
        btn = getattr(win, "_barge_btn", None)
        refresh = getattr(win, "_refresh_barge_btn", None)
        toggle = getattr(win, "_toggle_barge_in", None)
        writer = getattr(CM, "save_barge_in_mode", None)
        if btn is not None and refresh is not None and toggle is not None and writer is not None:
            check("the button is in the CONTROLS drawer",
                  win._ctrl_drawer.isAncestorOf(btn),
                  type(btn).__name__)
            writer("auto")
            refresh()
            check("the button shows the mode in force",
                  "AUTO" in btn.text(), btn.text())
            writer("off")
            refresh()
            check("and the mode that is off",
                  "OFF" in btn.text(), btn.text())

            # A tap writes the next mode and the button follows.
            writer("auto")
            refresh()
            told = []
            win.on_barge_in_mode = lambda mode: told.append(mode)
            toggle()
            check("a tap writes the next mode",
                  CM.get_barge_in()["mode"] == "on", CM.get_barge_in()["mode"])
            check("the button follows", "ON" in btn.text(), btn.text())
            check("the session is told", told == ["on"], str(told))
            toggle()
            check("and the next tap moves it on",
                  CM.get_barge_in()["mode"] == "off", CM.get_barge_in()["mode"])
            toggle()
            check("and the one after that comes back",
                  CM.get_barge_in()["mode"] == "auto", CM.get_barge_in()["mode"])
        else:
            check("the button can be read and tapped", False,
                  "the window has no way to show or move the mode")

    # ── the mode means something ────────────────────────────────────────────
    import main as M

    j = M.JarvisLive.__new__(M.JarvisLive)
    j.ui = FakeUI()
    j._barge_spoken_s = 0.0

    writer = getattr(CM, "save_barge_in_mode", None)

    def fresh(mode: str, spoken: float = 0.0):
        """What the assistant would do with this mode, read from the file."""
        if writer is None:
            return None
        writer(mode)
        j._barge_mode = None          # nothing cached: the file is the answer
        j._barge_spoken_s = spoken
        return j._barge_allowed()

    check("off: a voice never stops the assistant", fresh("off") is False,
          "there is no writer to set the mode with" if writer is None else "")
    check("on: a voice always stops it", fresh("on") is True)
    check("auto: not before the room has been heard", fresh("auto") is False)
    check("auto: after the room has been heard", fresh("auto", 5.0) is True)

    # ── and the change counts at once ───────────────────────────────────────
    check("the session can be told of a change",
          hasattr(M.JarvisLive, "_on_barge_in_mode"),
          "main.py has no _on_barge_in_mode()")
    toggle = getattr(win, "_toggle_barge_in", None) if win is not None else None
    if (hasattr(M.JarvisLive, "_on_barge_in_mode") and toggle is not None
            and writer is not None):
        writer("on")
        j._barge_mode = "on"
        j._barge_mode_at = 10 ** 12       # fresh: the five seconds have not run out
        j._barge_spoken_s = 5.0
        check("before the screen moves it, the assistant would be interrupted",
              j._barge_allowed() is True)
        win.on_barge_in_mode = j._on_barge_in_mode
        writer("auto")
        win._refresh_barge_btn()
        toggle()                        # auto -> on
        toggle()                        # on -> off
        check("the mode in the file is off", CM.get_barge_in()["mode"] == "off",
              CM.get_barge_in()["mode"])
        check("and the assistant stopped using the old mode at once",
              j._barge_allowed() is False,
              f"cached={j.__dict__.get('_barge_mode')}")

    # ── the recording of the room ───────────────────────────────────────────
    # `barge_in.record`: the last seconds of the microphone, and of the
    # assistant's own voice, are written to logs/aec/ after every answer, so
    # the echo canceller can be tuned to a room. main.py read it, and there
    # was no way to write it and no screen to turn it on.
    check("the recording has a writer of its own",
          hasattr(CM, "save_barge_in_record"),
          "memory/config_manager.py has no save_barge_in_record()")
    rec_writer = getattr(CM, "save_barge_in_record", None)
    if rec_writer is not None:
        rec_writer(True)
        check("the recording is written", CM.get_barge_in().get("record") is True,
              str(CM.get_barge_in()))
        rec_writer(False)
        check("and turned off", CM.get_barge_in().get("record") is False,
              str(CM.get_barge_in()))
        if writer is not None:
            writer("on")
            rec_writer(True)
            check("the two settings live side by side",
                  CM.get_barge_in()["mode"] == "on"
                  and CM.get_barge_in()["record"] is True,
                  str(CM.get_barge_in()))

    # ── the screen for it ───────────────────────────────────────────────────
    rec_btn = getattr(win, "_barge_rec_btn", None) if win is not None else None
    rec_refresh = getattr(win, "_refresh_barge_rec_btn", None) if win is not None else None
    rec_toggle = getattr(win, "_toggle_barge_rec", None) if win is not None else None
    if (rec_btn is not None and rec_refresh is not None and rec_toggle is not None
            and rec_writer is not None):
        check("the recording button is in the CONTROLS drawer",
              win._ctrl_drawer.isAncestorOf(rec_btn), type(rec_btn).__name__)
        rec_writer(False)
        rec_refresh()
        check("the button shows the recording is off",
              "OFF" in rec_btn.text(), rec_btn.text())
        rec_writer(True)
        rec_refresh()
        check("and that it is on", "ON" in rec_btn.text(), rec_btn.text())
        told = []
        win.on_barge_in_record = lambda on: told.append(on)
        rec_toggle()
        check("a tap writes the other way",
              CM.get_barge_in().get("record") is False, str(CM.get_barge_in()))
        check("the session is told", told == [False], str(told))
        check("the button follows", "OFF" in rec_btn.text(), rec_btn.text())
    else:
        check("the recording button can be read and tapped", False,
              "the window has no way to show or move the recording")

    # ── and the buffer follows at once ──────────────────────────────────────
    check("the session can be told of a recording change",
          hasattr(M.JarvisLive, "_on_barge_in_record"),
          "main.py has no _on_barge_in_record()")
    if hasattr(M.JarvisLive, "_on_barge_in_record"):
        j._aec_rec = None
        j._on_barge_in_record(True)
        check("the buffer is made at once", j._aec_rec is not None)
        j._on_barge_in_record(False)
        check("and dropped at once", j._aec_rec is None)

    # ── and the recording lands where the user can write ────────────────────
    # In a system package the code lives in /usr/lib/j4rv15 and belongs to
    # root: writing the recording there fails with a permission error, and the
    # setting would be a lie exactly where it matters. A log goes to the state
    # folder, like the other logs.
    #
    # This runs in a subprocess because the paths are worked out when the
    # modules are imported, and the pretending has to happen before that.
    import subprocess  # noqa: E402

    _RECORD_PROBE = r'''
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.environ["APP_DIR"])

import core.paths as P
P.is_system_install = lambda: True          # the Debian/Arch package

home = Path(tempfile.mkdtemp(prefix="j4rv15-sys-"))
os.environ["HOME"] = str(home)
os.environ["XDG_STATE_HOME"] = str(home / ".local" / "state")

import main as M

try:
    d = M._aec_record_dir()
except AttributeError:
    # the old way: next to the code
    d = Path(M.__file__).resolve().parent / "logs" / "aec"
print("RECORD " + str(d))
print("STATE " + str(P.state_dir()))
print("CODE " + str(Path(M.__file__).resolve().parent))
'''

    out = {}
    try:
        proc = subprocess.run([sys.executable, "-c", _RECORD_PROBE], capture_output=True,
                              text=True, timeout=180,
                              env={**os.environ, "APP_DIR": str(ROOT)})
        for line in proc.stdout.splitlines():
            if " " in line:
                key, _, value = line.partition(" ")
                if key in ("RECORD", "STATE", "CODE"):
                    out[key] = value.strip()
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    record = out.get("RECORD", "")
    state = out.get("STATE", "/nonexistent")
    code = out.get("CODE", "/nonexistent")
    check("the recording goes to the state folder, not next to the code",
          bool(record) and record.startswith(state) and not record.startswith(code),
          f"record={record} state={state} code={code}")

    # ── the voice command ───────────────────────────────────────────────────
    # "don't interrupt me" has to work even when the model forgets to call
    # the tool: the persona wishes needed a safety net for exactly that
    # reason (core/persona.py:catch_missed), and a person who says it and is
    # ignored says it again louder.
    try:
        from core import bargein as BG
    except Exception as e:
        BG = None
        check("the words are read somewhere", False, f"{type(e).__name__}: {e}")
    if BG is not None:
        check("don't interrupt me asks for off",
              BG.switch_request("don't interrupt me") == "off",
              BG.switch_request("don't interrupt me"))
        check("nao me interrompas asks for off",
              BG.switch_request("nao me interrompas") == "off",
              BG.switch_request("nao me interrompas"))
        check("deixa de me interromper asks for off",
              BG.switch_request("deixa de me interromper") == "off",
              BG.switch_request("deixa de me interromper"))
        check("always interrupt me asks for on",
              BG.switch_request("always interrupt me") == "on",
              BG.switch_request("always interrupt me"))
        check("sempre me interrompe asks for on",
              BG.switch_request("sempre me interrompe") == "on",
              BG.switch_request("sempre me interrompe"))
        check("let it decide asks for auto",
              BG.switch_request("let it decide") == "auto",
              BG.switch_request("let it decide"))
        check("como antes asks for auto",
              BG.switch_request("como antes") == "auto",
              BG.switch_request("como antes"))
        check("a question about it is not a request",
              BG.switch_request("podes nao me interrompar?") == "",
              BG.switch_request("podes nao me interrompar?"))
        check("and neither is an unrelated sentence",
              BG.switch_request("abre o Spotify") == "",
              BG.switch_request("abre o Spotify"))

    # ── the tool the model calls ────────────────────────────────────────────
    try:
        from actions import set_barge_in as SB
    except Exception as e:
        SB = None
        check("there is a tool for it", False, f"{type(e).__name__}: {e}")
    if SB is not None:
        out = SB.set_barge_in_action({"action": "set", "mode": "off"})
        check("the tool writes the mode", CM.get_barge_in()["mode"] == "off",
              CM.get_barge_in()["mode"])
        check("and says what changed", "interrupt" in out.lower(), out[:140])
        SB.set_barge_in_action({"action": "toggle"})
        check("the tool moves it on", CM.get_barge_in()["mode"] == "auto",
              CM.get_barge_in()["mode"])
        out = SB.set_barge_in_action({"action": "list"})
        check("the tool can say what it is", "auto" in out.lower(), out[:140])

    # ── and the session applies what the user asked for ─────────────────────
    check("the session reads the words",
          hasattr(M.JarvisLive, "_barge_in_switch"),
          "main.py has no _barge_in_switch()")
    if hasattr(M.JarvisLive, "_barge_in_switch") and BG is not None:
        CM.save_barge_in_mode("auto")
        want = j._barge_in_switch("don't interrupt me")
        check("the session applies what the user asked for",
              CM.get_barge_in()["mode"] == "off", CM.get_barge_in()["mode"])
        check("and says which one", want == "off", want)
        CM.save_barge_in_mode("auto")
        want = j._barge_in_switch("abre o Spotify")
        check("an unrelated request changes nothing",
              CM.get_barge_in()["mode"] == "auto" and want == "",
              f"{CM.get_barge_in()['mode']} {want}")

except Exception as e:  # a crash is a failure, not an excuse to stay silent
    FAIL += 1
    print(f"FAIL the suite ran to the end {type(e).__name__}: {e}")
finally:
    CM.CONFIG_DIR, CM.CONFIG_FILE = _real_dir, _real_file

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

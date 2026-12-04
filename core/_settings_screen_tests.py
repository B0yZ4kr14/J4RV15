"""core/_settings_screen_tests.py — the ten settings that were read and never written.

Run: python core/_settings_screen_tests.py

THE PROBLEM
    Ten settings were read by the code and could not be written by anything.
    The readme promised some of them, the file always held the default, and
    the value in the file was the only value there had ever been. Five of the
    ten had a writer in memory/config_manager.py that nothing ever called; the
    other five had no writer at all.

    A setting nobody can write is not a setting: it is a line in a readme.

WHAT IS MEASURED HERE
  * each of the ten has a writer AND a getter, and the writer goes through
    memory/config_manager.py — the only writer of the settings;
  * the five that had no writer now have one, and they behave like the rest
    of the file: a value nobody knows collapses to the default, and the
    numbers are kept inside the range the code expects;
  * the five readers ask the manager instead of opening the settings file
    themselves — the same rule the seventeen modules were migrated to;
  * there is a screen: one panel that shows all ten, and applying it writes
    them and tells the session;
  * the change counts: the settings the Live session was built with are
    applied by rebuilding the session, and the two that cannot be applied
    live (the Qt scale, the dashboard's certificate) say so instead of
    pretending they took effect.

Nothing here touches the real settings: the config file is redirected to a
temporary one for the length of the test. The window is built with Qt's
offscreen platform, so no display is needed and the desktop is untouched.
"""
from __future__ import annotations

import ast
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


def source_of(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def calls_in(rel: str) -> set:
    """The names called in a module — how a reader is identified without
    running it."""
    tree = ast.parse(source_of(rel))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute):
                out.add(fn.attr)
            elif isinstance(fn, ast.Name):
                out.add(fn.id)
    return out


from memory import config_manager as CM  # noqa: E402

# ── a temporary settings file, so the real one is never touched ─────────────
_tmp = Path(tempfile.mkdtemp(prefix="j4rv15-settings-"))
_real_dir, _real_file = CM.CONFIG_DIR, CM.CONFIG_FILE
CM.CONFIG_DIR = _tmp
CM.CONFIG_FILE = _tmp / "api_keys.json"


# ── the ten ─────────────────────────────────────────────────────────────────
# (key in the settings file, the writer, the getter)
THE_TEN = (
    ("ui_scale",           "save_ui_scale",           "get_ui_scale"),
    ("thinking_enabled",   "save_thinking_enabled",   "get_thinking_enabled"),
    ("turn_tuning",        "save_turn_tuning",        "get_turn_tuning"),
    ("proactive_audio",    "save_proactive_audio_enabled", "get_proactive_audio_enabled"),
    ("media_resolution",   "save_media_resolution",   "get_media_resolution"),
    ("tasks_max_parallel", "save_tasks_max_parallel", "get_tasks_max_parallel"),
    ("video_where",        "save_video_where",        "get_video_where"),
    ("operator_contact",   "save_operator_contact",   "get_operator_contact"),
    ("dashboard_https",    "save_dashboard_https",    "get_dashboard_https"),
    ("ui_language",        "save_ui_language",        "get_ui_language"),
)

# The five that had a writer nobody called.
HAD_A_WRITER = ("ui_scale", "thinking_enabled", "turn_tuning",
                "proactive_audio", "media_resolution")
# The five that had no writer at all.
HAD_NO_WRITER = ("tasks_max_parallel", "video_where", "operator_contact",
                 "dashboard_https", "ui_language")


class FakeUI:
    """The bits of the interface the settings code asks for."""

    muted = False

    def __init__(self):
        self.on_settings_changed = None
        self.lines = []

    def write_log(self, text):
        self.lines.append(text)


try:
    # ── every one of the ten has a writer and a getter ──────────────────────
    for key, writer, getter in THE_TEN:
        check(f"{key} has a writer of its own",
              hasattr(CM, writer),
              f"memory/config_manager.py has no {writer}()")
        check(f"{key} has a getter of its own",
              hasattr(CM, getter),
              f"memory/config_manager.py has no {getter}()")

    # ── the five writers that never existed ─────────────────────────────────
    if hasattr(CM, "save_tasks_max_parallel"):
        CM.save_tasks_max_parallel(3)
        check("the number of parallel tasks is written",
              CM.get_tasks_max_parallel() == 3, str(CM.get_tasks_max_parallel()))
        CM.save_tasks_max_parallel(9)
        check("a number above the range is brought down to it",
              CM.get_tasks_max_parallel() == 4, str(CM.get_tasks_max_parallel()))
        CM.save_tasks_max_parallel(0)
        check("and a number below it is brought up to it",
              CM.get_tasks_max_parallel() == 1, str(CM.get_tasks_max_parallel()))
        CM.save_tasks_max_parallel(2)

    if hasattr(CM, "save_video_where"):
        CM.save_video_where("browser")
        check("where the video opens is written",
              CM.get_video_where() == "browser", CM.get_video_where())
        CM.save_video_where("banana")
        check("a place nobody knows collapses to the default",
              CM.get_video_where() == "display", CM.get_video_where())
        CM.save_video_where("  BROWSER  ")
        check("a place with spaces around it is still the place",
              CM.get_video_where() == "browser", CM.get_video_where())

    if hasattr(CM, "save_operator_contact"):
        CM.save_operator_contact("me@example.com")
        check("the operator contact is written",
              CM.get_operator_contact() == "me@example.com",
              CM.get_operator_contact())
        CM.save_operator_contact("   ")
        check("and can be cleared",
              CM.get_operator_contact() == "", repr(CM.get_operator_contact()))

    if hasattr(CM, "save_dashboard_https"):
        CM.save_dashboard_https(True)
        check("the dashboard over HTTPS is written",
              CM.get_dashboard_https() is True, str(CM.get_dashboard_https()))
        CM.save_dashboard_https(False)
        check("and turned off",
              CM.get_dashboard_https() is False, str(CM.get_dashboard_https()))

    if hasattr(CM, "save_ui_language"):
        CM.save_ui_language("pt-BR")
        check("the interface language is written",
              CM.get_ui_language() == "pt-BR", CM.get_ui_language())
        CM.save_ui_language("")
        check("and can be emptied — English is the interface's own",
              CM.get_ui_language() == "", repr(CM.get_ui_language()))

    # ── the five writers that existed but nobody called ─────────────────────
    if hasattr(CM, "save_media_resolution"):
        CM.save_media_resolution("low")
        check("the resolution of the pictures is written",
              CM.get_media_resolution() == "low", CM.get_media_resolution())
        CM.save_media_resolution("banana")
        check("a resolution nobody knows collapses to the default",
              CM.get_media_resolution() == "medium", CM.get_media_resolution())
        CM.save_media_resolution("medium")

    if hasattr(CM, "save_thinking_enabled"):
        CM.save_thinking_enabled(True)
        check("thinking is written", CM.get_thinking_enabled() is True,
              str(CM.get_thinking_enabled()))
        CM.save_thinking_enabled(False)

    if hasattr(CM, "save_proactive_audio_enabled"):
        CM.save_proactive_audio_enabled(False)
        check("the proactive audio is written",
              CM.get_proactive_audio_enabled() is False,
              str(CM.get_proactive_audio_enabled()))
        CM.save_proactive_audio_enabled(True)

    if hasattr(CM, "save_turn_tuning"):
        CM.save_turn_tuning({"enabled": True, "silence_ms": 400})
        turn = CM.get_turn_tuning()
        check("the turn tuning is written",
              turn.get("enabled") is True and turn.get("silence_ms") == 400,
              str(turn))
        check("and the rest of the section survives",
              turn.get("end_sensitivity") == "high", str(turn))
        CM.save_turn_tuning({"enabled": False})

    if hasattr(CM, "save_ui_scale"):
        CM.save_ui_scale(1.25)
        check("the interface scale is written",
              CM.get_ui_scale() == 1.25, str(CM.get_ui_scale()))
        CM.save_ui_scale(0)
        check("and zero means 'work it out from the screen', not 'nothing'",
              CM.get_ui_scale() == 0.0, str(CM.get_ui_scale()))

    # ── the readers ask the manager, they do not open the file ─────────────
    # (module, the getter it must call, the setting it must not read directly)
    READERS = (
        ("core/tasks/desktop.py",  "get_tasks_max_parallel"),
        ("actions/video_player.py", "get_video_where"),
        ("core/weather_met.py",    "get_operator_contact"),
        ("dashboard/server.py",     "get_dashboard_https"),
        ("core/i18n.py",            "get_ui_language"),
    )
    for rel, getter in READERS:
        called = calls_in(rel)
        check(f"{rel} asks the manager for the setting",
              getter in called, f"{rel} does not call {getter}()")
        check(f"{rel} does not read the settings file itself",
              "load_api_keys" not in called,
              f"{rel} still calls load_api_keys()")

    # ── and the reader sees what was written ───────────────────────────────
    try:
        from core.tasks import desktop as _desk
        CM.save_tasks_max_parallel(3)
        check("the task engine reads the number that was written",
              _desk._max_parallel() == 3, str(_desk._max_parallel()))
    except Exception as e:
        check("the task engine reads the number that was written", False,
              f"{type(e).__name__}: {e}")

    try:
        from actions import video_player as _vp
        CM.save_video_where("browser")
        check("the video player reads the place that was written",
              _vp._default_where() == "browser", _vp._default_where())
    except Exception as e:
        check("the video player reads the place that was written", False,
              f"{type(e).__name__}: {e}")

    try:
        from core import weather_met as _met
        CM.save_operator_contact("me@example.com")
        check("the weather reader uses the contact that was written",
              _met._contact() == "me@example.com", _met._contact())
    except Exception as e:
        check("the weather reader uses the contact that was written", False,
              f"{type(e).__name__}: {e}")

    try:
        from core import i18n as _i18n
        CM.save_ui_language("pt-BR")
        check("the interface language is the one that was written",
              _i18n.current() == "pt", _i18n.current())
        CM.save_ui_language("")
    except Exception as e:
        check("the interface language is the one that was written", False,
              f"{type(e).__name__}: {e}")

    # ── the screen ──────────────────────────────────────────────────────────
    win = None
    overlay = None
    try:
        from core.qt.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from gui.overlays import SettingsOverlay
        overlay = SettingsOverlay(parent=None)
    except Exception as e:
        check("the screen can be built", False, f"{type(e).__name__}: {e}")

    try:
        from core.qt.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from gui.window import MainWindow
        win = MainWindow(str(ROOT / "core" / "face_model.obj"))
    except Exception as e:
        check("the window can be built", False, f"{type(e).__name__}: {e}")

    if overlay is not None:
        values = overlay.values()
        check("the screen carries all ten settings",
              all(k in values for k, _w, _g in THE_TEN),
              str(sorted(values.keys())))

        CM.save_media_resolution("low")
        try:
            again = SettingsOverlay(parent=None)
            check("the screen shows the setting in force",
                  again.values().get("media_resolution") == "low",
                  str(again.values().get("media_resolution")))
        except Exception as e:
            check("the screen shows the setting in force", False,
                  f"{type(e).__name__}: {e}")
        CM.save_media_resolution("medium")

        # The scale is a number, and the panel has to show the number that is
        # in force: 1.0 and "1" are the same scale, and a panel that showed
        # "Automatic" for a scale of 1.0 would reset it the next time it was
        # applied — silently, and to a value the user never chose.
        CM.save_ui_scale(1.0)
        try:
            scaled = SettingsOverlay(parent=None)
            check("the panel shows the scale in force",
                  scaled.values().get("ui_scale") == 1.0,
                  str(scaled.values().get("ui_scale")))
        except Exception as e:
            check("the panel shows the scale in force", False,
                  f"{type(e).__name__}: {e}")
        CM.save_ui_scale(0)

        # Applying emits the values, so the window can write them.
        got = []
        overlay.applied.connect(lambda v: got.append(v))
        try:
            overlay.set_value("media_resolution", "high")
            overlay._apply()
        except Exception as e:
            check("the screen can be applied", False, f"{type(e).__name__}: {e}")
        check("applying the screen hands over the values",
              got and got[0].get("media_resolution") == "high", str(got[:1]))

    if win is not None:
        check("the window can open the screen",
              hasattr(win, "_open_settings"), "the window has no _open_settings()")
        check("and can apply what it hands over",
              hasattr(win, "_apply_settings"), "the window has no _apply_settings()")

        # The button that opens it is in the SETUP drawer.
        opener = getattr(win, "_open_settings", None)
        if opener is not None:
            try:
                opener()
                check("the screen opens over the window",
                      any(type(w).__name__ == "SettingsOverlay"
                          for w in win.centralWidget().children()),
                      "no SettingsOverlay was shown")
            except Exception as e:
                check("the screen opens over the window", False,
                      f"{type(e).__name__}: {e}")

        apply_settings = getattr(win, "_apply_settings", None)
        if apply_settings is not None:
            told = []
            win.on_settings_changed = lambda keys: told.append(list(keys))
            CM.save_media_resolution("medium")
            apply_settings({"media_resolution": "low"})
            check("the window writes what the screen handed over",
                  CM.get_media_resolution() == "low", CM.get_media_resolution())
            check("and tells the session what changed",
                  told and "media_resolution" in told[0], str(told))
            told.clear()
            apply_settings({"media_resolution": "low"})
            check("a setting that did not change is not reported as changed",
                  told == [], str(told))
            CM.save_media_resolution("medium")

            # The turn tuning is a SECTION: the writer merges into it, so it
            # can hold keys the panel does not show. The panel owns five of
            # them, and the other five are not a change the user made.
            CM.save_turn_tuning({"custom": 1})
            told.clear()
            turn = CM.get_turn_tuning()
            apply_settings({"turn_tuning": {
                "enabled": turn["enabled"], "silence_ms": turn["silence_ms"],
                "prefix_ms": turn["prefix_ms"],
                "end_sensitivity": turn["end_sensitivity"],
                "start_sensitivity": turn["start_sensitivity"]}})
            check("a section the panel does not show is not a change",
                  told == [], str(told))
            CM.save_turn_tuning({"enabled": False})

    # ── and the session applies it ─────────────────────────────────────────
    import main as M

    check("the session can be told of a change",
          hasattr(M.JarvisLive, "_on_settings_changed"),
          "main.py has no _on_settings_changed()")

    # The window says what it SAVED; the session says what it APPLIED. Two
    # lines saying the same thing is noise, and the log is what the user
    # reads to find out what happened. Measured on the live app: the panel
    # wrote "Settings saved — thinking_enabled." twice.
    if win is not None and hasattr(M.JarvisLive, "_on_settings_changed"):
        j2 = M.JarvisLive.__new__(M.JarvisLive)
        j2.ui = FakeUI()
        j2.request_reconnect = (lambda keep_context=True, reason="": None)
        win.on_settings_changed = j2._on_settings_changed
        CM.save_thinking_enabled(False)
        win._apply_settings({"thinking_enabled": True})
        check("the session does not repeat what the window already said",
              not any("Settings saved" in line for line in j2.ui.lines),
              str(j2.ui.lines))
        check("it says what it did instead",
              any("rebuilt" in line.lower() for line in j2.ui.lines),
              str(j2.ui.lines))
        CM.save_thinking_enabled(False)

    if hasattr(M.JarvisLive, "_on_settings_changed"):
        j = M.JarvisLive.__new__(M.JarvisLive)
        j.ui = FakeUI()
        calls = []
        j.request_reconnect = (lambda keep_context=True, reason="":
                               calls.append((keep_context, reason)))

        j._on_settings_changed(["media_resolution"])
        check("a setting the Live session was built with rebuilds it",
              calls and calls[0][0] is True, str(calls))
        calls.clear()
        j._on_settings_changed(["thinking_enabled"])
        check("the same goes for the thinking",
              len(calls) == 1, str(calls))
        calls.clear()
        j._on_settings_changed(["turn_tuning"])
        check("and for the turn tuning", len(calls) == 1, str(calls))
        calls.clear()
        j._on_settings_changed(["tasks_max_parallel"])
        check("a setting the session was not built with does not rebuild it",
              calls == [], str(calls))
        calls.clear()
        j._on_settings_changed(["ui_scale"])
        check("nor the interface scale", calls == [], str(calls))
        check("and it says the scale needs a restart",
              any("restart" in line.lower() for line in j.ui.lines),
              str(j.ui.lines))

    # ── and nobody is told to edit the settings file by hand ───────────────
    # Three places used to say exactly that: the comment above the thinking
    # switch, the dashboard's own message on the screen, and the docstring of
    # the turn tuning. The manager is the only writer, and an instruction
    # inside the code is worse than one in a readme: it is read by whoever
    # programs.
    FORBIDDEN = (
        ("main.py", "in config/api_keys.json to true to let it reason"),
        ("dashboard/server.py", '"dashboard_https": true in config/api_keys.json'),
        ("dashboard/server.py", "config/api_keys.json (your phone will ask"),
        ("memory/config_manager.py", 'Turn it on with "turn_tuning"'),
    )
    for rel, phrase in FORBIDDEN:
        check(f"{rel} no longer tells the user to edit the file by hand",
              phrase not in source_of(rel), f"still says: {phrase!r}")

except Exception as e:  # a crash is a failure, not an excuse to stay silent
    FAIL += 1
    print(f"FAIL the suite ran to the end {type(e).__name__}: {e}")
finally:
    CM.CONFIG_DIR, CM.CONFIG_FILE = _real_dir, _real_file

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

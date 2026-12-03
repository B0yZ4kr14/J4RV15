"""
tools/validate_wayland.py — does the assistant really work on THIS session?

    python tools/validate_wayland.py              # everything
    python tools/validate_wayland.py --no-app     # without starting the app
    python tools/validate_wayland.py --json       # machine-readable

WHY THIS EXISTS
    The project's own tests are unit tests: they check that the code takes the
    right branch. They cannot check that the compositor answers, that the
    pointer really moved, or that a keystroke produced by `wtype` reached a
    window that was in front. On Wayland those are exactly the things that
    fail silently — the tools accept the command and nothing happens, which is
    the failure that makes an assistant look broken.

    So this script does the one thing a unit test cannot: it asks the real
    machine, and it reports what it observed. Every line it prints is a fact
    that was seen, not a fact that was assumed.

WHAT IT CHECKS
    1. The session      — Wayland or X11, and what the app's own
                         platform_support says is possible here.
    2. The picture      — core.wayland.capture_desktop() must return a real
                         PNG of the real screen (bytes, size, and that it is
                         not one flat colour).
    3. The pointer      — core.wayland.move_cursor() must move the pointer,
                         read back from the compositor itself.
    4. The keyboard    — wtype must deliver text into a window THIS script
                         opened, focused and verified. Nothing is typed into
                         the user's own window: the focus is checked first
                         and the typing is skipped when it is not ours.
    5. The mouse       — ydotool's button must reach a button in our own
                         window, at a position the compositor moved to.
    6. The app         — the installed J4RV15 must start on the native
                         Wayland platform, map its window, paint something
                         there and stop cleanly.

    Nothing here touches the user's documents, their keys, their clipboard or
    their own windows. The only input it ever sends goes to a window it
    created itself.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import platform_support, wayland  # noqa: E402


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
class Report:
    """What was seen, and whether it was what should have been."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, name: str, passed: bool, detail: str, skip: bool = False) -> bool:
        self.items.append({"name": name, "passed": bool(passed),
                           "detail": detail, "skipped": bool(skip)})
        mark = "·" if skip else ("✓" if passed else "✗")
        print(f"  {mark} {name}: {detail}", flush=True)
        return bool(passed)

    @property
    def failed(self) -> list[dict]:
        return [i for i in self.items if not i["passed"] and not i["skipped"]]

    @property
    def skipped(self) -> list[dict]:
        return [i for i in self.items if i["skipped"]]

    def as_json(self) -> dict:
        return {
            "items": self.items,
            "passed": len(self.items) - len(self.failed) - len(self.skipped),
            "failed": len(self.failed),
            "skipped": len(self.skipped),
        }


def head(title: str) -> None:
    print(f"\n▶ {title}", flush=True)


# ---------------------------------------------------------------------------
# Where a window sits, in the space a picture is in
# ---------------------------------------------------------------------------
# WHY THIS EXISTS
#     The compositor speaks LOGICAL coordinates — the space the pointer is
#     driven in. A picture speaks REAL pixels — the space a PNG has. On a
#     scaled display the two differ, and on a second monitor they differ by
#     the monitor's own origin.
#
#     `grim` with no arguments photographs the outputs that are ON, and lays
#     them out as they are. A window that the compositor placed at
#     (2245, 27) on an output whose origin is (1280, 0) is at (965, 27)
#     inside that output's picture — not at (2245, 27). Cropping the
#     desktop picture with the compositor's numbers reads past the edge of
#     the image and returns an empty rectangle, which is one flat colour:
#     the check then says "the window never painted" about a window that
#     painted perfectly well.
def picture_of(window: dict) -> tuple[bytes, int, int, int, int, str]:
    """(PNG, x0, y0, x1, y1, description) for the area a window covers.

    The picture is the output the window is on, cropped in that output's
    own pixels. When no output holds the window — a window that spans two
    of them, or one on a display the compositor has since taken away — the
    whole desktop is used and the rectangle is clamped to it.
    """
    outputs = wayland.monitors()[1:]      # the first entry is the union
    for out in outputs:
        left = int(out.get("left") or 0)
        top = int(out.get("top") or 0)
        width = int(out.get("width") or 0)
        height = int(out.get("height") or 0)
        if not width or not height:
            continue
        if not (left <= int(window["left"]) < left + width
                and top <= int(window["top"]) < top + height):
            continue
        name = str(out.get("name") or "")
        png = wayland.capture_output(name) if name else None
        if not png:
            continue
        try:
            from PIL import Image
            import io
            with Image.open(io.BytesIO(png)) as image:
                px = image.width / float(width)      # real px per logical px
        except Exception:
            px = 1.0
        x0 = (int(window["left"]) - left) * px
        y0 = (int(window["top"]) - top) * px
        x1 = x0 + int(window["width"]) * px
        y1 = y0 + int(window["height"]) * px
        return png, int(x0), int(y0), int(x1), int(y1), f"output {name}"

    png = wayland.capture_desktop()
    whole = wayland.monitors()[0] if wayland.monitors() else {}
    left = int(whole.get("left") or 0)
    top = int(whole.get("top") or 0)
    width = int(whole.get("width") or 1) or 1
    try:
        from PIL import Image
        import io
        with Image.open(io.BytesIO(png)) as image:
            px = image.width / float(width)
    except Exception:
        px = 1.0
    x0 = max(0.0, (int(window["left"]) - left) * px)
    y0 = max(0.0, (int(window["top"]) - top) * px)
    x1 = max(0.0, (int(window["left"]) + int(window["width"]) - left) * px)
    y1 = max(0.0, (int(window["top"]) + int(window["height"]) - top) * px)
    return png, int(x0), int(y0), int(x1), int(y1), "the whole desktop"


# ---------------------------------------------------------------------------
# 1. The session
# ---------------------------------------------------------------------------
def check_session(rep: Report) -> bool:
    head("The session")
    kind = wayland.session()
    rep.add("session", kind in ("wayland", "x11"),
             f"{kind or 'none'} (XDG_SESSION_TYPE={os.environ.get('XDG_SESSION_TYPE')!r})")
    if kind != "wayland":
        rep.add("wayland", False, "this is not a Wayland session — "
                                   "the Wayland checks below cannot run here", skip=True)
        return False

    support = platform_support.detect()
    rep.add("capture", support.can_capture_screen,
             "the screen can be captured" if support.can_capture_screen
             else "the screen CANNOT be captured")
    rep.add("input", support.can_control_input,
             "the keyboard and pointer can be driven" if support.can_control_input
             else "the keyboard and pointer CANNOT be driven")
    rep.add("windows", support.can_focus_windows,
             "windows can be listed and focused" if support.can_focus_windows
             else "windows CANNOT be focused")
    for note in support.notes:
        print(f"    · {note}", flush=True)
    return True


# ---------------------------------------------------------------------------
# 2. The picture
# ---------------------------------------------------------------------------
def check_capture(rep: Report) -> bytes | None:
    head("The picture (grim, through core.wayland)")
    started = time.monotonic()
    data = wayland.capture_desktop()
    took = time.monotonic() - started
    if not data:
        rep.add("capture", False, f"grim returned nothing ({took:.2f}s)")
        return None
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        rep.add("capture", False,
                f"{len(data)} bytes that are not a PNG")
        return None
    size = "?"
    try:
        from PIL import Image
        import io
        with Image.open(io.BytesIO(data)) as image:
            size = f"{image.width}x{image.height}"
            grey = image.convert("L")
            # A real screen is not one flat colour. A black frame means the
            # compositor gave us nothing, which is a failure that looks like
            # success everywhere else.
            extrema = grey.getextrema()
            colours = len(grey.getcolors(maxcolors=1 << 16) or [])
    except Exception as e:  # PIL is optional for the check itself
        rep.add("capture", True, f"{len(data)} bytes of PNG ({took:.2f}s) "
                                 f"— PIL could not read it ({e})")
        return data
    flat = extrema[0] == extrema[1]
    rep.add("capture", not flat,
            f"{len(data)} bytes, {size}, {colours} tones ({took:.2f}s)")
    if flat:
        rep.add("capture-content", False,
                "the picture is one flat colour — the compositor gave nothing")
    else:
        rep.add("capture-content", True,
                f"the picture has real content (tones {extrema[0]}–{extrema[1]})")
    return data


# ---------------------------------------------------------------------------
# 3. The pointer
# ---------------------------------------------------------------------------
def cursor_position() -> tuple[int, int] | None:
    """Where the compositor says the pointer is."""
    exe = shutil.which("hyprctl")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "cursorpos"], capture_output=True,
                             timeout=5, text=True).stdout
    except Exception:
        return None
    x = y = None
    for line in out.splitlines():
        if "," in line:
            try:
                x, y = (int(v.strip()) for v in line.split(",")[:2])
            except ValueError:
                pass
    return (x, y) if x is not None and y is not None else None


def check_pointer(rep: Report) -> bool:
    head("The pointer (hyprctl dispatch, through core.wayland)")
    before = cursor_position()
    # Somewhere harmless: a point near the middle of the desktop. The
    # pointer is only moved — nothing is clicked here.
    moved = wayland.move_cursor(1400, 400)
    time.sleep(0.4)
    after = cursor_position()
    rep.add("move_cursor", moved,
            f"the compositor accepted the move ({before} → {after})"
            if moved else "the compositor refused the move")
    if before and after:
        rep.add("move_cursor-exact", after == (1400, 400),
                f"the pointer is exactly at {after}")
    else:
        rep.add("move_cursor-exact", False,
                "the compositor did not report a pointer position", skip=True)
    return moved


# ---------------------------------------------------------------------------
# 4 + 5. Real input into a window of our own
# ---------------------------------------------------------------------------
# The child process is a small PyQt6 window: a line edit and a button. It
# prints where it is, waits, and prints what it received. The parent drives
# the keyboard and the mouse at it.
CHILD = r'''
import json, os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "wayland")
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QLineEdit,
                             QPushButton, QLabel)
from PyQt6.QtCore import QTimer

app = QApplication(sys.argv)
win = QWidget()
win.setWindowTitle("J4RV15-VALIDATION")
layout = QVBoxLayout(win)
edit = QLineEdit()
button = QPushButton("alvo")
counter = {"clicks": 0}
label = QLabel("aguardando")

def on_click():
    counter["clicks"] += 1
    label.setText("cliques=%d" % counter["clicks"])

button.clicked.connect(on_click)
layout.addWidget(edit)
layout.addWidget(button)
layout.addWidget(label)
win.resize(360, 180)
win.show()
win.raise_()
win.activateWindow()
edit.setFocus()

def geometry():
    # ONLY the offsets inside the window are taken from Qt.
    #
    # WHY NOT win.x() / mapToGlobal()
    #     On Wayland the client does not choose where its window goes: the
    #     compositor does, and it tells the client afterwards. Qt keeps
    #     reporting the position the window would have on a screen it made
    #     up — measured here, Qt said (1280, 0) while the compositor had
    #     put the very same window at (2245, 27). A click aimed with those
    #     numbers lands somewhere else entirely, silently. So the offset
    #     inside the window comes from Qt, and the position OF the window
    #     comes from the compositor, which is the only authority on it.
    return {
        "title": win.windowTitle(),
        "class": type(win).__name__,
        "win_w": win.width(), "win_h": win.height(),
        "button_dx": button.x() + button.width() // 2,
        "button_dy": button.y() + button.height() // 2,
        "edit_dx": edit.x() + edit.width() // 2,
        "edit_dy": edit.y() + edit.height() // 2,
    }

def report():
    print(json.dumps({
        "geometry": geometry(),
        "typed": edit.text(),
        "clicks": counter["clicks"],
        "has_focus": app.applicationState() == 5 or win.hasFocus(),
    }), flush=True)

QTimer.singleShot(1200, report)          # geometry, before anything is sent
QTimer.singleShot(2600, report)          # after the typing
QTimer.singleShot(4600, report)          # after the click
QTimer.singleShot(5200, app.quit)
app.exec()
'''


def _our_window() -> dict | None:
    """Where the compositor says OUR window is. It is the only authority."""
    for win in wayland.windows():
        if "J4RV15-VALIDATION" in (win.get("title") or ""):
            return win
    return None


def check_input(rep: Report) -> None:
    head("The keyboard and the mouse (wtype + ydotool, into our own window)")
    script = Path("/tmp/j4rv15_validation_child.py")
    script.write_text(CHILD, encoding="utf-8")

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "wayland"
    env.pop("PYTHONPATH", None)
    proc = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env)
    samples: list[dict] = []
    placed = (0, 0)
    try:
        deadline = time.time() + 25
        while time.time() < deadline and len(samples) < 3:
            line = proc.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line.startswith("{"):
                continue
            samples.append(json.loads(line))
            if len(samples) == 1:
                # The geometry is known now. Before typing anything, make
                # sure the keyboard really is going into OUR window.
                focus = wayland.active_window()
                title = focus.get("title", "")
                ours = "J4RV15-VALIDATION" in title
                rep.add("focus", ours,
                        f"the front window is {title!r}"
                        + ("" if ours else " — NOT ours, so nothing was typed"))
                if not ours:
                    rep.add("typing", False, "skipped: the focus was not ours",
                            skip=True)
                    samples.append({"typed": None, "clicks": None})
                    break
                wayland.type_text("J4RV15-OK")
                time.sleep(0.8)
            elif len(samples) == 2:
                # Now the mouse. The position of the window comes from the
                # compositor; the offset of the button inside it comes from
                # the window itself.
                win = _our_window()
                geo = samples[0]["geometry"]
                if not win:
                    rep.add("clicking", False, "the compositor does not know "
                                              "about the test window")
                    samples.append({"typed": samples[-1].get("typed"),
                                    "clicks": None})
                    break
                x = int(win["left"]) + int(geo["button_dx"])
                y = int(win["top"]) + int(geo["button_dy"])
                placed = (int(win["left"]), int(win["top"]))
                wayland.move_cursor(x, y)
                time.sleep(0.4)
                at = cursor_position()
                rep.add("clicking-target", at == (x, y),
                        f"the pointer is at {at}, the button is at ({x}, {y})")
                wayland.click()
                time.sleep(0.8)
    finally:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    if len(samples) < 2:
        err = ""
        try:
            err = (proc.stderr.read() or "")[-600:]
        except Exception:
            pass
        rep.add("input-window", False,
                f"the test window did not report ({err.strip()})")
        return

    geo = samples[0]["geometry"]
    rep.add("input-window", True,
            f"mapped, {geo['win_w']}x{geo['win_h']}, "
            f"the compositor put it at {placed[0]},{placed[1]}")

    typed = samples[-1].get("typed")
    rep.add("typing", typed == "J4RV15-OK",
            f"wtype delivered {typed!r} into the field"
            if typed else "nothing arrived in the field")

    clicks = samples[-1].get("clicks")
    rep.add("clicking", isinstance(clicks, int) and clicks >= 1,
            f"the button was pressed {clicks} time(s)")


# ---------------------------------------------------------------------------
# Which window is the app's?
# ---------------------------------------------------------------------------
# WHY NOT THE TITLE
#     The first version of this check asked the compositor for a window whose
#     TITLE contains "J4RV15" or "JARVIS". That is a match on a word, and the
#     word turns up in places that have nothing to do with the app: a browser
#     tab showing this repository's own page carries the repository's
#     description in its title, and it matched.
#
#     Measured: the check answered "the app is running" and named a window of
#     class=chromium — while the app was not running at all. A check that
#     passes on the wrong window is worse than no check: it says the app
#     works when nobody proved it.
#
#     So the window is found the two ways that cannot lie:
#       * by PID — the launcher execs the interpreter, so the process this
#         script started IS the app, and the compositor reports the pid of
#         every window it knows;
#       * by CLASS — the compositor shows the app under the name of its own
#         executable, and the installer hard-links the interpreter under the
#         app's name. Measured here: class=j4rv15.
APP_CLASS = "j4rv15"


def _app_window(pid: int | None = None, pids: list[int] | None = None) -> dict | None:
    """The compositor's window for the J4RV15 app, or None if there is none."""
    windows = wayland.windows()
    wanted = set()
    if pid:
        wanted.add(int(pid))
    for other in (pids or []):
        try:
            wanted.add(int(other))
        except (TypeError, ValueError):
            continue
    for win in windows:
        if int(win.get("pid") or 0) in wanted:
            return win
    for win in windows:
        if (win.get("class") or "").strip().lower() == APP_CLASS:
            return win
    return None


def _window_classes() -> str:
    """What the compositor actually has, for a report that says "not found"."""
    classes = sorted({(w.get("class") or "?") for w in wayland.windows()})
    return ", ".join(classes)


# ---------------------------------------------------------------------------
# 6. The app itself
# ---------------------------------------------------------------------------
def check_app(rep: Report, prefix: Path) -> None:
    head("The installed app on the native Wayland platform")
    launcher = prefix / "j4rv15.sh"
    if not launcher.is_file():
        rep.add("app", False, f"there is no launcher at {launcher}")
        return

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "wayland"
    env.pop("PYTHONPATH", None)
    log = Path("/tmp/j4rv15_validation_app.log")
    with log.open("w", encoding="utf-8") as handle:
        proc = subprocess.Popen([str(launcher)], stdout=handle,
                                stderr=subprocess.STDOUT, env=env,
                                start_new_session=True)

    found = None
    deadline = time.time() + 60
    while time.time() < deadline:
        time.sleep(2)
        found = _app_window(proc.pid)
        if found:
            break
        if proc.poll() is not None:
            break

    # THE APP WAS ALREADY UP
    #   The launcher takes a lock, so a second start says "already running"
    #   and stops. That is the single-instance guard working, not a broken
    #   install — and what has to be checked then is the app that is already
    #   running, not the one that refused to start.
    already = False
    if proc.poll() is not None:
        tail = ""
        try:
            tail = log.read_text(encoding="utf-8", errors="replace")[-1200:]
        except Exception:
            pass
        if "already running" in tail.lower():
            already = True
            rep.add("app-starts", True,
                    "the app was already running and the launcher refused a "
                    "second start — the single-instance lock works")
            pids: list[int] = []
            try:
                from core import app_process
                pids = app_process.running_instances(prefix)
            except Exception:
                pass
            found = _app_window(pids=pids)
        else:
            rep.add("app-starts", False,
                    f"the app exited with {proc.returncode}\n{tail}")
            return
    else:
        rep.add("app-starts", True, "the app is running")
    if not found:
        rep.add("app-window", False,
                "the app runs but no window of it appeared in the "
                "compositor's list "
                f"(the compositor has: {_window_classes()})")
    else:
        rep.add("app-window", True,
                f"the window {found['title']!r} is mapped at "
                f"{found['left']},{found['top']} ({found['width']}x{found['height']})")

        # Is anything actually painted there? A mapped window with a black
        # rectangle is a window that failed to draw.
        try:
            shot, x0, y0, x1, y1, where = picture_of(found)
        except Exception as e:
            rep.add("app-painted", False, f"the screen could not be captured "
                                          f"while the app was up ({e})")
        else:
            if not shot:
                rep.add("app-painted", False, "the screen could not be captured "
                                              "while the app was up")
            else:
                try:
                    from PIL import Image
                    import io
                    with Image.open(io.BytesIO(shot)) as image:
                        frame = image.convert("RGB")
                        # Clamp to the picture: a window that hangs over an
                        # edge is cropped to what is really there.
                        box = (max(0, x0), max(0, y0),
                               min(frame.width, x1), min(frame.height, y1))
                        region = frame.crop(box)
                        tones = len(region.getcolors(maxcolors=1 << 20) or [])
                except Exception as e:
                    rep.add("app-painted", False,
                            f"the picture could not be read ({e})")
                else:
                    rep.add("app-painted", tones > 3,
                            f"the window area holds {tones} colours ({where})")

    # Stop it the way a user would, and check it really stopped — but only
    # when this check is the one that started it.
    if already:
        rep.add("app-stops", True,
                "the app that was already running was left alone",
                skip=True)
        return
    proc.terminate()
    try:
        proc.wait(timeout=15)
        rep.add("app-stops", True, "the app stopped when asked")
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)
        rep.add("app-stops", False, "the app had to be killed")


# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--no-app", action="store_true",
                        help="do not start the installed app")
    parser.add_argument("--no-input", action="store_true",
                        help="do not open the test window")
    parser.add_argument("--prefix", type=Path,
                        default=Path.home() / ".local" / "share" / "J4RV15",
                        help="where J4RV15 is installed")
    parser.add_argument("--json", action="store_true",
                        help="print the result as JSON at the end")
    args = parser.parse_args()

    print("J4RV15 — real check of this session")
    print(f"  source: {ROOT}")

    rep = Report()
    is_wayland = check_session(rep)

    if is_wayland:
        check_capture(rep)
        check_pointer(rep)
        if not args.no_input:
            check_input(rep)
    else:
        for name in ("capture", "pointer", "input"):
            rep.add(name, False, "not a Wayland session", skip=True)

    if not args.no_app:
        check_app(rep, args.prefix.expanduser())

    summary = rep.as_json()
    print(f"\n{summary['passed']} ok, {summary['failed']} failed, "
          f"{summary['skipped']} skipped")
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    if rep.failed:
        print("\nFAILED:")
        for item in rep.failed:
            print(f"  ✗ {item['name']}: {item['detail']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

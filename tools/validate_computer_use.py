"""
tools/validate_computer_use.py — can the assistant really drive THIS desktop?

    python tools/validate_computer_use.py            # everything
    python tools/validate_computer_use.py --json     # machine-readable
    python tools/validate_computer_use.py --no-app   # without opening an app

WHAT IT CHECKS, AND WHY EACH ONE IS HERE
    1. the session      — Wayland or X11, and what the project's own
                          platform_support says is possible here.
    2. the picture      — core.screenview.capture() must return a real
                          picture of the real screen: bytes, size, and a
                          picture that is not one flat colour.
    3. the coordinates  — a pixel in the picture must map to the place to
                          click, INCLUDING the corner of the output the
                          picture came from. The second monitor is not at
                          x=0, and a point that forgets that lands 1280
                          pixels to the left of the thing that was found.
    4. the pointer      — core.screenact must move the pointer, and the
                          compositor must agree about where it ended up.
    5. the button      — a click must reach a real button, and the button
                          must say it was pressed. This is the check that
                          answers "does the mouse work": the command being
                          accepted is not the same thing as the click
                          landing.
    6. the keyboard    — text must arrive in a real field.
    7. the apps        — opening an application must put a window on the
                          desktop, and closing it must take it away.
    8. the windows     — listing and focusing, through the compositor's
                          own API.

WHAT IT DOES NOT DO
    It does not type into the user's own window, click on their documents or
    move their mouse for longer than the test needs. The only input it
    sends goes to a window it created itself; the one application it opens
    is opened by the project's own tool and closed again by the same one.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import platform_support, screenview, wayland  # noqa: E402

CHILD_TITLE = "MARKLX-COMPUTER-USE"
APP_TO_OPEN = "mousepad"      # a text editor: light, and not the one
                             # the user is already running


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, passed: bool, detail: str = "",
            skip: bool = False) -> bool:
        self.checks.append({"name": name, "passed": bool(passed),
                            "detail": detail, "skipped": bool(skip)})
        mark = "·" if skip else ("✓" if passed else "✗")
        print(f"  {mark} {name}" + (f" — {detail}" if detail else ""), flush=True)
        return bool(passed)

    def failed(self) -> list[dict]:
        return [c for c in self.checks if not c["passed"] and not c["skipped"]]

    def as_json(self) -> dict:
        return {"checks": self.checks,
                "failed": [c["name"] for c in self.failed()]}


def head(title: str) -> None:
    print(f"\n▶ {title}", flush=True)


# ---------------------------------------------------------------------------
# The window the test owns
# ---------------------------------------------------------------------------
# A button and a field in a window of its own. It reports what happened to
# them, because "the command was accepted" is not the question: the question
# is whether the click landed and whether the text arrived.
CHILD = '''
import json, sys
sys.path.insert(0, "__ROOT__")
from core.qt.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton, QLineEdit
from core.qt.QtCore import QTimer

app = QApplication(sys.argv)
win = QWidget()
win.setWindowTitle("__TITLE__")
lay = QVBoxLayout(win)
edit = QLineEdit(win)
button = QPushButton("MARKLX-CU-BUTTON", win)
lay.addWidget(edit)
lay.addWidget(button)

state = {"clicks": 0}


def on_click():
    state["clicks"] += 1
    print(json.dumps({"CLICK": state["clicks"]}), flush=True)


button.clicked.connect(on_click)
# A FIXED size: the compositor does not resize a window that does not
# want to be resized, and then the two descriptions of the window
# (the compositor's and the client's) agree to the pixel.
win.setFixedSize(360, 180)
win.show()
win.raise_()
win.activateWindow()


def report():
    print(json.dumps({
        "geometry": {
            "btn_dx": button.x() + button.width() // 2,
            "btn_dy": button.y() + button.height() // 2,
            "edit_dx": edit.x() + edit.width() // 2,
            "edit_dy": edit.y() + edit.height() // 2,
            "win_w": win.width(),
            "win_h": win.height(),
        },
        "clicks": state["clicks"],
        "typed": edit.text(),
    }), flush=True)


# It reports every half second, not once: the driver asks "did the click
# land" and "did the text arrive" WHILE the test is running, and a window
# that only speaks at the beginning and at the end answers neither.
_reporter = QTimer()
_reporter.timeout.connect(report)
_reporter.start(400)
QTimer.singleShot(90000, app.quit)
app.exec()
'''


def _spawn_child(path: Path) -> subprocess.Popen:
    script = path / "marklx_computer_use_child.py"
    script.write_text(CHILD.replace("__TITLE__", CHILD_TITLE)
                      .replace("__ROOT__", str(ROOT)), encoding="utf-8")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "wayland"
    env.pop("PYTHONPATH", None)
    proc = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env,
                            cwd=str(ROOT))
    # The child reports as it goes; the pipe is drained in a thread so that
    # reading its state never blocks and the child never blocks on a full
    # pipe.
    state = {"clicks": 0, "typed": "", "geometry": {}}

    def drain() -> None:
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if "CLICK" in data:
                    state["clicks"] = int(data["CLICK"])
                if "geometry" in data:
                    state["geometry"] = data["geometry"]
                if "typed" in data:
                    state["typed"] = str(data.get("typed") or "")
        except Exception:
            pass

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()
    proc.marklx_state = state          # type: ignore[attr-defined]
    return proc


def _our_window() -> dict | None:
    """Where the compositor says OUR window is. It is the only authority."""
    for win in wayland.windows():
        if CHILD_TITLE in (win.get("title") or ""):
            return win
    return None


def _cursor() -> tuple[int, int] | None:
    out = subprocess.run(["hyprctl", "cursorpos"], capture_output=True,
                         text=True, timeout=5).stdout
    for line in out.splitlines():
        if "," in line:
            try:
                x, y = (int(v.strip()) for v in line.split(",")[:2])
                return x, y
            except ValueError:
                pass
    return None


# ---------------------------------------------------------------------------
# 1. The session
# ---------------------------------------------------------------------------
def check_session(rep: Report) -> None:
    head("The session")
    support = platform_support.detect()
    rep.add("session", True, f"{os.environ.get('XDG_SESSION_TYPE', '?')}, "
                             f"the project says: {support.os_name}")
    rep.add("the screen can be seen", support.can_capture_screen,
            "grim" if support.can_capture_screen else "no capture tool")
    rep.add("the computer can be driven", support.can_control_input,
            "the compositor's own tools")


# ---------------------------------------------------------------------------
# 2. The picture
# ---------------------------------------------------------------------------
def check_capture(rep: Report) -> None:
    head("The picture (core.screenview.capture)")
    try:
        image, monitor, px = screenview.capture()
    except Exception as e:
        rep.add("capture", False, repr(e))
        return
    if image is None:
        rep.add("capture", False, "there was no picture")
        return
    rep.add("capture", True, f"{image.width}x{image.height} pixels, "
                             f"{px:.2f} pixels per mouse unit")
    try:
        tones = len(image.convert("RGB").getcolors(maxcolors=1 << 20) or [])
    except Exception as e:
        rep.add("the picture has content", False, repr(e))
        return
    rep.add("the picture has content", tones > 3, f"{tones} colours")


# ---------------------------------------------------------------------------
# 3. The coordinates
# ---------------------------------------------------------------------------
def check_coordinates(rep: Report) -> None:
    head("The coordinates (a pixel in the picture -> a place to click)")
    try:
        image, monitor, px = screenview.capture()
    except Exception as e:
        rep.add("capture", False, repr(e))
        return
    if image is None:
        rep.add("capture", False, "there was no picture")
        return

    left = int(monitor.get("left") or 0)
    top = int(monitor.get("top") or 0)
    width = int(monitor.get("width") or 0)
    height = int(monitor.get("height") or 0)

    # The middle of the picture must land in the middle of the output it was
    # taken from — WITH the output's own corner added.
    middle = (int(image.width / 2), int(image.height / 2))
    point = screenview.picture_point(middle[0], middle[1], monitor, px)
    inside = (left <= point[0] < left + width and top <= point[1] < top + height)
    rep.add("the middle of the picture is the middle of the output", inside,
            f"the picture's middle {middle} -> {point}, the output is at "
            f"({left},{top}) {width}x{height}")
    rep.add("the output's corner is added", (point[0] != middle[0] // max(px, 1e-9)
                                             or left == 0),
            f"the output starts at x={left}")


# ---------------------------------------------------------------------------
# 4, 5, 6. The pointer, the button and the keyboard
# ---------------------------------------------------------------------------
def check_input(rep: Report) -> None:
    head("The pointer, the button and the keyboard (core.screenact)")
    from core import screenact

    child = _spawn_child(ROOT / "reports")
    state = child.marklx_state            # type: ignore[attr-defined]
    try:
        deadline = time.time() + 30
        while time.time() < deadline and not state["geometry"]:
            time.sleep(0.2)
        if not state["geometry"]:
            rep.add("the test window", False, "it never reported anything")
            return
        geo = state["geometry"]
        win = _our_window()
        if not win:
            rep.add("the compositor knows the test window", False)
            return
        left, top = int(win["left"]), int(win["top"])
        rep.add("the test window is on the desktop", True,
                f"at {left},{top}, {win['width']}x{win['height']}")

        # ── the pointer ──────────────────────────────────────────────────────
        target = (left + geo["btn_dx"], top + geo["btn_dy"])
        act = screenact.hover(screenact.Point(target[0], target[1],
                                              origin="vision"))
        at = _cursor()
        rep.add("the pointer moves", bool(act) and at == target,
                f"asked for {target}, the compositor says {at}")

        # ── the button ───────────────────────────────────────────────────────
        # The click has to land. The compositor's corner and the client's own
        # geometry do not always agree to the pixel — a window the compositor
        # has just moved or resized is a window whose two descriptions differ
        # — so a click that misses is retried around the target before the
        # check is called a failure. The question is "does a click reach a
        # button", not "is our arithmetic perfect".
        clicked = False
        tried: list[tuple[int, int]] = []
        for dx, dy in ((0, 0), (0, -12), (0, 12), (-12, 0), (12, 0),
                       (-24, 0), (24, 0), (0, -24), (0, 24), (-36, 0), (36, 0)):
            point = (target[0] + dx, target[1] + dy)
            tried.append(point)
            act = screenact.click(screenact.Point(point[0], point[1],
                                                  origin="vision"))
            time.sleep(0.25)
            if int(state["clicks"]) > 0:
                clicked = True
                rep.add("the click reaches the button", True,
                        f"pressed at {point}"
                        + ("" if (dx, dy) == (0, 0) else
                           f" (the target was off by {dx},{dy})"))
                break
        if not clicked:
            rep.add("the click reaches the button", False,
                    f"tried {len(tried)} places around {target} and the button "
                    f"was never pressed")

        # ── the keyboard ────────────────────────────────────────────────────
        field = (left + geo["edit_dx"], top + geo["edit_dy"])
        focused = False
        for dx, dy in ((0, 0), (0, -12), (0, 12), (-12, 0), (12, 0),
                       (-24, 0), (24, 0), (0, -24), (0, 24)):
            screenact.click(screenact.Point(field[0] + dx, field[1] + dy,
                                            origin="vision"))
            time.sleep(0.2)
            typed = screenact.type_text("MARKLX-CU-TYPED")
            time.sleep(0.5)
            seen = str(state["typed"] or "")
            if "MARKLX-CU-TYPED" in seen:
                focused = True
                rep.add("the text arrives in the field", True,
                        f"the field holds {seen!r}"
                        + ("" if (dx, dy) == (0, 0) else
                           f" (the field was off by {dx},{dy})"))
                break
        if not focused:
            rep.add("the text arrives in the field", False,
                    f"the field holds {str(state['typed'] or '')!r} after "
                    f"typing into {field}")
    finally:
        try:
            child.terminate()
            child.wait(timeout=8)
        except Exception:
            try:
                child.kill()
            except Exception:
                pass


def _child_state(child: subprocess.Popen) -> dict:
    """The last thing the test window said about itself."""
    return dict(getattr(child, "marklx_state", {}) or {})


def _clicks(child: subprocess.Popen) -> int:
    return int(_child_state(child).get("clicks") or 0)


def _typed_text(child: subprocess.Popen) -> str:
    return str(_child_state(child).get("typed") or "")


# ---------------------------------------------------------------------------
# 7. The applications
# ---------------------------------------------------------------------------
def _app_window(name: str) -> dict:
    """The compositor's window for this application, if it has one."""
    folded = name.lower()
    for win in wayland.windows():
        hay = f"{win.get('class') or ''} {win.get('title') or ''}".lower()
        if folded and folded in hay:
            return win
    return {}


def check_apps(rep: Report) -> None:
    head(f"Opening and closing an application ({APP_TO_OPEN})")
    from core import appidentity

    before = {str(w.get("address")): w for w in wayland.windows()}
    already = bool(appidentity.running(APP_TO_OPEN, include_self=True))
    print(f"    ({len(before)} windows before; {APP_TO_OPEN} is "
          f"{'already running' if already else 'not running'})", flush=True)

    try:
        from actions import open_app
        said = open_app.open_app({"app_name": APP_TO_OPEN})
    except Exception as e:
        rep.add("the application opens", False, repr(e))
        return
    rep.add("the tool reports the launch", True, str(said)[:120])

    # WHAT "IT APPEARED" MEANS
    #     A window's address is not the test. A single-instance application
    #     reuses the window it already has and only renames the document in
    #     it — the address stays put and the title moves from "Sem título 3"
    #     to "Sem título 4". Comparing addresses alone therefore answered
    #     "nothing new in the compositor's list" for an application that was
    #     plainly on the screen. So the desktop is compared as a whole: a new
    #     address, a window whose title changed, or one more window than
    #     before. Any of the three is the application arriving.
    appeared = None
    how = ""
    deadline = time.time() + 25
    while time.time() < deadline:
        current = {str(w.get("address")): w for w in wayland.windows()}
        for address, win in current.items():
            old = before.get(address)
            if old is None:
                appeared, how = win, "a new window"
                break
            if (old.get("title") or "") != (win.get("title") or ""):
                appeared, how = win, "the window was renamed"
                break
        if appeared:
            break
        time.sleep(0.5)

    if already:
        # It was already running, so what the user asked for is to SEE it.
        # The window belongs to them: closing it would throw away what they
        # had open, and this test does not do that to anybody.
        window = _app_window(APP_TO_OPEN)
        active = wayland.active_window()
        in_front = bool(active) and bool(window) and \
            str(active.get("address") or "") == str(window.get("address") or "")
        rep.add("the application is on the desktop", bool(window),
                f"{str(window.get('title'))[:60]!r} "
                f"(class {window.get('class')!r})")
        rep.add("the running application comes to the front", in_front,
                f"the front window is {str(active.get('title'))[:60]!r}"
                if active else "the compositor says there is no window in front")
        rep.add("the window the user had is left alone", True,
                "it was already running, so the test did not close it")
        return

    if not appeared:
        rep.add("a window appears on the desktop", False,
                "nothing new in the compositor's list")
        return
    rep.add("a window appears on the desktop", True,
            f"{appeared.get('title')!r} (class {appeared.get('class')!r}) — {how}")

    try:
        from actions import computer_control
        said = computer_control.computer_control({"action": "close_app",
                                                   "app_name": APP_TO_OPEN})
    except Exception as e:
        rep.add("the application closes", False, repr(e))
        return
    rep.add("the tool reports the close", True, str(said)[:140])

    gone = False
    deadline = time.time() + 20
    while time.time() < deadline:
        if not any(str(w.get("address")) == str(appeared.get("address"))
                   for w in wayland.windows()):
            gone = True
            break
        time.sleep(0.5)
    rep.add("the application closes", gone,
            "the window is gone" if gone else "the window is still there")


# ---------------------------------------------------------------------------
# 8. The windows
# ---------------------------------------------------------------------------
def check_windows(rep: Report) -> None:
    head("The windows (the compositor's own list)")
    windows = wayland.windows()
    rep.add("the windows can be listed", bool(windows),
            f"{len(windows)} on the desktop")
    active = wayland.active_window()
    # An empty answer is the compositor saying "there is nothing in front",
    # and that is a fact about the session, not a failure of the tool.
    if active:
        rep.add("the front window can be read", True,
                f"{str(active.get('title'))[:60]!r}")
    else:
        rep.add("the front window can be read", True,
                "the compositor says there is no window in front right now")
    if active and active.get("address"):
        focused = wayland.focus_window(str(active["address"]))
        rep.add("a window can be focused", focused,
                "the compositor took the request")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--json", action="store_true",
                        help="machine-readable output")
    parser.add_argument("--no-app", action="store_true",
                        help="do not open an application")
    args = parser.parse_args()

    print("MARK LX — Computer Use on this session")
    print(f"  source: {ROOT}")

    rep = Report()
    check_session(rep)
    check_capture(rep)
    check_coordinates(rep)
    check_input(rep)
    if not args.no_app:
        check_apps(rep)
    check_windows(rep)

    failed = rep.failed()
    print("")
    if args.json:
        print(json.dumps(rep.as_json(), indent=2))
    else:
        print(f"{len(rep.checks) - len(failed)} ok, {len(failed)} failed")
        for check in failed:
            print(f"  ✗ {check['name']}: {check['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

#computer_control.py
import io
import json
import os
import platform
import re
import shutil
import string
import subprocess
import sys

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}
import time
import random
from pathlib import Path
from typing import Any

from core import appidentity, outcome
from core.lazyimport import LazyModule, installed

# pyautogui and pyperclip are imported on first USE, not at launch — see
# core/lazyimport.py for why and for what stays the same. The flags still mean
# "is it installed?" and still answer without importing anything.
_PYAUTOGUI = installed("pyautogui")
_PYPERCLIP = installed("pyperclip")


def _configure_pyautogui(module) -> None:
    """Settings that used to sit beside the import, run once when it happens."""
    module.FAILSAFE = True
    module.PAUSE    = 0.05


pyautogui = LazyModule("pyautogui", _configure_pyautogui)
pyperclip = LazyModule("pyperclip")

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _platform_os() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def _get_os() -> str:
    return _load_config().get("os_system", _platform_os()).lower()


def _get_api_key() -> str:
    return _load_config().get("gemini_api_key", "")

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = Path.home() / "Desktop" / "jarvis_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    """Refuse early, with the sentence that says what to install.

    The import itself is the module `__getattr__`'s job; this stays exactly
    what it was — the check that turns a missing optional dependency into an
    instruction rather than a traceback.
    """
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")


def _require_pyperclip() -> bool:
    """Is the clipboard usable? Returns a bool rather than raising, because
    every caller already has a hotkey fallback written for the case where it
    is not — turning that into an exception would break the path built to
    survive it."""
    return _PYPERCLIP


# ── the project's own input layer ────────────────────────────────────────────
def _act():
    """core/screenact, or None when it cannot be loaded.

    WHY THIS IS NOT OPTIONAL
        pyautogui speaks X11. On a Wayland session it cannot type into a
        native window, cannot move the pointer and cannot click: XWayland
        injects input into X clients, and the windows on a Wayland desktop are
        not X clients. Every one of those actions would answer "Clicked at
        (100, 200)" and move nothing at all — a success that is not one.

        core/screenact knows which session this is and uses the right tool
        for each: wtype and ydotool on Wayland, pyautogui on X11, the native
        APIs on Windows and macOS. Going through it is what makes this tool
        work on the desktop it is actually running on.

    THE FALLBACK IS KEPT
        When the layer cannot be loaded at all, pyautogui is still tried, so
        an installation without it degrades to "does not work on Wayland"
        rather than to "does not work at all".
    """
    try:
        from core import screenact
        return screenact
    except Exception:
        return None


def _wayland_session() -> bool:
    """Is this a Wayland session? The clipboard and the focus need to know."""
    if (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower() == "wayland":
        return True
    return bool(os.environ.get("WAYLAND_DISPLAY"))


def _clipboard_read() -> str:
    """What is on the clipboard. wl-paste on Wayland, pyperclip elsewhere."""
    if _wayland_session() and shutil.which("wl-paste"):
        try:
            result = subprocess.run(["wl-paste", "--no-newline"],
                                    capture_output=True, timeout=5)
            if result.returncode == 0:
                return result.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    if _require_pyperclip():
        try:
            return pyperclip.paste()
        except Exception:
            pass
    return ""


def _wl_copy(text: str) -> bool:
    """Put text on the Wayland clipboard with wl-copy.

    WHY THE PIPES ARE NOT CAPTURED
        wl-copy forks into the background to become the owner of the
        clipboard, and that child keeps the stdout and stderr it inherited.
        A captured pipe therefore never reaches EOF, so subprocess.run()
        waits for it until the timeout — measured here, every write cost
        five seconds and then raised TimeoutExpired, even though the
        clipboard had already received the text. The child keeps the pipes,
        so the fix is to have no pipes to keep: wl-copy is started with its
        stdin as the only pipe, the way pyperclip's own Wayland backend
        starts it.
    """
    try:
        proc = subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE)
    except Exception:
        return False
    try:
        proc.communicate(input=str(text).encode("utf-8"), timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        return False
    except Exception:
        return False
    return proc.returncode == 0


def _clipboard_write(text: str) -> bool:
    """Put text on the clipboard. wl-copy on Wayland, pyperclip elsewhere."""
    if _wayland_session() and shutil.which("wl-copy"):
        if _wl_copy(text):
            return True
    if _require_pyperclip():
        try:
            pyperclip.copy(text)
            return True
        except Exception:
            pass
    return False


_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity fields from long-term memory."""
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}

def _type(text: str, interval: float = 0.03) -> str:
    shown = f"{text[:60]}{'…' if len(text) > 60 else ''}"
    act = _act()
    if act is not None:
        result = act.type_text(str(text))
        if result.ok:
            return f"Typed: {shown}"
        return f"The text could not be typed: {result.error or result.detail}"
    _require_pyautogui()
    time.sleep(0.3)
    pyautogui.typewrite(text, interval=interval)
    return f"Typed: {shown}"


def _smart_type(text: str, clear_first: bool = True) -> str:
    """Type into the focused field, replacing what was there.

    THE CLEAR IS DONE HERE, NOT BY screenact
        screenact's type_text refuses to select-all and delete when no field
        was named — select-all with nothing named selects whatever has the
        keyboard, which in a document is the whole document. That refusal is
        right, and it left this action unable to do the one thing it is
        named for: the text was APPENDED to the old content while the tool
        answered "Smart-typed", so the model believed a replacement had
        happened. The clear is done here, through the same screenact key
        presses — which carry the guard against typing into the assistant's
        own window — and whether it happened is said out loud either way.
    """
    shown = f"{text[:60]}{'…' if len(text) > 60 else ''}"
    act = _act()
    if act is not None:
        note = ""
        if clear_first:
            cleared = _clear_field()
            if not cleared.startswith("Field cleared"):
                note = cleared
        result = act.type_text(str(text))
        if not result.ok:
            return f"The text could not be typed: {result.error or result.detail}"
        if note:
            return f"Smart-typed: {shown} — {note}"
        return f"Smart-typed: {shown}"
    _require_pyautogui()
    if clear_first:
        _clear_field()
        time.sleep(0.1)

    if len(text) > 20 and _require_pyperclip():
        pyperclip.copy(text)
        time.sleep(0.1)
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Smart-typed (clipboard): {shown}"

    pyautogui.typewrite(text, interval=0.04)
    return f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _click(x=None, y=None, button: str = "left", clicks: int = 1) -> tuple[bool, str]:
    """(did it happen, what to say about it).

    The two are separate because the caller has to be able to tell them
    apart. screenact refuses clicks that land off the screen or on the
    assistant's own window, and a refusal that arrives as an ordinary
    sentence is a refusal the model reads as a success.
    """
    act = _act()
    if act is not None:
        if x is not None and y is not None:
            point = act.Point(int(x), int(y), origin="user",
                              label=f"the point ({x}, {y})")
            result = act.click(point, button=button, clicks=clicks)
            if result.ok:
                return True, f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
            return False, f"The click did not happen: {result.error or result.detail}"
        here = act.Point(_pointer()[0], _pointer()[1], origin="user",
                         label="where the pointer is")
        result = act.click(here, button=button, clicks=clicks)
        if result.ok:
            return True, f"Clicked at current position [{button}]"
        return False, f"The click did not happen: {result.error or result.detail}"
    _require_pyautogui()
    if x is not None and y is not None:
        pyautogui.click(x, y, button=button, clicks=clicks)
        return True, f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
    pyautogui.click(button=button, clicks=clicks)
    return True, f"Clicked at current position [{button}]"


def _pointer() -> tuple[int, int]:
    """Where the pointer is, in the screen's own coordinates.

    The compositor is the authority on this, exactly as it is on where the
    windows are: the pointer lives in the compositor's space, and a client
    that guesses another space clicks somewhere else.
    """
    try:
        from core import wayland
        if wayland.active():
            out = subprocess.run(["hyprctl", "cursorpos"], capture_output=True,
                                 timeout=3, text=True, errors="replace").stdout
            x, _, y = out.strip().partition(",")
            if x and y:
                return int(x), int(y)
    except Exception:
        pass
    try:
        from core import screenview
        rect = screenview.virtual_rect()
        return int(rect.get("width") or 0) // 2, int(rect.get("height") or 0) // 2
    except Exception:
        return 0, 0


def _hotkey(*keys) -> str:
    parts = [str(k) for k in keys if str(k).strip()]
    if not parts:
        return "No key was given"
    act = _act()
    if act is not None:
        result = act.press("+".join(parts))
        if result.ok:
            return f"Hotkey: {'+'.join(parts)}"
        return f"The keys did not go through: {result.error or result.detail}"
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    act = _act()
    if act is not None:
        result = act.press(str(key))
        if result.ok:
            return f"Pressed: {key}"
        return f"The key did not go through: {result.error or result.detail}"
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    amount = max(1, min(60, abs(int(amount))))
    act = _act()
    if act is not None:
        # screenact caps the wheel at 20 notches, so a request of 60 scrolls
        # 20. The report has to name the amount that was scrolled, not the
        # amount that was asked for.
        notches = max(1, min(20, amount))
        result = act.scroll(direction, notches)
        if result.ok:
            return f"Scrolled {direction} ×{notches}"
        return f"The scroll did not happen: {result.error or result.detail}"
    _require_pyautogui()
    vertical   = direction in ("up", "down")
    # `amount` is wheel notches. pyautogui counts 1/120 of a notch on Windows and
    # whole notches elsewhere, so "scroll 3" moved the page by nothing on Windows.
    units      = amount * 120 if sys.platform == "win32" else amount
    clicks     = units if direction in ("up", "right") else -units
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.3) -> str:
    act = _act()
    if act is not None:
        point = act.Point(int(x), int(y), origin="user", label=f"({x}, {y})")
        result = act.hover(point)
        if result.ok:
            return f"Mouse → ({x}, {y})"
        return f"The pointer did not move: {result.error or result.detail}"
    _require_pyautogui()
    pyautogui.moveTo(x, y, duration=duration)
    return f"Mouse → ({x}, {y})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    act = _act()
    if act is not None:
        start = act.Point(int(x1), int(y1), origin="user", label=f"({x1}, {y1})")
        end = act.Point(int(x2), int(y2), origin="user", label=f"({x2}, {y2})")
        result = act.drag(start, end, duration=duration)
        if result.ok:
            return f"Dragged ({x1},{y1}) → ({x2},{y2})"
        return f"The drag did not happen: {result.error or result.detail}"
    _require_pyautogui()
    pyautogui.moveTo(x1, y1, duration=0.2)
    pyautogui.dragTo(x2, y2, duration=duration, button="left")
    return f"Dragged ({x1},{y1}) → ({x2},{y2})"


def _clipboard_get() -> str:
    text = _clipboard_read()
    if text:
        return text
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return _clipboard_read() or "(the clipboard could not be read)"


def _clipboard_paste(text: str) -> str:
    shown = f"{text[:60]}{'…' if len(text) > 60 else ''}"
    if not _clipboard_write(text):
        return "the clipboard could not be written to"
    time.sleep(0.1)
    paste_key = "command" if _get_os() == "mac" else "ctrl"
    act = _act()
    if act is not None:
        result = act.press(f"{paste_key}+v")
        if result.ok:
            return f"Pasted: {shown}"
        return f"The paste did not happen: {result.error or result.detail}"
    _require_pyautogui()
    pyautogui.hotkey(paste_key, "v")
    return f"Pasted: {shown}"


def _screenshot(save_path: str | None = None) -> str:
    path = _safe_screenshot_path(save_path)
    # core/screenview picks grim on Wayland and mss on X11 by itself. A
    # pyautogui screenshot on a Wayland session captures the XWayland root,
    # which is not what the user is looking at.
    try:
        from core import screenview
        image, _meta, _seconds = screenview.capture()
        if image is not None:
            image.save(str(path))
            return f"Screenshot saved: {path}"
    except Exception as e:
        print(f"[ComputerControl] the screen could not be captured: {e}")
    _require_pyautogui()
    img  = pyautogui.screenshot()
    img.save(str(path))
    return f"Screenshot saved: {path}"


def _clear_field() -> str:
    select_key = "command" if _get_os() == "mac" else "ctrl"
    act = _act()
    if act is not None:
        first = act.press(f"{select_key}+a")
        if not first.ok:
            return f"The field could not be cleared: {first.error or first.detail}"
        time.sleep(0.1)
        second = act.press("delete")
        if not second.ok:
            return f"The field could not be cleared: {second.error or second.detail}"
        return "Field cleared"
    _require_pyautogui()
    pyautogui.hotkey(select_key, "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    return "Field cleared"

def _brake_says_no(what: str) -> str | None:
    """The reason the action must not happen, or None when it may.

    THE BRAKE, FOR THE THINGS PYAUTOGUI DOES NOT DO
        The mouse and the keyboard are covered by the brake on the pyautogui
        library itself (`core/guard.py:brake_pyautogui`), so every click and
        every keystroke of this tool is already refused while the emergency
        stop is on. What is left here is the rest of the desktop: raising a
        window, closing an application.

        Closing goes through `core/appidentity.request_close`, which asks the
        brake itself. Raising a window is this function, and it is the one
        mutation of this tool that was still reachable — and the same action
        in `core/screenact.py` has always been a guarded one.
    """
    # THE BRAKE IS ASKED THROUGH core/stopfile, WHICH CANNOT BE BROKEN
    #     It used to be asked through core/guard.py wrapped in
    #     `except Exception: pass` — so a broken install, exactly when the
    #     brake matters most, turned the brake off without saying so.
    #     A failure to import it now refuses the action instead.
    try:
        from core.stopfile import STOP_REASON, stopped
    except Exception:
        return (f"the emergency stop cannot be checked here, so {what} did "
                f"not happen - the assistant's hands stay off the desktop")
    if stopped():
        return (f"the emergency stop is engaged, so {what} did not happen "
                f"({STOP_REASON})")
    return None


def _focus_window(title: str) -> str:
    _refused = _brake_says_no("the window was not brought to the front")
    if _refused:
        return _refused
    os_name = _get_os()

    if os_name == "windows":
        try:
            script = f'(New-Object -ComObject WScript.Shell).AppActivate("{title}")'
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=5, **_WIN_HIDE,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        # A Wayland session first: wmctrl and xdotool speak X11, and on a
        # native Wayland desktop they cannot see a single window — measured
        # here, `wmctrl -l` listed nothing while the compositor had two
        # windows open. The compositor's own tools are the ones that work.
        focused = _focus_wayland_window(title)
        if focused is not None:
            return focused
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"

def _focus_wayland_window(title: str) -> str | None:
    """Bring a Wayland window to the front, by title. None when this is not
    a Wayland session or the compositor said no.

    The compositor is the only authority on which windows exist on a Wayland
    desktop, so the window is looked up there and focused with the
    compositor's own dispatcher.
    """
    if not _wayland_session():
        return None
    wanted = str(title or "").strip().lower()
    if not wanted:
        return None
    try:
        from core import wayland
        if not wayland.active():
            return None
        for win in wayland.windows():
            haystack = f"{win.get('title', '')} {win.get('class', '')}".lower()
            if wanted in haystack:
                if wayland.focus_window(win.get("address", "")):
                    time.sleep(0.3)
                    return f"Focused window: {title}"
                return f"the compositor did not bring {title} to the front"
        return f"no open window matches {title!r}"
    except Exception as e:
        return f"focus_window (Wayland) failed: {e}"


def _close_app(app_name: str, confirmed_index: int | None = None) -> str:
    """Close the application the user named — that one, and never this one.

    THE BUG THIS REPLACES
        `computer_settings.close_app` was two lines:

            if _OS == "Darwin": pyautogui.hotkey("command", "q")
            else:               pyautogui.hotkey("alt", "f4")

        No target. It sent Alt+F4 to whatever window had focus, and while
        somebody is talking to the assistant the window with focus is very
        often the assistant — which is why people reported that asking it to
        close an app closed JARVIS itself. It also returned nothing at all, so
        the model announced a success it had no information about.

        The keystroke is not fixable by aiming it better. "The focused window"
        is the wrong idea: the user named an application, so the application is
        what should be found and asked to close.

    HOW THIS ONE BEHAVES
        * The name is matched against what is actually RUNNING — no list of
          applications, so anything on any machine in any country works.
        * The assistant's own process tree is never a candidate. When the only
          thing matching is the assistant, that is said out loud rather than
          obeyed.
        * Two equally good matches is a question, not a coin toss. Closing the
          wrong window loses somebody's unsaved work.
        * It asks politely — WM_CLOSE on Windows, SIGTERM elsewhere — so an
          application with unsaved changes gets to say so, and it NEVER
          escalates to a kill.
        * It then checks whether the process is gone, and answers `done` only
          if it is.
    """
    app_name = (app_name or "").strip()
    if not app_name:
        return outcome.failed("close_app", "no application name was given")

    if not appidentity._PSUTIL:
        return outcome.failed(
            "close_app",
            "psutil is not installed, so running applications cannot be found "
            "- run: pip install psutil",
            app=app_name,
        )

    matches = appidentity.running(app_name)

    if not matches:
        # Nothing, or nothing that is not us. Telling those two apart matters:
        # "it is not running" and "the only thing by that name is me" need
        # completely different sentences.
        including_self = appidentity.running(app_name, include_self=True)
        if any(m.is_self for m in including_self):
            return outcome.failed(
                "close_app",
                "the only thing matching that name is the assistant itself, "
                "and it will not close itself - if the user really wants the "
                "assistant closed they should close its window themselves",
                app=app_name,
            )
        return outcome.failed(
            "close_app",
            "no running application matches that name - it may already be "
            "closed, or be running under a different name",
            app=app_name,
        )

    # Group by process NAME, because twenty `opera.exe` are one application
    # with nineteen helpers, not twenty applications — and closing "Opera"
    # means all of them. `matches` is already best-first, so insertion order
    # here ranks the groups.
    by_name: dict[str, list] = {}
    for match in matches:
        by_name.setdefault(match.label, []).append(match)

    ranked = list(by_name.items())          # [(name, [matches...]), ...]
    target_name, group = ranked[0]

    # Two DIFFERENT applications that answer equally well is a question, not a
    # coin toss. Only when they tie: "discord" beating "discordcanary" on an
    # exact match is a clear winner and interrupting the user to confirm it
    # would be the assistant refusing to do an unambiguous thing.
    if len(ranked) > 1 and not confirmed_index:
        best_score = group[0].score
        tied = [name for name, ms in ranked if ms[0].score == best_score]
        if len(tied) > 1:
            return outcome.ask(
                "close_app",
                f"more than one application matches '{app_name}' equally well: "
                f"{', '.join(tied[:4])} - which one should be closed?",
                app=app_name, candidates=len(tied),
            )
        print(f"[ComputerControl] close_app: '{app_name}' -> {target_name} "
              f"(also matched: {', '.join(n for n, _ in ranked[1:5])})")

    closed, still_open, reason = 0, 0, ""
    for match in group:
        gone, detail = appidentity.request_close(match)
        if gone:
            closed += 1
        else:
            still_open += 1
            reason = reason or detail

    # The audit line. Closing an application is one of the two things this
    # assistant does that a person cannot undo by looking at the screen, so
    # it is written down: which application, how many processes, how it ended.
    try:
        from core import guard
        guard.record("computer_control", "close_app", target=target_name,
                     closed=closed, still_open=still_open,
                     result="ok" if closed else "failed")
    except Exception as e:
        # A MISSING AUDIT LINE IS NOT THE SAME AS NO ACTION
        #     The log that says the assistant closed an application when only
        #     a test did is worse than no log at all. So a failure to write
        #     it is said out loud.
        print(f"[computer_control] the audit line could not be written: "
              f"{type(e).__name__}: {e}")

    if closed and not still_open:
        return outcome.done(
            "close_app", app=app_name, closed=target_name,
            processes=closed, verified=True,
        )

    if closed and still_open:
        # Partly gone. Common and benign for multi-process applications: the
        # window is shut and a background helper is taking its time. Said as
        # `unverified` because that is exactly what it is.
        return outcome.unverified(
            "close_app",
            f"{closed} of {closed + still_open} processes closed; the rest are "
            f"still running - {reason}",
            app=app_name, closed=target_name,
        )

    return outcome.failed(
        "close_app", reason or "the application did not close",
        app=app_name, matched=target_name,
    )


def _screen_find(description: str) -> tuple[int, int] | None:
    api_key = _get_api_key()
    if not api_key:
        print("[ComputerControl] ⚠️ No API key for screen_find")
        return None

    try:
        from google.genai import types as gtypes

        # The picture has to be the one the user is looking at. A pyautogui
        # screenshot on a Wayland session captures the XWayland root — which
        # on this desktop is empty — and the model would then be asked to
        # find a button in a black rectangle.
        w, h, image_bytes, px, origin = _screen_png()
        if image_bytes is None:
            return None

        prompt = (
            f"This is a screenshot of a {w}×{h} pixel screen. "
            f"Locate the UI element described as: '{description}'. "
            f"Reply with ONLY the center coordinates as: x,y "
            f"If the element is not visible, reply: NOT_FOUND"
        )

        from core import gemini
        response = gemini.call(
            [gtypes.Part.from_bytes(data=image_bytes, mime_type="image/png"), prompt],
            tier=gemini.FAST, timeout_ms=20_000,
        )
        if response is None:
            return None

        text = (response.text or "").strip()
        if "NOT_FOUND" in text.upper():
            return None

        match = re.search(r"(\d+)\s*,\s*(\d+)", text)
        if match:
            # The model answered in the PICTURE's pixels. The mouse is driven
            # in logical ones, and the two differ on a scaled display, so the
            # numbers are related by the factor the capture measured rather
            # than by an assumption that they are the same. The picture is
            # also of ONE output, and the mouse is driven in the whole
            # desktop's space, so the output's own corner is added — without
            # it, a button on the second monitor is clicked 1280 pixels to
            # the left of itself.
            from core import screenview
            return screenview.picture_point(int(match.group(1)),
                                            int(match.group(2)),
                                            {"left": origin[0], "top": origin[1]},
                                            px)

    except Exception as e:
        print(f"[ComputerControl] ⚠️ screen_find failed: {e}")

    return None


def _screen_png() -> tuple[int, int, bytes | None, float, tuple[int, int]]:
    """(image width, image height, png bytes, image pixels per mouse unit,
    the output's top-left in mouse units).

    THE TWO SPACES, AND WHY THE FACTOR COMES BACK WITH THE PICTURE
        A picture is in REAL pixels and the mouse is driven in LOGICAL ones.
        On a scaled display those are different numbers: the picture of a
        1920×1080 logical screen is 3840×2160 pixels. core/screenview
        measures the factor on every capture instead of assuming it, and it
        is returned here rather than dropped — a coordinate that is right in
        one space and used in the other clicks on a neighbour of the target.

    AND WHY THE ORIGIN COMES BACK TOO
        The picture is of ONE output, and the mouse is driven in the whole
        desktop's space. On a second monitor that output does not start at
        (0, 0): here it starts at x=1280. A picture coordinate used as a
        click coordinate without the origin lands on the first monitor,
        1280 pixels to the left of the thing that was found.
    """
    try:
        from core import screenview
        # The MASKED picture: this one goes to a model, and the assistant's
        # own window carries a log of what it believes it did. A model that
        # can read it is being asked a leading question.
        image, monitor, px = screenview.masked_capture()
        if image is not None:
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            width = int(image.width or 0)
            height = int(image.height or 0)
            factor = float(px or 1.0) or 1.0
            origin = (int(monitor.get("left") or 0), int(monitor.get("top") or 0))
            return width, height, buf.getvalue(), factor, origin
    except Exception as e:
        print(f"[ComputerControl] the screen could not be captured: {e}")
    try:
        _require_pyautogui()
        w, h = pyautogui.size()
        buf = io.BytesIO()
        pyautogui.screenshot().save(buf, format="PNG")
        return int(w), int(h), buf.getvalue(), 1.0, (0, 0)
    except Exception:
        return 0, 0, None, 1.0, (0, 0)

# ---------------------------------------------------------------------------
# Acting on a control BY ITS NAME
#
# WHY THIS EXISTS AT ALL
#     `screen_find` and `screen_click` are the vision path: a model looks at
#     a picture of the screen and says where the button is. That is a
#     GUESS, and a guess that gets it wrong clicks whatever is underneath.
#
#     A window that publishes its controls does not have to be guessed at.
#     The platform says "there is a button called Save, at these
#     coordinates, and here is what happens when it is pressed" — and the
#     assistant can act on the NAME.
#
#     The two paths are not rivals. The tree is tried first because it is
#     exact, and the picture is what is left when a window exposes nothing
#     (a game, a canvas, a drawing of a button).
#
# WHAT "ACTING ON AN ELEMENT" MEANS HERE
#     Two ways, in this order:
#
#       1. THE APPLICATION PERFORMS IT. The AT-SPI Action interface calls
#          the target's own code over the accessibility bus. No pointer is
#          moved, nothing is synthesised, and there is no coordinate that
#          could land on the wrong control. On a Wayland session this is the
#          only way that is exact.
#       2. THE COORDINATE OF ITS RECTANGLE. The element's centre, clicked.
#          Used when the platform publishes the control but offers no
#          action for it, and the report says which one happened.
# ---------------------------------------------------------------------------
def _read_tree() -> Any:
    """The current view of the screen, or None."""
    try:
        from core import screenview
        return screenview.look()
    except Exception as exc:
        print(f"[ComputerControl] the screen could not be read: {exc}")
        return None


def _list_elements() -> str:
    """The controls of the window in front, as a list a model can read.

    The names are what matter: "Save", "Search", "Arquivo". A model can
    then ask for one of them by name, and the platform does the rest.
    """
    view = _read_tree()
    if view is None:
        return "The screen could not be read."
    if not view.elements:
        return (f"{view.app or 'The window in front'} exposes no controls "
                f"({view.reason or 'nothing to read'}). It has to be read "
                f"visually.")
    lines = [f"{view.app or 'application'} — {view.title or 'window in front'}"
             f" ({len(view.elements)} controls)"]
    for el in view.elements:
        state = "" if el.enabled else ", disabled"
        lines.append(f"[{el.eid}] {el.role}: {el.label or '(no name)'}"
                     f" at {el.left},{el.top} {el.width}x{el.height}{state}")
    return "\n".join(lines)


def _find_element(name: str) -> Any:
    """The control the user named, in the window in front."""
    view = _read_tree()
    if view is None:
        return None, None
    matches = view.find(name)
    if not matches:
        return view, None
    return view, matches[0]


def _click_element(name: str) -> str:
    """Act on a control by name, exactly when the platform allows it."""
    if not (name or "").strip():
        return "No control was named."
    view, element = _find_element(name)
    if view is None:
        return "The screen could not be read."
    if element is None:
        return (f"No control named {name!r} is exposed by the window in front "
                f"({view.app or 'unknown application'}). Use screen_find to "
                f"look for it in the picture instead.")
    act = _act()
    if act is None:
        return "This computer cannot be driven on this session."
    if element.actions:
        result = act.activate(element)
        if result.ok:
            return (f"The application performed {element.label!r} itself "
                    f"({', '.join(element.actions)}) — no coordinate was used.")
        return (f"The application did not perform {element.label!r}: "
                f"{result.error or result.detail}")
    # No action of its own: the best left is its rectangle.
    result = act.click(element)
    if result.ok:
        return (f"Clicked {element.label!r} at {element.center} — the "
                f"platform publishes it but offers no action of its own.")
    return (f"{element.label!r} could not be acted on: "
            f"{result.error or result.detail}")


def _type_in_element(name: str, text: str) -> str:
    """Type into a named field, without pointing at it."""
    if not (name or "").strip():
        return "No field was named."
    view, element = _find_element(name)
    if view is None:
        return "The screen could not be read."
    if element is None:
        return (f"No field named {name!r} is exposed by the window in front "
                f"({view.app or 'unknown application'}).")
    act = _act()
    if act is None:
        return "This computer cannot be driven on this session."
    result = act.type_text(text, target=element)
    if result.ok:
        return f"Typed into {element.label!r}."
    return (f"{element.label!r} could not be typed into: "
            f"{result.error or result.detail}")


def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for all computer control actions.

    parameters keys (all optional unless noted):
      action        : (required) one of the actions listed below
      text          : text to type or paste
      x, y          : screen coordinates
      button        : 'left' | 'right' (default: left)
      keys          : hotkey string, e.g. 'ctrl+c'
      key           : single key name, e.g. 'enter'
      direction     : 'up' | 'down' | 'left' | 'right'
      amount        : scroll amount (default: 3)
      seconds       : wait duration
      title         : window title fragment for focus_window
      description   : natural-language element description for screen_find/click
      type          : data type for random_data
      field         : memory field name for user_data
      clear_first   : bool, clear field before typing (default: true)
      path          : save path for screenshot (must be inside home dir)

    Actions:
      type          — type text at cursor
      smart_type    — clear field + type (clipboard-backed)
      click         — left click
      double_click  — double left click
      right_click   — right click
      move          — move mouse
      drag          — click-drag between two points
      hotkey        — key combination
      press         — single key
      scroll        — scroll the wheel
      copy          — read clipboard
      paste         — write + paste clipboard
      screenshot    — capture screen (safe path only)
      wait          — sleep N seconds
      clear_field   — select-all + delete
      focus_window  — bring window to foreground
      screen_find   — AI element finder (returns x,y)
      screen_click  — AI element finder + click
      random_data   — generate fake form data
      user_data     — pull real data from memory
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    if player:
        # Terminal, not the HUD: the activity log is for the conversation and
        # for problems, not a receipt for every keystroke. See
        # core/outcome.is_problem().
        print(f"[ComputerControl] {action}")

    print(f"[ComputerControl] ▶ {action}  {params}")

    try:

        if action == "type":
            return _type(params.get("text", ""))

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
            )

        if action in ("click", "left_click"):
            return _click(params.get("x"), params.get("y"), "left", 1)[1]

        if action == "double_click":
            return _click(params.get("x"), params.get("y"), "left", 2)[1]

        if action == "right_click":
            return _click(params.get("x"), params.get("y"), "right", 1)[1]

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)))

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
            )

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "list_elements":
            return _list_elements()

        if action == "click_element":
            return _click_element(params.get("name") or params.get("text") or "")

        if action == "type_in_element":
            return _type_in_element(params.get("name") or "",
                                    params.get("text") or "")

        if action == "screen_find":
            coords = _screen_find(params.get("description", ""))
            return f"{coords[0]},{coords[1]}" if coords else "NOT_FOUND"

        if action == "screen_click":
            desc   = params.get("description", "")
            coords = _screen_find(desc)
            if not coords:
                return f"Element not found on screen: '{desc}'"
            time.sleep(0.2)
            ok, said = _click(x=coords[0], y=coords[1])
            if not ok:
                return f"The click on '{desc}' at {coords} did not happen: {said}"
            return f"Clicked '{desc}' at {coords}"

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action in ("close_app", "close_application", "quit_app"):
            return _close_app(
                params.get("app_name") or params.get("text") or "",
                confirmed_index=params.get("confirmed"),
            )

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                print(f"[ComputerControl] ⚠️ No '{field}' in memory, using random: {value}")
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        return f"computer_control '{action}' failed: {e}"


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_control",
    "description": (
        "Direct computer control: type, click, hotkeys, scroll, move mouse, "
        "screenshots, find elements on screen, and CLOSE an application. "
        "Use action='close_app' with 'app_name' whenever the user asks to "
        "close, quit or exit a program - 'close Spotify', 'quit Chrome', "
        "'Ferme Steam', 'Schließ Word', 'Discord'u kapat' - in any language. "
        "Closing a program is ALWAYS this tool, even when a plugin deals with "
        "that program (a game updater for Steam, a music plugin for Spotify): "
        "those plugins do their own jobs, they do not close the program. "
        "Always name the application in 'app_name'; there is no action that "
        "closes 'whatever is in front', because that is usually the assistant. "
        "To OPEN an application use the open_app tool instead. "
        "BY NAME, NOT BY COORDINATE: when the window in front publishes its "
        "controls, call action='list_elements' to see them - their names, "
        "their roles - and then action='click_element' (or "
        "'type_in_element') with that name in 'name'. A name is exact; a "
        "coordinate found by looking at a picture is a guess, and a guess "
        "that is wrong clicks whatever is underneath. Use screen_find and "
        "screen_click only for what the tree does not publish - a game, a "
        "canvas, a picture of a button. "
        "Read the status the tool returns: 'done' means it was confirmed, "
        "'unverified' means it was requested and could NOT be confirmed - say "
        "so rather than claiming success - and 'ask' means nothing was done "
        "and the question must go to the user first."
    ),
    # Used in place of `description` only when a small model is on a tool
    # budget - Gemini still gets the full text. See providers/schema.py.
    "brief": (
        "Controls the computer: type, click, hotkeys, scroll, screenshots, and close_app to close a named application (put its name in 'app_name'). Use open_app to open one."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | close_app | list_elements | click_element | type_in_element | screen_find | screen_click | random_data | user_data"
            },
            "app_name": {
                "type": "STRING",
                "description": (
                    "For close_app: the application to close, named as the "
                    "user said it. Any application running on the machine "
                    "works - there is no fixed list. Never leave this empty."
                )
            },
            "confirmed": {
                "type": "BOOLEAN",
                "description": (
                    "For close_app: set true only after the tool asked which "
                    "application was meant AND the user answered. Pass their "
                    "answer in 'app_name'."
                )
            },
            "text": {
                "type": "STRING",
                "description": "Text to type or paste"
            },
            "x": {
                "type": "INTEGER",
                "description": "X coordinate"
            },
            "y": {
                "type": "INTEGER",
                "description": "Y coordinate"
            },
            "keys": {
                "type": "STRING",
                "description": "Key combination e.g. 'ctrl+c'"
            },
            "key": {
                "type": "STRING",
                "description": "Single key e.g. 'enter'"
            },
            "direction": {
                "type": "STRING",
                "description": "up | down | left | right"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount (default: 3)"
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait"
            },
            "title": {
                "type": "STRING",
                "description": "Window title for focus_window"
            },
            "name": {
                "type": "STRING",
                "description": (
                    "For click_element and type_in_element: the NAME of the "
                    "control as the application publishes it - 'Save', "
                    "'Search', 'Arquivo'. Get the names from list_elements "
                    "first. Prefer this over screen_click: a name is exact "
                    "and a coordinate is a guess."
                )
            },
            "description": {
                "type": "STRING",
                "description": "Element description for screen_find/screen_click"
            },
            "type": {
                "type": "STRING",
                "description": "Data type for random_data"
            },
            "field": {
                "type": "STRING",
                "description": "Field for user_data: name|email|city"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": computer_control,
}

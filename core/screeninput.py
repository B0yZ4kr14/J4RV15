"""
core/screeninput.py — the project's own way of driving the keyboard and the
mouse, for the plugins that were written against pyautogui.

WHY THIS EXISTS
    pyautogui speaks X11. On a Wayland session it cannot type into a native
    window, cannot move the pointer and cannot click: XWayland injects input
    into X clients, and the windows on a Wayland desktop are not X clients.
    Worse, importing it opens the X display, and every import prints

        Xlib:  extension "MIT-SCREEN-SAVER" missing on display ":0"

    — on a native Wayland session, where there is no X server to talk to in
    the first place. That is what the log looked like on a machine whose
    windows are all Wayland ones.

    So the plugins that drove the computer with pyautogui were driving it
    through a door that does not exist on this machine. They now go through
    core/screenact, which knows which session this is and uses the right
    tool for each: wtype, ydotool and hyprctl on Wayland, pyautogui on X11,
    the native APIs on Windows and macOS.

    THE SHAPE OF THE CALLS IS KEPT
        press, hotkey, write, click, size — the same names and the same
        meaning, so the code that uses them reads the way it did. Nothing
        here raises: a plugin runs on a worker thread and must return a
        sentence, not a traceback, so a call that could not be made says so
        and moves on.
"""
from __future__ import annotations

from typing import Optional


class Failsafe(RuntimeError):
    """The mouse-corner stop fired: the automation was aborted on purpose.

    The corner stop is the one safety catch a screen automation has: a
    person who wants it to stop slams the pointer into the top-left corner.
    A caller that was watching for it (a takeover loop that should give the
    computer back the moment the person intervenes) needs to hear about it
    as an exception, not as a false.
    """


def _act() -> Optional[object]:
    """The project's own input layer, or None when it cannot be loaded."""
    try:
        from core import screenact
        return screenact
    except Exception:
        return None


def _result(act) -> bool:
    """True when the action worked. The corner stop is raised, not returned."""
    if act is None:
        return False
    try:
        if act.ok:
            return True
        error = f"{act.error or ''} {act.detail or ''}".lower()
        if "failsafe" in error:
            raise Failsafe("the mouse-corner stop fired")
    except Failsafe:
        raise
    except Exception:
        return False
    return False


def press(key: str) -> bool:
    """Press one key: "enter", "esc", "tab", "win"."""
    screenact = _act()
    if screenact is None:
        return False
    try:
        return _result(screenact.press(str(key)))
    except Failsafe:
        raise
    except Exception:
        return False


def hotkey(*keys: str) -> bool:
    """Press a chord: hotkey("ctrl", "v")."""
    parts = [str(k) for k in keys if str(k).strip()]
    if not parts:
        return False
    return press("+".join(parts))


def write(text: str) -> bool:
    """Type text into whatever has the keyboard.

    Text goes as CHARACTERS, not as key presses, so a keyboard layout that is
    not US still gets the right letters — and an emoji survives.
    """
    if not text:
        return True
    screenact = _act()
    if screenact is None:
        return False
    try:
        return _result(screenact.type_text(str(text)))
    except Failsafe:
        raise
    except Exception:
        return False


def click(x: int, y: int) -> bool:
    """Click at a point on the screen."""
    screenact = _act()
    if screenact is None:
        return False
    try:
        point = screenact.Point(int(x), int(y), origin="relative",
                                label="a point on the screen")
        return _result(screenact.click(point))
    except Failsafe:
        raise
    except Exception:
        return False


def size() -> tuple[int, int]:
    """The size of the whole desktop, in the coordinates the mouse is driven
    in — the same space the click above uses."""
    try:
        from core import screenview
        rect = screenview.virtual_rect()
        return int(rect.get("width") or 0), int(rect.get("height") or 0)
    except Exception:
        return 0, 0

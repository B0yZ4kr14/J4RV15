"""
core/wayland.py — driving a Wayland session, the way Wayland allows.

WHY THIS EXISTS
    The rule in a Wayland session is not "the assistant may not drive the
    computer". It is narrower and stranger than that: no program may drive
    another program THROUGH THE DISPLAY SERVER, because that was the hole
    X11 left open. What the compositor itself offers, though, is a door.

    On a Hyprland session with the usual wlroots tools installed, that door
    is four commands wide:

      grim      — a picture of an output                     (screenshot)
      hyprctl   — the window list, the window in front, and
                  an exact pointer position                 (windows, clicks)
      wtype     — synthesised typing                        (keyboard)
      ydotool   — a mouse button, through uinput            (clicking)

    This module is the one place that knows how to use them, because each
    of them has a detail that is easy to get wrong and impossible to notice:

      * THE POINTER IS NOT WHERE YOU THINK IT IS. ydotool's absolute
        coordinates are not the compositor's. On this machine, asking for
        x=100 landed the pointer 200 pixels to the right. So the pointer is
        moved with the COMPOSITOR's own dispatcher (hyprctl), which speaks
        Hyprland's global logical coordinates and is exact; only the BUTTON
        comes from ydotool, and a button lands wherever the pointer already
        is.

      * THE DISPATCH SYNTAX CHANGED. Hyprland 0.55 replaced the plain
        "hyprctl dispatch movecursor X Y" with a Lua expression, and 0.56
        refuses the old form outright with a syntax error. Both are tried,
        and the one that works is remembered.

      * THE COORDINATES ARE NOT THE PIXELS. hyprctl reports an output's
        width and height as the MODE's pixels; the logical size — the one
        the mouse is driven in — is that divided by the scale factor. A
        picture is always in real pixels, so a scaled display needs the two
        spaces kept apart.

WHAT IT DOES NOT DO
    It does not pretend. Every function here reports what happened; none of
    them claims an action that was not observed. Where a tool is missing the
    answer is "no", and the caller says so out loud rather than pretending
    the click happened — the same rule the rest of this project follows.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from typing import Any, Optional

# How long a compositor call may take. These are local IPC calls; anything
# slower than this means the compositor is busy or gone.
_TIMEOUT = 5.0

# ydotool's button codes. The low bits are the button (0 left, 1 right,
# 2 middle); 0x40 is "button down" and 0x80 is "button up", so a plain
# click is down|up.
_DOWN = 0x40
_UP = 0x80
BUTTON_LEFT = _DOWN | _UP | 0x00
BUTTON_RIGHT = _DOWN | _UP | 0x01
BUTTON_MIDDLE = _DOWN | _UP | 0x02

_lock = threading.Lock()
_dispatch_style: Optional[str] = None      # "lua" | "legacy" | None (unknown)


# ---------------------------------------------------------------------------
# What is here
# ---------------------------------------------------------------------------
def session() -> str:
    """'wayland', 'x11' or '' — the same question core/platform_support.py
    asks, kept here so this module stands on its own."""
    kind = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if kind in ("wayland", "x11"):
        return kind
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return ""


def active() -> bool:
    """Is this a Wayland session?"""
    return session() == "wayland"


def tool(name: str) -> Optional[str]:
    """The full path of a tool, or None when it is not installed."""
    return shutil.which(name)


def have_wayland_tools() -> bool:
    """Is there any way at all to see this session?"""
    return active() and bool(tool("grim") or tool("hyprctl"))


# ---------------------------------------------------------------------------
# Talking to the compositor
# ---------------------------------------------------------------------------
def _hyprctl(args: list[str], timeout: float = _TIMEOUT) -> Optional[str]:
    """One hyprctl call. None when it failed or is not there."""
    exe = tool("hyprctl")
    if not exe:
        return None
    try:
        result = subprocess.run([exe] + args, capture_output=True,
                                timeout=timeout, text=True, errors="replace")
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return result.stdout or ""


def _hyprctl_json(args: list[str], timeout: float = _TIMEOUT) -> Any:
    """One hyprctl call that answers with JSON. None when it failed."""
    out = _hyprctl(args + ["-j"], timeout=timeout)
    if not out:
        return None
    try:
        return json.loads(out)
    except (ValueError, TypeError):
        return None


def dispatch(expression: str) -> bool:
    """Run one compositor action.

    "expression" is written in the Lua form ("hl.dsp.focus({ window = ... })").
    Hyprland before 0.55 does not know that form, so the plain one is tried
    as well; whichever works is remembered for the next call.
    """
    global _dispatch_style
    exe = tool("hyprctl")
    if not exe:
        return False
    with _lock:
        style = _dispatch_style
        order = []
        if style == "lua":
            order = ["lua"]
        elif style == "legacy":
            order = ["legacy"]
        else:
            order = ["lua", "legacy"]
        for which in order:
            if which == "lua":
                cmd = [exe, "dispatch", expression]
            else:
                cmd = [exe, "dispatch"] + expression.split()
            try:
                result = subprocess.run(cmd, capture_output=True, timeout=_TIMEOUT,
                                        text=True, errors="replace")
            except Exception:
                continue
            out = (result.stdout or "").strip().lower()
            if result.returncode == 0 and out.startswith("ok"):
                _dispatch_style = which
                return True
        if style is None:
            _dispatch_style = "legacy" if _legacy_known() else "lua"
    return False


def _legacy_known() -> bool:
    """Does this Hyprland still take the plain dispatcher words?

    Asked once, with a harmless call, because the answer decides whether
    every future call is wrapped in Lua or not.
    """
    exe = tool("hyprctl")
    if not exe:
        return False
    try:
        result = subprocess.run([exe, "dispatch", "exec", "true"],
                                capture_output=True, timeout=_TIMEOUT,
                                text=True, errors="replace")
    except Exception:
        return False
    return result.returncode == 0 and (result.stdout or "").strip().lower().startswith("ok")


# ---------------------------------------------------------------------------
# The outputs, in the coordinates the mouse is driven in
# ---------------------------------------------------------------------------
def monitors() -> list[dict]:
    """The outputs of this session: [the whole desktop, output 1, ...].

    The rectangle of an output is LOGICAL — the space the pointer is driven
    in — while "physical_width" and "physical_height" hold the real pixels,
    because a picture is always in real pixels and the two spaces differ on
    a scaled display.

    The first entry is the whole desktop: the union of the outputs, which
    is not the sum of their widths when they do not sit side by side.
    """
    data = _hyprctl_json(["monitors"])
    if not isinstance(data, list):
        return []
    outputs: list[dict] = []
    for entry in data:
        try:
            if entry.get("disabled"):
                continue
            scale = float(entry.get("scale") or 1) or 1.0
            if scale < 1:
                scale = 1.0
            phys_w = int(entry.get("width") or 0)
            phys_h = int(entry.get("height") or 0)
            if phys_w <= 0 or phys_h <= 0:
                continue
            log_w = int(phys_w / scale)
            log_h = int(phys_h / scale)
            # A rotated output is reported in its rotated size.
            if int(entry.get("transform") or 0) % 2 == 1:
                log_w, log_h = log_h, log_w
            outputs.append({
                "left": int(entry.get("x") or 0),
                "top": int(entry.get("y") or 0),
                "width": log_w,
                "height": log_h,
                "name": entry.get("name") or "",
                "scale": scale,
                "physical_width": phys_w,
                "physical_height": phys_h,
                "focused": bool(entry.get("focused")),
            })
        except (TypeError, ValueError, AttributeError):
            continue
    if not outputs:
        return []
    left = min(o["left"] for o in outputs)
    top = min(o["top"] for o in outputs)
    right = max(o["left"] + o["width"] for o in outputs)
    bottom = max(o["top"] + o["height"] for o in outputs)
    whole = {"left": left, "top": top, "width": right - left, "height": bottom - top}
    return [whole] + outputs


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------
def _grim(args: list[str], timeout: float = 12.0) -> Optional[bytes]:
    """One grim call, as PNG bytes. None when it failed.

    grim writes to a file, and "-" means standard output — which is how a
    picture reaches this process without a temporary file on disk.
    """
    exe = tool("grim")
    if not exe:
        return None
    try:
        result = subprocess.run([exe] + args + ["-"], capture_output=True,
                                timeout=timeout)
    except Exception:
        return None
    if result.returncode != 0 or not result.stdout:
        return None
    return result.stdout


def capture_output(name: str) -> Optional[bytes]:
    """A picture of one output, in real pixels."""
    if not name:
        return None
    return _grim(["-o", name])


def capture_desktop() -> Optional[bytes]:
    """A picture of everything the outputs show together, in real pixels."""
    return _grim([])


# ---------------------------------------------------------------------------
# The pointer and the keyboard
# ---------------------------------------------------------------------------
def move_cursor(x: int, y: int) -> bool:
    """Put the pointer at a position, exactly.

    The compositor's own dispatcher is used, because it speaks the same
    coordinates as everything else here. ydotool's own absolute positioning
    is not used at all: it does not speak this space.
    """
    return dispatch(f"hl.dsp.cursor.move({{ x = {int(x)}, y = {int(y)} }})")


def click(button: int = BUTTON_LEFT) -> bool:
    """Press and release a mouse button, wherever the pointer already is."""
    exe = tool("ydotool")
    if not exe:
        return False
    try:
        result = subprocess.run([exe, "click", f"0x{button:02X}"],
                                capture_output=True, timeout=_TIMEOUT)
    except Exception:
        return False
    return result.returncode == 0


def type_text(text: str) -> Optional[str]:
    """Type text into whatever has the keyboard. None on success, else why not."""
    exe = tool("wtype")
    if not exe:
        return "wtype is not installed"
    if not text:
        return None
    try:
        result = subprocess.run([exe, "--", text], capture_output=True,
                                timeout=max(10.0, len(text) * 0.05))
    except subprocess.TimeoutExpired:
        return "wtype timed out"
    except Exception as e:
        return f"wtype failed: {e}"
    if result.returncode != 0:
        return ((result.stderr or b"").decode("utf-8", "replace").strip()
                or f"wtype exited with {result.returncode}")
    return None


# ---------------------------------------------------------------------------
# The windows
# ---------------------------------------------------------------------------
def windows() -> list[dict]:
    """Every window the compositor knows about, with its position and size."""
    data = _hyprctl_json(["clients"])
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for entry in data:
        try:
            if not entry.get("mapped"):
                continue
            at = entry.get("at") or [0, 0]
            size = entry.get("size") or [0, 0]
            out.append({
                "address": entry.get("address") or "",
                "class": entry.get("class") or "",
                "title": entry.get("title") or "",
                "pid": int(entry.get("pid") or 0),
                "left": int(at[0]),
                "top": int(at[1]),
                "width": int(size[0]),
                "height": int(size[1]),
                "floating": bool(entry.get("floating")),
                "workspace": (entry.get("workspace") or {}).get("name") or "",
                "monitor": int(entry.get("monitor") or 0),
            })
        except (TypeError, ValueError, AttributeError, IndexError):
            continue
    return out


def active_window() -> dict:
    """The window in front. {} when there is none.

    An empty answer from the compositor means "there is no window in front",
    and that is said as {} rather than as a window with no name — the
    difference matters to a caller that asks "is anything in front?".
    """
    data = _hyprctl_json(["activewindow"])
    if not isinstance(data, dict) or not data:
        return {}
    try:
        at = data.get("at") or [0, 0]
        size = data.get("size") or [0, 0]
        return {
            "address": data.get("address") or "",
            "class": data.get("class") or "",
            "title": data.get("title") or "",
            "pid": int(data.get("pid") or 0),
            "left": int(at[0]),
            "top": int(at[1]),
            "width": int(size[0]),
            "height": int(size[1]),
            "floating": bool(data.get("floating")),
        }
    except (TypeError, ValueError, AttributeError, IndexError):
        return {}


def active_workspaces() -> dict[int, dict]:
    """The active workspace of every output, by the output's id.

    EACH OUTPUT HAS ITS OWN. `hyprctl activeworkspace` answers for the
    FOCUSED output only, and on a desktop with two of them that is the
    wrong answer for a window on the other one. Measured 2026-12-04 on this
    desktop: the eDP-1 showed workspace 1 — where the assistant's window
    was — while the focused HDMI-A-1 showed workspace 14.

    A window is on the screen when it is on ITS output's active workspace.
    """
    data = _hyprctl_json(["monitors"])
    out: dict[int, dict] = {}
    for entry in data or []:
        try:
            if entry.get("disabled"):
                continue
            workspace = entry.get("activeWorkspace") or {}
            out[int(entry.get("id") or 0)] = {
                "id": int(workspace.get("id") or 0),
                "name": str(workspace.get("name") or ""),
                "monitor": str(entry.get("name") or ""),
            }
        except (TypeError, ValueError, AttributeError):
            continue
    return out


def focus_window(address: str) -> bool:
    """Bring a window to the front, by the address the compositor gave it.

    The selector is the one the compositor itself prints ("address:0x…"); a
    bare address is not understood, and the compositor says so instead of
    focusing nothing.
    """
    if not address:
        return False
    if not address.startswith("address:"):
        address = f"address:{address}"
    return dispatch(f"hl.dsp.focus({{ window = {address!r} }})")

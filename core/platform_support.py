"""
core/platform_support.py — what this particular machine can actually let the
assistant do, and what it cannot.

WHY THIS EXISTS
    "It doesn't work properly on Linux" and "it's bad on macOS" were reported
    for a long time without anybody being able to say WHICH part failed. The
    answer turns out to be the same in both cases, and it is not a bug in any
    one file: on some systems the operating system refuses to let any program
    drive the keyboard, the mouse or the screen, and everything built on top of
    that then fails silently.

    LINUX / WAYLAND
        Wayland is the default session on Ubuntu 22.04 and later, on Fedora,
        and on current GNOME and KDE. It has no equivalent of X11's "any client
        may synthesise input anywhere" — that was the security hole it was
        designed to close. So `pyautogui` cannot type or click, `mss` cannot
        capture the screen, and `xdotool` and `wmctrl` do nothing. None of them
        raises: they return success and have no effect, which is the worst
        possible failure and precisely why this reads as "the assistant is
        broken" rather than "the platform does not permit this".

        BUT THE COMPOSITOR ITSELF OFFERS A WAY IN
            The rule is not "the assistant may not drive the computer" — it is
            "no program may drive another program THROUGH THE DISPLAY
            SERVER". A compositor that offers its own door (grim for pictures,
            hyprctl for windows and an exact pointer position, wtype for
            typing, ydotool for the button) can still be driven, and on such a
            session most of what X11 allowed is available after all. Those
            tools are therefore asked about, and a session without them keeps
            the older, narrower answer.

    macOS / PERMISSIONS
        Driving the keyboard needs Accessibility, and capturing the screen
        needs Screen Recording. Both are off until the user grants them in
        System Settings, and until then the same APIs return success and do
        nothing.

WHAT THIS MODULE DOES ABOUT IT
    It does not fix any of that — none of it is fixable from inside the app.
    It makes it VISIBLE: the limits are reported to the user in the activity
    log, and, more importantly, to the MODEL through `_describe_limits`, so the
    assistant says "I can't drive the screen in this session, because Wayland
    does not allow it" instead of cheerfully reporting a click that never
    happened.

    That is the same rule the rest of this release follows: never claim an
    outcome that was not observed. A platform that forbids the action is just
    another thing that was not observed.
"""
from __future__ import annotations

import os
import platform
import shutil
import sys
from dataclasses import dataclass, field


@dataclass
class Support:
    """What is possible here. Every field is a fact about THIS machine."""

    os_name: str
    can_control_input: bool = True      # type, click, hotkeys
    can_capture_screen: bool = True     # screenshots, vision
    can_focus_windows: bool = True      # raise another app's window
    notes: list[str] = field(default_factory=list)

    @property
    def fully_capable(self) -> bool:
        return (self.can_control_input and self.can_capture_screen
                and self.can_focus_windows)


def _linux_session() -> str:
    """'wayland', 'x11', or '' when there is no graphical session at all."""
    session = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if session in ("wayland", "x11"):
        return session
    # XDG_SESSION_TYPE is not always set — a compositor's own variable is the
    # reliable second opinion, and DISPLAY is the last one.
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return ""


def _which(name: str) -> str | None:
    """The full path of a tool, or None when it is not installed."""
    import shutil
    return shutil.which(name)


def _ydotoold_running() -> bool:
    """Is the daemon behind ydotool there?

    Without it, ydotool accepts the command and moves nothing — the same
    silent success that made X11's absent tools so confusing.
    """
    import os as _os
    for path in (_os.environ.get("YDOTOOL_SOCKET"), "/tmp/.ydotool_socket"):
        if path and _os.path.exists(path):
            return True
    if not _os.path.exists("/dev/uinput"):
        return False
    try:
        import subprocess
        result = subprocess.run(["pgrep", "-x", "ydotoold"], capture_output=True,
                                timeout=5)
        return result.returncode == 0
    except Exception:
        return False


def _probe_wayland(support: Support) -> None:
    """Fill in what this Wayland session can really do, from the tools it has.

    Each capability is asked of the machine:
      * a picture of the screen   — grim
      * typing                    — wtype
      * moving and clicking       — ydotool AND its daemon
      * the window list and focus — hyprctl

    What is missing is named, so the user is told what to install instead of
    being told the platform forbids something it does not.
    """
    grim = _which("grim")
    wtype = _which("wtype")
    ydotool = _which("ydotool")
    pointer_ok = bool(ydotool) and _ydotoold_running()
    hyprctl = _which("hyprctl")

    support.can_capture_screen = bool(grim)
    support.can_control_input = bool(wtype) and pointer_ok
    support.can_focus_windows = bool(hyprctl)

    missing: list[str] = []
    if not grim:
        missing.append("grim, to take pictures of the screen")
    if not wtype:
        missing.append("wtype, to type")
    if not pointer_ok:
        missing.append("ydotool and its ydotoold daemon, to move and click")
    if not hyprctl:
        missing.append("hyprctl, to list windows and bring one to the front")

    if missing:
        support.notes.append(
            "This is a Wayland session, which does not let one program drive "
            "another through the display server. What is missing here is "
            + "; ".join(missing)
            + ". Opening applications, files, the web, memory and the whole "
              "voice pipeline are unaffected, and logging out to an Xorg "
              "session restores the rest."
        )
    else:
        support.notes.append(
            "This is a Wayland session, which does not let one program drive "
            "another through the display server — but this one has the tools "
            "that do it another way (grim for pictures, wtype for typing, "
            "ydotool for the pointer, hyprctl for windows), so the screen can "
            "be seen, typed at and clicked."
        )


def detect() -> Support:
    """Work out what this machine permits. Never raises, never blocks.

    Deliberately cheap — environment variables and `shutil.which` — because it
    runs at startup and because the expensive way to find out is to try the
    action and watch it silently do nothing, which is the problem.
    """
    system = platform.system()

    if system == "Windows":
        return Support(os_name="Windows")

    if system == "Darwin":
        support = Support(os_name="macOS")
        # There is no reliable way to READ the Accessibility permission without
        # a native extension, so this cannot be a hard answer — it is a warning
        # attached to the thing people actually get wrong.
        support.notes.append(
            "macOS asks for two permissions before an assistant can drive the "
            "computer: Accessibility (to type and click) and Screen Recording "
            "(to see the screen), both under System Settings > Privacy & "
            "Security. Until they are granted, those actions appear to succeed "
            "and do nothing."
        )
        return support

    # ── Linux ────────────────────────────────────────────────────────────────
    session = _linux_session()
    support = Support(os_name="Linux")

    if not session:
        support.can_control_input = False
        support.can_capture_screen = False
        support.can_focus_windows = False
        support.notes.append(
            "No graphical session was found, so nothing on this machine can be "
            "typed, clicked, captured or focused. Voice, memory, files and the "
            "web still work."
        )
        return support

    if session == "wayland":
        # The rule in a Wayland session is not "the assistant may not drive
        # the computer" — it is "no program may drive another program through
        # the display server". The compositor offers its own ways in, and a
        # session that has them installed can do most of what X11 did. So the
        # tools are asked, not assumed: a session without them keeps the
        # answer it always had.
        support = Support(os_name="Linux")
        _probe_wayland(support)
        return support

    # X11: everything is possible, but two small tools carry window focus.
    if not (shutil.which("xdotool") or shutil.which("wmctrl")):
        support.can_focus_windows = False
        support.notes.append(
            "Neither xdotool nor wmctrl is installed, so an application that "
            "is already running cannot be brought to the front — it will be "
            "launched again instead. Install either one to fix that."
        )
    return support


def describe_for_model(support: Support) -> list[str]:
    """The limits, phrased for `_describe_limits` in main.py.

    Written as facts about the machine rather than as refusals, because a model
    told "you cannot do X here, and this is why" explains it to the user; a
    model told "do not do X" invents a reason.
    """
    lines: list[str] = []
    if not support.can_control_input:
        lines.append(
            "- You CANNOT type, click, press keys or move the mouse in this "
            "session: this operating system does not permit one program to "
            "drive another. Do not attempt it and do not report having done "
            "it — say plainly that this machine does not allow it.")
    if not support.can_capture_screen:
        lines.append(
            "- You CANNOT see the screen in this session, for the same reason. "
            "Say so rather than describing anything.")
    if not support.can_focus_windows and support.can_control_input:
        lines.append(
            "- You cannot bring an already-running application to the front "
            "here; opening it starts another window instead.")
    return lines


def describe_for_user(support: Support) -> list[str]:
    """One line per note, for the activity log at startup."""
    return [f"SYS: {note}" for note in support.notes]


def _is_socket(path: str) -> bool:
    try:
        import stat
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def choose_qt_platform() -> str:
    """Choose the platform plugin Qt should use, before any window exists.

    Qt6 picks Wayland by itself when the session is Wayland. The trouble is
    the variable: a session (or a shell profile) that exports
    QT_QPA_PLATFORM=xcb makes the app run through XWayland for good — and
    XWayland is the path that cannot see the screen. So an inherited value
    is not trusted here.

    The order:
      1. MARKLX_QT_PLATFORM, when set, is a deliberate choice and wins.
      2. A QT_QPA_PLATFORM that already names wayland is kept as it is.
      3. A Wayland session gets "wayland;xcb" — Wayland first, XWayland as
         the fallback, which is what a desktop session sets for itself.

    Returns the platform set, "" when Qt's own choice is kept.
    """
    chosen = (os.environ.get("MARKLX_QT_PLATFORM") or "").strip()
    if chosen:
        os.environ["QT_QPA_PLATFORM"] = chosen
        return chosen
    current = (os.environ.get("QT_QPA_PLATFORM") or "").strip()
    if "wayland" in current:
        return ""
    if _linux_session() != "wayland":
        return ""
    os.environ["QT_QPA_PLATFORM"] = "wayland;xcb"
    return "wayland;xcb"


def choose_qt_audio_backend() -> str:
    """On Linux, point Qt Multimedia at the sound server this session really
    runs, before Qt picks one. Returns the backend set, "" when Qt's own
    choice is kept.

    Qt takes PipeWire whenever the PipeWire LIBRARY is installed — and many
    systems carry the library without running a PipeWire server (PulseAudio
    only, WSL, minimal desktops). There, Qt's PipeWire backend crashes the
    whole process (a segfault, nothing to catch) as soon as it lists the audio
    devices. So: a PipeWire server's socket is there → Qt's own choice; else a
    PulseAudio server → "pulseaudio"; else → "alsa". A QT_AUDIO_BACKEND the
    user set is never overridden.
    """
    if not sys.platform.startswith("linux") or os.environ.get("QT_AUDIO_BACKEND"):
        return ""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    remote = os.environ.get("PIPEWIRE_REMOTE") or "pipewire-0"
    if _is_socket(remote if os.path.isabs(remote) else os.path.join(run, remote)):
        return ""
    pulse = (os.environ.get("PULSE_SERVER") or "").strip()
    if pulse or _is_socket(os.path.join(run, "pulse", "native")):
        backend = "pulseaudio"
    else:
        backend = "alsa"
    os.environ["QT_AUDIO_BACKEND"] = backend
    return backend

"""
J4RV15 — one-time setup.

Installs the Python dependencies for THIS operating system only: the OS-specific
packages in requirements.txt carry `sys_platform` markers, so a macOS or Linux
user never pulls Windows-only libraries (and vice-versa). Then it fetches the
Playwright browsers needed for web automation (current-OS builds only).

Two things it deliberately does NOT install:
  * the optional local wake word ("Hey Jarvis") — one-click, opt-in, from
    ⚙ → WAKE WORD inside the app;
  * anything for the avatar — the holographic head renders in software on the
    PyQt6 and numpy already listed here. No GPU, no OpenGL, no extra packages.
"""
import platform
import subprocess
import sys
from pathlib import Path

OS = platform.system()  # "Windows" | "Darwin" | "Linux"
HERE = Path(__file__).resolve().parent

MIN_PY = (3, 11)        # hard floor: below this the syntax used here won't parse
MAX_PY = (3, 13)        # highest version this is actually tested on


def _run(label: str, args: list[str]) -> None:
    print(f"\n▶ {label}")
    subprocess.run(args, check=True)


def _remove_deprecated_pynvml() -> None:
    """Take the deprecated `pynvml` package out of this environment.

    Not a requirement, and not a failure: it is only there so the GPU meter
    does not fill the log with a deprecation warning. `nvidia-ml-py` provides
    the same `pynvml` module and is what requirements.txt now asks for.
    """
    print("\n▶ The deprecated pynvml package")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "uninstall", "-y", "pynvml"],
        capture_output=True, text=True)
    if result.returncode == 0:
        if "not installed" in (result.stdout or "").lower():
            print("  ✓ it was not installed here")
        else:
            print("  ✓ removed — its warning no longer fills the log")
    else:
        print("  ! it could not be removed; the GPU meter may still warn.")
        print(f"    {sys.executable} -m pip uninstall -y pynvml")


def _install_accessibility_bridge() -> None:
    """Put the AT-SPI bridge in this environment, if it can be put there.

    NOT A REQUIREMENT, AND NOT A FAILURE
        PyGObject compiles against the system's GObject-introspection
        headers, and no wheel exists for it. On a machine without
        libgirepository-2.0-dev the build fails — and that must not fail
        the install, because the bridge does not NEED this environment: it
        belongs to the system python on every desktop that ships GTK, and
        core/atspi.py looks for it there.

        So this is an attempt, not a requirement, and the report says
        plainly which of the two the app ends up with.
    """
    print("\n▶ The accessibility bridge (reading a window's controls by name)")

    # Already there? Then there is nothing to build, and saying so is
    # better than rebuilding it.
    try:
        import gi  # noqa: F401
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi  # noqa: F401
        print("   ✓ this environment can already reach AT-SPI")
        return
    except Exception:
        pass

    try:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "PyGObject>=3.50,<4"],
            check=True,
        )
        print("   ✓ PyGObject is installed — the assistant can read the "
              "controls of a window by name")
        return
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"   ⚠️  PyGObject could not be built here ({exc}).")

    # The system python is the normal answer, and it is usually already
    # there. Say what to do when it is not.
    for candidate in ("/usr/bin/python3",):
        if not Path(candidate).exists():
            continue
        try:
            result = subprocess.run(
                [candidate, "-c",
                 "import gi; gi.require_version('Atspi','2.0'); "
                 "from gi.repository import Atspi"],
                capture_output=True, timeout=15)
        except Exception:
            continue
        if result.returncode == 0:
            print(f"   ✓ the system python ({candidate}) has the bridge — "
                  f"that is the one the assistant will use")
            return
    print("   ⚠️  no AT-SPI bridge was found. The assistant will read the "
          "screen as a picture instead of by name.")
    print("      On Debian/Ubuntu:  sudo apt install python3-gi "
          "gir1.2-atspi-2.0")
    print("      On Arch:            sudo pacman -S python-gobject")


def _check_python() -> None:
    """Fail immediately and clearly rather than deep inside a pip resolver.

    A wrong interpreter is the single most common way this install goes sideways,
    and the error it produces on its own names a wheel, not the real problem.
    """
    v = sys.version_info[:2]
    if v > MAX_PY:
        # Newer is a warning, not a wall. Turning away someone who installed
        # today's Python is a worse first impression than a version that
        # turns out to work fine, and if a wheel really is missing pip says
        # so plainly.
        print(f"\n⚠️  Python {v[0]}.{v[1]} is newer than the "
              f"{MAX_PY[0]}.{MAX_PY[1]} this is tested on. Continuing — if a "
              f"package has no wheel yet, install Python "
              f"{MAX_PY[0]}.{MAX_PY[1]} and run setup with that.")
        return
    if v < MIN_PY:
        print(f"\n❌ Python {v[0]}.{v[1]} detected — J4RV15 needs at "
              f"least Python {MIN_PY[0]}.{MIN_PY[1]}.")
        print("   Install a supported version and run setup with it, e.g.:")
        print(f"     py -{MIN_PY[0]}.{MIN_PY[1]} setup.py        (Windows)")
        print(f"     python{MIN_PY[0]}.{MIN_PY[1]} setup.py      (macOS / Linux)")
        sys.exit(1)


def _check_assets() -> None:
    """The avatar's face is a shipped file; a truncated clone should say so."""
    face = HERE / "core" / "face_model.obj"
    if not face.exists() or face.stat().st_size < 4096:
        print(
            "\n⚠️  core/face_model.obj is missing or truncated — the avatar will "
            "fall back to the plain glowing core.\n"
            "    Re-clone the repository, or fetch that one file again."
        )


def main() -> None:
    print(f"⚙  J4RV15 setup — detected OS: {OS or 'unknown'}, "
          f"Python {sys.version_info[0]}.{sys.version_info[1]}")
    _check_python()

    # requirements.txt filters OS-specific extras by itself via pip markers.
    _run("Installing Python dependencies (OS-specific extras auto-filtered)…",
         [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])

    # The deprecated `pynvml` package installs a .pth that puts a finder at the
    # front of sys.meta_path, and that finder warns on every import of
    # `pynvml` — even when nvidia-ml-py, which provides the same module, is
    # installed alongside it. The warning lands in the log while the app is
    # running and reads as a failure to start. Removing the old package is
    # what actually silences it; installing the new one alone does not.
    _remove_deprecated_pynvml()

    # Chromium covers Chrome/Edge/Opera/Brave/Vivaldi; Firefox for Firefox.
    # (Safari automation additionally needs: python -m playwright install webkit)
    # Not fatal: these are a few hundred megabytes from a CDN that a corporate
    # network or a flaky connection can refuse, and everything except browser
    # automation works without them. Failing the whole install there would send
    # a user away from a working app.
    try:
        _run("Installing Playwright browsers (chromium + firefox)…",
             [sys.executable, "-m", "playwright", "install", "chromium", "firefox"])
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"\n⚠️  Playwright browsers were not installed ({e}).")
        print("    Everything except browser automation works. Retry later with:")
        print(f'    {sys.executable} -m playwright install chromium firefox')

    # ── The accessibility bridge (Linux) ──────────────────────────────────────
    # The assistant can act on a control BY NAME — the "Save" button — when
    # the platform publishes the window's controls. That needs the AT-SPI
    # bridge, and it comes in two shapes:
    #
    #   * the SYSTEM python, with `gi` and the Atspi typelib. Every desktop
    #     that ships GTK already has it, and it costs nothing to install.
    #   * THIS environment, with PyGObject and python3-pyatspi.
    #
    # PyGObject is a SOURCE package: it compiles against the system's
    # GObject-introspection headers, and no wheel exists for it. So it is
    # installed HERE, separately, and a failure is not a failure of the
    # install — the system bridge is there and the app finds it by itself.
    # Putting it in requirements.txt would break the whole install on every
    # machine without libgirepository-2.0-dev, for a feature that works
    # without it.
    if OS == "Linux":
        _install_accessibility_bridge()

    _check_assets()

    # ── OS-specific post-install notes ────────────────────────────────────────
    if OS == "Windows":
        try:
            import win32com.client  # noqa: F401
        except ImportError:
            postinstall = Path(sys.executable).parent / "Scripts" / "pywin32_postinstall.py"
            print(
                "\n⚠️  pywin32 did not register correctly — desktop-shortcut "
                "creation will use a slower fallback. To fix it, run:\n"
                f'    "{sys.executable}" -m pip install --force-reinstall pywin32\n'
                f'    "{sys.executable}" "{postinstall}" -install'
            )
    elif OS == "Linux":
        print(
            "\nℹ️  Linux note — a few voice-controlled OS actions shell out to "
            "native tools. Install the ones you'll use via your package manager:\n"
            "    • volume      → pulseaudio-utils   (pactl)\n"
            "    • brightness  → brightnessctl\n"
            "    • reminders   → systemd (systemd-run) or 'at'\n"
            "    • open URLs   → xdg-utils          (xdg-open)"
        )
    elif OS == "Darwin":
        print(
            "\nℹ️  macOS note — volume, brightness and reminders use the built-in "
            "'osascript' / LaunchAgents, so no extra tools are required.\n"
            "    For Safari automation only: python -m playwright install webkit"
        )

    print("\n✅ Setup complete!")
    print("   1) Launch it:  python main.py")
    print("   2) Paste your free Gemini API key when the setup screen appears.")
    print("   3) (Optional) Enable 'Hey Jarvis' from ⚙ → WAKE WORD.")


if __name__ == "__main__":
    main()

"""
core/paths.py — where Jarvis keeps its files, under the names plugins use.

    from core.paths import data_dir, data, resource, APP_ID

Plugins written for Torvis (the same plugin file runs in both) find their
storage through these names. Here they mean what Jarvis already does
everywhere else (memory/config_manager.get_base_dir): the project folder when
run from source, the folder beside the executable when packaged. Nothing moves:
this module only names the places that already exist.

TWO WAYS OF RUNNING, TWO PLACES FOR THE FILES
    Run from source, or installed for one user: the program lives in a folder
    the user owns, and writing beside the code is correct. `data_dir()` is the
    program folder, as it always was.

    Installed as a system package (Arch, Ubuntu): the code lives in
    `/usr/lib/j4rv15`, owned by root and read-only for the user who
    runs it. A program that writes there fails for everybody who is not root,
    and a program that runs as root owns the user's keys. So the package
    leaves a `.system-install` marker in the code folder, and when that marker
    is there the data moves to where the XDG specification says it belongs:

        configuration   $XDG_CONFIG_HOME/j4rv15   (the API key)
        data            $XDG_DATA_HOME/j4rv15    (memory, uploads)
        state           $XDG_STATE_HOME/j4rv15   (logs)
        cache           $XDG_CACHE_HOME/j4rv15   (disposable)
        runtime         $XDG_RUNTIME_DIR/j4rv15  (the lock)

    The files that were written before the switch are migrated once, on the
    first run, so an upgrade never loses the API key or the conversation.

Deliberately no override (Torvis reads ASSISTANT_DATA_DIR): every other module
here works out the same folder by itself, and a plugin writing somewhere else
than the settings it reads would be two installs in one. To test against a
clean install, test in a copy of the folder.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# The program's id: the scope its secrets are stored under in the OS keyring,
# and the name it puts in file names (".jarvis_profiles", "jarvis_screenshot.png").
APP_ID = "J4RV15"

# The ids this program had before. A secret stored under an older id still
# opens (core/oskey.py, core/secretstore.py), and the one that matters here is
# "Jarvis": the fork inherited that id, and the keyring entry made under it is
# still the one holding the API key. Dropping it from this tuple would orphan
# that entry, and the app would ask the user for a key it already has.
LEGACY_APP_IDS: tuple[str, ...] = ("Jarvis",)

_SOURCE_ROOT = Path(__file__).resolve().parent.parent

# The marker the system package leaves in the code folder. Its presence is
# what says "the code is read-only; the data lives in the XDG directories".
SYSTEM_MARKER = ".system-install"

# The name of the data folder under the XDG directories. Not APP_ID: this is
# the product's name on disk, and the product is called J4RV15.
PRODUCT = "j4rv15"


def is_compiled() -> bool:
    """True inside a frozen build (PyInstaller, Nuitka)."""
    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """The folder the program itself is in."""
    return Path(sys.executable).parent if is_compiled() else _SOURCE_ROOT


def is_system_install() -> bool:
    """True when the program was installed as a system package.

    The marker file is written by the packaging. Its absence means the
    program runs from a source tree or a user-local install, where writing
    beside the code is what has always happened and what the plugins expect.
    """
    try:
        return (app_dir() / SYSTEM_MARKER).is_file()
    except OSError:
        return False


def _xdg(variable: str, fallback: str) -> Path:
    """An XDG base directory, with the specification's fallback."""
    raw = os.environ.get(variable, "").strip()
    if raw and raw.startswith("/"):
        return Path(raw)
    return Path.home() / fallback


def data_dir() -> Path:
    """The folder the program writes to — where memory/ and uploads/ are."""
    if is_system_install():
        return _xdg("XDG_DATA_HOME", ".local/share") / PRODUCT
    return app_dir()


def config_dir() -> Path:
    """The folder the settings live in — the one holding the API key."""
    if is_system_install():
        return _xdg("XDG_CONFIG_HOME", ".config") / PRODUCT
    return data_dir() / "config"


def state_dir() -> Path:
    """The folder for things that persist between runs but are not settings."""
    if is_system_install():
        return _xdg("XDG_STATE_HOME", ".local/state") / PRODUCT
    return data_dir()


def cache_dir() -> Path:
    """The folder for things that can be thrown away at any time."""
    if is_system_install():
        return _xdg("XDG_CACHE_HOME", ".cache") / PRODUCT
    return data_dir()


def runtime_dir() -> Path:
    """The folder for things that belong to this run only (the lock)."""
    raw = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    base = Path(raw) if raw and raw.startswith("/") else Path("/tmp")
    return base / PRODUCT


def resource(*parts: str) -> Path:
    """A file that ships with the program, e.g. resource("models", "face", "x.onnx").

    The system package keeps the models and the translations in
    `/usr/share/j4rv15`, apart from the code, so that the code folder
    stays small and the data can be a package of its own.
    """
    if getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS).joinpath(*parts)
    if is_system_install():
        shared = Path("/usr/share") / PRODUCT
        candidate = shared.joinpath(*parts)
        if candidate.exists():
            return candidate
    return _SOURCE_ROOT.joinpath(*parts)


def data(*parts: str) -> Path:
    """A path under data_dir(). The parent folder is NOT created."""
    return data_dir().joinpath(*parts)


def memory_dir() -> Path:
    return data("memory")


def api_keys_file() -> Path:
    """config/api_keys.json — the settings file every module reads."""
    return config_dir() / "api_keys.json"


def migrate_system_data() -> list[str]:
    """Move the files written before the switch to the XDG directories.

    Only ever called in a system install, and only when the new place is
    empty: a file that already exists on the new side is never overwritten,
    because it is the newer one. Returns what was moved, for the log.
    """
    if not is_system_install():
        return []
    moved: list[str] = []
    pairs = (
        (app_dir() / "config", config_dir()),
        (app_dir() / "memory", data_dir() / "memory"),
        (app_dir() / "uploads", data_dir() / "uploads"),
        (app_dir() / "providers" / "voices", data_dir() / "providers" / "voices"),
        (app_dir() / "cloud_state", data_dir() / "cloud_state"),
    )
    for old, new in pairs:
        if not old.is_dir():
            continue
        try:
            new.mkdir(parents=True, exist_ok=True)
            for item in old.iterdir():
                target = new / item.name
                if target.exists():
                    continue
                item.rename(target)
                moved.append(str(target))
        except OSError:
            continue
    return moved


def pip_install_argv(*packages: str) -> list[str] | None:
    """argv that installs packages for this program, or None in a frozen build."""
    if is_compiled():
        return None
    return [sys.executable, "-m", "pip", "install", *packages]


def missing_hint(package: str) -> str:
    """One sentence on how to get a missing package."""
    if is_compiled():
        return f"This version of the app does not include '{package}'."
    return f"Install it with: pip install {package}"


def user_python() -> str | None:
    """A Python for running the user's own code: this one from source, else
    whatever is on PATH (never the Microsoft Store placeholder)."""
    if not is_compiled():
        return sys.executable
    import shutil
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found and "WindowsApps" not in found:
            return found
    return None

"""
tools/install_j4rv15.py — install J4RV15 on this machine.

    python tools/install_j4rv15.py --dry-run     # show every step, change nothing
    python tools/install_j4rv15.py               # install
    python tools/install_j4rv15.py --check       # check what is installed, change nothing
    python tools/install_j4rv15.py --uninstall   # take it away again

WHAT IT DOES
    1. Copies the project into ~/.local/share/J4RV15/app — the same
       clean copy tools/make_release.py makes: no API keys, no conversation
       history, no logs, no voiceprints, no caches. The installed app creates
       those for itself, on this machine, the first time it runs.
    2. Builds a virtual environment beside it with the project's own
       dependencies (setup.py) and its own interpreter (Python 3.13).
    3. Writes a launcher, a desktop entry, an autostart switch, an icon, an
       uninstaller and a diagnostic script.
    4. Verifies the result and prints what to run next.

WHY A SEPARATE FOLDER FROM THE OTHER JARVIS
    This project and JARVIS CyberBot are two different assistants that happen
    to share a name and a creator. They get separate folders, separate
    virtual environments, separate desktop entries and separate autostart
    entries, so neither can break the other and neither can be mistaken for
    the other. Nothing here reads, writes or stops anything of CyberBot's.

THE THREE THINGS THAT USED TO GO WRONG
    They are the reason this file is shaped the way it is.

    A RUNNING INSTANCE. The app holds the microphone and, while it runs, it
    writes the API key and the memory back to disk. An install performed
    underneath a running instance therefore moves the folder the process is
    writing to — and every write the old process makes afterwards lands in
    the copy that was moved aside, where the new one will never see it. The
    symptom is an upgrade that "loses" the key and the conversation history.
    So an install now refuses to run while an instance is up, and says how to
    stop it.

    THE BACKUPS THAT PILE UP. Every install keeps the previous copy, moved
    aside with a timestamp. That is what makes an upgrade reversible, and it
    is also how the folder grew to a gigabyte and more. The old copies are
    now pruned after a successful install, keeping the two most recent.

    TWO INSTANCES. Two starts mean two microphones and two of everything
    else, and the second one fails in a way that looks like a broken audio
    device. The launcher takes a lock, so the second start says so and stops.

WAYLAND
    The launcher clears QT_QPA_PLATFORM before starting the app. A shell
    profile that exports QT_QPA_PLATFORM=xcb is the trap here: it makes the
    app run through XWayland for good, and XWayland is the path that cannot
    see the screen. Set J4RV15_QT_PLATFORM to choose a platform deliberately.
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

from core import app_process  # noqa: E402  (needs ROOT on the path first)
from core import release_files  # noqa: E402  (needs ROOT on the path first)

APP_NAME = "J4RV15"
PREFIX_DEFAULT = Path.home() / ".local" / "share" / "J4RV15"
DESKTOP_DIR = Path.home() / ".local" / "share" / "applications"
AUTOSTART_DIR = Path.home() / ".config" / "autostart"
# A systemd USER unit belongs to the person who logged in, and this is where
# systemd --user looks for it. A user install has no business writing to
# /usr: the distro package ships the same unit there.
USER_UNIT_DIR = Path.home() / ".config" / "systemd" / "user"
YDO_UNIT_NAME = "ydotoold.service"
DESKTOP_FILE = "j4rv15.desktop"
# Where a command the user types lives. XDG_BIN_HOME is the standard place
# for it; ~/.local/bin is the fallback and is on PATH on this machine.
BIN_DIR = Path(os.environ.get("XDG_BIN_HOME") or (Path.home() / ".local" / "bin"))
COMMAND_NAME = "j4rv15"
PYTHON_VERSION = "3.13"
BACKUPS_KEPT = 2          # how many old copies stay on disk
WM_CLASS = "j4rv15"  # what the window calls itself, in the compositor


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def say(text: str) -> None:
    print(text, flush=True)


def step(text: str) -> None:
    say(f"\n▶ {text}")


def ok(text: str) -> None:
    say(f"  ✓ {text}")


def warn(text: str) -> None:
    say(f"  ! {text}")


def fail(text: str) -> None:
    say(f"  ✗ {text}")


def run(cmd: list[str], cwd: Path | None = None, check: bool = True,
        capture: bool = True) -> subprocess.CompletedProcess:
    """Run a command, never letting a failure pass silently."""
    result = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                            capture_output=capture, text=True,
                            errors="replace")
    if check and result.returncode != 0:
        out = (result.stdout or "") + (result.stderr or "")
        raise RuntimeError(f"{' '.join(cmd[:3])}… exited with {result.returncode}\n{out[-2000:]}")
    return result


def fill(template: str, **values: str) -> str:
    """Put the values into a script template.

    The templates are shell scripts, and shell scripts are full of ${...}
    and {} — so a format() call would need every one of them doubled and
    would break the moment somebody writes a brace. Plain tokens are used
    instead, and they are replaced once, by name.
    """
    out = template
    for key, value in values.items():
        out = out.replace(f"__{key.upper()}__", value)
    return out


# ---------------------------------------------------------------------------
# 0. Is it running?
# ---------------------------------------------------------------------------
def running_instances(prefix: Path) -> list[int]:
    """The PIDs of the J4RV15 instances running from THIS prefix.

    The answer lives in core/app_process.py, because the "j4rv15"
    command asks the same question of the same processes and two copies of
    one answer drift apart — and a wrong answer here means stopping a live
    session that belongs to somebody else.
    """
    return app_process.running_instances(prefix)


def check_not_running(prefix: Path, dry: bool) -> bool:
    """Refuse to install over a running app. Returns True when it is fine."""
    pids = running_instances(prefix)
    if not pids:
        return True
    step("Looking for a running instance")
    for pid in pids:
        fail(f"J4RV15 is running (pid {pid})")
    fail("an install now would move the folder that process is writing to, "
         "and everything it writes afterwards would land in the copy that was "
         "moved aside")
    say("")
    say("  stop it first, then install again:")
    say(f"    pkill -f '{prefix}/venv/bin/.*main.py'")
    if not dry:
        say("")
        say("  (nothing was changed)")
    return False


# ---------------------------------------------------------------------------
# 1. The app copy
# ---------------------------------------------------------------------------
# The user's own data, by the project's own list. Everything .gitignore
# calls private is what must survive an upgrade: the API key, the
# conversation history, the learned habits, the voiceprints, the voices.
def preserve_user_data(old: Path, new: Path) -> int:
    """Carry the user's own data from the old copy into the new one.

    WHY THIS IS NOT OPTIONAL
        The app folder is replaced wholesale on every upgrade, and the user's
        API key, conversation history, learned habits and voiceprints live
        INSIDE it. Copying the program over the top would keep them, but
        replacing the folder would take them away — and an upgrade that
        silently costs the user their key and their memory is not an upgrade.

        What is carried over is exactly what the project's own .gitignore
        declares private: the same list that decides what may be published.
    """
    if not old.is_dir():
        return 0
    rules = []
    try:
        sys.path.insert(0, str(ROOT))
        from core import release_files
        rules = release_files.read_rules(ROOT / ".gitignore")
    except Exception as e:
        # AN UPGRADE THAT SILENTLY COSTS THE USER THEIR KEY AND THEIR MEMORY
        #     IS NOT AN UPGRADE.
        #     The rules come from the project's own .gitignore, and a failure
        #     to read them used to mean "no rules", which meant "nothing is
        #     private", which meant "nothing is carried over" — silently. The
        #     failure is said out loud and the private folders are carried
        #     over by name instead.
        print(f"[install] the .gitignore rules could not be read ({e}); the "
              f"private folders are being carried over by name")
        rules = []
    moved = 0
    for path in old.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(old).as_posix()
        if rules:
            if not release_files.is_ignored(rel, rules):
                continue
        elif not _is_private_by_name(rel):
            continue
        target = new / rel
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        moved += 1
    return moved


def _is_private_by_name(rel: str) -> bool:
    """Is this path one of the things the project keeps private?

    The fallback for when the .gitignore cannot be read. It errs towards
    keeping the file: an upgrade that carries one file too many is a
    nuisance, and one that carries none of them is the loss of the user's
    key and their memory.
    """
    head = rel.split("/", 1)[0]
    # logs/ holds what the assistant wrote for this user — the recorded room
    # the echo canceller is tuned with (barge_in.record). An upgrade that
    # threw it away would throw away the tuning.
    if head in ("memory", "cloud_state", "logs"):
        return True
    return rel.startswith(("config/api_keys.json", "config/certs/",
                            "config/whatsapp_web/", "config/project_briefs/"))


def copy_app(dest: Path, dry: bool) -> int:
    """The clean copy of the project into <prefix>/app."""
    files = release_files.publishable_files(ROOT)
    if dry:
        say(f"  would copy {len(files)} files into {dest}")
        return len(files)
    previous = None
    if dest.exists():
        # Never delete: the old copy is moved aside, with a timestamp, so a
        # bad install can be undone by moving it back — and so the user's own
        # data can be carried over from it.
        previous = dest.with_name(f"app.bak.{int(time.time())}")
        dest.rename(previous)
        ok(f"previous copy moved aside to {previous.name}")
    dest.mkdir(parents=True, exist_ok=True)
    for rel in files:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    if previous is not None:
        kept = preserve_user_data(previous, dest)
        if kept:
            ok(f"{kept} file(s) of yours carried over (the key, the memory, the voices)")
    return len(files)


def prune_backups(prefix: Path, keep: int = BACKUPS_KEPT, dry: bool = False) -> int:
    """Keep only the newest few copies. The old ones are just disk.

    The copy that was moved aside a moment ago is the newest and is always
    kept — it is the way back if this install is worse than the last one.
    """
    backups = sorted(prefix.glob("app.bak.*"), key=lambda p: p.name, reverse=True)
    removed = 0
    for old in backups[max(0, keep):]:
        size = sum(f.stat().st_size for f in old.rglob("*") if f.is_file())
        if dry:
            say(f"  would remove {old.name} ({size / 1_048_576:.0f} MB)")
            removed += 1
            continue
        shutil.rmtree(old, ignore_errors=True)
        ok(f"old copy removed: {old.name} ({size / 1_048_576:.0f} MB)")
        removed += 1
    return removed


# ---------------------------------------------------------------------------
# 2. The virtual environment
# ---------------------------------------------------------------------------
def find_uv() -> str | None:
    return shutil.which("uv")


def build_venv(venv: Path, app: Path, dry: bool) -> str:
    """A virtual environment with the project's dependencies. Returns the python."""
    python = venv / "bin" / "python"
    uv = find_uv()
    if venv.exists() and python.is_file():
        ok(f"virtual environment already there ({python})")
    else:
        if dry:
            say(f"  would create {venv} with Python {PYTHON_VERSION}")
            return str(python)
        step(f"Creating the virtual environment (Python {PYTHON_VERSION})")
        if uv:
            run([uv, "venv", "--seed", "--python", PYTHON_VERSION, str(venv)])
        else:
            base = shutil.which(f"python{PYTHON_VERSION}") or sys.executable
            run([base, "-m", "venv", str(venv)])
        if not python.is_file():
            raise RuntimeError(f"the virtual environment has no python at {python}")
        ok(f"virtual environment ready ({python})")

    if dry:
        say(f"  would run {python} {app / 'setup.py'}")
        return str(python)

    step("Installing the dependencies (setup.py)")
    # The INSTALLED copy runs its own setup.py, so a missing file in the copy
    # is found here and not on the user's first run.
    result = run([str(python), str(app / "setup.py")], check=False, capture=False)
    if result.returncode != 0:
        raise RuntimeError("setup.py failed — the install is incomplete")
    ok("dependencies installed")
    return str(python)


# ---------------------------------------------------------------------------
# 2b. The interpreter's own name, and the runtime it stands on
# ---------------------------------------------------------------------------
def _read_pyvenv_home(cfg: Path) -> str | None:
    """The 'home' line of a pyvenv.cfg — where the base interpreter lives."""
    try:
        for line in cfg.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("home"):
                _, _, value = line.partition("=")
                return value.strip()
    except OSError:
        pass
    return None


def own_python_runtime(prefix: Path, venv: Path, dry: bool) -> str | None:
    """Give J4RV15 its own copy of the Python runtime.

    WHY
        The virtual environment was created against the portable CPython that
        the OTHER assistant brought along — JARVIS CyberBot keeps one in its
        own folder, and this venv's pyvenv.cfg points straight at it. A venv
        built on another program's files is a loan: when that program is
        uninstalled, this one stops finding its standard library, and it
        stops at exactly the moment the user was tidying up.

    WHAT
        The runtime is COPIED into "$PREFIX/python/" and pyvenv.cfg is
        rewritten to point at the copy. The other assistant's files are only
        read — nothing of theirs is moved, edited or removed.

    WHY IT MATTERS FOR THE WINDOW, TOO
        The copy is what makes the next step possible: the interpreter is
        hard-linked under the app's own name, and a hard link can only be
        made between two files on the same disk. The copy is inside this
        install, so the link always works.
    """
    cfg = venv / "pyvenv.cfg"
    home = _read_pyvenv_home(cfg)
    if not home:
        warn("the virtual environment has no pyvenv.cfg — the runtime stays where it is")
        return None
    home_path = Path(home)
    if not home_path.is_absolute():
        home_path = (venv / home_path).resolve()
    try:
        runtime = home_path.resolve().parent          # the folder that holds bin/
    except OSError:
        return None
    if not runtime.is_dir():
        warn(f"the interpreter's home ({home}) is not there — the runtime stays where it is")
        return None
    if str(runtime).startswith(str(prefix)):
        ok(f"the runtime is already this install's own ({runtime})")
        return str(runtime)

    target = prefix / "python" / runtime.name
    if dry:
        say(f"  would copy the Python runtime to {target}")
        return None
    step("Giving the install its own Python runtime")
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(runtime, target, symlinks=True)
        ok(f"runtime copied: {target}")
    else:
        ok(f"runtime already copied: {target}")

    # The venv now stands on the copy.
    try:
        text = cfg.read_text(encoding="utf-8")
        lines = []
        for line in text.splitlines():
            if line.strip().startswith("home"):
                lines.append(f"home = {target / 'bin'}")
            else:
                lines.append(line)
        cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as e:
        warn(f"the virtual environment's pyvenv.cfg could not be rewritten: {e}")
        return str(target)

    # The venv's own python names are links into the old runtime. They are
    # repointed at the copy so that "$PREFIX/venv/bin/python" also stands on
    # this install and not on the other one.
    for name in ("python", "python3", f"python{PYTHON_VERSION}"):
        link = venv / "bin" / name
        source = target / "bin" / f"python{PYTHON_VERSION}"
        if not source.exists():
            continue
        try:
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(source)
        except OSError as e:
            warn(f"{link} could not be repointed: {e}")
    ok(f"the environment now stands on {target}")
    return str(target)


def named_interpreter(venv: Path, runtime: str | None, dry: bool) -> Path | None:
    """Give the interpreter the app's own name, so the window has one.

    WHY
        On Wayland the compositor shows a window under the APPLICATION ID the
        client declares, and Qt derives that id from the NAME OF THE
        EXECUTABLE — with the last dot-suffix removed. Run through
        "python3.13" the assistant announced itself as "python3", and every
        launcher on the desktop grouped it with the other Python programs.

    WHY NOT THE OBVIOUS WAYS
        QGuiApplication.setDesktopFileName() does change the id — but only if
        it is called after the QApplication exists, which is too late: the
        connection to the compositor is already open, and the portal then
        complains that the connection is "already associated with an
        application ID". QCoreApplication.setApplicationName() changes no id
        at all. Naming the executable changes it at the source, where the
        compositor, the portal and the X11 WM_CLASS all read the same truth.

    HOW
        A HARD LINK, not a copy and not a symlink. A symlink is resolved by
        the kernel, so /proc/self/exe — and therefore the name the compositor
        sees — would still be the old one. A hard link keeps the name.
    """
    target = venv / "bin" / WM_CLASS
    source = None
    if runtime:
        candidate = Path(runtime) / "bin" / f"python{PYTHON_VERSION}"
        if candidate.exists():
            source = candidate
    if source is None:
        python = venv / "bin" / "python"
        try:
            source = python.resolve()
        except OSError:
            source = None
    if source is None or not source.exists():
        warn("the interpreter could not be located — the window will keep the "
             "name of the python binary")
        return None
    if dry:
        say(f"  would name the interpreter {target}")
        return target
    if target.exists() or target.is_symlink():
        try:
            if target.stat().st_ino == source.stat().st_ino:
                ok(f"the interpreter is already named {target.name}")
                return target
        except OSError:
            pass
        try:
            target.unlink()
        except OSError as e:
            warn(f"{target} could not be replaced: {e}")
            return None
    try:
        os.link(source, target)
    except OSError as e:
        warn(f"the interpreter could not be named {target.name}: {e}")
        return None
    try:
        target.chmod(0o755)
    except OSError:
        pass
    ok(f"the interpreter is now {target} (the window will carry that name)")
    return target


# ---------------------------------------------------------------------------
# 3. The files the desktop needs
# ---------------------------------------------------------------------------
LAUNCHER = """#!/usr/bin/env bash
# __APP__ — launcher
#
# Started from the desktop entry or from the autostart entry. Three things it
# does that a bare "python main.py" does not:
#
#   * it uses the virtual environment beside it, not the system's python;
#   * it clears QT_QPA_PLATFORM;
#   * it takes a lock, so a second start does not fight the first one for
#     the microphone.
#
# THE QT_QPA_PLATFORM TRAP
#   A shell profile that exports QT_QPA_PLATFORM=xcb makes every program
#   started from that shell run through XWayland — including this one, and
#   including on a Wayland session where XWayland is the path that cannot see
#   the screen. So the variable is cleared here, and J4RV15_QT_PLATFORM is
#   honoured when the user wants a platform on purpose.
#
# ONE INSTANCE ONLY
#   Two of them would mean two microphones, two voice pipelines and two
#   writers for the same memory file. The lock makes the second one say so
#   and stop, which is a much better failure than a device that is busy.
#
# THE INTERPRETER'S NAME
#   On Wayland the compositor shows a window under the APPLICATION ID the
#   client declares, and Qt takes that id from the name of the executable.
#   Started through "python3" the assistant was listed as "python3" and
#   grouped with every other Python program in the launcher. The installer
#   hard-links the interpreter under the app's own name; this runs that one,
#   and falls back to the plain python when it is not there.
set -u

PREFIX="__PREFIX__"
APP="$PREFIX/app"
VENV="$PREFIX/venv"
LOG="$PREFIX/j4rv15.log"

if [ -n "${J4RV15_QT_PLATFORM:-}" ]; then
    export QT_QPA_PLATFORM="$J4RV15_QT_PLATFORM"
else
    unset QT_QPA_PLATFORM
fi

# The app's own tools first (hyprctl, grim, wl-copy … are found on PATH
# anyway; this only puts the venv's bin in front).
export PATH="$VENV/bin:$PATH"

mkdir -p "$PREFIX" || exit 1

# The lock. flock is in util-linux, which every Linux has; without it the
# app still starts, it just loses the guarantee.
if command -v flock >/dev/null 2>&1; then
    exec 9>"$PREFIX/.running.lock"
    if ! flock -n 9; then
        echo "__APP__ is already running." >&2
        exit 0
    fi
fi

cd "$APP" || { echo "the app folder is missing: $APP" >&2; exit 1; }

PY="$VENV/bin/j4rv15"
[ -x "$PY" ] || PY="$VENV/bin/python"

# THE LOG IS THIS SESSION'S LOG
#   The log is appended to, so a traceback from three sessions ago sits at the
#   top of the file and looks like the assistant is broken now. Each start
#   moves the old log aside and keeps one of them, so what is in the log is
#   what happened in this session.
if [ -f "$LOG" ] && [ ! -t 1 ]; then
    mv -f "$LOG" "$LOG.1" 2>/dev/null || true
fi

# From a terminal the output goes to the terminal; started from the desktop
# there is no terminal, so it goes to the log — where diagnostico.sh and the
# user can find it. -u is there because Python buffers a file, and a log
# that only appears when the app exits is not a log.
if [ -t 1 ]; then
    exec "$PY" -u main.py "$@"
else
    exec "$PY" -u main.py "$@" >>"$LOG" 2>&1
fi
"""

COMMAND = """#!/usr/bin/env bash
# __APP__ — the command: j4rv15 --start | --stop | --restart | --status
#
# WHY A COMMAND AND NOT AN ALIAS
#   An alias cannot take arguments: it can start the assistant, but it
#   cannot stop it. A shell function would only exist in the shell that
#   defined it. This is a real program on the PATH, so it works in every
#   terminal, in a script and from systemd.
#
# WHY THE INSTALL PATH IS WRITTEN IN
#   The install moves when it is upgraded, and the command has to keep
#   working after that. So the prefix is written in here once, and the rest
#   is read from it at run time.
set -u

PREFIX="__PREFIX__"
PY="$PREFIX/venv/bin/python"
[ -x "$PY" ] || PY="$PREFIX/venv/bin/j4rv15"
if [ ! -x "$PY" ]; then
    echo "j4rv15: there is no interpreter in $PREFIX/venv/bin." >&2
    exit 1
fi

exec "$PY" "$PREFIX/app/tools/j4rv15.py" "$@"
"""

UNINSTALLER = """#!/usr/bin/env bash
# __APP__ — uninstall
#
# Removes what the installer wrote and nothing else: the desktop entry, the
# autostart entry and the icon. The app folder, the virtual environment and
# the Python runtime are MOVED ASIDE, not deleted, so a mistake is a move
# away from being undone. Nothing of JARVIS CyberBot is touched: that is a
# different assistant with a different folder.
#
#   --keep-data    only remove the entries, keep everything else
#   --purge        remove the entries and the moved-aside folders too
set -u

PREFIX="__PREFIX__"
APPS="$HOME/.local/share/applications"
AUTOSTART="$HOME/.config/autostart"
COMMAND="__COMMAND_PATH__"

if [ "${1:-}" = "--keep-data" ]; then
    rm -f "$APPS/__DESKTOP__" "$AUTOSTART/__DESKTOP__" "$PREFIX/autostart/__DESKTOP__" "$COMMAND"
    echo "entries removed; $PREFIX/app and its data kept."
    exit 0
fi

STAMP=$(date +%s)
for what in app venv python; do
    if [ -e "$PREFIX/$what" ]; then
        mv "$PREFIX/$what" "$PREFIX/$what.removed.$STAMP"
        echo "the $what folder was moved aside to $PREFIX/$what.removed.$STAMP"
    fi
done
rm -f "$APPS/__DESKTOP__" "$AUTOSTART/__DESKTOP__" "$PREFIX/autostart/__DESKTOP__"
rm -f "$PREFIX/__ICON__" "$COMMAND"

# The mouse button's daemon goes with it: it is installed for the assistant,
# and it is the assistant's user unit.
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now ydotoold.service 2>/dev/null || true
fi
rm -f "$HOME/.config/systemd/user/ydotoold.service"

if [ "${1:-}" = "--purge" ]; then
    for what in "$PREFIX"/app.removed.* "$PREFIX"/venv.removed.* "$PREFIX"/python.removed.* "$PREFIX"/app.bak.*; do
        [ -e "$what" ] && rm -rf "$what"
    done
    echo "the moved-aside folders were deleted."
fi

echo "__APP__ was removed. The folder $PREFIX was left in place."
"""

DIAGNOSTIC = """#!/usr/bin/env bash
# __APP__ — what is installed, and does it work?
set -u
PREFIX="__PREFIX__"
echo "== __APP__ =="
echo "prefix:   $PREFIX"
echo "app:      $([ -d "$PREFIX/app" ] && echo present || echo MISSING)"
echo "venv:     $([ -x "$PREFIX/venv/bin/python" ] && echo present || echo MISSING)"
echo "runtime:  $([ -d "$PREFIX/python" ] && echo "own copy ($PREFIX/python)" || echo "borrowed from elsewhere")"
echo "named py: $([ -x "$PREFIX/venv/bin/__WMCLASS__" ] && echo present || echo MISSING)"
echo "launcher: $([ -x "$PREFIX/__LAUNCHER__" ] && echo present || echo MISSING)"
echo "entry:    $([ -f "$HOME/.local/share/applications/__DESKTOP__" ] && echo present || echo MISSING)"
echo "command:  $([ -x "__COMMAND_PATH__" ] && echo "__COMMAND_PATH__" || echo MISSING)"
echo "autostart:$([ -f "$HOME/.config/autostart/__DESKTOP__" ] && echo "ON" || echo "off (kept in $PREFIX/autostart)")"
echo "log:      $([ -f "$PREFIX/j4rv15.log" ] && echo "$PREFIX/j4rv15.log ($(wc -l < "$PREFIX/j4rv15.log") lines)" || echo none)"
echo
echo "== session =="
echo "desktop:  ${XDG_CURRENT_DESKTOP:-?}"
echo "session:  ${XDG_SESSION_TYPE:-?}  (wayland=${WAYLAND_DISPLAY:-no}  x11=${DISPLAY:-no})"
echo "qt:       ${QT_QPA_PLATFORM:-unset}"
echo
echo "== the tools a Wayland session needs =="
for tool in grim slurp hyprctl wtype ydotool wl-copy; do
    printf "%-9s %s\\n" "$tool" "$(command -v "$tool" || echo MISSING)"
done
echo
echo "== the app's own answer =="
PY="$PREFIX/venv/bin/__WMCLASS__"
[ -x "$PY" ] || PY="$PREFIX/venv/bin/python"
if [ -x "$PY" ]; then
    cd "$PREFIX/app" && "$PY" -c "
import sys
from core import platform_support
s = platform_support.detect()
print('system      :', s.os_name)
print('input       :', s.can_control_input)
print('capture     :', s.can_capture_screen)
print('focus       :', s.can_focus_windows)
print('runtime     :', sys.base_prefix)
for n in s.notes:
    print('note        :', n)
"
    echo
    echo "plugins:    $(ls "$PREFIX/app/plugins"/*.py 2>/dev/null | grep -cv '/_')"
    echo "window id:  $(hyprctl clients -j 2>/dev/null | grep -c '\"class\": \"__WMCLASS__\"' || echo 0) window(s) named __WMCLASS__"
else
    echo "no virtual environment — nothing to ask"
fi
"""

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Version=1.0
Name=__NAME__
GenericName=Assistente de voz
Comment=__NAME__ — assistente de voz, janela e memória local
Exec=__LAUNCHER__
Path=__APP__
Icon=__ICON__
Terminal=false
Categories=Utility;
Keywords=voice;assistant;jarvis;mark;
StartupNotify=true
StartupWMClass=__WMCLASS__
X-GNOME-UsesNotifications=true
"""

AUTOSTART_ENTRY = """[Desktop Entry]
Type=Application
Version=1.0
Name=__NAME__
Comment=__NAME__ — arranca com a sessão, em espera
Exec=env J4RV15_STANDBY=1 __LAUNCHER__
Icon=__ICON__
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
"""

# The switch that turns the autostart on and off. Kept in the install folder
# so the entry can be put back exactly as it was, and so that "is it on?"
# has an answer that does not involve guessing.
TOGGLE = """#!/usr/bin/env bash
# __APP__ — automatic start: on, off, or what is it now?
#
#     __SCRIPT__ ligar      start with the session
#     __SCRIPT__ desligar   do not start with the session
#     __SCRIPT__ estado     just tell me
set -u
PREFIX="__PREFIX__"
ENTRY="$HOME/.config/autostart/__DESKTOP__"
KEPT="$PREFIX/autostart/__DESKTOP__"

case "${1:-estado}" in
    ligar)
        mkdir -p "$HOME/.config/autostart" "$PREFIX/autostart"
        if [ -f "$KEPT" ]; then
            cp "$KEPT" "$ENTRY"
        else
            cat > "$ENTRY" <<'EOF'
[Desktop Entry]
Type=Application
Version=1.0
Name=__NAME__
Comment=__NAME__ — arranca com a sessão, em espera
Exec=env J4RV15_STANDBY=1 __LAUNCHER__
Icon=__ICON__
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF
        fi
        echo "the automatic start is ON."
        ;;
    desligar)
        if [ -f "$ENTRY" ]; then
            mkdir -p "$PREFIX/autostart"
            mv "$ENTRY" "$KEPT"
            echo "the automatic start is OFF (the entry was kept in $PREFIX/autostart)."
        else
            echo "the automatic start was already OFF."
        fi
        ;;
    estado)
        if [ -f "$ENTRY" ]; then
            echo "the automatic start is ON  ($ENTRY)"
        else
            echo "the automatic start is OFF."
        fi
        ;;
    *)
        echo "usage: $0 ligar | desligar | estado" >&2
        exit 2
        ;;
esac
"""


def write_launcher(prefix: Path, dry: bool) -> Path:
    path = prefix / "j4rv15.sh"
    if dry:
        say(f"  would write {path}")
        return path
    path.write_text(fill(LAUNCHER, app=APP_NAME, prefix=str(prefix)),
                    encoding="utf-8")
    path.chmod(0o755)
    ok(f"launcher: {path}")
    return path


def write_icon(prefix: Path, python: str, dry: bool) -> Path | None:
    """A PNG icon, taken from the project's own .ico."""
    src = ROOT / "config" / "j4rv15.ico"
    dst = prefix / "j4rv15.png"
    if not src.is_file():
        warn("no config/j4rv15.ico — no icon")
        return None
    if dry:
        say(f"  would write {dst}")
        return dst
    try:
        run([python, "-c",
             f"from PIL import Image; im=Image.open({str(src)!r}); "
             f"im.convert('RGBA').save({str(dst)!r})"])
    except Exception as e:
        warn(f"the icon could not be converted ({e}) — using the .ico")
        shutil.copy2(src, prefix / "j4rv15.ico")
        return prefix / "j4rv15.ico"
    ok(f"icon: {dst}")
    return dst


def write_desktop(prefix: Path, icon: Path | None, dry: bool) -> Path:
    body = fill(DESKTOP_ENTRY, name=APP_NAME,
                launcher=str(prefix / "j4rv15.sh"), app=str(prefix / "app"),
                icon=str(icon or (prefix / "j4rv15.ico")), wmclass=WM_CLASS)
    if dry:
        say(f"  would write {DESKTOP_DIR / DESKTOP_FILE}")
        return DESKTOP_DIR / DESKTOP_FILE
    DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    (DESKTOP_DIR / DESKTOP_FILE).write_text(body, encoding="utf-8")
    ok(f"desktop entry: {DESKTOP_DIR / DESKTOP_FILE}")
    return DESKTOP_DIR / DESKTOP_FILE


def write_autostart(prefix: Path, icon: Path | None, dry: bool) -> Path:
    body = fill(AUTOSTART_ENTRY, name=APP_NAME,
                launcher=str(prefix / "j4rv15.sh"),
                icon=str(icon or (prefix / "j4rv15.ico")))
    if dry:
        say(f"  would write {AUTOSTART_DIR / DESKTOP_FILE}")
        return AUTOSTART_DIR / DESKTOP_FILE
    AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
    (AUTOSTART_DIR / DESKTOP_FILE).write_text(body, encoding="utf-8")
    ok(f"autostart entry: {AUTOSTART_DIR / DESKTOP_FILE}")
    return AUTOSTART_DIR / DESKTOP_FILE


def disable_autostart(prefix: Path, dry: bool) -> None:
    """Take the autostart entry out of the session, and keep it aside.

    Moving it — rather than deleting it — is what makes this reversible: the
    entry is still there, in the install folder, ready to go back.
    """
    entry = AUTOSTART_DIR / DESKTOP_FILE
    kept = prefix / "autostart" / DESKTOP_FILE
    if not entry.exists():
        return
    if dry:
        say(f"  would move {entry} aside (the automatic start stays off)")
        return
    kept.parent.mkdir(parents=True, exist_ok=True)
    entry.replace(kept)
    ok(f"the automatic start is off ({entry} → {kept})")


def write_toggle(prefix: Path, icon: Path | None, dry: bool) -> None:
    path = prefix / "inicio-automatico.sh"
    if dry:
        say(f"  would write {path}")
        return
    path.write_text(fill(TOGGLE, app=APP_NAME, name=APP_NAME, prefix=str(prefix),
                         desktop=DESKTOP_FILE, script=path.name,
                         launcher=str(prefix / "j4rv15.sh"),
                         icon=str(icon or (prefix / "j4rv15.ico"))),
                    encoding="utf-8")
    path.chmod(0o755)
    ok(f"switch: {path}")


def write_command(prefix: Path, dry: bool) -> Path:
    """Put the "j4rv15" command on the PATH.

    WHY A FILE AND NOT A SHELL ALIAS
        An alias cannot take arguments, and a shell function only exists in
        the shell that defined it. The command the user types has to start
        the assistant AND stop it, from any terminal, so it is a program.

    WHERE IT GOES
        XDG_BIN_HOME, or ~/.local/bin — the standard place for a command the
        user types, and on PATH on this machine. When the folder is NOT on
        PATH the command is still written (the installer says where it is),
        because a command that exists somewhere and is named in the message
        is better than one that was silently left out.
    """
    path = BIN_DIR / COMMAND_NAME
    if dry:
        say(f"  would write {path}")
        return path
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(fill(COMMAND, app=APP_NAME, prefix=str(prefix)),
                    encoding="utf-8")
    path.chmod(0o755)
    ok(f"command: {path}")
    if str(BIN_DIR) not in os.environ.get("PATH", "").split(os.pathsep):
        warn(f"{BIN_DIR} is not on the PATH — the command will not be found "
             f"until it is")
    return path


def write_ydotoold_unit(dry: bool) -> Path | None:
    """The daemon that delivers the mouse button on Wayland.

    WHY
        On a Wayland session the button is delivered by ydotool, which talks
        to a virtual input device it creates through /dev/uinput. The tool
        itself is only the client: without the daemon, "ydotool click" is
        accepted and nothing happens — the failure that makes an assistant
        look broken while every command says it worked.

    WHERE
        A systemd USER unit in ~/.config/systemd/user/. The distro package
        ships the very same unit in /usr/lib/systemd/user/, and a user
        install has no business writing to /usr: the unit belongs to the
        person who logged in, and it starts with their session.

    THE UNIT ITSELF
        Copied from packaging/common/ydotoold.service — the same file the
        distro package installs — so there is one description of the daemon
        and not two that drift apart.
    """
    source = ROOT / "packaging" / "common" / YDO_UNIT_NAME
    if not source.is_file():
        warn(f"there is no {source} — the mouse button will not work")
        return None
    if not shutil.which("ydotoold"):
        warn("ydotoold is not installed on this machine — the mouse button "
             "will not work")
        return None
    target = USER_UNIT_DIR / YDO_UNIT_NAME
    if dry:
        say(f"  would write {target}")
        return target
    USER_UNIT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    ok(f"unit: {target}")
    # The daemon is of no use until it runs.
    if shutil.which("systemctl"):
        run(["systemctl", "--user", "daemon-reload"], check=False)
        result = run(["systemctl", "--user", "enable", "--now", YDO_UNIT_NAME],
                     check=False)
        if result.returncode == 0:
            ok(f"the ydotool daemon is running ({YDO_UNIT_NAME})")
        else:
            warn(f"the ydotool daemon did not start: "
                 f"{(result.stderr or '').strip()[:200]}")
    return target


def write_helpers(prefix: Path, dry: bool) -> None:
    if dry:
        say(f"  would write {prefix / 'desinstalar.sh'} and {prefix / 'diagnostico.sh'}")
        return
    values = dict(app=APP_NAME, prefix=str(prefix), desktop=DESKTOP_FILE,
                  icon="j4rv15.png", launcher="j4rv15.sh", wmclass=WM_CLASS,
                  command_path=str(BIN_DIR / COMMAND_NAME))
    for name, template in (("desinstalar.sh", UNINSTALLER), ("diagnostico.sh", DIAGNOSTIC)):
        path = prefix / name
        path.write_text(fill(template, **values), encoding="utf-8")
        path.chmod(0o755)
    ok(f"helpers: {prefix / 'desinstalar.sh'}, {prefix / 'diagnostico.sh'}")


# ---------------------------------------------------------------------------
# 4. Verification
# ---------------------------------------------------------------------------
def verify(prefix: Path, python: str) -> bool:
    step("Checking the install")
    good = True

    for path, label in ((prefix / "app" / "main.py", "app"),
                         (prefix / "j4rv15.sh", "launcher"),
                         (prefix / "inicio-automatico.sh", "autostart switch"),
                         (prefix / "diagnostico.sh", "diagnostic"),
                         (prefix / "app" / "tools" / "j4rv15.py", "the command's code"),
                         (DESKTOP_DIR / DESKTOP_FILE, "desktop entry")):
        if path.exists():
            ok(f"{label}: {path}")
        else:
            fail(f"{label} missing: {path}")
            good = False

    # The command the user types has to be a real file on the PATH: an alias
    # cannot take arguments, and a shell function only exists in the shell
    # that defined it.
    command = BIN_DIR / COMMAND_NAME
    if command.exists():
        ok(f"the command: {command}")
    else:
        fail(f"the command is missing: {command}")
        good = False

    # The autostart is off by default, so its ABSENCE is the right answer;
    # what matters is that the state is known and reversible.
    entry = AUTOSTART_DIR / DESKTOP_FILE
    kept = prefix / "autostart" / DESKTOP_FILE
    if entry.exists():
        ok(f"the automatic start is ON ({entry})")
    elif kept.exists():
        ok(f"the automatic start is OFF (the entry is kept at {kept})")
    else:
        warn("the automatic start is off and no entry was kept — "
             "inicio-automatico.sh will write a new one")

    if shutil.which("desktop-file-validate"):
        result = run(["desktop-file-validate", str(DESKTOP_DIR / DESKTOP_FILE)],
                     check=False)
        if result.returncode == 0:
            ok("the desktop entry is valid")
        else:
            warn(f"desktop-file-validate says: {result.stdout}{result.stderr}")

    try:
        result = run([python, "-c", "import PyQt6.QtWidgets, sounddevice, numpy"], check=False)
        if result.returncode == 0:
            ok("the environment imports the app's dependencies")
        else:
            fail(f"the environment is missing dependencies: {result.stderr}")
            good = False
    except Exception as e:
        warn(f"the environment could not be checked: {e}")

    # The window's name in the compositor comes from the name of the
    # executable. Without the link below the assistant shows up as "python3".
    named = prefix / "venv" / "bin" / WM_CLASS
    if named.exists():
        ok(f"the window carries the name {WM_CLASS}")
    else:
        warn(f"the interpreter is not named {WM_CLASS} — the window will show "
             "as 'python3' in the launcher")

    # The environment must stand on this install's own runtime, not on another
    # program's folder. A venv borrowed from elsewhere stops working the day
    # the other program is removed.
    try:
        result = run([python, "-c", "import sys; print(sys.base_prefix)"],
                     check=False)
        base = (result.stdout or "").strip()
        if base and str(prefix) in base:
            ok(f"the environment stands on this install's runtime ({base})")
        elif base:
            warn(f"the environment still leans on another program's runtime ({base})")
    except Exception as e:
        warn(f"the runtime could not be checked: {e}")

    try:
        result = run([python, "-c",
                      "from core import platform_support; "
                      "s=platform_support.detect(); print(s.os_name)"],
                     cwd=prefix / "app", check=False)
        if result.returncode == 0:
            ok(f"the app starts here ({result.stdout.strip()})")
        else:
            fail(f"the app does not start here: {result.stderr}")
            good = False
    except Exception as e:
        warn(f"the app could not be checked: {e}")

    # The plugins are the app's hands: an install that lost them is an
    # install that answers "I cannot do that" for everything.
    try:
        result = run([python, "-c",
                      "import glob, os; "
                      "print(len([p for p in glob.glob('plugins/*.py') "
                      "if not os.path.basename(p).startswith('_')]))"],
                     cwd=prefix / "app", check=False)
        count = int((result.stdout or "0").strip() or 0)
        if count:
            ok(f"{count} plugins are installed")
        else:
            fail("no plugins were installed")
            good = False
    except Exception as e:
        warn(f"the plugins could not be counted: {e}")

    # The user's own data must still be there. An upgrade that costs the
    # key is not an upgrade.
    key = prefix / "app" / "config" / "api_keys.json"
    if key.exists():
        try:
            data = json.loads(key.read_text(encoding="utf-8"))
            has = bool(data.get("gemini_api_key") or data.get("api_key"))
            ok("the API key survived the upgrade" if has
               else "config/api_keys.json is there but has no key")
        except Exception:
            ok("config/api_keys.json is there")
    else:
        warn("config/api_keys.json is not there yet — the app will ask for the key")

    return good


# ---------------------------------------------------------------------------
# 5. Uninstall
# ---------------------------------------------------------------------------
def uninstall(prefix: Path, dry: bool) -> None:
    step("Removing the install")
    if dry:
        say(f"  would remove {prefix}/app, {prefix}/venv, the desktop entry "
            f"and the autostart entry")
        return
    stamp = int(time.time())
    for what in ("app", "venv", "python"):
        path = prefix / what
        if path.exists():
            moved = prefix / f"{what}.removed.{stamp}"
            path.rename(moved)
            ok(f"the {what} folder was moved aside to {moved}")
    for path in (DESKTOP_DIR / DESKTOP_FILE, AUTOSTART_DIR / DESKTOP_FILE,
                 prefix / "autostart" / DESKTOP_FILE,
                 BIN_DIR / COMMAND_NAME, USER_UNIT_DIR / YDO_UNIT_NAME):
        if path.exists():
            path.unlink()
            ok(f"{path} removed")
    if shutil.which("systemctl"):
        run(["systemctl", "--user", "disable", "--now", YDO_UNIT_NAME],
            check=False)
    say(f"\n{APP_NAME} is gone. {prefix} was left in place.")


# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="Install J4RV15 on this machine.")
    parser.add_argument("--prefix", type=Path, default=PREFIX_DEFAULT,
                        help="where to install (default: %(default)s)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print every step and change nothing")
    parser.add_argument("--uninstall", action="store_true",
                        help="remove the install")
    parser.add_argument("--check", action="store_true",
                        help="check what is installed and change nothing")
    parser.add_argument("--skip-deps", action="store_true",
                        help="do not build the virtual environment")
    parser.add_argument("--keep-backups", type=int, default=BACKUPS_KEPT,
                        help="how many old copies to keep (default: %(default)s)")
    parser.add_argument("--autostart", action="store_true",
                        help="start with the session (OFF by default: the "
                             "assistant would otherwise take the microphone "
                             "and the focus on every login)")
    args = parser.parse_args()

    prefix: Path = args.prefix.expanduser()

    say(f"{APP_NAME} — install")
    say(f"  source: {ROOT}")
    say(f"  prefix: {prefix}")

    if args.uninstall:
        uninstall(prefix, args.dry_run)
        return 0

    if args.check:
        python = str(prefix / "venv" / "bin" / "python")
        return 0 if verify(prefix, python) else 1

    # An install underneath a running app loses the user's data. Stop here.
    if not check_not_running(prefix, args.dry_run):
        return 1

    step("Copying the app (no keys, no history, no logs)")
    count = copy_app(prefix / "app", args.dry_run)
    if not args.dry_run:
        ok(f"{count} files in {prefix / 'app'}")

    python = str(prefix / "venv" / "bin" / "python")
    if not args.skip_deps:
        step("Building the environment")
        python = build_venv(prefix / "venv", prefix / "app", args.dry_run)
    elif not (prefix / "venv" / "bin" / "python").is_file():
        fail("there is no virtual environment to use — run without --skip-deps")
        return 1

    # The runtime the environment stands on, and the name the window carries.
    runtime = own_python_runtime(prefix, prefix / "venv", args.dry_run)
    named = named_interpreter(prefix / "venv", runtime, args.dry_run)
    if named is not None and not args.dry_run:
        python = str(named)

    step("Writing the launcher, the entries and the helpers")
    write_launcher(prefix, args.dry_run)
    icon = write_icon(prefix, python, args.dry_run)
    write_desktop(prefix, icon, args.dry_run)
    write_toggle(prefix, icon, args.dry_run)
    write_command(prefix, args.dry_run)
    write_ydotoold_unit(args.dry_run)
    if args.autostart:
        write_autostart(prefix, icon, args.dry_run)
    else:
        disable_autostart(prefix, args.dry_run)
        say("  the automatic start is OFF (use inicio-automatico.sh ligar to turn it on)")
    write_helpers(prefix, args.dry_run)

    if args.dry_run:
        say("\n(dry run — nothing was changed)")
        return 0

    step("Pruning the old copies")
    prune_backups(prefix, max(0, args.keep_backups))

    good = verify(prefix, python)
    say("")
    if good:
        say(f"{APP_NAME} is installed.")
        say(f"  start it:  {prefix / 'j4rv15.sh'}")
        say(f"  or from the launcher, under 'Utilities'")
        say(f"  from the terminal: {COMMAND_NAME} --start | --stop | --status")
        say(f"  diagnose:  {prefix / 'diagnostico.sh'}")
        say(f"  autostart: {prefix / 'inicio-automatico.sh'} ligar | desligar | estado")
        say(f"  remove it: {prefix / 'desinstalar.sh'}")
    else:
        say("The install is INCOMPLETE — see the failures above.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

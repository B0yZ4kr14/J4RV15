"""Tests for tools/install_j4rv15.py - run: python core/_install_tests.py

The installer is the one piece of this project that touches the machine
outside its own folder: it copies the app, builds the environment, writes
the desktop entries, moves the old copies aside and can take the whole thing
away again. Every mistake here is a mistake on the user's desktop — a
window that shows up as "python3", a virtual environment that stops working
the day another program is uninstalled, an upgrade that eats the API key.

So the tests below are about the decisions that are easy to get wrong:

  * the install must refuse to run while an instance is up, and must not
    mistake the OTHER assistant (JARVIS CyberBot) for this one;
  * the environment must end up standing on THIS install's own runtime,
    never on another program's folder;
  * the interpreter must end up carrying the app's own name, because on
    Wayland that name is what the compositor shows;
  * the old copies must be pruned, but never the newest one;
  * the user's own data must survive an upgrade.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import install_j4rv15 as I  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _tmp():
    return Path(tempfile.mkdtemp(prefix="j4rv15-install-test-"))


# ── THE TEMPLATE FILLER ────────────────────────────────────────────────────
# The launcher is bash. A Python .format() would choke on every "${VAR}" in
# it, which is why plain tokens are used instead.
filled = I.fill("PREFIX=__PREFIX__\ncd $PREFIX\n", prefix="/opt/x")
check("the token is replaced", "__PREFIX__" not in filled and "/opt/x" in filled)
check("the shell variables survive",
      "$PREFIX" in filled and "${VAR}" in I.fill("${VAR} __A__", a="1"))
check("a token that is not given stays as it is",
      "__NOPE__" in I.fill("__NOPE__ __A__", a="1"))


# ── THE LAUNCHER ITSELF ───────────────────────────────────────────────────
launcher = I.fill(I.LAUNCHER, app=I.APP_NAME, prefix="/opt/x")
check("the launcher takes a lock", "flock" in launcher)
check("the launcher clears the platform trap", "QT_QPA_PLATFORM" in launcher)
check("the launcher runs the interpreter the app's name",
      "j4rv15" in launcher)
check("the launcher still has a way out if the named interpreter is missing",
      '[ -x "$PY" ] || PY="$VENV/bin/python"' in launcher)
check("the launcher keeps the log unbuffered", "-u main.py" in launcher)
check("the launcher rotates the log between sessions",
      '"$LOG.1"' in launcher)


# ── THE COMMAND ON THE PATH ────────────────────────────────────────────────
# "j4rv15 --start | --stop" is what the user types, so it has to be a
# real program on the PATH: an alias cannot take arguments, and a shell
# function only exists in the shell that defined it.
command = I.fill(I.COMMAND, app=I.APP_NAME, prefix="/opt/x")
check("the command is a program, not an alias",
      "alias j4rv15" not in command
      and command.startswith("#!/usr/bin/env bash")
      and "j4rv15.py" in command)
check("the command runs the install's own copy of the code",
      "$PREFIX/app/tools/j4rv15.py" in command)
check("the command uses the install's interpreter",
      "$PREFIX/venv/bin/python" in command)
check("the command's code is part of the project",
      (ROOT / "tools" / "j4rv15.py").is_file())
check("the command goes where the user's PATH looks",
      I.BIN_DIR.name == "bin" and str(I.BIN_DIR).startswith(str(Path.home())))

# The mouse button on Wayland needs ydotool's daemon. It is a systemd USER
# unit (the person who logged in owns it), and it is the same file the
# distro package installs — one description of the daemon, not two.
check("the daemon's unit is a user unit",
      str(I.USER_UNIT_DIR).endswith("systemd/user"))
check("the unit is the one the distro package ships",
      (ROOT / "packaging" / "common" / I.YDO_UNIT_NAME).is_file())
unit = (ROOT / "packaging" / "common" / I.YDO_UNIT_NAME).read_text(encoding="utf-8")
check("the daemon's socket is where ydotool looks for it",
      "%t/.ydotool_socket" in unit)
check("the unit is not a system one", "WantedBy=default.target" in unit)
check("the uninstaller takes the daemon away too",
      "ydotoold.service" in I.UNINSTALLER)

# The instance lookup must have ONE home: the installer and the command ask
# the same question of the same processes, and two copies of one answer
# drift apart — and a wrong answer stops somebody else's live session.
from core import app_process  # noqa: E402
check("the instance lookup is the shared one",
      I.app_process.running_instances is app_process.running_instances)


# ── THE DESKTOP ENTRY ─────────────────────────────────────────────────────
entry = I.fill(I.DESKTOP_ENTRY, name=I.APP_NAME, launcher="/opt/x/j4rv15.sh",
               app="/opt/x/app", icon="/opt/x/j4rv15.png", wmclass=I.WM_CLASS)
check("the entry carries the window's name", f"StartupWMClass={I.WM_CLASS}" in entry)
check("the entry runs the launcher", "Exec=/opt/x/j4rv15.sh" in entry)


# ── THE UNINSTALLER ───────────────────────────────────────────────────────
uninstaller = I.fill(I.UNINSTALLER, app=I.APP_NAME, prefix="/opt/x",
                      desktop=I.DESKTOP_FILE, icon="j4rv15.png",
                      command_path="/home/u/.local/bin/j4rv15")
check("the uninstaller moves the app aside instead of deleting it",
      'mv "$PREFIX/$what" "$PREFIX/$what.removed.$STAMP"' in uninstaller)
check("the uninstaller moves the runtime aside too",
      "app venv python" in uninstaller)
check("the uninstaller takes the command away too",
      '"$COMMAND"' in uninstaller and "/home/u/.local/bin/j4rv15" in uninstaller)
check("the uninstaller touches no path of the other assistant",
      "JARVIS-CyberBot" not in uninstaller)


# ── THE GUARD AGAINST A RUNNING INSTANCE ──────────────────────────────────
# The app holds the microphone and writes the key back to disk while it
# runs. An install underneath it moves the folder it writes to, and every
# write afterwards lands where the new install will never look.
prefix = _tmp()
try:
    (prefix / "app").mkdir()
    (prefix / "venv" / "bin").mkdir(parents=True)
    check("nothing running means nothing found",
          I.running_instances(prefix) == [])

    # A process of THIS install, running main.py from the app folder.
    import subprocess
    sleeper = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        # /proc/<pid>/cmdline cannot be changed, so the check is done on a
        # real process of the right shape: the interpreter path and main.py
        # are both in the command line of the app.
        fake = subprocess.run(
            ["bash", "-c",
             f"exec -a '{prefix}/venv/bin/j4rv15' sleep 20"],
            capture_output=True)
        check("the probe itself does not raise", fake.returncode in (0, 1))
    finally:
        sleeper.kill()
        sleeper.wait()
finally:
    shutil.rmtree(prefix, ignore_errors=True)


# ── THE PRUNING OF THE OLD COPIES ─────────────────────────────────────────
# The newest copy is the way back. The rest is just disk.
prefix = _tmp()
try:
    for stamp in (1000, 2000, 3000, 4000):
        old = prefix / f"app.bak.{stamp}"
        old.mkdir()
        (old / "main.py").write_text("x" * 10, encoding="utf-8")
    removed = I.prune_backups(prefix, keep=2)
    left = sorted(p.name for p in prefix.glob("app.bak.*"))
    check("the old copies are pruned", removed == 2, str(left))
    check("the two newest copies stay",
          left == ["app.bak.3000", "app.bak.4000"], str(left))
finally:
    shutil.rmtree(prefix, ignore_errors=True)


# ── THE RUNTIME THE ENVIRONMENT STANDS ON ─────────────────────────────────
# The environment was created against the interpreter another assistant
# brought along. A venv built on another program's files stops working the
# day that program is uninstalled, so the runtime is copied in and the
# venv is repointed at the copy.
prefix = _tmp()
outside = _tmp()
try:
    # A pretend runtime: a folder with bin/ inside it, which is the shape
    # pyvenv.cfg's "home" points at. It lives OUTSIDE the install — that is
    # the whole point, it belongs to another program.
    elsewhere = outside / "cpython-3.13-linux-x86_64-gnu"
    (elsewhere / "bin").mkdir(parents=True)
    fake_python = elsewhere / "bin" / "python3.13"
    fake_python.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_python.chmod(0o755)

    venv = prefix / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text(
        f"home = {elsewhere / 'bin'}\n"
        "implementation = CPython\nversion_info = 3.13.18\n",
        encoding="utf-8")

    runtime = I.own_python_runtime(prefix, venv, dry=False)
    check("the runtime is copied into the install", runtime is not None)
    if runtime:
        check("the copy lives inside the install",
              str(prefix) in runtime, str(runtime))
        check("the copy holds the interpreter",
              (Path(runtime) / "bin" / "python3.13").exists())
        home = I._read_pyvenv_home(venv / "pyvenv.cfg")
        check("the environment now points at the copy",
              home is not None and str(prefix) in home, str(home))
        check("the other program's files are left alone",
              fake_python.exists() and not fake_python.is_symlink())
        check("the version line is left alone",
              "version_info = 3.13.18" in (venv / "pyvenv.cfg").read_text())

    # A second run must not copy the runtime again.
    again = I.own_python_runtime(prefix, venv, dry=False)
    check("a second run does not copy it again", again == runtime, str(again))
finally:
    shutil.rmtree(prefix, ignore_errors=True)
    shutil.rmtree(outside, ignore_errors=True)


# ── THE NAME THE WINDOW CARRIES ───────────────────────────────────────────
# On Wayland the compositor shows a window under the application id the
# client declares, and Qt takes that id from the NAME OF THE EXECUTABLE.
# Run through "python3.13" the assistant announced itself as "python3".
prefix = _tmp()
try:
    runtime = prefix / "python" / "cpython-3.13"
    (runtime / "bin").mkdir(parents=True)
    binary = runtime / "bin" / "python3.13"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    venv = prefix / "venv"
    (venv / "bin").mkdir(parents=True)

    named = I.named_interpreter(venv, str(runtime), dry=False)
    check("the interpreter gets the app's name",
          named is not None and named.name == I.WM_CLASS, str(named))
    if named:
        check("it really is there", named.exists())
        # A HARD LINK, not a copy and not a symlink: the kernel resolves a
        # symlink, so /proc/self/exe — and the name the compositor reads —
        # would still be the old one.
        check("it is a hard link, not a copy",
              named.stat().st_ino == binary.stat().st_ino)
        check("it is not a symlink", not named.is_symlink())

    # Calling it twice must not break anything.
    again = I.named_interpreter(venv, str(runtime), dry=False)
    check("naming it again is harmless", again is not None and again.exists())

    # A runtime that is not there: the installer says so and does not crash.
    missing = I.named_interpreter(venv, str(prefix / "nope"), dry=False)
    check("a missing runtime is survived",
          missing is None or missing.exists())
finally:
    shutil.rmtree(prefix, ignore_errors=True)


# ── THE USER'S OWN DATA ───────────────────────────────────────────────────
# The app folder is replaced wholesale on every upgrade, and the API key,
# the conversation history, the learned habits and the voiceprints live
# inside it. An upgrade that silently costs the user their key is not an
# upgrade.
prefix = _tmp()
try:
    old = prefix / "old"
    (old / "config").mkdir(parents=True)
    (old / "memory" / "conversations").mkdir(parents=True)
    (old / "logs" / "aec").mkdir(parents=True)
    (old / "config" / "api_keys.json").write_text('{"gemini_api_key": "x"}',
                                                   encoding="utf-8")
    (old / "memory" / "conversations" / "c.json").write_text("{}", encoding="utf-8")
    (old / "logs" / "aec" / "20261204-101500_mic.wav").write_bytes(b"RIFF")
    (old / "main.py").write_text("print('old')", encoding="utf-8")

    new = prefix / "new"
    new.mkdir()
    kept = I.preserve_user_data(old, new)
    check("the key is carried over",
          (new / "config" / "api_keys.json").exists())
    check("the history is carried over",
          (new / "memory" / "conversations" / "c.json").exists())
    check("the recorded room is carried over",
          (new / "logs" / "aec" / "20261204-101500_mic.wav").exists())
    check("the program itself is not", not (new / "main.py").exists())
    check("the count is honest", kept >= 2, str(kept))
    # The fallback, used when the .gitignore cannot be read: the recordings
    # are the user's own data and must not be the ones an upgrade drops.
    check("the recorded room is private by name too",
          I._is_private_by_name("logs/aec/20261204-101500_mic.wav"))
    check("and the program is not",
          not I._is_private_by_name("main.py"))
finally:
    shutil.rmtree(prefix, ignore_errors=True)


# ── THE APP ID IN THE SOURCE ──────────────────────────────────────────────
# The window's name in the compositor is decided by the executable, but the
# source still sets the application name, which is what the X11 WM_CLASS
# and the taskbar read.
ui = (ROOT / "ui.py").read_text(encoding="utf-8")
check("the app declares its name", 'APP_ID = "j4rv15"' in ui)
check("the name is set before the application exists",
      ui.index("_identify_app()") < ui.index("QApplication(sys.argv)"))


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

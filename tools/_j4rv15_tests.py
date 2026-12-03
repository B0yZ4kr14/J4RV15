"""Tests for tools/j4rv15.py - run: python tools/_j4rv15_tests.py

The command is what the user types:

    j4rv15 --start | --stop | --restart | --status

It is the one piece of this project that reaches out of the folder and
touches the running machine, so the tests are about the two mistakes that
matter:

  * it must never start a SECOND assistant (two microphones, two writers
    for the same memory file), and
  * it must never stop a process that is not this install's — the other
    JARVIS has a folder of its own and a live session of somebody's.

The app itself is never started here: the tests use a fake launcher and a
process put into the shape the real one has, so nothing touches the
microphone, the screen or the network.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import j4rv15 as J  # noqa: E402
from core import app_process as A  # noqa: E402
from core import guard  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _tmp_prefix(with_launcher: bool = True) -> Path:
    """A prefix shaped like an install."""
    prefix = Path(tempfile.mkdtemp(prefix="j4rv15-cmd-test-"))
    (prefix / "app").mkdir()
    (prefix / "venv" / "bin").mkdir(parents=True)
    if with_launcher:
        launcher = prefix / "j4rv15.sh"
        launcher.write_text(
            "#!/usr/bin/env bash\n"
            f'exec -a "{prefix / "venv" / "bin" / "j4rv15"} main.py" sleep 30\n',
            encoding="utf-8")
        launcher.chmod(0o755)
    return prefix


def _fake_instance(prefix: Path, seconds: int = 30):
    """A process in the shape of the running app."""
    return subprocess.Popen(
        ["bash", "-c",
         f"exec -a '{prefix / 'venv' / 'bin' / 'j4rv15'} main.py' sleep {seconds}"],
        cwd=str(prefix / "app"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _run(argv: list[str]) -> tuple[int, str]:
    """Run the command and capture what it said."""
    import io
    from contextlib import redirect_stdout, redirect_stderr

    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = J.main(argv)
        except SystemExit as e:
            code = int(e.code or 0)
    return code, out.getvalue() + err.getvalue()


# ── THE COMMAND LINE ────────────────────────────────────────────────────────
parser = J.build_parser()
for flag in ("--start", "--stop", "--restart", "--status"):
    args = parser.parse_args([flag])
    check(f"{flag} is a flag of its own",
          getattr(args, flag.lstrip("-").replace("-", "_")) is True)
check("--foreground only makes sense with --start",
      parser.parse_args(["--start", "--foreground"]).foreground is True)
try:
    import io
    from contextlib import redirect_stderr
    with redirect_stderr(io.StringIO()):
        parser.parse_args(["--start", "--stop"])
    check("two actions at once are refused", False)
except SystemExit:
    check("two actions at once are refused", True)

# ── WHERE THE INSTALL IS ────────────────────────────────────────────────────
check("the default install is the standard one",
      J.default_prefix() == Path.home() / ".local" / "share" / "J4RV15",
      str(J.default_prefix()))
check("the app folder is the one that holds main.py",
      J.APP_DIR == ROOT and (J.APP_DIR / "main.py").is_file(),
      str(J.APP_DIR))
check("the path that is added is the app's own folder",
      J.ROOT == ROOT, str(J.ROOT))

# ── THE STATUS OF AN INSTALL THAT IS NOT THERE ──────────────────────────────
prefix = _tmp_prefix(with_launcher=False)
try:
    code, said = _run(["--status", "--prefix", str(prefix)])
    check("the status says the install is missing", "no launcher" in said, said)
    check("the status of a missing install is not an error", code == 0, said)
finally:
    shutil.rmtree(prefix, ignore_errors=True)

# ── STARTING WITHOUT AN INSTALL ─────────────────────────────────────────────
prefix = _tmp_prefix(with_launcher=False)
try:
    code, said = _run(["--start", "--prefix", str(prefix)])
    check("starting without an install fails", code == 1, said)
    check("and says how to install it", "install_j4rv15.py" in said, said)
finally:
    shutil.rmtree(prefix, ignore_errors=True)

# ── STOPPING WHAT IS NOT RUNNING ────────────────────────────────────────────
prefix = _tmp_prefix()
try:
    code, said = _run(["--stop", "--prefix", str(prefix)])
    check("stopping nothing is not an error", code == 0, said)
    check("and it says so", "not running" in said, said)
finally:
    shutil.rmtree(prefix, ignore_errors=True)

# ── STARTING WHEN IT IS ALREADY RUNNING ─────────────────────────────────────
prefix = _tmp_prefix()
proc = _fake_instance(prefix)
try:
    time.sleep(0.3)
    code, said = _run(["--start", "--prefix", str(prefix)])
    check("starting an assistant that is up is not an error", code == 0, said)
    check("and it says it is already running", "already running" in said, said)
    check("no second instance was started",
          A.running_instances(prefix) == [proc.pid],
          str(A.running_instances(prefix)))
finally:
    A.stop(proc.pid, timeout=5)
    proc.wait(timeout=5)
    shutil.rmtree(prefix, ignore_errors=True)

# ── STARTING FOR REAL (with a fake launcher) ────────────────────────────────
prefix = _tmp_prefix()
try:
    code, said = _run(["--start", "--prefix", str(prefix)])
    check("the start succeeds", code == 0, said)
    check("and it says the assistant started", "started" in said, said)
    running = A.running_instances(prefix)
    check("the assistant is running", len(running) == 1, str(running))
    check("the status agrees", "running" in _run(["--status", "--prefix", str(prefix)])[1])
finally:
    A.stop_all(prefix, timeout=5)
    shutil.rmtree(prefix, ignore_errors=True)

# ── STOPPING WHAT IS RUNNING ────────────────────────────────────────────────
prefix = _tmp_prefix()
proc = _fake_instance(prefix)
try:
    time.sleep(0.3)
    code, said = _run(["--stop", "--prefix", str(prefix)])
    check("the stop succeeds", code == 0, said)
    check("and it says it stopped", "stopped" in said, said)
    check("nothing is running afterwards", A.running_instances(prefix) == [])
finally:
    if proc.poll() is None:
        proc.kill()
        proc.wait()
    shutil.rmtree(prefix, ignore_errors=True)

# ── THE OTHER INSTALL IS LEFT ALONE ─────────────────────────────────────────
prefix = _tmp_prefix()
other = _tmp_prefix()
proc = _fake_instance(other)
try:
    time.sleep(0.3)
    code, said = _run(["--stop", "--prefix", str(prefix)])
    check("the other install's process is not stopped", proc.poll() is None)
    check("and the command says nothing was running",
          "not running" in said, said)
finally:
    A.stop(proc.pid, timeout=5)
    proc.wait(timeout=5)
    shutil.rmtree(prefix, ignore_errors=True)
    shutil.rmtree(other, ignore_errors=True)

# ── THE COMMAND IS A REAL PROGRAM ───────────────────────────────────────────
# The prose may mention pkill and aliases — it says why they are not used.
# The CODE must not use them, so the docstrings are left out of the search.
source = Path(J.__file__).read_text(encoding="utf-8")


def _code_strings() -> list[str]:
    """Every string in the code, except the docstrings."""
    import ast

    tree = ast.parse(source)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(id(body[0].value))
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings]


code_strings = _code_strings()
check("it is not a shell alias",
      not any("alias " in text for text in code_strings))
check("it does not kill by pattern",
      not any("pkill" in text or "killall" in text for text in code_strings))
check("it starts the assistant through the install's launcher",
      "j4rv15.sh" in source)
check("the prefix is found from the command's own place",
      "INSTALL_PREFIX" in source)

# ── THE EMERGENCY BRAKE ──────────────────────────────────────────────────────
# The brake is a FILE, and this command is how a hotkey or a script reaches
# it. The tests point XDG_STATE_HOME at a folder of their own, so a test
# never leaves the brake on the user's machine.
_state = tempfile.mkdtemp(prefix="j4rv15-freio-tests-")
os.environ["XDG_STATE_HOME"] = _state

check("the brake starts off", not guard.stopped())
check("--freio estado says so", J.main(["--freio", "estado"]) == 0)
check("and the file is not there", not guard.stop_file().exists())

check("--freio ligar returns cleanly", J.main(["--freio", "ligar"]) == 0)
check("the brake is on", guard.stopped())
check("and the file exists", guard.stop_file().exists())
check("the file is where the app reads it",
      guard.stop_file() == Path(_state) / "j4rv15" / "STOP", str(guard.stop_file()))

check("--freio estado says it is on", J.main(["--freio", "estado"]) == 0)
check("--freio desligar returns cleanly", J.main(["--freio", "desligar"]) == 0)
check("the brake is off", not guard.stopped())
check("and the file is gone", not guard.stop_file().exists())
check("disengaging twice is not an error", J.main(["--freio", "desligar"]) == 0)

# The bare flag means "engage": a hotkey should not have to remember the word.
check("the bare --freio engages the brake", J.main(["--freio"]) == 0)
check("the brake is on again", guard.stopped())
J.main(["--freio", "desligar"])

# An unknown action is refused, not guessed.
check("an unknown action is refused", J.main(["--freio", "inventar"]) != 0)

shutil.rmtree(_state, ignore_errors=True)

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

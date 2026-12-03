"""
Tests for actions/file_processor.py — run: python actions/_file_processor_tests.py

WHAT THIS FILE IS ABOUT
    "Run this script" has to run it on the interpreter this app runs on.

    The runner used to say `["python", str(path)]` — a bare name, resolved
    against the PATH. On a modern desktop that is the SYSTEM interpreter, not
    the project's: measured here /usr/bin/python was 3.14.8, while the project
    supports 3.11–3.13 and runs on 3.13.18 in its own venv, with numpy,
    sounddevice and google-genai installed.

    The consequence was a failure that said nothing about what went wrong. A
    two-line script importing numpy ran perfectly when the person typed it and
    FAILED through the tool with a ModuleNotFoundError — the script was fine,
    the interpreter was wrong, and the message pointed at the script.

    So the checks below are about the INTERPRETER, and one of them runs the
    script for real and asks it which interpreter it is.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import file_processor  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


tmp = Path(tempfile.mkdtemp(prefix="j4rv15-fileprocessor-"))

# ── THE INTERPRETER IS THIS ONE ─────────────────────────────────────────────
# The script is asked, from the inside, which interpreter is running it.
probe = tmp / "which_python.py"
probe.write_text(
    "import sys\n"
    "print('EXEC=' + sys.executable)\n"
    "print('VER=' + '.'.join(str(v) for v in sys.version_info[:3]))\n",
    encoding="utf-8")

out = file_processor._process_code(probe, "run", {}) or ""
check("the script ran", "EXEC=" in out, out[:200])
check("and it ran on THIS interpreter", f"EXEC={sys.executable}" in out,
      f"asked for {sys.executable}, got {out[:200]}")
check("on a supported Python (3.11-3.13)", "VER=3.13." in out or "VER=3.12." in out
      or "VER=3.11." in out, out[:200])

# ── A SCRIPT THAT USES THE PROJECT'S OWN DEPENDENCIES ──────────────────────
# numpy is a hard dependency of this app. A script that imports it must run.
numpy_probe = tmp / "needs_numpy.py"
numpy_probe.write_text(
    "import numpy\n"
    "print('NUMPY=' + numpy.__version__)\n",
    encoding="utf-8")
out = file_processor._process_code(numpy_probe, "run", {}) or ""
check("a script that imports numpy runs", "NUMPY=" in out, out[:300])
check("and numpy is really there (no ModuleNotFoundError)",
      "ModuleNotFoundError" not in out, out[:300])

# ── THE SOURCE DOES NOT GO BACK TO A BARE NAME ──────────────────────────────
source = Path(file_processor.__file__).read_text(encoding="utf-8")
check("the runner uses sys.executable", "sys.executable" in source)
check("and not a bare 'python'", '"python", str(path)' not in source,
      "the old bare name is still there")

# ── THE OUTPUT IS STILL MARKED AS CONTENT FROM OUTSIDE ──────────────────────
# The output of a script is data, not an instruction: it arrives wrapped.
res = file_processor.file_processor({"action": "run", "file_path": str(probe)})
text = str(res)
check("the output is wrapped as untrusted", "UNTRUSTED" in text, text[:200])

# ── WHAT IT DOES NOT RUN ────────────────────────────────────────────────────
shell = tmp / "script.sh"
shell.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
out = file_processor._process_code(shell, "run", {}) or ""
check("a .sh file is refused with a reason",
      "not supported" in out.lower(), out[:160])

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

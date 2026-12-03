"""Tests for core/code_checks.py - run: python core/_code_checks_tests.py

The interesting part here is the test runner itself. This project keeps its
tests as plain scripts, so `pytest` and `unittest` see nothing at all — and
"no tests ran" used to be reported as a pass, which meant the assistant
believed a whole suite was green while it had run nothing.

So the tests here build fake projects on disk — a script-style suite, a
pytest-style suite, a suite that fails — and check that the right command
runs and the right verdict comes back.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import code_checks as C  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


SCRIPT_TEST = '''
import sys
PASS = FAIL = 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL " + name)


check("good", True)
check("bad", {bad})
print(f"\\n{{PASS}} passed, {{FAIL}} failed")
sys.exit(1 if FAIL else 0)
'''

PYTEST_TEST = '''
import pytest


def test_something():
    assert True
'''


def make_project(**files) -> Path:
    """A folder shaped like a small Python project."""
    root = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


# ── finding the script-style suites ─────────────────────────────────────────
project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="False"),
    "core/_other_tests.py": SCRIPT_TEST.format(bad="True"),
    "core/thing.py": "x = 1\n",
    "lib_tests.py": SCRIPT_TEST.format(bad="True"),
})
found = C._script_style_tests(project)
check("a script-style suite inside a package is found",
      "m:core._thing_tests" in found, found)
check("it is run as a module, not as a path",
      "m:core._thing_tests" in found and "f:core/_thing_tests.py" not in found, found)
check("a script-style suite outside a package is found as a path",
      "f:lib_tests.py" in found, found)
check("both suites are found", len(found) == 3, found)

project = make_project(**{
    "test_stuff.py": PYTEST_TEST,
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="True"),
})
found = C._script_style_tests(project)
check("a pytest file is not taken for a script suite",
      not any("test_stuff" in f for f in found), found)
check("the script-style suite beside it is still taken",
      "m:core._thing_tests" in found, found)

project = make_project(**{"notes.py": "print('hello')\n"})
check("a folder with no tests offers none", C._script_style_tests(project) == [])

# A helper named test_something is not a pytest test: this project's suites
# use those names for plain helpers, and they must still be found.
project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="True") + "\ndef test_helper():\n    return 1\n",
})
found = C._script_style_tests(project)
check("a suite whose helpers are named test_* is still a script suite",
      "m:core._thing_tests" in found, found)

project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    pass\n",
})
check("a unittest suite is not taken for a script suite",
      C._script_style_tests(project) == [], C._script_style_tests(project))


# ── the command the assistant runs ──────────────────────────────────────────
project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="True"),
})
stack = C.detect_stack(project)
check("with no other command the scripts ARE the command",
      stack.get("test_name") == "script tests", stack.get("test_name"))
check("the command is the runner", "-c" in stack["test_cmd"], stack.get("test_cmd"))
check("the project is told about the scripts",
      any("script" in n for n in stack["notes"]), stack["notes"])

project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="True"),
    "tests/__init__.py": "",
})
stack = C.detect_stack(project)
check("with another command the scripts stay a fallback",
      bool(stack.get("test_cmd_fallback")), stack.get("test_cmd_fallback"))
check("the usual command is still the primary one",
      stack.get("test_cmd") is not None and "-m" in stack["test_cmd"],
      stack.get("test_cmd"))

project = make_project(**{"test_stuff.py": PYTEST_TEST})
stack = C.detect_stack(project)
check("a project with no script suites gets no fallback",
      not stack.get("test_cmd_fallback"), stack.get("test_cmd_fallback"))


# ── running them ────────────────────────────────────────────────────────────
project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="True"),
})
stack = C.detect_stack(project)
result = C.run_tests(project, stack)
check("a passing script suite is a pass", result["ok"] is True, result)
check("and it reports no failures", result["failed"] == [], result["failed"])
check("its output says how many passed", "2 passed, 0 failed" in result["output"],
      result["output"][-300:])

project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="False"),
})
stack = C.detect_stack(project)
result = C.run_tests(project, stack)
check("a failing script suite is a failure", result["ok"] is False, result)
check("the failing test is named", "bad" in result["failed"], result["failed"])

# The case that mattered: the usual command finds nothing, and that used to
# be reported as a pass.
project = make_project(**{
    "core/__init__.py": "",
    "core/_thing_tests.py": SCRIPT_TEST.format(bad="False"),
    "tests/__init__.py": "",
})
stack = C.detect_stack(project)
check("the usual command is unittest here",
      "unittest" in stack["test_cmd"], stack["test_cmd"])
check("and the scripts are its fallback", bool(stack["test_cmd_fallback"]))
result = C.run_tests(project, stack)
check("'no tests ran' is not a pass when there are script suites",
      result["ok"] is False, result)
check("the script suite was the one that ran",
      "1 passed, 1 failed" in result["output"], result["output"][-300:])


# ── reading the failures out of the output ──────────────────────────────────
script_output = "FAIL bad one\nFAIL worse two\n30 passed, 2 failed\n"
found = sorted({m for rx in C._FAIL_RE for m in rx.findall(script_output)})
check("the script convention's failures are found", "bad one" in found, found)
check("all of them are found", "worse two" in found, found)

unittest_output = "FAIL: test_thing (mod.TestThing.test_thing)\nRan 1 test\n"
found = sorted({m for rx in C._FAIL_RE for m in rx.findall(unittest_output)})
check("unittest failures are still read", any("test_thing" in f for f in found), found)
check("and they are not read twice",
      not any(f.startswith(":") for f in found), found)

pytest_output = "FAILED tests/test_thing.py::test_thing - assert 1 == 2\n"
found = sorted({m for rx in C._FAIL_RE for m in rx.findall(pytest_output)})
check("pytest failures are still read",
      any("test_thing" in f for f in found), found)

script_output = "FAIL too short \nFAIL worse two\n80 passed, 1 failed\n"
found = sorted({m for rx in C._FAIL_RE for m in rx.findall(script_output)})
check("a name with no detail has no trailing space",
      "too short" in found and "too short " not in found, found)


# ── what the assistant is told when a test breaks ───────────────────────────
green = {"ok": True, "failed": [], "output": "80 passed, 0 failed\n"}
broken = {"ok": False, "failed": ["too short"], "output": "noisy tail\n"}

check("a green run says nothing broke", C.test_regressions(green, green) == "")
check("a green run with no after says nothing broke",
      C.test_regressions(green, None) == "")

message = C.test_regressions(green, broken)
check("a new failure is named", "too short" in message, message[:200])
check("and it says it is new", "before the change" in message, message[:200])

already = {"ok": False, "failed": ["too short"], "output": "same tail\n"}
check("a failure that was already there is not blamed on the change",
      C.test_regressions(already, broken) == "", C.test_regressions(already, broken))
check("but a failure that is new among old ones is named",
      "worse" in C.test_regressions(already,
                                    {"ok": False, "failed": ["too short", "worse"],
                                     "output": "tail\n"}),
      C.test_regressions(already, {"ok": False, "failed": ["too short", "worse"],
                                  "output": "tail\n"}))


# ── the guide this module hands the assistant ───────────────────────────────
project = make_project(**{"AGENTS.md": "# Rules\n\nDo not break things.\n"})
guide = C.project_guide(project)
check("the guide is read from the folder", "Do not break things" in guide, guide[:200])
check("a folder with no rules has no rules in the guide",
      "The project's own rules" not in C.project_guide(make_project()),
      C.project_guide(make_project())[:200])


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

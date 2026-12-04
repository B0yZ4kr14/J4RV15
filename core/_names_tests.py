"""Tests for the NAMES in the code - run: python core/_names_tests.py

Two ways a name can lie, and both of them were measured in this project.

THE SAME NAME DEFINED TWICE
    Python keeps the LAST definition and throws the first away, silently.
    `core/screenview.py` had `foreground_pid()` twice: the cross-platform one,
    and far below it a Windows-only one. The Windows one won — so on Linux the
    function that answers "does the assistant's own window have the keyboard?"
    always answered NO, and the guard that stops the assistant from typing
    into its own window never fired. `core/language.py` had the same accident
    once, with two `warm()` functions.

A NAME USED THAT IS NOT DEFINED ANYWHERE
    `dashboard/server.py` used `port` in its Linux firewall branch, where no
    such name exists: the phone could not be reached from the network.
    `tools/validate_accessibility.py` called a function that had never been
    written, on the exact path where the validator was supposed to report
    "nothing was pressed".

WHY THIS IS STATIC, AND WHY IT CANNOT GIVE A FALSE ALARM
    A name is reported only when it is USED and NEVER BOUND anywhere in the
    file. That is not a scope analysis: a name bound in one function and used
    in another is not reported, because this cannot tell the two apart. What
    it does catch is the name that does not exist at all — the case where the
    code reads as if it worked, and does not.

    A module with `import *` is left out of the undefined check entirely:
    the names it brings in are not knowable from the file alone.
"""
from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# Where the assistant's own code lives. `Plugins_Extras/` is in the list
# because it is the ORIGIN of the plugins: a fix made only in `plugins/` is
# deleted by the next installation.
FOLDERS = ("core", "actions", "plugins", "gui", "providers", "dashboard",
           "tools", "memory")
ROOT_FILES = ("main.py", "ui.py", "clap_launcher.pyw")

# The names Python puts in every module on its own.
ALWAYS = {"__file__", "__name__", "__doc__", "__package__", "__spec__",
          "__loader__", "__builtins__", "__annotations__", "__all__",
          "__class__", "__debug__", "__path__", "__dict__", "__weakref__"}


def _files() -> list[Path]:
    """Every file of the assistant's own code."""
    out: list[Path] = []
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            out.append(path)
    for path in sorted((ROOT / "Plugins_Extras").glob("*.py")):
        out.append(path)
    for name in ROOT_FILES:
        path = ROOT / name
        if path.is_file():
            out.append(path)
    return out


def _tree(path: Path):
    try:
        return ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return None


def _has_star_import(tree) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                return True
    return False


def _module_level_names(tree) -> list[tuple[str, int]]:
    """The functions and classes defined at the top level of the module.

    A definition inside `if TYPE_CHECKING:` is not one of them: it is a
    declaration for a type checker, and the runtime definition is the other
    one. That pattern is legitimate and must not be reported.
    """
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.append((node.name, node.lineno))
    return out


def _bound_names(tree) -> set[str]:
    """Every name bound anywhere in the module."""
    names = set(ALWAYS) | set(dir(builtins))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                names.add(node.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
        elif isinstance(node, ast.MatchAs) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchStar) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
    return names


def _used_names(tree) -> list[tuple[str, int]]:
    """Every name the module reads."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            out.append((node.id, node.lineno))
    return out


def main() -> int:
    files = _files()
    check("the code was found", len(files) > 100, f"{len(files)} files")

    duplicates: list[str] = []
    undefined: list[str] = []
    unreadable: list[str] = []

    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        tree = _tree(path)
        if tree is None:
            unreadable.append(rel)
            continue

        seen: dict[str, int] = {}
        for name, lineno in _module_level_names(tree):
            if name in seen:
                duplicates.append(f"{rel}: {name} (line {seen[name]} and {lineno})")
            else:
                seen[name] = lineno

        if _has_star_import(tree):
            continue
        bound = _bound_names(tree)
        for name, lineno in _used_names(tree):
            if name not in bound:
                undefined.append(f"{rel}: {name} (line {lineno})")

    check("every file parses", not unreadable, ", ".join(unreadable[:5]))
    check("no name is defined twice at the top level", not duplicates,
          "; ".join(duplicates[:6]))
    check("no name is used that does not exist", not undefined,
          "; ".join(undefined[:6]))

    print(f"{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

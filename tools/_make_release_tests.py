"""
Tests for tools/make_release.py — run: python tools/_make_release_tests.py

WHAT THIS FILE IS ABOUT
    The release copy is the folder a person drags to GitHub, zips, or copies
    to a friend. It is the last thing between this machine's private data
    and the world, so the check that guards it is the one that must not have
    a hole in it.

    THE HOLE IT HAD
    The scanner read a file only when its EXTENSION was on a list:
    .py .md .json .txt .html … . A file with any other extension was never
    opened at all — not scanned, not even read. And a path is not written in
    a .md file: it is written in a .patch, in a PKGBUILD with no extension
    at all, in a debian/rules, in a man page named "j4rv15.1".

    Measured on 2026-12-04: the scanner said "NOT READY" and named two
    files, while a THIRD file in the same copy carried the same home
    folder — a .patch. The copy was not safe, and the tool that exists to
    say so did not say it.

    So the rule now: a file is read if it is TEXT, whatever it is called.
    The extension is not a security boundary. The home folder and the user
    name are looked for as BYTES, so they are found in a file of any kind;
    the shapes of a key are looked for in the text, because a string that
    looks like a key inside a picture is noise, not a leak.

Nothing here touches the real settings or the real files: every file the
scanner reads is written into a temporary folder and thrown away.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "j4rv15_make_release", ROOT / "tools/make_release.py")
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


HOME = str(Path.home())
USER = os.environ.get("USER") or os.environ.get("LOGNAME") or ""


def _scan(files: dict[str, bytes | str]) -> list[str]:
    """Write the files into a temporary folder and scan them, as the tool does."""
    tmp = Path(tempfile.mkdtemp(prefix="j4rv15-release-"))
    names = []
    for rel, body in files.items():
        path = tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8") if isinstance(body, str) else body)
        names.append(rel)
    return mr.scan(tmp, names)


def _flagged(files: dict[str, bytes | str], rel: str) -> bool:
    return any(p.startswith(rel + ":") for p in _scan(files))


# ── the home folder, in a file of EVERY kind of name ────────────────────────
for rel, label in (
    ("notes.md", "a .md file"),
    ("patch.diff", "a .diff file"),
    ("0001-rebrand.patch", "a .patch file"),
    ("PKGBUILD", "a file with no extension"),
    ("j4rv15.1", "a man page"),
    ("rules", "a debian rules file"),
    ("thing.qqq", "a file with an extension nobody knows"),
    ("deep/nested/inside.txt", "a file in a subfolder"),
):
    check(f"the home folder is found in {label}",
          _flagged({rel: f"cd {HOME}/Projects/J4RV15\n"}, rel))

# ── and the user name, in a path, without the full home ────────────────────
if USER and len(USER) >= 4:
    check("a path with the user name is found",
          _flagged({"where.txt": f"/home/{USER}/x\n"}, "where.txt"))
    check("a path with the user name is found in a .patch too",
          _flagged({"0002-x.patch": f"/home/{USER}/x\n"}, "0002-x.patch"))

# ── what must NOT be flagged ───────────────────────────────────────────────
check("a clean file is not flagged",
      not _flagged({"readme.md": "nothing private here\n"}, "readme.md"))
check("a file with the word 'key' is not flagged",
      not _flagged({"core.py": "def load_key():\n    pass\n"}, "core.py"))
check("a binary file is not read as text",
      not _flagged({"logo.png": b"\x89PNG\r\n\x1a\nAIza" + b"\x00" * 40}, "logo.png"))

# ── and what must be ───────────────────────────────────────────────────────
check("an API key is found in a .patch",
      _flagged({"0003-x.patch": "AIza" + "A" * 35 + "\n"}, "0003-x.patch"))
check("an API key is found in a file with no extension",
      _flagged({"PKGBUILD": "AIza" + "A" * 35 + "\n"}, "PKGBUILD"))

# ── the scan must survive what it meets ────────────────────────────────────
try:
    problems = _scan({"weird.bin": b"\x00\xff\xfe" + bytes(range(256)) * 40,
                       "empty.txt": "",
                       "big.txt": "x" * 100})
    check("the scan survives odd files", isinstance(problems, list), problems)
except Exception as e:
    check("the scan survives odd files", False, f"{type(e).__name__}: {e}")

# ── and the extension list must not come back ──────────────────────────────
check("there is no extension list deciding what is read",
      not hasattr(mr, "_TEXT"), getattr(mr, "_TEXT", ""))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

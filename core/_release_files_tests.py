"""Tests for core/release_files.py - run: python core/_release_files_tests.py

This module decides what may LEAVE the machine, so it is tested against the
files it must keep out rather than only the ones it must let through: the
API keys, the conversation history, the logs, the voiceprints, the caches.

The grammar is checked piece by piece, because the failure is silent: a
pattern that is read wrongly either publishes something private or hides
something public, and nothing complains until the copy is already gone.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import release_files as RF  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── reading one line ───────────────────────────────────────────────────────
check("a comment is not a rule", RF.compile_rule("# a comment") is None)
check("an empty line is not a rule", RF.compile_rule("") is None)
check("whitespace only is not a rule", RF.compile_rule("   ") is None)

plain = RF.compile_rule("*.log")
check("a plain rule exists", plain is not None)
check("a plain rule is not a negation", plain is not None and not plain.negated)

negated = RF.compile_rule("!keep.log")
check("a negated rule is a negation", negated is not None and negated.negated)
check("a negated rule keeps its pattern", negated is not None
      and negated.pattern == "keep.log")

dir_only = RF.compile_rule("config/certs/")
check("a trailing slash means a directory", dir_only is not None and dir_only.dir_only)
check("the trailing slash is not part of the pattern",
      dir_only is not None and dir_only.pattern == "config/certs")


# ── what a pattern matches ─────────────────────────────────────────────────
def ignored(path, pattern):
    """Is this path ignored by this one pattern?"""
    rule = RF.compile_rule(pattern)
    return rule is not None and RF.is_ignored(path, [rule])


check("a bare name matches at the top", ignored("session.log", "*.log"))
check("a bare name matches deeper down", ignored("memory/session.log", "*.log"))
check("a bare name matches much deeper", ignored("a/b/c/session.log", "*.log"))
check("a bare name does not match another extension",
      not ignored("session.txt", "*.log"))

check("a path with a slash is anchored", ignored("config/api_keys.json",
                                                 "config/api_keys.json"))
check("an anchored path does not match deeper", not ignored("sub/config/api_keys.json",
                                                            "config/api_keys.json"))
check("a directory rule covers what is inside", ignored("config/certs/key.pem",
                                                        "config/certs/"))
check("a directory rule covers the directory itself", ignored("config/certs",
                                                              "config/certs/"))
check("a directory rule does not cover a sibling", not ignored("config/other/key.pem",
                                                               "config/certs/"))

check("** matches any depth", ignored("token.json", "**/token*.json"))
check("** matches a deeper depth", ignored("core/deep/token.json", "**/token*.json"))
check("** matches the top too", ignored("credentials.json", "*credentials*.json"))

check("a question mark is one character", ignored("a.log", "?.log"))
check("a question mark is not two", not ignored("ab.log", "?.log"))
check("a character class works", ignored("main.pyc", "*.py[cod]"))
check("a character class does not match others", not ignored("main.pyt", "*.py[cod]"))
check("a star inside a segment does not cross a slash", not ignored("a/b", "a*b"))
check("a star inside a segment matches inside one", ignored("axxb", "a*b"))

# The last rule that matches decides, which is how git reads a list.
rules = [RF.compile_rule("*.log"), RF.compile_rule("!important.log")]
check("a later rule brings a path back",
      not RF.is_ignored("important.log", rules))
check("an earlier rule still applies to the rest",
      RF.is_ignored("other.log", rules))


# ── the whole file ─────────────────────────────────────────────────────────
def build(root: Path) -> None:
    """A project shaped like this one: code to publish, data to keep."""
    (root / "core").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "memory" / "conversations").mkdir(parents=True)
    (root / "providers" / "voices").mkdir(parents=True)
    (root / ".venv" / "lib").mkdir(parents=True)
    (root / "config" / "certs").mkdir()
    (root / ".gitignore").write_text(
        "config/api_keys.json\n"
        "config/certs/\n"
        "**/token*.json\n"
        "*.log\n"
        "__pycache__/\n"
        ".venv/\n"
        "memory/conversations/\n"
        "providers/voices/\n"
        "memory/habits.jsonl\n",
        encoding="utf-8")
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "core" / "engine.py").write_text("x = 1\n", encoding="utf-8")
    (root / "core" / "__pycache__").mkdir()
    (root / "core" / "__pycache__" / "engine.pyc").write_text("junk", encoding="utf-8")
    (root / "config" / "api_keys.json").write_text('{"key": "AIzaSECRET"}', encoding="utf-8")
    (root / "config" / "certs" / "key.pem").write_text("private", encoding="utf-8")
    (root / "memory" / "conversations" / "chat.json").write_text("{}", encoding="utf-8")
    (root / "memory" / "habits.jsonl").write_text("{}\n", encoding="utf-8")
    (root / "providers" / "voices" / "voice.onnx").write_text("x", encoding="utf-8")
    (root / ".venv" / "lib" / "python").write_text("x", encoding="utf-8")
    (root / "run.log").write_text("noise", encoding="utf-8")
    (root / "core" / "token.json").write_text("{}", encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "project"
    root.mkdir()
    build(root)
    files = RF.publishable_files(root)

    check("the source is published", "main.py" in files)
    check("the package is published", "core/engine.py" in files)
    check("the .gitignore itself is published", ".gitignore" in files)
    check("the API keys stay behind", "config/api_keys.json" not in files)
    check("the certificates stay behind",
          not any(f.startswith("config/certs/") for f in files))
    check("the conversation history stays behind",
          "memory/conversations/chat.json" not in files)
    check("the habits stay behind", "memory/habits.jsonl" not in files)
    check("the voices stay behind",
          not any(f.startswith("providers/voices/") for f in files))
    check("the cache stays behind",
          not any("__pycache__" in f for f in files))
    check("the virtual environment stays behind",
          not any(f.startswith(".venv/") for f in files))
    check("the logs stay behind", "run.log" not in files)
    check("a token file stays behind", "core/token.json" not in files)
    check("nothing private slipped through",
          not any(f.endswith(".log") or "api_keys" in f for f in files),
          str([f for f in files if f.endswith(".log") or "api_keys" in f]))

# A folder with no .gitignore publishes everything — and says so by having
# no rules, which is the honest answer for a folder that has no list.
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "bare"
    (root / "a").mkdir(parents=True)
    (root / "a" / "b.txt").write_text("x", encoding="utf-8")
    check("without a .gitignore everything is published",
          RF.publishable_files(root) == ["a/b.txt"])
    check("without a .gitignore there are no rules",
          RF.read_rules(root / ".gitignore") == [])

# A missing .gitignore must not raise.
check("a missing .gitignore is read as no rules",
      RF.read_rules(Path("/definitely/not/here/.gitignore")) == [])

# The files come out sorted and relative.
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "project"
    build(root)
    files = RF.publishable_files(root)
    check("the list is sorted", files == sorted(files))
    check("the paths are relative", all(not f.startswith("/") for f in files))
    check("the paths use forward slashes", all("\\" not in f for f in files))


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

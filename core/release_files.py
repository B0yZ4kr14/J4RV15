"""
core/release_files.py — which files of this folder may leave it, without git.

WHY THIS EXISTS
    tools/make_release.py has always asked git what would be published, because
    .gitignore is the one list that already knows which files are private: the
    API keys, the conversation history, the logs, the voiceprints, the learned
    habits, the caches. In a clone that answer is exact.

    It is not exact everywhere. A folder that is not a clone — an unpacked zip,
    a copy carried to another machine, a working directory that was never a
    repository — gets "fatal: not a git repository" from git, and the release
    tool is left with nothing to publish, or with everything. The safe answer
    (publish nothing) is a silent failure and the unsafe one (publish
    everything) hands over the keys; neither is acceptable.

    So this module reads .gitignore itself and answers the same question with
    the same rules. It implements the part of gitignore's grammar this
    project's own file uses:

      * blank lines and "#" comments are ignored;
      * a pattern with a slash in it is anchored to the folder ("config/certs/"
        means that directory and nothing else);
      * a pattern without a slash matches at any depth ("*.log" matches
        "memory/session.log");
      * "**" stands for any number of directories, including none;
      * inside one segment, "*", "?" and "[...]" work as they do in a shell;
      * a trailing slash means directories only;
      * a leading "!" brings a path back that an earlier rule had taken.

    What it deliberately does NOT do
        It does not implement gitignore's edge cases: escaping a trailing
        space, "**" alone, character ranges with a closing bracket, or a
        pattern that only matches when it is the last segment. Those do not
        appear in this project's .gitignore, and a rule that is understood
    wrongly here would either publish something private or hide something
    public — so anything not understood is left OUT of the copy, which is the
    safe direction for a file that must not leave the machine.

WHY A SEPARATE MODULE
    Because it can be tested on its own. This file decides what leaves the
    computer; it deserves the same scrutiny as the thing that decides what
    the assistant may do.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

#: Folders that hold a person's editor or assistant's settings, not the
#: project's. Git's own ignore list does not cover them; this project's
#: make_release.py has always left them out.
SKIP_DIRS = (".git", ".claude", ".vscode", ".idea")


@dataclass(frozen=True)
class Rule:
    """One line of .gitignore, compiled."""

    pattern: str
    regex: re.Pattern
    dir_only: bool
    negated: bool


def _segment_regex(segment: str) -> str:
    """One path segment as a regular expression, the way git reads it.

    "*" and "?" never cross a slash: "a*b" matches "axxb" and not "a/b".
    """
    out: list[str] = []
    i = 0
    while i < len(segment):
        ch = segment[i]
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "[":
            end = segment.find("]", i + 1)
            if end == -1:
                out.append(re.escape(ch))
            else:
                body = segment[i + 1:end]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body + "]")
                i = end
        else:
            out.append(re.escape(ch))
        i += 1
    return "".join(out)


def compile_rule(line: str) -> Rule | None:
    """One .gitignore line as a rule, or None when there is nothing in it."""
    negated = line.startswith("!")
    if negated:
        line = line[1:]
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    dir_only = line.endswith("/")
    line = line.rstrip("/")
    if not line:
        return None
    anchored = "/" in line
    segments = line.split("/")
    if segments and segments[0] == "**":
        segments = segments[1:]
        prefix = "(?:.*/)?"
    elif anchored:
        prefix = ""
    else:
        # No slash: the pattern may sit at any depth.
        prefix = "(?:.*/)?"
    body = "/".join(_segment_regex(s) for s in segments)
    if not body:
        return None
    return Rule(pattern=line, regex=re.compile("^" + prefix + body + "$"),
                dir_only=dir_only, negated=negated)


def read_rules(path: Path) -> list[Rule]:
    """The rules of a .gitignore file. A missing file simply has no rules."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rules: list[Rule] = []
    for line in text.splitlines():
        rule = compile_rule(line)
        if rule is not None:
            rules.append(rule)
    return rules


def is_ignored(rel: str, rules: list[Rule]) -> bool:
    """Should this path stay behind?

    The last rule that matches decides, which is how git reads a list of rules:
    a later "!" brings a path back.

    A rule matches a path when it matches the path itself OR any of its
    parent directories — a rule for a directory covers everything inside it,
    and a rule for a file name covers a directory of that name too.
    """
    parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
    if not parts:
        return False
    ignored = False
    for rule in rules:
        matched = False
        for depth in range(1, len(parts) + 1):
            if rule.regex.match("/".join(parts[:depth])):
                matched = True
                break
        if matched:
            ignored = not rule.negated
    return ignored


def publishable_files(root: Path, skip_dirs: tuple[str, ...] = SKIP_DIRS,
                      gitignore: Path | None = None) -> list[str]:
    """The files of `root` that may leave it, sorted, relative, POSIX-style.

    The same answer git gives with "git ls-files -co --exclude-standard",
    computed from the .gitignore file itself.
    """
    root = Path(root)
    rules = read_rules(Path(gitignore) if gitignore else root / ".gitignore")
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        keep: list[str] = []
        for name in sorted(dirnames):
            if name in skip_dirs:
                continue
            child = Path(dirpath) / name
            rel = child.relative_to(root).as_posix()
            if is_ignored(rel, rules):
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if is_ignored(rel, rules):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            out.append(rel)
    # os.walk yields a directory before the directories inside it, so the
    # order is decided by the tree, not by the names. Sorting here makes two
    # runs of the same folder produce the same copy, in the same order.
    return sorted(out)

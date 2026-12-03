#!/usr/bin/env python3
"""
patches/rebrand.py — apply the J4RV15 rename to a tree of Mark LX.

WHAT THIS IS
    The fork renamed the program, from Mark LX to J4RV15: the app id, the
    name the compositor shows, the command, the install prefix, the
    systemd unit, the desktop entries, the packages, the icons. The diff
    of that rename is `0001-rebrand-jarvis-marklx-to-j4rv15.patch`, and it
    is the record of exactly what changed.

WHY THERE IS ALSO A SCRIPT
    A patch carries CONTEXT. Apply it to a tree that upstream has moved
    on from and it conflicts in every file upstream also touched — and
    upstream touches most of the files the rename touches. So:

      * the PATCH is the record. It is what to read, to audit, and to
        replay onto a tree that still matches this fork's pre-rename
        state.
      * the SCRIPT is the tool. It works from the PATTERN and not from
        context lines, so it does not care what else changed in the file.
        It is idempotent: run it twice and the second run changes
        nothing.

WHAT IT NEVER TOUCHES, AND HOW THAT IS GUARANTEED
    Three things must survive the rename untouched, and none of them is
    reached by the substitutions below:

      * "JARVIS CyberBot" — the OTHER assistant on this machine, with its
        own folder and its own process tree. A rename that reached it
        would point this project's installer at somebody else's program.
      * "FatihMakes" and "github.com/FatihMakes/Mark-LVII" — the upstream's
        authorship and the repository this fork came from. The credit is
        the author's, and a fork that hides it is not a fork.
      * The lineage names — Mark LIX, Mark LVIII, Mark LVII, Mark LVI,
        Mark LV. Those are the upstream's own versions, and rewriting them
        would rewrite the history this fork is built on.

    The script does not merely believe that: it counts the protected
    strings before and after, and says so if any of them moved.

HOW TO USE IT
    python patches/rebrand.py --check /path/to/tree   # what would change
    python patches/rebrand.py /path/to/tree            # do it
    python patches/rebrand.py --check .                # this tree

    On a tree that is a git checkout, commit the result — the rename is
    easier to review as a commit than as a pile of edited files.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

# ── the blocks the rules do not go inside ───────────────────────────────────
# The readme's own section about the fork is the fork's writing ABOUT the
# upstream, and there the upstream's name is not the product's name. The
# rules would turn "J4RV15 is a fork of [Mark LX](...)" into "J4RV15 is a
# fork of [J4RV15](...)", and "what came after Mark LX" into "what came
# after J4RV15" — both nonsense, and neither visible in a diff that says
# "changed the product's name".
#
# So the block is left exactly as it is. (filename, start marker, end marker)
# The end marker is NOT part of the skipped block.
SKIP_BLOCKS: tuple[tuple[str, str, str], ...] = (
    ("readme.md", "## \U0001F374 This repository is a fork",
     "\n---\n\n## ✨ Overview"),
)

# ── the substitutions, in the order they have to run in ─────────────────────
# The order matters and is not arbitrary:
#
#   1. "JARVIS Mark LX" before "Mark LX", or the product's own name would be
#      replaced twice and the second pass would find the first one's result.
#   2. "jarvis-marklx" before "jarvis-mark", for the same reason: otherwise
#      "jarvis-marklx" would become "j4rv15lx".
#   3. "MarkLX" last, because it is the shortest and the most dangerous:
#      it is a substring of nothing else here, but it IS the QSettings
#      organization name, and getting it wrong moves the folder the
#      settings live in.
#
# Every rule below is a literal, never a pattern: "Mark LX" must not match
# "Mark LIX" nor "Mark LVII", and a regular expression would have to be
# written so carefully to prove it.
RULES: tuple[tuple[str, str], ...] = (
    ("JARVIS Mark LX", "J4RV15"),
    ("JARVIS-MarkLX", "J4RV15"),
    ("jarvis-marklx", "j4rv15"),
    ("jarvis-mark", "j4rv15"),
    ("jarvis_mark", "j4rv15"),
    ("JARVIS_STANDBY", "J4RV15_STANDBY"),
    ("MARK LX", "J4RV15"),
    ("Mark LX", "J4RV15"),
    ("MarkLX", "J4RV15"),
    ("marklx.log", "j4rv15.log"),
    ("marklx.sh", "j4rv15.sh"),
    ("marklx.png", "j4rv15.png"),
    ("jarvis.ico", "j4rv15.ico"),
    ("marklx-", "j4rv15-"),
    ("marklx_", "j4rv15_"),
    ("MARKLX-", "J4RV15-"),
    ("MARKLX_", "J4RV15_"),
    ("install_marklx", "install_j4rv15"),
    ("MARKLX_QT_PLATFORM", "J4RV15_QT_PLATFORM"),
    ("_marklx_reverse", "_j4rv15_reverse"),
    ("JARVIS_MARKLX_APP_DIR", "J4RV15_APP_DIR"),
    ("jarvis\\-marklx", "j4rv15"),
    ("jarvis@marklx.local", "b0.y.z4kr14@gmail.com"),
)

# The changes that a substitution cannot make, because they are not a
# substitution: they are a decision about a specific line.
#
# Each one is an EXACT piece of text, applied after the rules above, and
# each one exists because the mechanical rename would have got it wrong.
EXACT_RULES: tuple[tuple[str, str, str], ...] = (
    # The keyring scope. This is the id the OS keyring holds the settings
    # key under, and the entry that holds the user's API key was made
    # under the id the program had BEFORE the rename — "Jarvis". Leaving
    # APP_ID as "Jarvis" would keep the key reachable but would name the
    # program wrongly; changing it without the legacy id would orphan the
    # entry and the app would ask for a key the user already has. So the
    # id changes AND the old one is kept as a legacy id.
    ('APP_ID = "Jarvis"',
     'APP_ID = "J4RV15"',
     "the program's own id, which the keyring scopes the secrets under"),
    ("LEGACY_APP_IDS: tuple[str, ...] = ()",
     'LEGACY_APP_IDS: tuple[str, ...] = ("Jarvis",)',
     "the id the keyring entry was made under, kept so it still opens"),

    # The name the taskbar shows. The rules above turn "JARVIS — MARK LX"
    # into "JARVIS — J4RV15", which is a sentence nobody wants to read in
    # a title bar.
    ('"JARVIS — J4RV15"', '"J4RV15"', "the name in the title bar"),

    # The man page's own header, in the spelling the troff macros want.
    (".TH JARVIS-MARKLX", ".TH J4RV15", "the man page header"),

    # The launcher's override for the program's own folder. The rules
    # above rename the tail of the variable and leave the "JARVIS_" in
    # front of it, and a variable called JARVIS_J4RV15_APP_DIR is a name
    # that says nothing.
    ("JARVIS_J4RV15_APP_DIR", "J4RV15_APP_DIR", "the launcher's path override"),

    # The maintainer's name next to the address. The rules above change
    # the address; the NAME is the person, and this fork's maintainer is
    # not the product.
    ("J4RV15 <b0.y.z4kr14@gmail.com>", "B0yZ4kr14 <b0.y.z4kr14@gmail.com>",
     "the package maintainer's name"),

    # ── the readme's own wording ──────────────────────────────────────
    # The upstream's readme names the product in a few places where the
    # name is not a version and the sentence has to be rewritten with it.
    # These are the upstream's sentences; the fork's own section about
    # the fork is skipped above and keeps the upstream's name on purpose.
    # NOTE ON THE ORDER OF THESE: they run AFTER the blanket rules above,
    # so they are written against the text as it is by then. "MARK LX" is
    # already "J4RV15" when the title rule looks for it.
    ("# ⚙️ J4RV15 (60)", "# ⚙️ J4RV15",
     "the readme's title"),
    ("There is no MARK server", "There is no J4RV15 server",
     "the sentence about what leaves the machine"),
    ("\nMark 60/\n", "\nJ4RV15/\n",
     "the folder name in the project tree"),
    ("## 🗺️ Mark Roadmap\n\n| Mark | Focus |", "## 🗺️ Roadmap\n\n| Version | Focus |",
     "the roadmap's heading and its first column"),
    ("moving up a Mark never loses them", "moving up a version never loses them",
     "the shared row of the roadmap"),
    ("Before this Mark, the same idea", "Before that Mark, the same idea",
     "the sentence that meant 'before the release this section is about'"),
    ("written against an older Mark still imports", "written against an older release still imports",
     "the sentence about plugins written before"),
    ("a file from a **newer Mark** was rejected", "a file from a **newer release** was rejected",
     "the sentence about a plugin from a newer version"),
    ("**Mark LVI changes what that sentence can say about you.**",
     "**Since Mark LVI, that sentence can say more about you.**",
     "the sentence about what the local engine changed"),
)

# The strings that must come out the other side untouched. The script
# counts them before and after and complains if any of them moved.
PROTECTED: tuple[str, ...] = (
    "JARVIS CyberBot",
    "FatihMakes",
    "github.com/FatihMakes/Mark-LVII",
    "Mark LIX",
    "Mark LVIII",
    "Mark LVII",
    "Mark LVI",
    "Mark LV",
)

# The files that carry the name. Renaming the file is half of the rename:
# a systemd unit called j4rv15.service that installs a program calling
# itself jarvis-marklx is a system with two names.
RENAMES: tuple[tuple[str, str], ...] = (
    ("packaging/common/99-jarvis-marklx.rules", "packaging/common/99-j4rv15.rules"),
    ("packaging/common/jarvis-marklx.1", "packaging/common/j4rv15.1"),
    ("packaging/common/jarvis-marklx-autostart.desktop",
     "packaging/common/j4rv15-autostart.desktop"),
    ("packaging/common/jarvis-marklx.desktop", "packaging/common/j4rv15.desktop"),
    ("packaging/common/jarvis-marklx-launcher", "packaging/common/j4rv15-launcher"),
    ("packaging/common/jarvis-marklx.metainfo.xml", "packaging/common/j4rv15.metainfo.xml"),
    ("packaging/common/jarvis-marklx.service", "packaging/common/j4rv15.service"),
    ("packaging/debian/jarvis-marklx.lintian-overrides",
     "packaging/debian/j4rv15.lintian-overrides"),
    ("packaging/debian/jarvis-marklx.postinst", "packaging/debian/j4rv15.postinst"),
    ("packaging/debian/jarvis-marklx.postrm", "packaging/debian/j4rv15.postrm"),
    ("packaging/debian/jarvis-marklx.prerm", "packaging/debian/j4rv15.prerm"),
    ("packaging/debian/jarvis-marklx.udev", "packaging/debian/j4rv15.udev"),
    ("tools/jarvis_mark.py", "tools/j4rv15.py"),
    ("tools/install_marklx.py", "tools/install_j4rv15.py"),
    ("tools/_jarvis_mark_tests.py", "tools/_j4rv15_tests.py"),
    ("MARKLX_AUDIT_2026-12.md", "J4RV15_AUDIT_2026-12.md"),
    ("config/jarvis.ico", "config/j4rv15.ico"),
)

# The icon files, one per size. They are named after the package, and a
# desktop entry that asks for an icon the package no longer installs shows
# nothing at all.
ICON_DIR = "packaging/common/icons/hicolor"
ICON_SIZES = ("16x16", "24x24", "32x32", "48x48", "64x64", "128x128", "256x256")

# Files that are not text. They are not edited; they are only renamed.
BINARY_SUFFIXES = {".png", ".ico", ".zip", ".onnx", ".obj", ".jpg", ".jpeg", ".gif"}

# Folders that never hold anything to rename.
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".mypy_cache",
             ".pytest_cache", "build", "dist", "cloud_state"}


def text_files(root: Path) -> list[Path]:
    """Every text file under root that is worth reading."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() in BINARY_SUFFIXES:
                continue
            out.append(path)
    return out


def read_text(path: Path) -> str | None:
    """The file's text, or None when it is not text."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\0" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def scannable(text: str, name: str) -> list[str]:
    """The parts of a file the rules are allowed to touch.

    A block that is skipped is not scanned for leftovers either: it is
    where the upstream's own name is supposed to be, and finding it there
    is the point.
    """
    for filename, start, end in SKIP_BLOCKS:
        if filename != name:
            continue
        at = text.find(start)
        if at < 0:
            continue
        stop = text.find(end, at)
        if stop < 0:
            continue
        return [text[:at], text[stop:]]
    return [text]


def substitute(text: str, name: str = "") -> str:
    """The renamed text. The blocks this file holds are left alone."""
    for filename, start, end in SKIP_BLOCKS:
        if filename != name:
            continue
        at = text.find(start)
        if at < 0:
            continue
        stop = text.find(end, at)
        if stop < 0:
            continue
        head = _rules(text[:at])
        tail = _rules(text[stop:])
        return head + text[at:stop] + tail
    return _rules(text)


def _rules(text: str) -> str:
    for old, new in RULES:
        text = text.replace(old, new)
    for old, new, _ in EXACT_RULES:
        text = text.replace(old, new)
    return text


def count_protected(texts: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name in PROTECTED:
        counts[name] = sum(t.count(name) for t in texts)
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply the J4RV15 rename to a Mark LX tree.")
    parser.add_argument("root", nargs="?", default=".", help="the tree to rename (default: this one)")
    parser.add_argument("--check", action="store_true",
                        help="report what would change, and change nothing")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    files = text_files(root)
    before = []
    after = []
    changed: list[tuple[Path, int]] = []
    renamed_text: list[tuple[Path, str]] = []
    for path in files:
        text = read_text(path)
        if text is None:
            continue
        before.append(text)
        new_text = substitute(text, path.name)
        after.append(new_text)
        renamed_text.append((path, new_text))
        if new_text != text:
            hits = sum(text.count(old) for old, _ in RULES)
            hits += sum(text.count(old) for old, _, _ in EXACT_RULES)
            changed.append((path, hits))
            if not args.check:
                path.write_text(new_text, encoding="utf-8")

    # The renames. The file has to be moved AND its contents renamed, so
    # the move happens after the substitutions — a file that no longer
    # holds the old name would not be found by the rule that looks for it.
    renames: list[tuple[Path, Path]] = []
    for old, new in RENAMES:
        src, dst = root / old, root / new
        if src.is_file() and not dst.exists():
            renames.append((src, dst))
            if not args.check:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
    for size in ICON_SIZES:
        src = root / ICON_DIR / size / "apps" / "jarvis-marklx.png"
        dst = root / ICON_DIR / size / "apps" / "j4rv15.png"
        if src.is_file() and not dst.exists():
            renames.append((src, dst))
            if not args.check:
                shutil.move(str(src), str(dst))

    # What is left of the old name anywhere in the tree. The scan is over
    # the RENAMED text, not over the files on disk: in --check nothing was
    # written, so reading the disk would report every file as a leftover.
    # Anything still here is a place the rules did not reach — a new file
    # upstream added, or a new spelling — and the human has to look at it.
    leftovers: list[tuple[Path, list[str]]] = []
    for path, text in renamed_text:
        hits = []
        for part in scannable(text, path.name):
            hits += [old for old, _ in RULES if old in part]
            hits += [old for old, _, _ in EXACT_RULES if old in part]
        if hits:
            leftovers.append((path, sorted(set(hits))))

    protected_before = count_protected(before)
    protected_after = count_protected(after)
    moved_protected = [name for name in PROTECTED
                        if protected_before[name] != protected_after[name]]

    mode = "would change" if args.check else "changed"
    print(f"J4RV15 rebrand — {root}")
    print(f"  {mode}: {len(changed)} file(s) with the old name in them")
    for path, hits in changed[:40]:
        print(f"      {path.relative_to(root)}  ({hits})")
    if len(changed) > 40:
        print(f"      ... and {len(changed) - 40} more")
    print(f"  {mode}: {len(renames)} file name(s)")
    for src, dst in renames:
        print(f"      {src.relative_to(root)}  ->  {dst.relative_to(root)}")

    if moved_protected:
        print("  FAILED — these must not move, and they did:", file=sys.stderr)
        for name in moved_protected:
            print(f"      {name!r}: {protected_before[name]} -> {protected_after[name]}",
                  file=sys.stderr)
        return 1
    print("  the upstream's authorship and the other assistant were not touched")

    if leftovers:
        print("  LEFT OVER — look at these, the rules did not reach them:")
        for path, hits in leftovers[:40]:
            names = ", ".join(repr(h) for h in hits)
            print(f"      {path.relative_to(root)}  ({names})")
        if len(leftovers) > 40:
            print(f"      ... and {len(leftovers) - 40} more")
        return 1

    print("  nothing of the old name is left in the tree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

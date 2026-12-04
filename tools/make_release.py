"""
Make a clean copy of this folder to publish.

    python tools/make_release.py                 -> "<this folder> - release" beside it
    python tools/make_release.py D:\\out\\Mark58   -> that folder (must not exist yet)

WHY, WHEN .gitignore ALREADY LISTS THE PRIVATE FILES
    .gitignore only protects what goes through git. A folder dragged into a
    GitHub upload, zipped, or copied to a friend takes EVERYTHING with it: the
    API keys (config/api_keys.json), the assistant's memory of you, your
    routines, and logs/ — which holds transcripts of what you said to it.

WHAT IT DOES
    1. Copies exactly the files git would publish: tracked files plus new ones,
       minus everything .gitignore excludes (`git ls-files -co --exclude-standard`).
       Tool folders of the editor and of coding assistants (.claude, .vscode,
       .idea) are left out as well.
       When there is no git, or this folder is not a repository, the
       .gitignore file is read directly instead — the answer is the same, and
       "no git here" never becomes "publish everything".
    2. Scans the copy for anything that still looks private: API-key shapes
       (Google "AIza…", OpenAI-style "sk-…"), token and credential files, and
       this computer's user name or home folder written into a file.
       Every hit is listed, and the copy is marked NOT READY until they are gone.

Nothing in the original folder is changed or deleted.
"""
from __future__ import annotations

import getpass
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SKIP_DIRS = (".git/", ".claude/", ".vscode/", ".idea/")
_SECRET_FILES = re.compile(r"(api_keys\.json|token[^/]*\.json|client_secret[^/]*\.json|"
                           r"credentials[^/]*\.json|\.env(\..*)?)$", re.IGNORECASE)
_KEY_SHAPES = [
    ("a Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("an OpenAI-style secret key", re.compile(r"\bsk-[A-Za-z0-9_\-]{24,}")),
]
# There is no list of extensions here, and that is the point: a whitelist of
# extensions is a hole with the file names in it. A file is read if it is
# text, whatever it is called.
# A file bigger than this is not read as text: the regexes over it cost more
# than they are worth. Its BYTES are still searched — a path inside a big
# file is a path.
_TEXT_LIMIT = 2_000_000
_CHUNK = 1_000_000


def publishable_files() -> list[str]:
    """The files that may be published.

    git is asked first, because in a clone its answer is exact. When there is
    no git, or this folder is not a repository at all, the .gitignore file is
    read directly (core/release_files.py) — because "there is no git here"
    must never turn into "publish everything": that is where the API keys,
    the conversation history and the logs live.
    """
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"],
                             cwd=ROOT, capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        sys.path.insert(0, str(ROOT))
        try:
            from core import release_files
        except Exception as e:
            sys.exit(f"could not read .gitignore without git: {e!r}")
        files = release_files.publishable_files(ROOT)
        print(f"(no git here — read .gitignore directly: {len(files)} files)")
        return files
    files = [f for f in out.stdout.decode("utf-8", "replace").split("\0") if f]
    return [f for f in files if not f.replace("\\", "/").startswith(_SKIP_DIRS)
            and (ROOT / f).is_file()]


def scan(dest: Path, files: list[str]) -> list[str]:
    """Anything in the copy that still looks private.

    EVERY file is looked at. The extension is not a security boundary: the
    home folder is written in a .patch, in a PKGBUILD with no extension at
    all, in a debian/rules and in a man page named "j4rv15.1" — and a
    scanner that reads only the extensions it knows does not see any of
    them. Measured on 2026-12-04: it said "NOT READY" and named two files,
    while a third carried the same home folder, because it was a .patch.

    So a file is read if it is TEXT, whatever it is called. The home folder
    and the user name are looked for as BYTES, so they are found in a file
    of any kind; the shapes of a key are looked for in the text, because a
    string that looks like a key inside a picture is noise, not a leak.
    """
    problems = []
    user = ""
    try:
        user = getpass.getuser()
    except Exception:
        pass
    home = str(Path.home())
    markers = [m for m in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")} if m]
    marker_bytes = [(m, m.encode("utf-8", "ignore")) for m in markers]
    user_rx = (re.compile(rb"[\\/]" + re.escape(user).encode() + rb"[\\/]")
               if user and len(user) >= 4 else None)
    for rel in files:
        if _SECRET_FILES.search(rel.replace("\\", "/")):
            problems.append(f"{rel}: a key or credential file")
            continue
        path = dest / rel
        try:
            size = path.stat().st_size
        except Exception:
            continue
        try:
            raw = path.read_bytes() if size <= _TEXT_LIMIT else b""
        except Exception:
            continue
        # ── the paths, as bytes, in every file ──────────────────────────────
        hit = ""
        for m, mb in marker_bytes:
            if mb and (mb in raw or (size > _TEXT_LIMIT and _big_has(path, mb))):
                hit = m
                break
        if hit:
            problems.append(f"{rel}: contains this computer's home folder ({hit})")
        elif user_rx and (user_rx.search(raw) or
                          (size > _TEXT_LIMIT and _big_has(path, user_rx))):
            problems.append(f"{rel}: contains a path with your user name ({user})")
        # ── the key shapes, in the text ──────────────────────────────────────
        if size > _TEXT_LIMIT:
            continue
        if b"\x00" in raw[:65536]:
            continue                      # a picture is not text
        text = raw.decode("utf-8", errors="ignore")
        for label, rx in _KEY_SHAPES:
            if rx.search(text):
                problems.append(f"{rel}: contains what looks like {label}")
    return problems


def _big_has(path: Path, needle) -> bool:
    """Whether a file bigger than the text limit holds the bytes given.

    Read in pieces, because the whole point of the limit is not to hold a
    huge file in memory — and a path that crosses a piece boundary still
    has to be found, so the tail of each piece is carried over.
    """
    rx = needle if hasattr(needle, "search") else None
    want = needle if rx is None else None
    try:
        with path.open("rb") as fh:
            carry = b""
            while True:
                chunk = fh.read(_CHUNK)
                if not chunk:
                    return False
                buf = carry + chunk
                if want is not None and want in buf:
                    return True
                if rx is not None and rx.search(buf):
                    return True
                carry = buf[-4096:]
    except Exception:
        return False
    return False


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__.strip())
        print("\nusage: python tools/make_release.py [DESTINATION]")
        return 0
    dest = Path(args[0]) if args else ROOT.with_name(ROOT.name + " - release")
    if dest.exists():
        sys.exit(f"{dest} already exists - choose another folder or delete it first.")
    files = publishable_files()
    for rel in files:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    left_out = sum(1 for _ in ROOT.rglob("*") if _.is_file()) - len(files)
    print(f"Copied {len(files)} files to {dest}")
    print(f"Left out {left_out} files: private data, caches, logs, .git and editor folders.")
    problems = scan(dest, files)
    if problems:
        print("\nNOT READY - remove or fix these in the copy before publishing:")
        for p in problems:
            print("  -", p)
        return 1
    print("\nNo keys, credential files or personal paths found. Ready to publish.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

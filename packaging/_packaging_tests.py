"""Tests for the two system packages - run: python packaging/_packaging_tests.py

The Debian package and the Arch package had never been BUILT. Everything
about them had been written on paper and checked by reading, which is
exactly the kind of code that looks right and ships a broken artefact.

Three bugs showed up the first time they were built, and all three are the
same mistake wearing different clothes: the build system did not do what
its author assumed it did.

  * THE DEBIAN PACKAGE INSTALLED NOTHING OF THE PROGRAM. "dh prep" calls
    "dh auto clean", and "dh binary" calls "dh prep" AGAIN - after "dh
    build" has already run. So everything the build step had copied into
    the staging tree was wiped again before the .deb was assembled.
    Measured: the first .deb was 85 KB and had no /usr/lib/j4rv15 in it.
    The program has to be installed by the step that runs AFTER the last
    clean, which is dh_auto_install.

  * THE ARCH PACKAGE LOOKED FOR ITS LAUNCHER IN THE WRONG PLACE. It read
    "$startdir/common/j4rv15-launcher", but common/ is a SIBLING of arch/,
    inside packaging/ - not inside packaging/arch/. The package() function
    died on the first install line.

  * THE LIBRARIES WERE NAMED AFTER THE DISTRIBUTION, NOT AFTER PyPI.
    "python-pdfplumber", "python-sgp4" and "python-tinytuya" do not exist;
    pip answered "Could not find a version that satisfies the requirement".
    And a version specifier written without quotes is a shell redirection:
    "google-genai>=2.8.0,<3" makes the shell read the file "=2.8.0".

The tests below check the properties that would have caught each one. The
end-to-end build is the real proof, but it needs debhelper and a network,
so it only runs when J4RV15_DEB_BUILD=1 says so.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
DEBIAN = PACKAGING / "debian"
ARCH = PACKAGING / "arch"

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _target(text, name):
    """The body of one make target in debian/rules."""
    out = []
    inside = False
    for line in text.splitlines():
        if line.startswith(name + ":"):
            inside = True
            continue
        if not inside:
            continue
        if not line.strip() or not line[0].isspace():
            break
        out.append(line)
    return "\n".join(out)


def _pypi_names(text):
    """The package names in a quoted requirements list."""
    found = []
    for m in re.finditer(r"'([A-Za-z0-9_.\-]+)(?:[<>=!~][^']*)?'", text):
        found.append(m.group(1))
    return found


# ── THE DEBIAN PACKAGE ─────────────────────────────────────────────────────
rules = (DEBIAN / "rules").read_text(encoding="utf-8")

install = _target(rules, "override_dh_auto_install")
build = _target(rules, "override_dh_auto_build")
clean = _target(rules, "override_dh_auto_clean")
configure = _target(rules, "override_dh_auto_configure")

# The program has to go into the package by the step that runs after the
# LAST clean. "dh binary" runs "dh prep" (which runs "dh auto clean")
# after "dh build" has run - measured, the first .deb shipped without the
# code because the build step's output was wiped by that clean.
check("the debian package installs the program in dh_auto_install",
      "$(APPDIR)" in install and "core" in install,
      "the copy is not in the install step")
check("the debian package does not install the program in dh_auto_build",
      "$(APPDIR)" not in build,
      "dh_auto_build's output is wiped by the clean that dh binary runs")
check("the debian package answers dh_auto_configure",
      "override_dh_auto_configure:" in rules,
      "debhelper 13 removed the feature and the step has to be answered")
check("the debian clean does not leave a stale staging tree",
      "rm -rf debian/$(PKG)" in clean or "rm -rf debian/j4rv15" in clean,
      "the staging tree has to be cleanable")

# A version specifier written bare is a shell redirection.
pip_block = re.search(r"PIP_REQUIREMENTS\s*:?=?\s*\\\n(.*?)\n\n", rules, re.S)
check("the debian package declares its pip requirements",
      pip_block is not None)
if pip_block:
    block = pip_block.group(1)
    specs = [s for s in re.findall(r"^\s*(.+?)\s*\\?\s*$", block, re.M) if s]
    unquoted = [s for s in specs if not (s.startswith("'") and s.endswith("'"))]
    check("every debian pip requirement is quoted",
          not unquoted,
          "a bare '>=' is a shell redirection: " + ", ".join(unquoted))

# ── THE DEBIAN DEPENDENCIES ───────────────────────────────────────────────
# The shared libraries are named differently in Debian and in Arch, and the
# Debian control file had the ARCH names. Measured 2026-12-04 inside
# debian:bookworm: apt answered "not installable" for every one of them
# and the package could not be installed at all.
#
# The pairs are measured, not guessed: apt-cache inside the container says
# which name Debian ships.
_DEBIAN_NAMES = {
    "alsa-lib": "libasound2",
    "libxkbcommon": "libxkbcommon0",
    "libxkbcommon-x11": "libxkbcommon-x11-0",
    "xcb-util-cursor": "libxcb-util1",
    "xcb-util-wm": "libxcb-util1",
    "xcb-util-keysyms": "libxcb-util1",
    "xcb-util-renderutil": "libxcb-util1",
    "xcb-util-image": "libxcb-util1",
    "xcb-util-xinerama": "libxcb-util1",
    "xcb-util-icccm": "libxcb-util1",
}

control = (DEBIAN / "control").read_text(encoding="utf-8")


def _control_section(name):
    """The package names of one field of the control file."""
    out = []
    inside = False
    for line in control.splitlines():
        if not line.strip():
            inside = False
            continue
        if not line[0].isspace():
            inside = line.strip() == name + ":"
            continue
        if inside:
            out.append(line.strip().rstrip(","))
    return out


depends = _control_section("Depends")
recommends = _control_section("Recommends")
suggests = _control_section("Suggests")

# A COMMENT INSIDE A FIELD IS NOT A COMMENT. In deb822, an indented line
# continues the field above it, and dpkg-gencontrol reads it as one more
# dependency. Measured 2026-12-04: the build died with "can't parse
# dependency # Hyprland is not in Debian bookworm ..." — a comment that
# looked like a comment everywhere except to the tool that reads the file.
for field in ("Depends", "Recommends", "Suggests"):
    for name in _control_section(field):
        check(f"no comment inside the debian {field} field",
              not name.startswith("#"),
              f"-> {name!r}")

for arch_name, debian_name in sorted(_DEBIAN_NAMES.items()):
    check(f"the debian package does not depend on the arch name: {arch_name}",
          arch_name not in depends)
    check(f"the debian package depends on: {debian_name}",
          debian_name in depends)

# Debian has no "python3-sounddevice": the app takes sounddevice from pip
# and the C library it loads from libportaudio2. Measured 2026-12-04 with
# apt-cache inside debian:bookworm — "python3-sounddevice" is not a
# package, and apt answered "not installable" for it, which stopped the
# whole installation.
check("the debian package does not depend on python3-sounddevice",
      "python3-sounddevice" not in depends)
check("the debian package depends on the portaudio library",
      "libportaudio2" in depends)

# The same table for Arch, measured with pacman -Ss on 2026-12-04: the
# xinerama and icccm parts are not packages of their own there, they are
# inside "xcb-util".
_ARCH_NAMES = {
    "xcb-util-xinerama": "xcb-util",
    "xcb-util-icccm": "xcb-util",
}

# A Recommends the archive does not have warns on EVERY install. Hyprland
# is not in Debian bookworm.
check("hyprland is not a hard recommendation of the debian package",
      "hyprland" not in recommends)
check("hyprland is still suggested",
      "hyprland" in suggests)

# ── THE ARCH PACKAGE ──────────────────────────────────────────────────────
pkgbuild = (ARCH / "PKGBUILD").read_text(encoding="utf-8")

arch_depends = [line.strip().strip("'\"")
                for line in pkgbuild.splitlines()
                if line.strip().startswith("'") and "=" not in line]
for arch_name, real_name in sorted(_ARCH_NAMES.items()):
    check(f"the arch package does not depend on: {arch_name}",
          arch_name not in arch_depends)
    check(f"the arch package depends on: {real_name}",
          real_name in arch_depends)

# Every path the package reads has to exist where it says it is.
paths = []
for m in re.finditer(r"\$(startdir|_common)([^\s\"'\\)]*)", pkgbuild):
    root, frag = m.group(1), m.group(2).rstrip("\\")
    if not frag:
        continue
    base = ARCH if root == "startdir" else PACKAGING / "common"
    paths.append((root, frag, base / frag.lstrip("/")))
check("the arch package reads at least one path",
      bool(paths))
for root, frag, target in sorted(set(paths)):
    target = target.resolve()
    if any(ch in frag for ch in "*?["):
        from glob import glob as _glob
        found = _glob(str(target))
        check(f"the arch path exists: {frag}", bool(found),
              f"-> {target}")
    else:
        check(f"the arch path exists: {frag}", target.exists(),
              f"-> {target}")

# ── THE TWO PACKAGES MUST AGREE ──────────────────────────────────────────
# The pip list is what the DISTRIBUTION does not ship, so the two lists
# are not the same list: Debian ships less of what the app imports than
# Arch does (measured 2026-12-04 with apt-cache inside debian:bookworm:
# there is no python3-sounddevice, no python3-mss, no python3-nvidia-ml-py
# and no python3-playwright). Debian's list is therefore a SUPERSET of
# Arch's, and every library neither distribution ships has to be in BOTH.
debian_names = set()
if pip_block:
    debian_names = set(_pypi_names(pip_block.group(1)))
arch_block = re.search(r"pip_requirements=\((.*?)\n\)", pkgbuild, re.S)
check("the arch package declares its pip requirements", arch_block is not None)
arch_names = set(_pypi_names(arch_block.group(1))) if arch_block else set()
check("the debian package installs everything the arch one does",
      arch_names <= debian_names,
      f"missing in debian: {sorted(arch_names - debian_names)}")

# What NEITHER distribution ships. A library missing from one of the two
# lists is a library that is not there at runtime on that system.
_NEITHER_SHIPS = (
    "google-genai", "onnxruntime", "py3langid", "python-pptx", "pdfplumber",
    "sgp4", "tinytuya", "ddgs", "youtube-transcript-api", "pyautogui",
    "pygetwindow",
)
for name in _NEITHER_SHIPS:
    check(f"the debian package installs {name}", name in debian_names)
    check(f"the arch package installs {name}", name in arch_names)

# What only Debian is missing, measured with apt-cache in debian:bookworm.
# Debian takes these from pip; Arch takes them from its own repositories.
for name in ("sounddevice", "mss", "nvidia-ml-py", "playwright"):
    check(f"the debian package installs {name} from pip", name in debian_names)

# The names are PyPI names, not distribution names. These three are the
# ones pip rejected, in the first build.
for wrong in ("python-pdfplumber", "python-sgp4", "python-tinytuya"):
    check(f"no distribution name in the pip requirements: {wrong}",
          wrong not in pip_block.group(1) if pip_block else True)
for right in ("pdfplumber", "sgp4", "tinytuya"):
    check(f"the PyPI name is in the debian requirements: {right}",
          right in pip_block.group(1) if pip_block else False)
    check(f"the PyPI name is in the arch requirements: {right}",
          right in arch_names)

# ── THE MAN PAGE AND THE LAUNCHER MUST AGREE ─────────────────────────────
# The man page documents three options. Measured 2026-12-04, the first
# time the package was installed: the launcher passed EVERY argument to
# main.py, which takes none — so "j4rv15 --check" started the whole
# assistant instead of reporting anything, and the man page described a
# command that did not exist.
manpage = (PACKAGING / "common" / "j4rv15.1").read_text(encoding="utf-8")
launcher = (PACKAGING / "common" / "j4rv15-launcher").read_text(encoding="utf-8")

# The options the man page lists, read out of the .TP blocks.
options = []
for m in re.finditer(r"^\.TP\n(?:\.B\\?-?\s*)?(.*?)\n", manpage, re.M):
    raw = m.group(1).replace("\\-", "-").replace(".B ", "").replace(".BR ", "")
    for word in raw.split():
        if word.startswith("-"):
            options.append(word.rstrip(","))
check("the man page lists some options", bool(options), str(options))
for option in options:
    check(f"the launcher handles the option the man page lists: {option}",
          option in launcher,
          "the man page promises it and the launcher does not have it")

# The version. One file, and both packages ship it; the metadata of each
# distribution has to say the same thing.
version_file = (ROOT / "VERSION")
check("the project has a VERSION file", version_file.is_file())
if version_file.is_file():
    version = version_file.read_text(encoding="utf-8").strip()
    pkgver = re.search(r"^pkgver=(.+)$", pkgbuild, re.M)
    check("the arch package version matches the VERSION file",
          pkgver is not None and pkgver.group(1).strip() == version,
          f"pkgver={pkgver.group(1) if pkgver else '?'} VERSION={version}")
    changelog = (DEBIAN / "changelog").read_text(encoding="utf-8")
    m = re.match(r"j4rv15 \(([0-9.]+)", changelog)
    check("the debian package version matches the VERSION file",
          m is not None and m.group(1) == version,
          f"changelog={m.group(1) if m else '?'} VERSION={version}")
    check("the launcher reads the VERSION file", "VERSION" in launcher)

# ── THE END-TO-END BUILD ──────────────────────────────────────────────────
# The real proof. It needs debhelper and a network, so it is opt-in.
if os.environ.get("J4RV15_DEB_BUILD") == "1":
    import shutil
    import subprocess
    import tempfile

    if shutil.which("dpkg-buildpackage"):
        tree = Path(tempfile.mkdtemp(prefix="j4rv15-deb-test-"))
        try:
            src = subprocess.run(
                ["git", "archive", "HEAD"], cwd=ROOT, capture_output=True,
                check=True).stdout
            subprocess.run(["tar", "-x", "-C", str(tree)], input=src,
                           check=True)
            shutil.copytree(DEBIAN, tree / "debian", dirs_exist_ok=True)
            (tree / "debian" / "rules").chmod(0o755)
            out = subprocess.run(
                ["dpkg-buildpackage", "-b", "-us", "-uc"], cwd=tree,
                capture_output=True, text=True)
            debs = list(tree.parent.glob("j4rv15_*.deb"))
            check("the debian package builds", bool(debs),
                  out.stderr[-800:] if out.stderr else "")
            if debs:
                listing = subprocess.run(
                    ["dpkg-deb", "-c", str(debs[0])], capture_output=True,
                    text=True).stdout
                check("the debian package carries the program",
                      "./usr/lib/j4rv15/main.py" in listing)
                check("the debian package carries the launcher",
                      "./usr/bin/j4rv15" in listing)
                check("the debian package carries the venv",
                      "./usr/lib/j4rv15/venv/bin/python" in listing)
        finally:
            shutil.rmtree(tree, ignore_errors=True)
    else:
        print("SKIP the debian build: dpkg-buildpackage is not here")


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

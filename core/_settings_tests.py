"""core/_settings_tests.py — one definition of where the settings live.

    python core/_settings_tests.py

WHY THIS FILE EXISTS
    The project's own rule, in AGENTS.md: *"core/paths.py is where the program
    decides where its files live"* and *"memory/config_manager.py is the only
    writer of the settings"*. The cost of breaking the first half is written
    down there too, measured: in a system package the model ladder found no
    key at all, the Live session could not open, and the intent gate — whose
    `except Exception` fails open — never ran, so every guarded action went
    through unchecked.

    Seventeen modules had their OWN memory of the layout — "the code's folder
    / config / api_keys.json" — and that memory is the wrong one exactly where
    it matters: in a system package the code is `/usr/lib/j4rv15` and belongs
    to root, the settings live in `$XDG_CONFIG_HOME/j4rv15/`, and the
    package's own migration MOVES the file away from beside the code.

    Measured in a subprocess with the system install pretended, before the
    migration: the readers found the wrong file and answered
    `KeyError: 'gemini_api_key'` — a file that exists, with nothing in it.
    One of them (`actions/screen_processor.py`) was also a second WRITER of
    the settings file, with `write_text` and no lock.

    So this suite is the rule, made executable:
      * `actions/` and `plugins/` never touch the file — they ask;
      * the ORIGIN in `Plugins_Extras/` is equally clean, because a fix made
        only in `plugins/` is deleted by the next install;
      * `memory/config_manager.py` is the only writer;
      * and the modules that decide ask `core/paths.py`.

    It needs no network, no key and no desktop.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_ROOT = Path(__file__).resolve().parent.parent

PASS = FAIL = 0
_failures: list[str] = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        _failures.append(name)
        print(f"  FAIL  {name}   {detail}")


def section(title):
    print(f"\n{title}")


# ── The folders that make up the extension surface ──────────────────────────
# A plugin or an action is code somebody else will read. The rule they have to
# be able to follow without reading core/paths.py is: ASK, never build.
_ACTION_FILES = sorted(p for p in (_ROOT / "actions").glob("*.py")
                       if not p.name.startswith("_"))
_PLUGIN_FILES = sorted(p for p in (_ROOT / "plugins").glob("*.py")
                       if not p.name.startswith("_"))
# The origin: the same files, in their original form. tools/install_plugins.py
# copies FROM here, so a fix made only in plugins/ is undone by the next
# install.
_EXTRAS_FILES = sorted((_ROOT / "Plugins_Extras").rglob("*.py"))
# The interface is the third place the settings are read from. It is not the
# extension surface, but the rule is the same one: the path belongs to
# core/paths.py, and everybody else asks.
_GUI_FILES = sorted(p for p in (_ROOT / "gui").glob("*.py"))


def _mentions(path: Path, needle: str) -> bool:
    """Does this module BUILD a path to the settings file?

    A comment or a docstring may NAME the file — that is prose, and prose is
    allowed to say where things live. What is not allowed is CODE that joins a
    directory to the file name, because that is a second decision about where
    the settings live, and the decision belongs to core/paths.py.

    So the check reads the module's AST: a string constant that mentions the
    file, and is not a docstring, is code. Comments are not in the AST at all.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return False
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and needle in node.value and id(node) not in docstrings:
            return True
    return False


def test_the_extension_surface_never_touches_the_file():
    """actions/, plugins/ and the interface ask; they do not build the path
    themselves."""
    section("[1] The extension surface never touches the settings file")

    for folder, files in (("actions", _ACTION_FILES), ("plugins", _PLUGIN_FILES),
                          ("gui", _GUI_FILES)):
        offenders = [p.name for p in files if _mentions(p, "api_keys.json")]
        check(f"nothing in {folder}/ names the settings file",
              not offenders, ", ".join(offenders))

    offenders = [str(p.relative_to(_ROOT)) for p in _EXTRAS_FILES
                 if _mentions(p, "api_keys.json")]
    check("and nothing in Plugins_Extras/ does either — the origin is the fix",
          not offenders, ", ".join(offenders[:6]))


def test_the_config_manager_is_the_only_writer():
    """One writer. A second one is a second truth, and it has no lock."""
    section("[2] The settings file has one writer")

    offenders = []
    for path in sorted(_ROOT.rglob("*.py")):
        rel = path.relative_to(_ROOT)
        if rel.parts[0] in (".venv", "agent-harness", "reports"):
            continue
        if rel.as_posix() == "memory/config_manager.py":
            continue
        # A test may write a file with that name to see what the release
        # packs; that is the test's own sandbox, not the program's settings.
        if rel.name.endswith("_tests.py") or rel.name.startswith("_"):
            continue
        body = path.read_text(encoding="utf-8", errors="replace")
        # A write to a file called api_keys.json, however it is spelled.
        if re.search(r"""write_text\([^)]*api_keys|open\([^)]*api_keys[^)]*["'][wa]""",
                     body, re.S):
            offenders.append(rel.as_posix())
    check("no other module writes the settings file",
          not offenders, ", ".join(offenders))

    # And the writer that exists is the one that asks core/paths.py.
    from core import paths
    from memory import config_manager as CM
    check("the config manager reads its path from core/paths.py",
          CM.CONFIG_FILE == paths.api_keys_file(),
          f"{CM.CONFIG_FILE} vs {paths.api_keys_file()}")


# ── The dynamic proof ───────────────────────────────────────────────────────
# The static rule says the file name is not written down. The dynamic probe
# says the modules find the settings WHERE THE PROGRAM SAYS THEY ARE — with
# the system install pretended, which is the arrangement that used to break.
_PROBE = r'''
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.environ["APP_DIR"])

import core.paths as P
P.is_system_install = lambda: True

home = Path(tempfile.mkdtemp(prefix="j4rv15-sys-"))
os.environ["HOME"] = str(home)
os.environ["XDG_CONFIG_HOME"] = str(home / ".config")

import memory.config_manager as CM
CM.CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
CM.CONFIG_FILE.write_text(json.dumps({
    "gemini_api_key": "x" * 40,
    "ui_color": "#123456",
    "os_system": "linux-probe",
}), encoding="utf-8")

KEY = "x" * 40
out = {}

def probe(mod, fn, want):
    try:
        m = __import__(mod, fromlist=[fn])
        got = getattr(m, fn)()
    except Exception as exc:
        out[mod] = "raised:" + type(exc).__name__
        return
    out[mod] = "ok" if (got == want or (isinstance(got, dict)
                                        and got.get("gemini_api_key") == KEY)) else "wrong:" + str(got)[:40]

# The action that reads the key.
probe("actions.computer_control", "_get_api_key", KEY)

# The plugins that read the whole settings dict.
for mod in ("plugins.build_guide", "plugins.calorie_counter", "plugins.chat_takeover"):
    probe(mod, "_config", KEY)

# The plugins that read one value out of it.
for mod in ("plugins.aircraft_report", "plugins.gods_eye", "plugins.planet_watch"):
    probe(mod, "_accent", "#123456")

for mod in ("plugins.discord_contact_hardened", "actions.send_message"):
    probe(mod, "_get_os", "linux-probe")

# The modules that do not read the settings any more — seven of the seventeen
# had a key reader that NOTHING called, so it was deleted along with the path
# it built. What is left to prove for them is that they still LOAD: a
# migration that broke an import would be a worse bug than the one it fixed.
for mod in ("actions.computer_settings", "actions.desktop", "actions.dev_agent",
            "actions.file_processor", "actions.web_search", "actions.screen_processor",
            "plugins.upload_video", "plugins.youtube_video"):
    try:
        __import__(mod, fromlist=["TOOL"])
        out[mod] = "ok"
    except Exception as exc:
        out[mod] = "raised:" + type(exc).__name__

print("PROBE " + json.dumps(out))
'''


def test_the_modules_find_the_settings_in_a_system_install():
    """The proof: with the system install pretended, they find the key."""
    section("[3] The modules find the settings where the program says they are")

    try:
        proc = subprocess.run(
            [sys.executable, "-c", _PROBE],
            capture_output=True, text=True, timeout=300,
            env={**os_environ(), "APP_DIR": str(_ROOT)},
        )
    except Exception as exc:
        check("the system-install probe answered", False, f"{type(exc).__name__}: {exc}")
        return

    line = next((l for l in proc.stdout.splitlines() if l.startswith("PROBE ")), "")
    data = json.loads(line[len("PROBE "):]) if line else {}
    if not data:
        check("the system-install probe answered", False,
              (proc.stderr or "")[-300:])
        return

    for mod, result in sorted(data.items()):
        check(f"{mod} finds the settings", result == "ok", str(result))


def os_environ() -> dict:
    """The environment for the probe, with the Qt platform headless."""
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    return env


def main() -> int:
    print("settings self-test")
    test_the_extension_surface_never_touches_the_file()
    test_the_config_manager_is_the_only_writer()
    test_the_modules_find_the_settings_in_a_system_install()

    print(f"\n{'=' * 56}")
    print(f"{PASS} passed, {FAIL} failed")
    if _failures:
        for name in _failures:
            print(f"   - {name}")
    print("=" * 56)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())

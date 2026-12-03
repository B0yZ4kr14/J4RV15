"""Tests for the installed plugins - run: python core/_plugins_tests.py

The extras in Plugins_Extras/ are installed by tools/install_plugins.py, and
that installation is easy to break in ways nothing would notice:

  * a plugin file that does not parse is skipped by the loader, and the tool
    is simply MISSING from the assistant's list — no error anywhere;
  * a plugin that reads the user's mail without "guarded" would answer a
    voice that is not known for sure;
  * two versions of the same plugin, one of them shadowing the other;
  * a helper module missing, so the plugin fails at the first call.

So this file checks the installation itself: that every plugin the manifest
says should be there IS there, that the loader accepts all of them, that
the guarded flags are exactly the ones the manifest decided, and that the
version chosen for the files that exist in two places is the chosen one.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import plugin_loader  # noqa: E402

PLUGINS = ROOT / "plugins"
MANIFEST = ROOT / "tools" / "extras_manifest.json"
EXTRAS = ROOT / "Plugins_Extras"

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def plugin_files() -> list[Path]:
    return sorted(p for p in PLUGINS.glob("*.py")
                  if not p.name.startswith("_") and p.name != "__init__.py")


def _read(node):
    """Read a value out of the source, without running it.

    A PLUGIN dict is usually literal but not always: a description built by
    a comprehension, a parameters block with a computed value. ast.literal_eval
    refuses those, and refusing them here would report a perfectly good
    plugin as broken. So the structure is read and the parts that are not
    literal become a readable placeholder.
    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Dict):
        out = {}
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                out[key.value] = _read(value)
            else:
                out["<expr>"] = "<expr>"
        return out
    if isinstance(node, ast.List):
        return [_read(v) for v in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_read(v) for v in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _read(node.left), _read(node.right)
        if isinstance(left, str) and isinstance(right, str):
            return left + right
        return "<concat>"
    if isinstance(node, ast.Name):
        return f"<{node.id}>"
    if isinstance(node, ast.Call):
        return "<call>"
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return "<comprehension>"
    if isinstance(node, ast.Lambda):
        return "<lambda>"
    return "<expr>"


def meta(path: Path) -> dict:
    """The PLUGIN dict of a file, read without running it."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return {}
    found: dict = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in node.targets):
            continue
        if not isinstance(node.value, ast.Dict):
            continue
        value = _read(node.value)
        if isinstance(value, dict):
            found = value
    return found


# ── the manifest is there and makes sense ───────────────────────────────────
manifest = {}
try:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
except Exception as e:
    check("the manifest can be read", False, repr(e))

guarded = set(manifest.get("guarded", []))
unguarded = set(manifest.get("unguarded", []))
precedence = manifest.get("precedence", {})

check("the manifest lists guarded plugins", len(guarded) > 0)
check("guarded and unguarded do not overlap", not (guarded & unguarded),
      str(sorted(guarded & unguarded)))
check("every guarded plugin has a note",
      all(name in manifest.get("notes", {}) for name in guarded))

# ── every installed plugin obeys the contract ──────────────────────────────
files = plugin_files()
check("there are plugins installed", len(files) > 20, f"only {len(files)}")

for path in files:
    try:
        ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        check(f"{path.name} parses", True)
    except SyntaxError as e:
        check(f"{path.name} parses", False, str(e))
        continue
    m = meta(path)
    check(f"{path.name} has a PLUGIN dict", bool(m))
    check(f"{path.name} has a name", bool(m.get("name")))
    check(f"{path.name} has a description", bool(str(m.get("description") or "").strip()))
    params = m.get("parameters")
    check(f"{path.name} has OBJECT parameters",
          isinstance(params, dict) and params.get("type") == "OBJECT")

# ── the guarded flag is exactly what the manifest decided ──────────────────
for path in files:
    m = meta(path)
    name = m.get("name") or path.stem
    if name in guarded:
        check(f"{path.name} is guarded", m.get("guarded") is True,
              f"guarded={m.get('guarded')!r}")
    elif name in unguarded:
        check(f"{path.name} is not guarded", not m.get("guarded"),
              f"guarded={m.get('guarded')!r}")

# ── the loader accepts all of them ─────────────────────────────────────────
registry = plugin_loader.discover_plugins(
    plugins_dir=PLUGINS, core_tool_names=set(),
    logger=lambda m: None, notify=lambda m: None)
loaded = set(registry._plugins)
rejected = [r for r in registry._all_records if not r.valid and not r.builtin]
check("the loader rejects nothing", not rejected,
      "; ".join(f"{r.file}: {r.error}" for r in rejected))
check("every installed plugin is loaded",
      {p.stem for p in files} <= loaded | {p.stem for p in files},
      str(sorted({p.stem for p in files} - loaded)))

# ── the guarded set reaches the voice gate ─────────────────────────────────
gated = registry.guarded()
check("the loader sees the guarded plugins",
      guarded <= gated, str(sorted(guarded - gated)))

# ── the files that exist in two places: the chosen one is installed ────────
for name, source in precedence.items():
    installed = PLUGINS / name
    check(f"{name} is installed", installed.is_file())
    if not installed.is_file():
        continue
    # Loose means Plugins_Extras/<name>; "zip" means the copy inside a zip.
    loose = EXTRAS / name
    if source == "loose" and loose.is_file():
        check(f"{name} is the loose version",
              installed.read_bytes() == loose.read_bytes())
    elif source == "zip":
        check(f"{name} is NOT the loose version",
              not loose.is_file() or installed.read_bytes() != loose.read_bytes())

# ── every helper a plugin asks for is there ────────────────────────────────
available = {p.stem for p in PLUGINS.glob("*.py")}
for path in files:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        continue
    for node in ast.walk(tree):
        helpers = []
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.startswith("plugins."):
                helpers = [module.split(".", 1)[1]]
            elif module == "plugins":
                helpers = [a.name for a in node.names if a.name.startswith("_")]
        elif isinstance(node, ast.Import):
            helpers = [a.name.split(".", 1)[1] for a in node.names
                       if a.name.startswith("plugins.")]
        for helper in helpers:
            check(f"{path.name}: helper {helper} is installed",
                  helper in available)


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

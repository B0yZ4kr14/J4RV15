"""
tools/install_plugins.py — install the extra plugins, properly.

    python tools/install_plugins.py --dry-run     # show the plan, change nothing
    python tools/install_plugins.py               # install into plugins/
    python tools/install_plugins.py --check       # only validate what is there
    python tools/install_plugins.py --target DIR  # install somewhere else

WHAT IT DOES
    1. Reads Plugins_Extras/ — the loose .py files AND the .py files inside
       every *.zip — and decides, per file, what to install. The decisions
       live in tools/extras_manifest.json, not in the code, so they can be
       read and argued about.

    2. Copies the chosen files into plugins/. The ones that come from a zip
       are extracted first; when the same filename exists in both places the
       manifest says which one wins, because two versions of a plugin is one
       too many and the loser would silently shadow the winner.

    3. Adds "guarded": True to the plugins that read someone's private data
       or act on the computer. Not one of these plugins had it, and the
       rule is not optional: an unrecognised voice must have to confirm on
       screen before the assistant reads the user's mail or drives their
       printer. The flag is added to the INSTALLED copy; the sources in
       Plugins_Extras/ are never modified, so the next update starts again
       from the author's own file.

    4. Validates the result the way the app will actually use it: every
       file parses, every plugin has its PLUGIN dict and its run(), every
       helper a plugin imports exists and really has the names the plugin
       asks of it, every third-party import is installed here, and the
       project's own loader discovers what was installed.

WHY NOT JUST COPY THE FILES
    Because a copied file that fails to import is invisible: the app boots,
    the tool is missing, and nothing says why. And a plugin that reads the
    user's mail without the guarded flag is worse than one that does not
    load at all.

WHAT IT DOES NOT DO
    It does not install packages. A plugin whose dependency is missing is
    installed anyway and reported, because the dependency may be optional
    on this platform (a Windows-only automation library, for instance) and
    the plugin says so itself at run time.
"""
from __future__ import annotations

import argparse
import ast
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EXTRAS = ROOT / "Plugins_Extras"
MANIFEST = ROOT / "tools" / "extras_manifest.json"


# ---------------------------------------------------------------------------
# The manifest
# ---------------------------------------------------------------------------
def load_manifest() -> dict:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"could not read {MANIFEST}: {e}")
        raise SystemExit(1)


# ---------------------------------------------------------------------------
# Collecting the candidates
# ---------------------------------------------------------------------------
def collect(stage: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """(loose files, files from zips) as {filename: path}.

    The zip members are extracted into `stage`, which the caller owns: the
    temporary directory has to outlive this function, because the files are
    copied out of it afterwards.
    """
    loose: dict[str, Path] = {}
    zipped: dict[str, Path] = {}
    if not EXTRAS.is_dir():
        return loose, zipped

    for path in sorted(EXTRAS.glob("*.py")):
        loose[path.name] = path

    for archive in sorted(EXTRAS.glob("*.zip")):
        try:
            with zipfile.ZipFile(archive) as zf:
                for member in zf.namelist():
                    if member.endswith("/") or not member.endswith(".py"):
                        continue
                    flat = Path(member).name
                    data = zf.read(member)
                    if flat in zipped and zipped[flat].read_bytes() == data:
                        continue        # the same file inside two zips
                    target = stage / f"{archive.stem}__{flat}"
                    target.write_bytes(data)
                    zipped[flat] = target
        except zipfile.BadZipFile as e:
            print(f"  ! {archive.name} is not a readable zip: {e}")
    return loose, zipped


# ---------------------------------------------------------------------------
# The guarded flag
# ---------------------------------------------------------------------------
def _plugin_dict(path: Path) -> dict | None:
    """The PLUGIN dict of a file, found without running it."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in node.targets):
            continue
        keys = {}
        for key, value in zip(node.value.keys, node.value.values):
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys[key.value] = value
        return keys
    return None


def _declared_name(path: Path) -> str:
    """The name the plugin declares, or the file's stem."""
    keys = _plugin_dict(path)
    if keys:
        name = keys.get("name")
        if isinstance(name, ast.Constant) and isinstance(name.value, str):
            return name.value
    return path.stem


def _dict_keys(path: Path) -> set[str]:
    keys = _plugin_dict(path)
    return set(keys) if keys else set()


def add_guarded(path: Path) -> bool:
    """Add "guarded": True to a plugin's PLUGIN dict. True when it changed."""
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError) as e:
        print(f"  ! {path.name}: {e}")
        return False

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in node.targets):
            continue
        if not isinstance(node.value, ast.Dict):
            continue
        keys = [k.value for k in node.value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        if "guarded" in keys:
            return False
        lines = source.splitlines(keepends=True)
        # The dict starts on the line of the assignment's value.
        insert_at = node.value.lineno          # 1-based, the line with "{"
        # Indent like the keys already inside the dict.
        indent = " " * (node.value.col_offset + 4)
        for key in node.value.keys:
            if key is not None and key.col_offset:
                indent = " " * key.col_offset
                break
        lines.insert(insert_at, f'{indent}"guarded": True,\n')
        path.write_text("".join(lines), encoding="utf-8")
        return True
    return False


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def helper_names(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return set()
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                out.add(alias.asname or alias.name.split(".")[0])
    return out


def imports_of(path: Path) -> dict[str, set[str]]:
    """{helper module: the names the file asks of it}."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return {}
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.startswith("plugins."):
                helper = module.split(".", 1)[1]
                out.setdefault(helper, set()).update(a.name for a in node.names)
            elif module == "plugins":
                for alias in node.names:
                    if alias.name.startswith("_"):
                        out.setdefault(alias.name, set())
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("plugins."):
                    out.setdefault(alias.name.split(".", 1)[1], set())
    return out


def validate(target: Path) -> tuple[int, list[str]]:
    """(number of plugins found, the problems)."""
    problems: list[str] = []
    files = sorted(target.glob("*.py"))
    plugins = 0
    available = {p.stem for p in files}
    for path in files:
        if path.name.startswith("_"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError as e:
            problems.append(f"{path.name}: does not parse ({e})")
            continue
        has_plugin = any(
            isinstance(n, ast.Assign) and
            any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in n.targets)
            for n in tree.body)
        has_run = any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                      and n.name == "run" for n in ast.walk(tree))
        if not has_plugin:
            problems.append(f"{path.name}: no PLUGIN dict")
        if not has_run:
            problems.append(f"{path.name}: no run()")
        if has_plugin and has_run:
            plugins += 1

    # every helper a plugin asks for must be there, with the names it wants
    for path in files:
        for helper, wanted in imports_of(path).items():
            if helper not in available:
                problems.append(f"{path.name}: needs plugins.{helper}, which is not installed")
                continue
            have = helper_names(target / f"{helper}.py")
            missing = {w for w in wanted if w not in have}
            if missing:
                problems.append(f"{path.name}: plugins.{helper} has no "
                                f"{', '.join(sorted(missing))}")
    return plugins, problems


def missing_dependencies(target: Path) -> dict[str, list[str]]:
    """Third-party imports that are not installed here, per file."""
    import importlib.util
    out: dict[str, list[str]] = {}
    for path in sorted(target.glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            continue
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("plugins."):
                        continue        # the app's own package, not a dependency
                    names.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.startswith("plugins"):
                    continue
                names.add(node.module.split(".")[0])
        absent = []
        for name in sorted(names):
            if name in sys.stdlib_module_names or name in (
                    "core", "memory", "actions", "plugins", "dashboard",
                    "config", "providers", "gui", "ui", "PyQt6"):
                continue
            # A helper of this very folder, imported by its plain name as a
            # fallback for running outside the app, is not a dependency.
            if (target / f"{name}.py").is_file():
                continue
            try:
                if importlib.util.find_spec(name) is None:
                    absent.append(name)
            except (ImportError, ValueError):
                absent.append(name)
        if absent:
            out[path.name] = absent
    return out


def discover(target: Path) -> tuple[int, list[str]]:
    """What the app's own loader makes of what was installed."""
    try:
        from core import plugin_loader
    except Exception as e:
        return 0, [f"the loader could not be imported: {e}"]
    messages: list[str] = []
    registry = plugin_loader.discover_plugins(
        plugins_dir=target, core_tool_names=set(),
        logger=lambda m: messages.append(m), notify=lambda m: None)
    loaded = sorted(registry._plugins)
    rejected = [f"{r.file}: {r.error}" for r in registry._all_records
                if not r.valid and not r.builtin]
    return len(loaded), rejected


# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="Install the extra plugins.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true",
                        help="only validate what is installed")
    parser.add_argument("--target", type=Path, default=ROOT / "plugins",
                        help="where the plugins live (default: %(default)s)")
    args = parser.parse_args()
    target: Path = args.target

    if args.check:
        print(f"=== validating {target} ===")
        plugins, problems = validate(target)
        print(f"{plugins} plugin(s) with PLUGIN + run")
        for p in problems:
            print(f"  ✗ {p}")
        deps = missing_dependencies(target)
        for name, absent in sorted(deps.items()):
            print(f"  ! {name}: not installed here — {', '.join(absent)}")
        loaded, rejected = discover(target)
        print(f"the loader accepts {loaded}")
        for r in rejected:
            print(f"  ✗ {r}")
        return 1 if problems or rejected else 0

    manifest = load_manifest()
    precedence = manifest.get("precedence", {})
    guarded = set(manifest.get("guarded", []))
    skipped = manifest.get("skip", {})

    with tempfile.TemporaryDirectory(prefix="marklx-extras-") as tmp:
        stage = Path(tmp)
        loose, zipped = collect(stage)

        # The decision, per file.
        chosen: dict[str, Path] = {}
        for name, path in loose.items():
            chosen[name] = path
        for name, path in zipped.items():
            if name not in chosen:
                chosen[name] = path
            elif precedence.get(name) == "zip":
                chosen[name] = path
            elif precedence.get(name) == "loose":
                pass
            else:
                print(f"  ! two versions of {name} and the manifest does not say "
                      f"which wins — keeping the loose one")
        for name in skipped:
            if "/" in name:
                chosen.pop(Path(name).name, None)

        print(f"=== {len(chosen)} ficheiro(s) a instalar em {target} ===")
        if not args.dry_run:
            target.mkdir(parents=True, exist_ok=True)
        installed = 0
        for name in sorted(chosen):
            source = chosen[name]
            if args.dry_run:
                print(f"  · {name}")
            else:
                shutil.copy2(source, target / name)
                installed += 1

    # The guarded flag, on the installed copies. The decision is looked up by
    # the name the plugin DECLARES, not by the file's name: "netflix_control"
    # lives in "netflix_control_v2.py", and matching the file name would have
    # left that one unguarded.
    patched = 0
    if not args.dry_run:
        for path in sorted(target.glob("*.py")):
            if path.name.startswith("_"):
                continue
            declared = _declared_name(path)
            wanted = declared if declared in guarded else path.stem
            if wanted not in guarded:
                continue
            if "guarded" in _dict_keys(path):
                continue
            if add_guarded(path):
                patched += 1
                print(f"  ✓ {path.name}: guarded")

    print(f"\n{installed} ficheiro(s) instalado(s), {patched} com 'guarded'")
    if args.dry_run:
        print("\n(dry run — nada foi alterado)")
        return 0
    print("\n=== validação ===")
    plugins, problems = validate(target)
    print(f"{plugins} plugin(s) com PLUGIN + run")
    for p in problems:
        print(f"  ✗ {p}")
    deps = missing_dependencies(target)
    if deps:
        print("\ndependências em falta (o plugin dirá isso em execução):")
        for name, absent in sorted(deps.items()):
            print(f"  ! {name}: {', '.join(absent)}")
    loaded, rejected = discover(target)
    print(f"\no loader do JARVIS aceita {loaded} plugin(s)")
    for r in rejected:
        print(f"  ✗ {r}")
    if not problems and not rejected:
        print("\nOK — todos os plugins foram carregados.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

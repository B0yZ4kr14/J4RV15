"""
tools/analyze_plugins.py — what is in a plugin, and does it fit?

    python tools/analyze_plugins.py                       # the plugins/ folder
    python tools/analyze_plugins.py Plugins_Extras        # a folder of candidates
    python tools/analyze_plugins.py --json                # machine-readable

WHY THIS EXISTS
    A plugin is not just a file with a PLUGIN dict in it. It is a file that
    will be imported by the app on the Qt MAIN thread, whose run() will be
    called on a WORKER thread, and whose failure is invisible until the tool
    is picked. So the questions that matter are not "does it have a PLUGIN
    dict" but:

      * does it obey the contract (name, description, parameters, run)?
      * does it touch a Qt widget from the worker thread?  That is the rule
        this project breaks most often, and it breaks silently: the widget
        never appears, and nothing says why.
      * does it import something that is not installed here?
      * does it do its work at import time, where the app is still booting?
      * does it read someone's private data or act on the computer, and so
        need to be confirmed on screen for a voice that is not known for
        sure?  That is the "guarded" flag, and it is not optional in that
        case.

    The analysis is static — it reads the source, it does not run the
    plugin — because running an unknown plugin to find out what it does is
    exactly the thing this tool exists to prevent.

WHAT IT DOES NOT DO
    It does not install anything and it does not change anything. It
    reports; a human (or an agent) decides.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The app's own packages. A plugin that imports one of these is talking to
# MARK LX itself, not to a third party.
FIRST_PARTY = ("core", "memory", "actions", "plugins", "dashboard", "config",
                "providers", "gui", "ui")

# Widgets that may only exist on the Qt thread. A plugin that CREATES one of
# these is breaking the rule; a plugin that merely imports the module is
# not (it may need the class for isinstance() checks).
WIDGET_CLASSES = ("QApplication", "QWidget", "QDialog", "QMainWindow", "QThread",
                  "QTimer", "QObject", "QFrame", "QLabel", "QPushButton",
                  "QPlainTextEdit", "QLineEdit", "QMessageBox")

# The names of the Qt modules whose import means "this touches widgets".
QT_MODULES = ("PyQt6.QtWidgets", "PyQt6.QtGui", "PyQt6.QtCore", "PyQt6.QtMultimedia")

# A module-level statement that is not an import, a definition, a constant
# or a guard. These run at import time, which is during boot.
_BOOT_ALLOWED = (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.FunctionDef,
                 ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom,
                 ast.Expr, ast.If, ast.Try, ast.With, ast.For, ast.While,
                 ast.Pass, ast.Return, ast.Delete, ast.Assert, ast.Raise,
                 ast.Global, ast.Nonlocal)


class Analysis:
    def __init__(self, path: Path):
        self.path = path
        self.error = ""
        self.lines = 0
        self.plugin: dict = {}
        self.has_plugin = False
        self.has_run = False
        self.run_sig = ""
        self.run_params: list[str] = []
        self.settings = False
        self.imports: list[str] = []
        self.first_party: list[str] = []
        self.third_party: list[str] = []
        self.qt_imports: list[str] = []
        self.qt_widgets: list[str] = []
        self.qt_threads: list[str] = []
        self.uses_player = False
        self.uses_gemini = False
        self.uses_threading = False
        self.net_calls: list[str] = []
        self.subprocess_calls: list[str] = []
        self.import_time_work: list[str] = []

    def as_dict(self) -> dict:
        return {
            "file": self.path.name,
            "path": str(self.path),
            "lines": self.lines,
            "bytes": self.path.stat().st_size if self.path.exists() else 0,
            "error": self.error,
            "has_plugin": self.has_plugin,
            "plugin": self.plugin,
            "has_run": self.has_run,
            "run_signature": self.run_sig,
            "run_parameters": self.run_params,
            "has_settings": self.settings,
            "first_party_imports": sorted(set(self.first_party)),
            "third_party_imports": sorted(set(self.third_party)),
            "qt_imports": sorted(set(self.qt_imports)),
            "qt_widgets_created": sorted(set(self.qt_widgets)),
            "qt_thread_usage": sorted(set(self.qt_threads)),
            "uses_player": self.uses_player,
            "uses_gemini": self.uses_gemini,
            "uses_threading": self.uses_threading,
            "network_calls": sorted(set(self.net_calls)),
            "subprocess_calls": sorted(set(self.subprocess_calls)),
            "import_time_work": sorted(set(self.import_time_work)),
        }


def _call_name(node: ast.AST) -> str:
    """The dotted name of a call, e.g. 'requests.post'."""
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return ".".join(reversed(parts))


def _safe_value(node: ast.AST, consts: dict):
    """Read a value out of the source WITHOUT running it.

    A plugin's PLUGIN dict is usually literal, but not always: a description
    built with a join, a parameters block built by a comprehension, a name
    taken from a constant. Those are perfectly legal — the loader reads the
    dict at run time — but ast.literal_eval refuses them, and a tool that
    calls such a plugin "no PLUGIN dict" is simply wrong.

    So the values are read structurally: what is literal is kept, what is
    not becomes a readable placeholder, and nothing is executed.
    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Dict):
        out = {}
        for key, value in zip(node.keys, node.values):
            if key is None:               # a **spread — the shape is unknown
                out["**"] = "<spread>"
                continue
            if isinstance(key, ast.Constant):
                out[str(key.value)] = _safe_value(value, consts)
            else:
                out["<expr>"] = "<expr>"
        return out
    if isinstance(node, ast.List):
        return [_safe_value(v, consts) for v in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_safe_value(v, consts) for v in node.elts)
    if isinstance(node, ast.JoinedStr):
        return "<f-string>"
    if isinstance(node, ast.Name):
        if node.id in consts:
            return consts[node.id]
        return f"<{node.id}>"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _safe_value(node.left, consts)
        right = _safe_value(node.right, consts)
        if isinstance(left, str) and isinstance(right, str):
            return left + right
        return "<concat>"
    if isinstance(node, ast.Call):
        return f"<call {_call_name(node.func)}()>"
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return "<comprehension>"
    if isinstance(node, ast.Lambda):
        return "<lambda>"
    if isinstance(node, ast.Attribute):
        return f"<{_call_name(node)}>"
    return "<expr>"


def analyze(path: Path) -> Analysis:
    a = Analysis(path)
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        a.error = f"could not be read: {e}"
        return a
    a.lines = source.count("\n") + 1
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        a.error = f"does not parse: {e}"
        return a

    # Module-level constants, so a PLUGIN that refers to one can be read.
    consts: dict = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name.isupper():
                try:
                    consts[name] = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    consts[name] = "<expr>"

    # ── the PLUGIN dict, read without running anything ─────────────────────
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "PLUGIN":
                value = _safe_value(node.value, consts)
                if isinstance(value, dict):
                    a.plugin = value
                    a.has_plugin = True
            elif isinstance(target, ast.Name) and target.id == "PLUGIN_SETTINGS":
                a.settings = True

    # ── run() ──────────────────────────────────────────────────────────────
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "run":
            a.has_run = True
            a.run_params = [p.arg for p in node.args.args]
            kinds = []
            for arg in node.args.args[:-1]:
                kinds.append(arg.arg)
            a.run_sig = f"run({', '.join(a.run_params)})"
            break

    # ── imports ────────────────────────────────────────────────────────────
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                a.imports.append(alias.name)
                top = alias.name.split(".")[0]
                if top in FIRST_PARTY:
                    a.first_party.append(top)
                elif top not in sys.stdlib_module_names:
                    a.third_party.append(top)
                if any(alias.name.startswith(q) for q in QT_MODULES):
                    a.qt_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            a.imports.append(module)
            top = module.split(".")[0]
            if module.startswith("PyQt6"):
                a.qt_imports.append(module)
            elif top in FIRST_PARTY:
                a.first_party.append(top)
            elif top and top not in sys.stdlib_module_names:
                a.third_party.append(top)
            if module == "core" or module.startswith("core."):
                if "gemini" in module:
                    a.uses_gemini = True

    # ── what the code does ─────────────────────────────────────────────────
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node.func)
            tail = name.rsplit(".", 1)[-1]
            if tail in WIDGET_CLASSES:
                a.qt_widgets.append(tail)
            if tail in ("QThread", "moveToThread", "QTimer"):
                a.qt_threads.append(tail)
            if tail in ("post", "get", "put", "delete", "request", "urlopen",
                        "urlretrieve", "Session"):
                if any(name.startswith(p) for p in ("requests", "urllib", "httpx", "aiohttp")):
                    a.net_calls.append(name)
            if tail in ("run", "Popen", "call", "check_output", "check_call", "system"):
                a.subprocess_calls.append(name)
        elif isinstance(node, ast.Name):
            if node.id == "player":
                a.uses_player = True
            if node.id == "threading":
                a.uses_threading = True
        elif isinstance(node, ast.Attribute):
            if node.attr in ("Thread", "Timer") and isinstance(node.value, ast.Name) \
                    and node.value.id == "threading":
                a.uses_threading = True

    # ── work done at import time ───────────────────────────────────────────
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.Expr):
            # A docstring is fine; anything else at module level is work.
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                continue
            if isinstance(node.value, ast.Call):
                a.import_time_work.append(_call_name(node.value.func))
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            if isinstance(value, ast.Call):
                a.import_time_work.append(_call_name(value.func))
            continue
        if isinstance(node, ast.If):
            # `if __name__ == "__main__":` is the one guard that is welcome.
            test = node.test
            if isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) \
                    and test.left.id == "__name__":
                continue
            a.import_time_work.append("<conditional>")
            continue
        if isinstance(node, ast.Try):
            a.import_time_work.append("<try/except>")

    return a


def describe(a: Analysis) -> list[str]:
    """The lines of the report for one plugin."""
    out: list[str] = []
    name = a.plugin.get("name") or "(no PLUGIN)"
    out.append(f"\n■ {a.path.name}  —  {name}")
    if a.error:
        out.append(f"    ERRO: {a.error}")
        return out
    out.append(f"    {a.lines:,} linhas · {a.path.stat().st_size:,} B")
    if not a.has_plugin:
        out.append("    PLUGIN: ausente — não é um plugin, é um módulo auxiliar")
    else:
        params = a.plugin.get("parameters") or {}
        props = list((params.get("properties") or {}).keys())
        req = params.get("required") or []
        out.append(f"    PLUGIN: ok · parâmetros: {props or 'nenhum'} · obrigatórios: {req or 'nenhum'}")
        flags = []
        for key in ("guarded", "behavior", "scheduling", "tier", "brief"):
            if a.plugin.get(key) is not None:
                flags.append(f"{key}={a.plugin[key]!r}")
        out.append(f"    flags: {', '.join(flags) if flags else '(nenhum)'}")
        desc = str(a.plugin.get("description") or "")
        out.append(f"    descrição: {desc[:110]}{'…' if len(desc) > 110 else ''}")
    if a.has_run:
        out.append(f"    run: {a.run_sig}")
    else:
        out.append("    run: AUSENTE")
    if a.settings:
        out.append("    PLUGIN_SETTINGS: sim (campos no ⚙)")
    if a.qt_widgets:
        out.append(f"    ⚠ cria widgets Qt: {sorted(set(a.qt_widgets))}")
    if a.qt_imports:
        out.append(f"    importa Qt: {sorted(set(a.qt_imports))}")
    if a.qt_threads:
        out.append(f"    ⚠ usa QThread/QTimer: {sorted(set(a.qt_threads))}")
    if a.first_party:
        out.append(f"    usa o app: {sorted(set(a.first_party))}")
    if a.third_party:
        out.append(f"    dependencias: {sorted(set(a.third_party))}")
    if a.net_calls:
        out.append(f"    rede: {sorted(set(a.net_calls))}")
    if a.subprocess_calls:
        out.append(f"    processos: {sorted(set(a.subprocess_calls))}")
    if a.import_time_work:
        out.append(f"    ⚠ trabalho na importação: {sorted(set(a.import_time_work))[:8]}")
    out.append(f"    usa player: {'sim' if a.uses_player else 'não'} · "
               f"usa core.gemini: {'sim' if a.uses_gemini else 'não'} · "
               f"threads: {'sim' if a.uses_threading else 'não'}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyse the architecture of plugins.")
    parser.add_argument("folder", nargs="?", default="plugins",
                        help="the folder to analyse (default: plugins)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--all", action="store_true",
                        help="include files whose name starts with '_'")
    args = parser.parse_args()

    folder = Path(args.folder)
    if not folder.is_absolute():
        folder = ROOT / folder
    if not folder.is_dir():
        print(f"not a folder: {folder}")
        return 1

    files = sorted(folder.glob("*.py"), key=lambda p: p.name)
    if not args.all:
        files = [f for f in files if not f.name.startswith("_")]

    results = [analyze(f) for f in files]

    if args.json:
        print(json.dumps([r.as_dict() for r in results], indent=2, ensure_ascii=False))
        return 0

    print(f"=== {folder} — {len(results)} ficheiro(s) ===")
    plugins = [r for r in results if r.has_plugin]
    helpers = [r for r in results if not r.has_plugin]
    for r in results:
        for line in describe(r):
            print(line)
    print(f"\n--- {len(plugins)} plugin(s), {len(helpers)} módulo(s) auxiliar(es) ---")
    broken = [r for r in results if r.error]
    qt = [r for r in results if r.qt_widgets]
    if broken:
        print(f"quebrados: {', '.join(r.path.name for r in broken)}")
    if qt:
        print(f"criam widgets Qt: {', '.join(r.path.name for r in qt)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The catalogue of what the assistant can do.

The tools are not described here: they are read from the assistant's own
source, so the catalogue cannot drift from the code. `actions/*.py` declare a
`TOOL` dict, `plugins/*.py` declare a `PLUGIN` dict, and both are read the
same way the app's own analyzer reads them — the same AST, the same rules.

WHAT IS READ
    * `actions/*.py` — the TOOL dict: name, brief, description, parameters.
    * `plugins/*.py` — the PLUGIN dict: name, description, parameters, and
      the `guarded` flag that makes the assistant confirm on screen before a
      voice that is not recognised for sure may act.

The plugin half of this module calls the assistant's own
`tools/analyze_plugins.py` rather than repeating its reading rules: one
reader, one answer.
"""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from typing import Any

# Names that are never a tool, whatever a file says.
_SKIP_PREFIX = "_"


def _safe_value(node: ast.AST, consts: dict[str, Any]) -> Any:
    """Evaluate a literal as far as it is literal.

    A dict that holds a call is not a literal — `PLUGIN["parameters"]` may
    name a constant, or build a schema. Whatever cannot be evaluated becomes
    None instead of raising: the catalogue describes what it can read.
    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List):
        return [_safe_value(item, consts) for item in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_safe_value(item, consts) for item in node.elts)
    if isinstance(node, ast.Set):
        return [_safe_value(item, consts) for item in node.elts]
    if isinstance(node, ast.Dict):
        out: dict[Any, Any] = {}
        for key, value in zip(node.keys, node.values):
            if key is None:
                continue
            out[_safe_value(key, consts)] = _safe_value(value, consts)
        return out
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = _safe_value(node.operand, consts)
        return -value if isinstance(value, (int, float)) else None
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _safe_value(node.left, consts)
        right = _safe_value(node.right, consts)
        if isinstance(left, str) and isinstance(right, str):
            return left + right
        return None
    return None


def _module_constants(tree: ast.Module) -> dict[str, Any]:
    """The module's own constants, so a name can be resolved."""
    consts: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            value = _safe_value(node.value, consts)
            for target in node.targets:
                if isinstance(target, ast.Name):
                    consts[target.id] = value
    return consts


def extract_dict(path: Path, varname: str) -> dict[str, Any] | None:
    """The module-level `varname` dict of a file, read from its AST."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return None
    consts = _module_constants(tree)
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == varname:
                value = _safe_value(node.value, consts)
                return value if isinstance(value, dict) else None
    return None


def _load_analyzer(app_root: Path):
    """The assistant's own analyzer, loaded from its tree."""
    path = app_root / "tools" / "analyze_plugins.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("j4rv15_app_analyze_plugins", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_actions(app_root: Path) -> list[dict[str, Any]]:
    """Every action the assistant offers, read from `actions/*.py`."""
    out: list[dict[str, Any]] = []
    directory = app_root / "actions"
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith(_SKIP_PREFIX):
            continue
        tool = extract_dict(path, "TOOL")
        if not tool:
            continue
        parameters = tool.get("parameters") or {}
        out.append(
            {
                "kind": "action",
                "name": tool.get("name") or path.stem,
                "brief": tool.get("brief") or "",
                "description": tool.get("description") or "",
                "parameters": parameters,
                "parameter_names": sorted((parameters.get("properties") or {}).keys()),
                "guarded": bool(tool.get("guarded", False)),
                "file": str(path.relative_to(app_root)),
            }
        )
    out.sort(key=lambda item: item["name"])
    return out


def load_plugins(app_root: Path) -> list[dict[str, Any]]:
    """Every plugin the assistant offers, read with the assistant's analyzer."""
    out: list[dict[str, Any]] = []
    directory = app_root / "plugins"
    if not directory.is_dir():
        return out
    analyzer = _load_analyzer(app_root)
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith(_SKIP_PREFIX):
            continue
        plugin: dict[str, Any] = {}
        detail: dict[str, Any] = {}
        if analyzer is not None:
            try:
                detail = analyzer.analyze(path).as_dict()
                plugin = detail.get("plugin") or {}
            except Exception:  # noqa: BLE001 - a broken file is not a crash
                plugin = {}
        if not plugin:
            plugin = extract_dict(path, "PLUGIN") or {}
            if not plugin:
                continue
        parameters = plugin.get("parameters") or {}
        out.append(
            {
                "kind": "plugin",
                "name": plugin.get("name") or path.stem,
                "brief": plugin.get("brief") or "",
                "description": plugin.get("description") or "",
                "parameters": parameters,
                "parameter_names": sorted((parameters.get("properties") or {}).keys()),
                "guarded": bool(plugin.get("guarded", False)),
                "file": str(path.relative_to(app_root)),
                "has_run": bool(detail.get("has_run")),
                "uses_threading": bool(detail.get("uses_threading")),
                "network_calls": bool(detail.get("network_calls")),
                "subprocess_calls": bool(detail.get("subprocess_calls")),
                "qt_imports": list(detail.get("qt_imports") or []),
            }
        )
    out.sort(key=lambda item: item["name"])
    return out


def load_catalog(app_root: Path) -> dict[str, Any]:
    """The whole catalogue: the actions and the plugins, with the counts."""
    actions = load_actions(app_root)
    plugins = load_plugins(app_root)
    return {
        "actions": actions,
        "plugins": plugins,
        "counts": {
            "actions": len(actions),
            "plugins": len(plugins),
            "guarded": sum(1 for item in plugins if item["guarded"]),
            "total": len(actions) + len(plugins),
        },
    }


def find_tool(app_root: Path, name: str) -> dict[str, Any] | None:
    """One tool by name — an action or a plugin."""
    catalog = load_catalog(app_root)
    for item in catalog["actions"] + catalog["plugins"]:
        if item["name"] == name:
            return item
    return None

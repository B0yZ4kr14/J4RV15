"""The instructions the assistant runs on.

An assistant is a pile of instructions: the guide every contributor reads, the
conversation prompt, the background agent definitions, and the description
each tool carries for the model. This module inventories them from the
assistant's own tree, so the inventory cannot drift from the files.

WHAT COUNTS AS AN INSTRUCTION
    * `AGENTS.md`      — the guide: read by the built-in agent before every
                         change it makes, and by every other contributor.
    * `core/prompt.txt` — the conversation instruction the model is given.
    * `agents/*.md`   — one background agent each.
    * `tools/extras_manifest.json` — the decision record for the extra
                         plugins (which are guarded, which are skipped).
    * the tool descriptions themselves — every action's `TOOL` and every
                         plugin's `PLUGIN` tell the model what the tool does
                         and when to reach for it.

The plugin descriptions live in `catalog.py`, because they are read from the
same AST pass; this module asks the catalogue for them rather than reading
the files twice.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import catalog

_SECTION = re.compile(r"^(#{2,3})\s+(.*)$", re.M)
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$")


def _front_matter(text: str) -> dict[str, str]:
    match = _FRONTMATTER.match(text)
    if not match:
        return {}
    out: dict[str, str] = {}
    key: str | None = None
    for line in match.group(1).splitlines():
        found = _KEY.match(line)
        if found:
            key = found.group(1)
            out[key] = found.group(2).strip().strip("\"'")
        elif key and line.strip():
            out[key] = (out[key] + " " + line.strip()).strip()
    return out


def _sections(text: str) -> list[dict[str, str]]:
    """The `##`/`###` sections of a markdown file, with their first line."""
    out: list[dict[str, str]] = []
    matches = list(_SECTION.finditer(text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end].strip()
        first = body.splitlines()[0].strip() if body else ""
        out.append({"title": match.group(2).strip(), "summary": first[:200]})
    return out


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_guide(app_root: Path) -> dict[str, Any] | None:
    """AGENTS.md — the guide the assistant reads before every change."""
    path = app_root / "AGENTS.md"
    if not path.is_file():
        return None
    text = _read(path)
    return {
        "kind": "guide",
        "name": "AGENTS.md",
        "title": "The project's guide",
        "path": str(path.relative_to(app_root)),
        "bytes": len(text.encode("utf-8")),
        "sections": _sections(text),
        "text": text,
    }


def load_prompt(app_root: Path) -> dict[str, Any] | None:
    """core/prompt.txt — the instruction the conversation itself runs on."""
    path = app_root / "core" / "prompt.txt"
    if not path.is_file():
        return None
    text = _read(path)
    placeholders = sorted(set(re.findall(r"\{(\w+)\}", text)))
    return {
        "kind": "prompt",
        "name": "core/prompt.txt",
        "title": "The conversation instruction",
        "path": str(path.relative_to(app_root)),
        "bytes": len(text.encode("utf-8")),
        "placeholders": placeholders,
        "text": text,
    }


def load_agents(app_root: Path) -> list[dict[str, Any]]:
    """agents/*.md — one background agent each."""
    out: list[dict[str, Any]] = []
    directory = app_root / "agents"
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("*.md")):
        text = _read(path)
        meta = _front_matter(text)
        out.append(
            {
                "kind": "agent",
                "name": path.stem,
                "title": meta.get("name") or path.stem,
                "description": meta.get("description") or "",
                "path": str(path.relative_to(app_root)),
                "bytes": len(text.encode("utf-8")),
                "sections": _sections(text),
                "text": text,
            }
        )
    return out


def load_manifest(app_root: Path) -> dict[str, Any] | None:
    """tools/extras_manifest.json — the decision record for the extra plugins."""
    path = app_root / "tools" / "extras_manifest.json"
    if not path.is_file():
        return None
    import json

    try:
        data = json.loads(_read(path))
    except ValueError:
        return None
    return {
        "kind": "manifest",
        "name": "extras_manifest.json",
        "title": "The decision record for the extra plugins",
        "path": str(path.relative_to(app_root)),
        "bytes": len(_read(path).encode("utf-8")),
        "guarded": sorted(data.get("guarded", [])),
        "unguarded": sorted(data.get("unguarded", [])),
        "skip": sorted(data.get("skip", {}).keys()),
        "precedence": data.get("precedence", {}),
    }


def load_docs(app_root: Path) -> list[dict[str, Any]]:
    """The other documents at the root of the tree."""
    out: list[dict[str, Any]] = []
    for path in sorted(app_root.glob("*.md")):
        if path.name == "AGENTS.md":
            continue
        text = _read(path)
        out.append(
            {
                "kind": "doc",
                "name": path.name,
                "title": path.stem.replace("_", " "),
                "path": path.name,
                "bytes": len(text.encode("utf-8")),
                "sections": _sections(text),
            }
        )
    return out


def load_instructions(app_root: Path) -> dict[str, Any]:
    """The whole inventory, plus the tool descriptions that guide the model."""
    guide = load_guide(app_root)
    prompt = load_prompt(app_root)
    manifest = load_manifest(app_root)
    agents = load_agents(app_root)
    docs = load_docs(app_root)

    catalog_data = catalog.load_catalog(app_root)
    tool_instructions = [
        {
            "kind": item["kind"],
            "name": item["name"],
            "brief": item["brief"],
            "guarded": item["guarded"],
            "file": item["file"],
        }
        for item in catalog_data["actions"] + catalog_data["plugins"]
    ]

    files = [item for item in (guide, prompt, manifest) if item]
    files.extend(agents)
    files.extend(docs)

    return {
        "files": files,
        "agents": agents,
        "docs": docs,
        "guide": guide,
        "prompt": prompt,
        "manifest": manifest,
        "tool_instructions": tool_instructions,
        "counts": {
            "files": len(files),
            "agents": len(agents),
            "docs": len(docs),
            "tool_instructions": len(tool_instructions),
            "guide_sections": len(guide["sections"]) if guide else 0,
        },
    }


def find_instruction(app_root: Path, name: str) -> dict[str, Any] | None:
    """One instruction file by name."""
    data = load_instructions(app_root)
    for item in data["files"]:
        if item["name"] == name or item["path"] == name:
            return item
    return None

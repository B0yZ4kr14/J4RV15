"""Installs the harness skill for the agents on this machine.

    python tools/install_harness_skill.py

The skill of the harness lives in the project, at
`skills/cli-anything-j4rv15/SKILL.md`, and it is linked into the agents that
read a skill folder of their own. A symlink and not a copy: the skill
describes the commands of THIS tree, and a copy would go stale the moment
a command changed.

    ~/.agents/skills/cli-anything-j4rv15   the shared place every agent sees
    ~/.hermes/skills/cli-anything-j4rv15   Hermes Agent
    ~/.codex/skills/cli-anything-j4rv15    Codex
    ~/.config/opencode/skills/...          OpenCode
    ~/.minimax/skills/cli-anything-j4rv15  MiniMax Code

The relative target is calculated for each folder: `~/.codex/skills` and
`~/.config/opencode/skills` are at different depths, and a link that is one
level short points at a folder that does not exist.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_ID = "cli-anything-j4rv15"
SOURCE = ROOT / "skills" / SKILL_ID

# The shared folder, and the agents that read a folder of their own.
AGENT_DIRS = [
    Path.home() / ".agents" / "skills",
    Path.home() / ".hermes" / "skills",
    Path.home() / ".codex" / "skills",
    Path.home() / ".config" / "opencode" / "skills",
    Path.home() / ".minimax" / "skills",
]


def link(agent_dir: Path) -> str:
    """Point one agent's skill folder at the project's skill."""
    agent_dir.mkdir(parents=True, exist_ok=True)
    target = agent_dir / SKILL_ID
    relative = os.path.relpath(SOURCE, agent_dir)
    if target.is_symlink() or target.exists():
        if target.is_symlink() and os.readlink(target) == relative:
            return f"já ligado: {target}"
        if target.is_dir() and not target.is_symlink():
            return f"EXISTE E NÃO É LINK: {target} (nada foi feito)"
    target.unlink(missing_ok=True) if target.is_symlink() else None
    os.symlink(relative, target)
    return f"ligado: {target} -> {relative}"


def main() -> int:
    if not (SOURCE / "SKILL.md").is_file():
        print(f"the skill is not there: {SOURCE / 'SKILL.md'}", file=sys.stderr)
        return 1
    for agent_dir in AGENT_DIRS:
        print(link(agent_dir))
    print(f"\nskill: {SOURCE / 'SKILL.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

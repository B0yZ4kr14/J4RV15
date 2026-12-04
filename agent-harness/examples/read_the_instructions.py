"""Read the project's instructions before changing the project.

An agent about to work on J4RV15 reads the guide first. The harness reads it
from the tree, so the answer is the guide as it is on disk — not a copy
somebody forgot to update.

    python examples/read_the_instructions.py
"""
from __future__ import annotations

import json
import subprocess

CLI = ["cli-anything-j4rv15"]


def run(*args: str) -> dict:
    """Ask the harness, in JSON."""
    result = subprocess.run(CLI + list(args) + ["--json"], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"{' '.join(args)} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def main() -> None:
    inventory = run("instructions", "list")
    print(f"{inventory['counts']['files']} instruction files, "
          f"{inventory['counts']['guide_sections']} sections in the guide, "
          f"{inventory['counts']['tool_instructions']} tool descriptions\n")

    for item in inventory["files"]:
        print(f"  {item['kind']:<9} {item['name']:<32} {item.get('bytes', 0):>7} bytes")

    print("\n== the guide's sections ==")
    guide = next(f for f in inventory["files"] if f["name"] == "AGENTS.md")
    for section in guide["sections"]:
        print(f"  {section['title']}")

    print("\n== the guide's first rule ==")
    full = run("instructions", "show", "AGENTS.md")
    body = full.get("text", "").splitlines()
    print("\n".join(body[:12]))


if __name__ == "__main__":
    main()

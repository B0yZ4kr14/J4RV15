"""
utils/app_runner.py — one action, run in the assistant's own interpreter.

WHAT THIS FILE IS
    A bridge, and not a module the harness imports. The harness runs it with
    the interpreter the assistant itself runs with, so an action that needs
    one of the assistant's dependencies — numpy for the screen processor,
    playwright for the browser — can still be called from a terminal.

WHY THE ANSWER COMES BACK ON A MARKED LINE
    The app prints while it works: the guard says when the brake went on, a
    discovery says which action loaded. The harness has to tell the answer
    from the noise, so the answer is the only line that carries the marker.

WHAT THIS FILE DOES NOT DO
    It does not decide anything. It runs the app's own registry, in the app's
    own tree, and prints what the app's own registry answered.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# The line the harness looks for. Anything else on the output is the app
# talking to itself.
MARKER = "@@J4RV15-ANSWER@@"


def main(argv: list[str] | None = None) -> int:
    """Run one action and print the answer on the marked line."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2:
        print(f"usage: {Path(sys.argv[0]).name} <app-root> <action> [json-parameters]",
              file=sys.stderr)
        return 2
    app_root = args[0]
    name = args[1]
    parameters = json.loads(args[2]) if len(args) > 2 and args[2] else {}

    if app_root not in sys.path:
        sys.path.insert(0, app_root)
    from core import action_loader

    registry = action_loader.discover_actions(
        Path(app_root) / "actions", logger=lambda _m: None
    )
    print(MARKER + registry.run(name, parameters))
    return 0


if __name__ == "__main__":  # pragma: no cover - run as a script
    sys.exit(main())

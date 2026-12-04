"""The real J4RV15, reached from the harness.

The harness is a command-line interface TO the assistant, never a copy of it.
Everything in this module loads the app's own modules and reads the app's own
files: the brake comes from `core/guard.py`, the list of running instances
comes from `core/app_process.py`, the paths come from `core/paths.py`.

WHICH APP
    The assistant runs from a source tree (this repository) or from an
    installed copy (`~/.local/share/J4RV15/app`). The harness has to know
    which one it is talking to, and not guess: the brake and the audit log
    of a source tree are not the brake and the audit log of the installed
    copy, and the installed copy is the one that is actually running.

    The order is: `--app-root`, then `J4RV15_APP_ROOT`, then the source tree
    the harness itself lives in, then the installed copy. When none of them
    has a `core/paths.py`, this raises with the instruction — the real
    software is a hard dependency, and a harness that quietly answers from
    an empty catalogue would be worse than one that refuses to start.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import app_runner


class AppError(RuntimeError):
    """The assistant could not be reached."""


def find_app_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Where the real assistant lives.

    An explicit root that does not hold an assistant is an ERROR, not a
    hint to fall back: the caller asked for a tree, and answering from
    another one would be the harness talking about something else while
    appearing to answer about what was asked.
    """
    for given, source in ((explicit, "--app-root"),
                          (os.environ.get("J4RV15_APP_ROOT", "").strip(),
                           "J4RV15_APP_ROOT")):
        if not given:
            continue
        root = Path(given).expanduser()
        if (root / "core" / "paths.py").is_file():
            return root.resolve()
        raise AppError(
            f"{source} points at {root}, and there is no J4RV15 tree there "
            f"(no core/paths.py)."
        )

    # A source tree: this harness lives at <root>/agent-harness/cli_anything/...
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "core" / "paths.py").is_file() and (parent / "actions").is_dir():
            return parent.resolve()

    installed = Path.home() / ".local" / "share" / "J4RV15" / "app"
    if (installed / "core" / "paths.py").is_file():
        return installed.resolve()

    raise AppError(
        "the J4RV15 source tree was not found. Point the harness at it with "
        "--app-root or J4RV15_APP_ROOT, or install the assistant with "
        "`j4rv15 --start` (which installs it under ~/.local/share/J4RV15/app)."
    )


class Backend:
    """The assistant's own modules, loaded from its own tree."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root).resolve() if root else find_app_root()
        if not (self.root / "core" / "paths.py").is_file():
            raise AppError(f"{self.root} is not a J4RV15 tree (no core/paths.py)")
        self._loaded = False

    # ── loading the real modules ────────────────────────────────────────
    def _ensure(self) -> None:
        """Put the app's tree on the path and import its modules.

        The modules used here are the ones the assistant imports on its own
        main thread and that do not need Qt: paths, guard, app_process.
        """
        if self._loaded:
            return
        root = str(self.root)
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            self.paths = importlib.import_module("core.paths")
            self.guard = importlib.import_module("core.guard")
            self.app_process = importlib.import_module("core.app_process")
        except Exception as exc:  # noqa: BLE001 - the message is the product
            raise AppError(f"the assistant's modules did not load: {exc}") from exc
        self._loaded = True

    # ── where the assistant's own files are ─────────────────────────────
    @property
    def actions_dir(self) -> Path:
        return self.root / "actions"

    @property
    def plugins_dir(self) -> Path:
        return self.root / "plugins"

    @property
    def agents_dir(self) -> Path:
        return self.root / "agents"

    @property
    def tools_dir(self) -> Path:
        return self.root / "tools"

    @property
    def prompt_file(self) -> Path:
        return self.root / "core" / "prompt.txt"

    @property
    def guide_file(self) -> Path:
        return self.root / "AGENTS.md"

    # ── the state the assistant really has ──────────────────────────────
    def status(self) -> dict[str, Any]:
        """Is the assistant running, and is its brake on?"""
        self._ensure()
        prefix = self.paths.app_dir()
        try:
            pids = self.app_process.running_instances(prefix)
        except Exception as exc:  # noqa: BLE001
            pids = []
            self._status_error = str(exc)
        brake = self.brake_status()
        return {
            "app_root": str(self.root),
            "prefix": str(prefix),
            "running": bool(pids),
            "pids": pids,
            "brake_engaged": bool(brake.get("stopped")),
            "brake_reason": brake.get("reason", ""),
            "state_dir": str(self.guard.state_dir()),
            "audit_log": str(self.guard.audit_file()),
        }

    def brake_status(self) -> dict[str, Any]:
        """The emergency stop, as `core/guard.py` sees it.

        The app's own vocabulary is kept: `stopped` is what the guard calls
        it, and a harness that renamed it would answer a question nobody
        asked.
        """
        self._ensure()
        status = self.guard.stop_status()
        status.setdefault("stop_file", str(self.guard.stop_file()))
        status.setdefault("stopped", self.guard.stopped())
        return status

    def engage_brake(self, reason: str = "") -> dict[str, Any]:
        """Put the brake on. Stopping is always safe."""
        self._ensure()
        return self.guard.engage(reason)

    def release_brake(self) -> dict[str, Any]:
        """Take the brake off. That is the person's decision, not the model's."""
        self._ensure()
        released = self.guard.release()
        return {"released": bool(released), "engaged": self.guard.stopped()}

    def audit(self, limit: int = 50) -> list[dict[str, Any]]:
        """The redacted audit log: the shape of every action, never its content."""
        self._ensure()
        return self.guard.read(limit)

    def run_tool(self, item: dict[str, Any], parameters: dict[str, Any]) -> str:
        """Run one action or plugin through the assistant's own registries.

        The assistant keeps two registries: `actions/` are the tools the model
        may call, `plugins/` are the skills. The harness reaches them through
        the same loaders the app uses, so a tool that runs here runs there —
        and it answers in the assistant's own vocabulary, not in the harness's.

        An action that cannot be IMPORTED here — it needs one of the
        assistant's dependencies, and the harness's own environment does not
        carry them — is run in the interpreter the assistant runs with. The
        answer has to be the same one the assistant would give, and that is
        the environment where the action really works.
        """
        root = str(self.root)
        if root not in sys.path:
            sys.path.insert(0, root)
        if item.get("kind") == "plugin":
            from core import plugin_loader

            registry = plugin_loader.discover_plugins(
                self.plugins_dir, set(), logger=lambda _m: None
            )
            return registry.run(item["name"], parameters)
        from core import action_loader

        # The app prints a traceback for every module it cannot import, and
        # three of the modules in `actions/` are helpers rather than tools.
        # The harness knows which tool it wants, so the noise is captured
        # instead of printed — and it comes back in the answer when it is the
        # thing that matters.
        noise = io.StringIO()
        with contextlib.redirect_stderr(noise):
            registry = action_loader.discover_actions(self.actions_dir,
                                                      logger=lambda _m: None)
        if registry.has(item["name"]):
            return registry.run(item["name"], parameters)
        return self._run_in_app(item["name"], parameters, noise.getvalue())

    def app_python(self) -> str | None:
        """The interpreter the assistant itself runs with, when it has one.

        The assistant keeps its dependencies in its own virtual environment.
        `J4RV15_APP_PYTHON` overrides the search, the same way
        `J4RV15_APP_ROOT` overrides the tree.
        """
        given = os.environ.get("J4RV15_APP_PYTHON", "").strip()
        if given:
            candidate = Path(given).expanduser()
            return str(candidate) if candidate.is_file() else None
        # The app's own rule about its interpreter lives in the app's tree, so
        # the tree has to be on the path before it can be asked.
        self._ensure()
        try:
            from core import code_checks

            candidate = code_checks._project_python(self.root)
        except Exception:  # noqa: BLE001 - the app's rule is a nicety, not a need
            candidate = ""
        if candidate and Path(candidate).is_file() and candidate != sys.executable:
            return candidate
        return None

    def _run_in_app(self, name: str, parameters: dict[str, Any],
                    noise: str = "") -> str:
        """Run an action in the assistant's own interpreter."""
        python = self.app_python()
        if not python:
            detail = noise.strip().splitlines()[-1] if noise.strip() else ""
            return (f"Action '{name}' is not available in this environment, and "
                    f"the assistant's own interpreter was not found."
                    + (f" Last: {detail[:200]}" if detail else ""))
        script = Path(__file__).with_name("app_runner.py")
        try:
            finished = subprocess.run(
                [python, str(script), str(self.root), name, json.dumps(parameters)],
                capture_output=True, text=True, timeout=180,
            )
        except subprocess.TimeoutExpired:
            return f"Action '{name}' did not answer in the assistant's interpreter in time."
        for line in finished.stdout.splitlines():
            if line.startswith(app_runner.MARKER):
                return line[len(app_runner.MARKER):]
        return (f"Action '{name}' did not answer in the assistant's interpreter: "
                f"{finished.stderr.strip()[:200]}")

    def running_instances(self) -> list[int]:
        self._ensure()
        return list(self.app_process.running_instances(self.paths.app_dir()))

    def stop_instances(self) -> dict[int, str]:
        """Stop the assistant, gracefully, through the app's own path."""
        self._ensure()
        return self.app_process.stop_all(self.paths.app_dir())

    def version(self) -> str:
        """The assistant's version, from its own metadata."""
        for name in ("version.txt", "VERSION"):
            candidate = self.root / name
            if candidate.is_file():
                try:
                    return candidate.read_text(encoding="utf-8").strip()
                except OSError:
                    break
        return "unknown"

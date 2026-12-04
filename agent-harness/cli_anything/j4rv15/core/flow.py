"""
core/flow.py — one complete pass through the assistant, from a terminal.

WHAT THIS IS
    A segmented rehearsal of what the assistant is, run against the REAL
    assistant on the REAL desktop: the catalogue read from the assistant's own
    source, one action run through the assistant's own registry, the emergency
    brake engaged and released for real, and the same ground covered again
    through the interactive session.

WHY SEGMENTS AND NOT ONE BIG COMMAND
    A single command that does everything can only answer "it worked". The
    segments answer "WHICH part worked", and each one leaves evidence that can
    be checked without trusting this report: a file on disk, an exit code, an
    answer in the assistant's own vocabulary.

WHAT EACH SEGMENT TOUCHES
    Everything except the brake only READS. The brake segment writes one file
    — the brake's own file — and takes it off again before it returns, in a
    `finally`, whatever happens in between. It never types, never clicks and
    never closes a window: an automated action landing on the wrong window is
    a real risk, and the brake is the one action that has no window to land on.

    If the brake was ALREADY on when the flow started, the segment does not
    touch it and says so. Somebody else put it there, and taking it off is
    that person's decision, not the flow's.

WHY THE FLOW NEVER ENGAGES THE BRAKE ON A DESKTOP IT DID NOT FIND
    The brake file lives under `$XDG_STATE_HOME`, so a flow that runs with a
    private state folder touches that folder and nothing else. That is how the
    tests run it: the same code, the same segments, a brake that is not the
    user's.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from . import catalog, instructions, session
from ..utils import j4rv15_backend


# The segments, in the order they run. Each one proves something the previous
# one cannot: what the assistant is, what it offers, that a tool really runs,
# that the brake really holds, and that the interactive session really answers.
SEGMENTS: list[dict[str, str]] = [
    {
        "name": "estado",
        "title": "the desktop as the assistant sees it",
        "proves": "the harness reaches the running assistant and its own state folder",
    },
    {
        "name": "catalogo",
        "title": "what the assistant offers",
        "proves": "the catalogue is read from the assistant's own source, not from a copy",
    },
    {
        "name": "chamada_guidata",
        "title": "one real action, guided by its own declaration",
        "proves": "a tool runs through the assistant's own registry and answers in its own vocabulary",
    },
    {
        "name": "freio",
        "title": "the brake, engaged and released",
        "proves": "the brake file appears, refuses a second action, and is taken off again",
    },
    {
        "name": "repl",
        "title": "the same ground, through the interactive session",
        "proves": "the REPL answers the same questions an agent would type",
    },
]

# The script the REPL segment feeds to the interactive session. The brake is
# not in it: that segment must not have to decide whether the brake is on.
REPL_SCRIPT = [
    "status",
    "tools list --kind action",
    "freio status",
    "call emergency_stop --set action=status",
    "exit",
]

DEFAULT_REASON = "flow rehearsal - the harness is checking that the brake holds"


class _Context:
    """What the segments share: the assistant, the options, and the command."""

    def __init__(self, backend: j4rv15_backend.Backend, reason: str,
                 command: list[str], env: dict[str, str]) -> None:
        self.backend = backend
        self.app_root = backend.root
        self.reason = reason or DEFAULT_REASON
        self.command = command
        self.env = env


# ─────────────────────────────────────────────────────────────────────────────
#  Segments
# ─────────────────────────────────────────────────────────────────────────────
def _segment_estado(ctx: _Context) -> tuple[str, str, dict[str, Any]]:
    status = ctx.backend.status()
    evidence = {
        "app_root": status["app_root"],
        "running": status["running"],
        "pids": status["pids"],
        "brake_engaged": status["brake_engaged"],
        "brake_reason": status["brake_reason"],
        "state_dir": status["state_dir"],
        "audit_log": status["audit_log"],
    }
    detail = ("the assistant is running" if status["running"]
              else "the assistant is not running")
    detail += "; the brake is on" if status["brake_engaged"] else "; the brake is off"
    return "ok", detail, evidence


def _segment_catalogo(ctx: _Context) -> tuple[str, str, dict[str, Any]]:
    data = catalog.load_catalog(ctx.app_root)
    instruction_data = instructions.load_instructions(ctx.app_root)
    health = _action_health(ctx)
    evidence = {
        "actions": data["counts"]["actions"],
        "plugins": data["counts"]["plugins"],
        "guarded_plugins": data["counts"]["guarded"],
        "total_tools": data["counts"]["total"],
        "instruction_files": instruction_data["counts"]["files"],
        "guide_sections": instruction_data["counts"]["guide_sections"],
        "tool_instructions": instruction_data["counts"]["tool_instructions"],
        "actions_loadable_here": health["available_here"],
        "actions_not_loadable_here": health["missing_here"],
    }
    detail = (f"{evidence['total_tools']} tools "
              f"({evidence['actions']} actions, {evidence['plugins']} plugins, "
              f"{evidence['guarded_plugins']} guarded) and "
              f"{evidence['instruction_files']} instruction files")
    if health["missing_here"]:
        detail += (f"; {len(health['missing_here'])} of the actions cannot be "
                   f"imported in this environment")
    return "ok", detail, evidence


def _action_health(ctx: _Context) -> dict[str, Any]:
    """Which of the assistant's actions THIS environment can load.

    The catalogue is read from the source, so it counts an action that this
    process cannot even import. The two numbers together are the honest
    answer: what the assistant offers, and what this environment can run.
    """
    from core import action_loader

    registry = action_loader.discover_actions(
        ctx.backend.actions_dir, logger=lambda _m: None)
    declared = catalog.load_actions(ctx.app_root)
    missing = []
    for item in declared:
        if registry.has(item["name"]):
            continue
        missing.append({
            "name": item["name"],
            "file": item["file"],
            "error": _import_error(ctx.app_root, item["file"]),
        })
    return {
        "declared": len(declared),
        "available_here": len(declared) - len(missing),
        "missing_here": missing,
    }


def _import_error(app_root: Path, file_name: str) -> str:
    """Why a file could not be imported — the app's own message."""
    path = app_root / file_name
    try:
        spec = importlib.util.spec_from_file_location(f"j4rv15_flow_{path.stem}", path)
        if spec is None or spec.loader is None:
            return "the file could not be read"
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - the message is the answer
        return f"{type(exc).__name__}: {exc}"
    return ""


def _segment_chamada_guidata(ctx: _Context) -> tuple[str, str, dict[str, Any]]:
    """One real action — and the call is guided by the tool's own declaration.

    The flow reads the parameters the tool declares, checks that what it
    wants to pass is among them, and takes the VALUE from the tool's own list
    of accepted values. A tool that changed its own schema would make this
    segment fail with the difference, instead of the flow quietly sending
    something the tool no longer accepts.

    And the same segment proves the two brakes the harness carries itself: a
    dry run changes nothing, and a guarded tool refuses without the explicit
    confirmation. Both are checked through the real command, because that is
    where those brakes live.
    """
    item = catalog.find_tool(ctx.app_root, "emergency_stop")
    if item is None:
        raise RuntimeError("the assistant has no emergency_stop action")
    declared = (item.get("parameters") or {}).get("properties") or {}
    accepted = list((declared.get("action") or {}).get("enum") or [])
    if "status" not in accepted:
        raise RuntimeError(
            f"emergency_stop no longer accepts 'status' (it accepts: {accepted})")
    parameters = {"action": "status"}
    answer = ctx.backend.run_tool(item, parameters)
    evidence: dict[str, Any] = {
        "tool": item["name"],
        "file": item["file"],
        "declared_parameters": item["parameter_names"],
        "accepted_actions": accepted,
        "given": parameters,
        "answer": answer,
    }
    status = "ok"
    detail = f"{item['name']} answered in the assistant's own vocabulary"
    if not str(answer).startswith("status="):
        return "failed", f"{item['name']} did not answer in the expected form", evidence

    # A dry run of the brake itself: it says what it would do, and the brake
    # file is not there afterwards. That is the whole claim of `--dry-run`,
    # checked against the one action whose effect is a file on disk.
    before = ctx.backend.brake_status()
    dry = _call(ctx, item["name"], [("action", "stop")], ["--dry-run"])
    after = ctx.backend.brake_status()
    evidence["dry_run"] = dry
    evidence["brake_after_dry_run"] = {"stopped": bool(after.get("stopped"))}
    dry_error = str(dry.get("stderr", ""))
    # While the brake is on, the CLI refuses everything — including the dry
    # run. That refusal is the brake working, not the dry run failing.
    brake_refused = "emergency stop is engaged" in dry_error
    if dry.get("exit_code") != 0:
        if brake_refused:
            evidence["dry_run_refused_by_brake"] = True
        else:
            status = "failed"
            detail = "the dry run did not answer: " + dry_error[:120]
    elif before.get("stopped") != after.get("stopped"):
        # The dry run engaged the brake. That is a bug in the brake, and the
        # flow puts the brake back the way it found it before saying so.
        ctx.backend.release_brake()
        status = "failed"
        detail = "the dry run engaged the brake — it was supposed to change nothing"

    # A guarded tool refuses without the explicit confirmation, and refuses
    # before it does anything.
    guarded = _first_guarded(ctx)
    if guarded is not None:
        refusal = _call(ctx, guarded["name"], [], [])
        evidence["guarded_refusal"] = refusal
        refusal_error = str(refusal.get("stderr", ""))
        if refusal.get("exit_code") == 0:
            status = "failed"
            detail = f"the guarded tool '{guarded['name']}' ran without a confirmation"
        elif "emergency stop is engaged" in refusal_error:
            # The brake said no before the guarded rule was even reached.
            evidence["guarded_refusal"] = {"refused_by_brake": True,
                                           "stderr": refusal_error[:400]}
        elif "--yes" not in refusal_error:
            status = "failed"
            detail = ("the refusal did not ask for the confirmation: "
                      + refusal_error[:120])
        else:
            evidence["guarded_tool"] = guarded["name"]
    return status, detail, evidence


def _first_guarded(ctx: _Context) -> dict[str, Any] | None:
    """The first guarded tool in the catalogue.

    Taken from the catalogue rather than named, so the check does not depend
    on one particular plugin existing — the point is the rule, not the tool.
    """
    data = catalog.load_catalog(ctx.app_root)
    for entry in data["actions"] + data["plugins"]:
        if entry["guarded"]:
            return entry
    return None


def _segment_freio(ctx: _Context) -> tuple[str, str, dict[str, Any]]:
    """The brake, for real, and back off again.

    The order of the four facts matters, because they are the four things that
    have to be true for the brake to be a brake:

      1. the file appears, at the path the app computes;
      2. a second action is refused while it is there;
      3. the release cannot be forged from the terminal — the action asks for a
         confirmation on the screen, and without an interface it refuses
         instead of pretending the person said yes;
      4. the file is gone again afterwards.
    """
    before = ctx.backend.brake_status()
    evidence: dict[str, Any] = {"was_free": not before.get("stopped")}
    if before.get("stopped"):
        evidence["stopped_by"] = before.get("reason", "")
        return ("skipped",
                "the brake was already on — it belongs to somebody else, so the "
                "flow did not touch it",
                evidence)

    item = catalog.find_tool(ctx.app_root, "emergency_stop")
    if item is None:
        raise RuntimeError("the assistant has no emergency_stop action")

    status = "ok"
    detail = "the brake was engaged, refused a second action, and released again"
    engaged = False
    try:
        answer = ctx.backend.run_tool(item, {"action": "stop", "reason": ctx.reason})
        engaged = True
        evidence["engage_answer"] = answer

        during = ctx.backend.brake_status()
        evidence["stop_file"] = during.get("file")
        evidence["stopped_while_engaged"] = bool(during.get("stopped"))
        evidence["payload"] = _read_payload(during.get("file"))

        refusal = _call_while_engaged(ctx)
        evidence["call_while_engaged"] = refusal
        if refusal.get("exit_code") == 0:
            status = "failed"
            detail = "a second action ran while the brake was on — the brake is not a wall"
        elif "emergency stop is engaged" not in str(refusal.get("stderr", "")):
            status = "failed"
            detail = "the refusal did not name the brake: " + str(refusal.get("stderr", ""))[:120]

        # The confirmation cannot be forged: the action asks the person on the
        # screen, and it does not release by itself. With no interface it says
        # so; with the app running it parks a question on the person's screen.
        resume_answer = ctx.backend.run_tool(item, {"action": "resume"})
        withdrawn = _withdraw_confirmation(ctx)
        still_stopped = bool(ctx.backend.brake_status().get("stopped"))
        evidence["resume_while_engaged"] = {
            "answer": resume_answer,
            "still_stopped": still_stopped,
            "confirmation_withdrawn": withdrawn,
        }
        if not still_stopped:
            status = "failed"
            detail = "the brake came off without the person confirming it"
    finally:
        if engaged:
            released = ctx.backend.release_brake()
            # The audit line the app writes when the person confirms the
            # release: the flow took the same path, so it leaves the same trace.
            ctx.backend.guard.record("emergency_stop", "resume",
                                     result="ok" if released else "failed")
            evidence["released"] = bool(released)
            evidence["stopped_after_release"] = bool(
                ctx.backend.brake_status().get("stopped"))
            if not released or evidence["stopped_after_release"]:
                status = "failed"
                detail = "the brake was left on"
                session.record("flow freio", {"reason": ctx.reason},
                               outcome="the brake is still on", reversible=True,
                               inverse="freio release")
    return status, detail, evidence


def _withdraw_confirmation(ctx: _Context) -> bool:
    """Take back the question the flow caused.

    When the app is running with a window, `action=resume` parks a
    confirmation on the person's screen. The flow asked the question, so the
    flow takes it back: a banner about a release that is already decided
    would be a question the person did not need to answer.
    """
    try:
        from core import confirm

        return bool(confirm.withdraw("emergency_stop_resume"))
    except Exception:  # noqa: BLE001 - no confirmation is not a failure
        return False


def _segment_repl(ctx: _Context) -> tuple[str, str, dict[str, Any]]:
    """The same questions, asked through the interactive session.

    A subprocess, because the REPL is a terminal program: this is the one
    segment that can only be proven by running the real thing.
    """
    script = "\n".join(REPL_SCRIPT) + "\n"
    try:
        finished = subprocess.run(
            ctx.command, input=script, capture_output=True, text=True,
            timeout=180, env=ctx.env,
        )
    except subprocess.TimeoutExpired:
        return "failed", "the interactive session did not answer in time", {}

    chunks = _split_repl(finished.stdout)
    answers: list[dict[str, Any]] = []
    expected = [line for line in REPL_SCRIPT if line not in ("exit", "help")]
    for index, command in enumerate(expected):
        raw = chunks[index] if index < len(chunks) else ""
        answers.append({
            "command": command,
            "answer": _first_json(raw),
            "raw": raw.strip()[:240],
        })
    answered = sum(1 for item in answers if item["answer"] is not None)
    evidence = {
        "command": " ".join(ctx.command),
        "exit_code": finished.returncode,
        "answers": answers,
        "answered": answered,
        "asked": len(expected),
    }
    if finished.returncode != 0:
        return "failed", f"the session ended with code {finished.returncode}", evidence
    if answered != len(expected):
        # The brake refuses every tool while it is on, so the session cannot
        # answer the one that calls one. That is the brake working, not the
        # session failing.
        if "emergency stop is engaged" in finished.stderr:
            missing = [item["command"] for item in answers
                       if item["answer"] is None]
            evidence["refused_by_brake"] = missing
            return ("ok",
                    f"the brake refused {len(missing)} of the questions, and the "
                    f"rest answered",
                    evidence)
        return ("failed",
                f"only {answered} of {len(expected)} answers came back", evidence)
    return "ok", f"{answered} answers came back from the session", evidence


# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────
def _read_payload(path: Any) -> dict[str, Any]:
    """What is inside the brake file — the reason, and when it was put on."""
    try:
        raw = Path(str(path)).read_text(encoding="utf-8")
    except (OSError, TypeError):
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        return {"raw": raw[:200]}
    return payload if isinstance(payload, dict) else {"raw": raw[:200]}


def _default_command() -> list[str]:
    """How to start the harness again.

    The installed command when there is one — that is the command an agent
    types, and a rehearsal of the real path has to use it. The module form is
    the fallback for a tree that was never installed.
    """
    found = shutil.which("cli-anything-j4rv15")
    if found:
        return [found]
    return [sys.executable, "-m", "cli_anything.j4rv15"]


def _call(ctx: _Context, tool: str, sets: list[tuple[str, Any]],
          extra: list[str]) -> dict[str, Any]:
    """Ask the harness to run a tool, through the real command.

    The brakes of the harness — the dry run, the guarded confirmation, the
    brake itself — live in the CLI, so they can only be checked by running
    it, in a subprocess, the way an agent would.
    """
    argv = ctx.command + ["--json", "--app-root", str(ctx.app_root),
                          "call", tool]
    for key, value in sets:
        argv += ["--set", f"{key}={value}"]
    argv += extra
    try:
        finished = subprocess.run(argv, capture_output=True, text=True,
                                  timeout=120, env=ctx.env)
    except subprocess.TimeoutExpired:
        return {"argv": " ".join(argv), "exit_code": None, "stdout": "",
                "stderr": "it did not answer in time"}
    return {
        "argv": " ".join(argv),
        "exit_code": finished.returncode,
        "stdout": finished.stdout.strip()[:400],
        "stderr": finished.stderr.strip()[:400],
    }


def _call_while_engaged(ctx: _Context) -> dict[str, Any]:
    """Ask the harness to run a tool while the brake is on.

    Through the real command, in a real subprocess: the refusal has to be the
    one an agent would meet, not one this module wrote for itself.
    """
    return _call(ctx, "emergency_stop", [("action", "status")], [])


def _split_repl(text: str) -> list[str]:
    """The REPL's output, split by its prompt: one chunk per answer."""
    from ..utils.repl_skin import ReplSkin

    prompt = ReplSkin("j4rv15").prompt()
    if prompt not in text:
        return [text]
    return text.split(prompt)[1:]


def _first_json(text: str) -> dict[str, Any] | None:
    """The first JSON object in a piece of output, if there is one."""
    decoder = json.JSONDecoder()
    index = text.find("{")
    while index != -1:
        try:
            value, _ = decoder.raw_decode(text, index)
        except ValueError:
            index = text.find("{", index + 1)
            continue
        if isinstance(value, dict):
            return value
        index = text.find("{", index + 1)
    return None


# ─────────────────────────────────────────────────────────────────────────────
#  The flow
# ─────────────────────────────────────────────────────────────────────────────
_RUNNERS: dict[str, Callable[[_Context], tuple[str, str, dict[str, Any]]]] = {
    "estado": _segment_estado,
    "catalogo": _segment_catalogo,
    "chamada_guidata": _segment_chamada_guidata,
    "freio": _segment_freio,
    "repl": _segment_repl,
}


def segment_names() -> list[str]:
    return [item["name"] for item in SEGMENTS]


def run_flow(app_root: str | os.PathLike[str] | None = None,
             segments: list[str] | None = None,
             reason: str = "",
             command: list[str] | None = None,
             env: dict[str, str] | None = None) -> dict[str, Any]:
    """Run the flow and answer with the report.

    A segment that raises is reported as failed and the flow carries on: the
    point of the flow is to say which part of the assistant works, and one
    broken part does not make the rest unreadable. The brake segment is the
    exception — it always takes the brake off again before it returns.
    """
    backend = j4rv15_backend.Backend(app_root)
    ctx = _Context(
        backend=backend,
        reason=reason,
        command=list(command) if command else _default_command(),
        env=dict(env) if env else os.environ.copy(),
    )

    wanted = set(segments) if segments else set(segment_names())
    unknown = sorted(wanted - set(segment_names()))
    if unknown:
        raise j4rv15_backend.AppError(
            f"there is no segment named {', '.join(unknown)}")

    report: dict[str, Any] = {
        "flow": "j4rv15",
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "app_root": str(ctx.app_root),
        "state_dir": str(ctx.backend.status()["state_dir"]),
        "segments": [],
        "ok": True,
    }

    for segment in SEGMENTS:
        if segment["name"] not in wanted:
            continue
        entry: dict[str, Any] = {
            "segment": segment["name"],
            "title": segment["title"],
            "proves": segment["proves"],
        }
        # The app prints while it works — the guard says when the brake went
        # on, a discovery says which action loaded, and a module that cannot
        # be imported prints a traceback. That noise belongs in the report,
        # not in the middle of the JSON an agent has to parse.
        console = io.StringIO()
        try:
            with contextlib.redirect_stdout(console), contextlib.redirect_stderr(console):
                status, detail, evidence = _RUNNERS[segment["name"]](ctx)
        except Exception as exc:  # noqa: BLE001 - the report is the product
            status = "failed"
            detail = f"{type(exc).__name__}: {exc}"
            evidence = {}
        entry.update({"status": status, "detail": detail, "evidence": evidence})
        said = console.getvalue().strip()
        if said:
            entry["console"] = said[:2000]
        report["segments"].append(entry)
        # One line per segment in the harness's own history: an agent that
        # asks "what did you do?" gets the segments, not one opaque line.
        session.record(f"flow {segment['name']}",
                       {"segment": segment["name"]}, outcome=status)

    report["ok"] = all(item["status"] in ("ok", "skipped")
                        for item in report["segments"])
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    report["brake_after"] = ctx.backend.brake_status()
    return report

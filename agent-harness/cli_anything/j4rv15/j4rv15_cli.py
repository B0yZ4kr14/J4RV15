"""`cli-anything-j4rv15` — the assistant on the command line.

WHAT THIS CLI IS
    A command-line interface TO J4RV15, not a copy of it. Every answer comes
    from the assistant's own modules and files: the catalogue is read from
    the assistant's `TOOL` and `PLUGIN` declarations, the brake is
    `core/guard.py`, the running instances are `core/app_process.py`, and the
    instructions are the assistant's own guide, prompt and agent files.

TWO WAYS TO USE IT
    * one-shot: `cli-anything-j4rv15 --json status`
    * interactive: `cli-anything-j4rv15` with no command opens the REPL.

`--json` is accepted by every command, because an agent reads the output of
a command it did not type.
"""
from __future__ import annotations

import functools
import json
import shlex
import sys
from pathlib import Path
from typing import Any

import click

from . import __version__
from .core import catalog, flow, instructions, preview, session
from .utils import j4rv15_backend
from .utils.repl_skin import ReplSkin

HARNESS_VERSION = __version__


# ─────────────────────────────────────────────────────────────────────────────
#  Output
# ─────────────────────────────────────────────────────────────────────────────
def _dumps(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


def emit(ctx: click.Context, data: Any, human=None) -> None:
    """Print the answer, as JSON or as a human reading it."""
    if ctx.obj.get("json") or human is None:
        click.echo(_dumps(data))
        return
    human(data)


def _backend(ctx: click.Context) -> j4rv15_backend.Backend:
    """The assistant, reached through the real modules."""
    if "backend" not in ctx.obj:
        ctx.obj["backend"] = j4rv15_backend.Backend(ctx.obj.get("app_root"))
    return ctx.obj["backend"]


def _app_root(ctx: click.Context) -> Path:
    return _backend(ctx).root


# ─────────────────────────────────────────────────────────────────────────────
#  The root command
# ─────────────────────────────────────────────────────────────────────────────
@click.group(invoke_without_command=True,
             context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--json", "json_output", is_flag=True,
              help="Machine-readable output (every command accepts it too).")
@click.option("--app-root", default=None, metavar="PATH",
              help="The J4RV15 tree to talk to. Defaults to J4RV15_APP_ROOT, "
                   "the tree this harness lives in, then the installed copy.")
@click.version_option(HARNESS_VERSION, "-V", "--version", prog_name="cli-anything-j4rv15")
@click.pass_context
def cli(ctx: click.Context, json_output: bool, app_root: str | None) -> None:
    """The J4RV15 assistant, from a terminal.

    \b
    status              is it running, and is the brake on?
    tools list          every action and plugin the assistant offers
    instructions list   the guide, the prompt, the background agents
    freio               the emergency stop: status, engage, release
    call                run one tool, with the brake's rules
    preview             publish a bundle of the assistant's real state
    flow                one complete pass through the assistant, in segments
    """
    ctx.ensure_object(dict)
    ctx.obj["json"] = json_output
    ctx.obj["app_root"] = app_root
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


def _json_option(func):
    """Every command takes --json, beside the one on the group."""
    return click.option("--json", "cmd_json", is_flag=True,
                        help="Machine-readable output.")(func)


def handle_error(func):
    """One way for a failure to leave the CLI.

    An agent reading the output needs a sentence it can act on, not a
    traceback it has to parse. Click's own errors already read that way;
    this wraps everything else the same shape.
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except click.ClickException:
            raise
        except j4rv15_backend.AppError as exc:
            raise click.ClickException(str(exc)) from exc
        except FileNotFoundError as exc:
            raise click.ClickException(f"file not found: {exc.filename}") from exc
        except Exception as exc:  # noqa: BLE001 - the message is the product
            raise click.ClickException(f"{type(exc).__name__}: {exc}") from exc
    return wrapper


def _wrap_errors(command) -> None:
    """Apply `handle_error` to a command and to every command under it."""
    if getattr(command, "callback", None) is not None:
        command.callback = handle_error(command.callback)
    for sub in getattr(command, "commands", {}).values():
        _wrap_errors(sub)


def _resolve_json(ctx: click.Context, cmd_json: bool) -> None:
    ctx.obj["json"] = bool(cmd_json) or bool(ctx.obj.get("json"))


# ─────────────────────────────────────────────────────────────────────────────
#  status
# ─────────────────────────────────────────────────────────────────────────────
@cli.command("status")
@_json_option
@click.pass_context
def status_cmd(ctx: click.Context, cmd_json: bool) -> None:
    """Is the assistant running, and is its brake on?"""
    _resolve_json(ctx, cmd_json)
    backend = _backend(ctx)
    data = backend.status()
    data["version"] = backend.version()

    def human(payload: dict[str, Any]) -> None:
        state = "running" if payload["running"] else "not running"
        pids = ", ".join(str(pid) for pid in payload["pids"]) or "-"
        click.echo(f"j4rv15: {state} (pids: {pids})")
        click.echo(f"brake : {'ENGAGED — the hands are off the desktop' if payload['brake_engaged'] else 'off'}")
        if payload.get("brake_reason"):
            click.echo(f"        {payload['brake_reason']}")
        click.echo(f"tree  : {payload['app_root']}")
        click.echo(f"state : {payload['state_dir']}")

    emit(ctx, data, human)


# ─────────────────────────────────────────────────────────────────────────────
#  flow
# ─────────────────────────────────────────────────────────────────────────────
@cli.group("flow")
def flow_group() -> None:
    """A complete pass through the assistant, in segments.

    The flow reads the assistant's real state, runs one of its real actions,
    engages the brake and takes it off again, and repeats the ground through
    the interactive session. The `freio` segment is the only one that writes
    anything, and it always gives the brake back before it returns.
    """


@flow_group.command("list")
@_json_option
@click.pass_context
def flow_list(ctx: click.Context, cmd_json: bool) -> None:
    """The segments the flow is made of."""
    _resolve_json(ctx, cmd_json)
    payload = {"segments": flow.SEGMENTS}

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        skin.table(["segment", "what it does", "what it proves"],
                   [[item["name"], item["title"], item["proves"]]
                    for item in data["segments"]])

    emit(ctx, payload, human)


@flow_group.command("run")
@click.option("--segment", "segments", multiple=True, metavar="NAME",
              help="Only these segments. May be given more than once.")
@click.option("--reason", default="",
              help="Why the flow engages the brake.")
@_json_option
@click.pass_context
def flow_run(ctx: click.Context, segments: tuple[str, ...], reason: str,
             cmd_json: bool) -> None:
    """Run the flow against the real assistant."""
    _resolve_json(ctx, cmd_json)
    report = flow.run_flow(app_root=_app_root(ctx), segments=list(segments),
                           reason=reason)
    session.record("flow run", {"segments": list(segments)},
                   outcome="ok" if report["ok"] else "failed")

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        skin.table(["segment", "status", "what happened"],
                   [[item["segment"], item["status"], item["detail"]]
                    for item in data["segments"]])
        for item in data["segments"]:
            if item["status"] == "failed" and item.get("console"):
                click.echo("")
                click.echo(f"--- {item['segment']} said:")
                click.echo(item["console"])
        click.echo("")
        click.echo("flow: " + ("every segment held" if data["ok"]
                                else "something did not hold"))

    emit(ctx, report, human)


# ─────────────────────────────────────────────────────────────────────────────
#  tools / plugins
# ─────────────────────────────────────────────────────────────────────────────
@cli.group("tools")
def tools_group() -> None:
    """The actions and the plugins the assistant offers."""


@tools_group.command("list")
@click.option("--kind", type=click.Choice(["action", "plugin", "all"]), default="all",
              help="Which half of the catalogue to list.")
@_json_option
@click.pass_context
def tools_list(ctx: click.Context, kind: str, cmd_json: bool) -> None:
    """Every tool, with its description and its parameters."""
    _resolve_json(ctx, cmd_json)
    data = catalog.load_catalog(_app_root(ctx))
    items = data["actions"] + data["plugins"]
    if kind != "all":
        items = [item for item in items if item["kind"] == kind]
    payload = {"counts": data["counts"], "kind": kind, "tools": items}

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        rows = [
            [item["name"], item["kind"], "yes" if item["guarded"] else "no",
             (item["brief"] or item["description"])[:60]]
            for item in items
        ]
        skin.table(["tool", "kind", "guarded", "what it does"], rows)

    emit(ctx, payload, human)


@tools_group.command("show")
@click.argument("name")
@_json_option
@click.pass_context
def tools_show(ctx: click.Context, name: str, cmd_json: bool) -> None:
    """One tool: what it does, what it takes, whether it is guarded."""
    _resolve_json(ctx, cmd_json)
    item = catalog.find_tool(_app_root(ctx), name)
    if item is None:
        raise click.ClickException(f"no tool named '{name}'")
    payload = item

    def human(data: dict[str, Any]) -> None:
        click.echo(f"{data['name']}  ({data['kind']}, {'guarded' if data['guarded'] else 'open'})")
        click.echo(f"file: {data['file']}")
        click.echo("")
        click.echo(data["description"] or data["brief"])
        if data["parameter_names"]:
            click.echo("")
            click.echo("parameters: " + ", ".join(data["parameter_names"]))

    emit(ctx, payload, human)


@cli.group("plugins")
def plugins_group() -> None:
    """The plugins, and what they are allowed to do."""


@plugins_group.command("list")
@_json_option
@click.pass_context
def plugins_list(ctx: click.Context, cmd_json: bool) -> None:
    """Every plugin, with the guarded flag and where it lives."""
    _resolve_json(ctx, cmd_json)
    data = catalog.load_catalog(_app_root(ctx))
    payload = {"counts": data["counts"], "plugins": data["plugins"]}

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        rows = [
            [item["name"], "yes" if item["guarded"] else "no",
             "yes" if item["network_calls"] else "-",
             "yes" if item["subprocess_calls"] else "-",
             (item["brief"] or item["description"])[:50]]
            for item in data["plugins"]
        ]
        skin.table(["plugin", "guarded", "net", "sub", "what it does"], rows)

    emit(ctx, payload, human)


@plugins_group.command("show")
@click.argument("name")
@_json_option
@click.pass_context
def plugins_show(ctx: click.Context, name: str, cmd_json: bool) -> None:
    """One plugin, in full."""
    _resolve_json(ctx, cmd_json)
    item = catalog.find_tool(_app_root(ctx), name)
    if item is None or item["kind"] != "plugin":
        raise click.ClickException(f"no plugin named '{name}'")
    emit(ctx, item)


# ─────────────────────────────────────────────────────────────────────────────
#  agents / instructions
# ─────────────────────────────────────────────────────────────────────────────
@cli.group("agents")
def agents_group() -> None:
    """The background agents the assistant can delegate to."""


@agents_group.command("list")
@_json_option
@click.pass_context
def agents_list(ctx: click.Context, cmd_json: bool) -> None:
    """Every background agent definition."""
    _resolve_json(ctx, cmd_json)
    data = instructions.load_agents(_app_root(ctx))
    payload = {"agents": data, "count": len(data)}

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        skin.table(["agent", "file", "what it is for"],
                   [[a["name"], a["path"], a["description"][:70]] for a in data["agents"]])

    emit(ctx, payload, human)


@agents_group.command("show")
@click.argument("name")
@_json_option
@click.pass_context
def agents_show(ctx: click.Context, name: str, cmd_json: bool) -> None:
    """One agent definition, in full."""
    _resolve_json(ctx, cmd_json)
    data = instructions.load_agents(_app_root(ctx))
    for agent in data:
        if agent["name"] == name:
            emit(ctx, agent)
            return
    raise click.ClickException(f"no agent named '{name}'")


@cli.group("instructions")
def instructions_group() -> None:
    """The instructions the assistant runs on."""


@instructions_group.command("list")
@_json_option
@click.pass_context
def instructions_list(ctx: click.Context, cmd_json: bool) -> None:
    """Every instruction file: the guide, the prompt, the agents, the docs."""
    _resolve_json(ctx, cmd_json)
    data = instructions.load_instructions(_app_root(ctx))
    payload = {
        "counts": data["counts"],
        "files": [
            {k: v for k, v in item.items() if k != "text"} for item in data["files"]
        ],
    }

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        rows = [
            [item["kind"], item["name"], str(item.get("bytes", 0)),
             str(len(item.get("sections", [])))]
            for item in data["files"]
        ]
        skin.table(["kind", "file", "bytes", "sections"], rows)
        click.echo("")
        click.echo(f"{data['counts']['tool_instructions']} tool descriptions guide the model.")

    emit(ctx, payload, human)


@instructions_group.command("show")
@click.argument("name")
@_json_option
@click.pass_context
def instructions_show(ctx: click.Context, name: str, cmd_json: bool) -> None:
    """One instruction file, in full."""
    _resolve_json(ctx, cmd_json)
    item = instructions.find_instruction(_app_root(ctx), name)
    if item is None:
        raise click.ClickException(f"no instruction file named '{name}'")
    emit(ctx, item)


# ─────────────────────────────────────────────────────────────────────────────
#  the emergency brake
# ─────────────────────────────────────────────────────────────────────────────
@cli.group("freio")
def freio_group() -> None:
    """The emergency stop: the file whose existence means 'hands off'."""


@freio_group.command("status")
@_json_option
@click.pass_context
def freio_status(ctx: click.Context, cmd_json: bool) -> None:
    """Is the brake on?"""
    _resolve_json(ctx, cmd_json)
    data = _backend(ctx).brake_status()

    def human(data: dict[str, Any]) -> None:
        click.echo("ENGAGED — the assistant's hands are off the desktop"
                   if data.get("stopped") else "off — the assistant may act")
        click.echo(f"file: {data.get('stop_file')}")
        if data.get("reason"):
            click.echo(f"why : {data['reason']}")

    emit(ctx, data, human)


@freio_group.command("engage")
@click.option("--reason", default="", help="Why the brake is being put on.")
@_json_option
@click.pass_context
def freio_engage(ctx: click.Context, reason: str, cmd_json: bool) -> None:
    """Put the brake on. Stopping is always safe."""
    _resolve_json(ctx, cmd_json)
    data = _backend(ctx).engage_brake(reason)
    session.record("freio engage", {"reason": reason}, outcome="engaged",
                   reversible=True, inverse="freio release")
    emit(ctx, data)


@freio_group.command("release")
@click.option("--yes", is_flag=True, help="Confirm that the hands go back.")
@_json_option
@click.pass_context
def freio_release(ctx: click.Context, yes: bool, cmd_json: bool) -> None:
    """Take the brake off. That is the person's decision."""
    _resolve_json(ctx, cmd_json)
    if not yes:
        raise click.ClickException(
            "releasing the brake hands the computer back to something that was "
            "moving the mouse on its own a moment ago — pass --yes to confirm"
        )
    data = _backend(ctx).release_brake()
    session.record("freio release", {}, outcome="released" if data["released"] else "not released",
                   reversible=True, inverse="freio engage")
    emit(ctx, data)


# ─────────────────────────────────────────────────────────────────────────────
#  audit
# ─────────────────────────────────────────────────────────────────────────────
@cli.command("audit")
@click.option("--limit", default=50, show_default=True, help="How many entries.")
@_json_option
@click.pass_context
def audit_cmd(ctx: click.Context, limit: int, cmd_json: bool) -> None:
    """The redacted audit log: the shape of every action, never its content."""
    _resolve_json(ctx, cmd_json)
    entries = _backend(ctx).audit(limit)
    payload = {"entries": entries, "count": len(entries)}

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        skin.table(["when", "tool", "action", "target", "result"],
                   [[e.get("at", "")[:19], e.get("tool", ""), e.get("action", ""),
                     e.get("target", ""), e.get("result", "")] for e in data["entries"]])

    emit(ctx, payload, human)


# ─────────────────────────────────────────────────────────────────────────────
#  session
# ─────────────────────────────────────────────────────────────────────────────
@cli.group("session")
def session_group() -> None:
    """What this harness did, and what can be taken back."""


@session_group.command("show")
@_json_option
@click.pass_context
def session_show(ctx: click.Context, cmd_json: bool) -> None:
    """The session at a glance."""
    _resolve_json(ctx, cmd_json)
    data = session.summary()
    emit(ctx, data)


@session_group.command("history")
@click.option("--limit", default=20, show_default=True)
@_json_option
@click.pass_context
def session_history(ctx: click.Context, limit: int, cmd_json: bool) -> None:
    """Everything the harness did, newest last."""
    _resolve_json(ctx, cmd_json)
    data = session.load_session()
    history = data.get("history", [])[-limit:]
    payload = {"history": history, "count": len(history)}

    def human(data: dict[str, Any]) -> None:
        skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
        skin.table(["#", "when", "command", "reversible", "undone"],
                   [[e.get("seq"), e.get("at", "")[:19], e.get("command", ""),
                     "yes" if e.get("reversible") else "no",
                     "yes" if e.get("undone") else "no"] for e in data["history"]])

    emit(ctx, payload, human)


@session_group.command("undo")
@click.option("--yes", is_flag=True, help="Confirm the action is taken back.")
@_json_option
@click.pass_context
def session_undo(ctx: click.Context, yes: bool, cmd_json: bool) -> None:
    """Take back the last action that can be taken back."""
    _resolve_json(ctx, cmd_json)
    entry = session.undoable()
    if entry is None:
        raise click.ClickException("nothing here can be taken back")
    if not yes:
        raise click.ClickException(
            f"'{entry['command']}' would be taken back — pass --yes to confirm"
        )
    backend = _backend(ctx)
    if entry.get("inverse") == "freio release":
        data = backend.release_brake()
        session.mark_undone(entry)
        payload = {"undone": entry["command"], "result": data}
    else:
        payload = {"undone": None, "reason": f"no way to take back '{entry['command']}'"}
    emit(ctx, payload)


@session_group.command("redo")
@click.option("--yes", is_flag=True, help="Confirm the action is done again.")
@_json_option
@click.pass_context
def session_redo(ctx: click.Context, yes: bool, cmd_json: bool) -> None:
    """Do again the last action that was taken back."""
    _resolve_json(ctx, cmd_json)
    entry = session.redoable()
    if entry is None:
        raise click.ClickException("nothing here can be done again")
    if not yes:
        raise click.ClickException(
            f"'{entry['command']}' would be done again — pass --yes to confirm"
        )
    backend = _backend(ctx)
    if entry.get("inverse") == "freio release":
        data = backend.engage_brake(entry.get("args", {}).get("reason", ""))
        session.mark_redone(entry)
        payload = {"redone": entry["command"], "result": data}
    else:
        payload = {"redone": None, "reason": f"cannot do '{entry['command']}' again"}
    emit(ctx, payload)


# ─────────────────────────────────────────────────────────────────────────────
#  preview
# ─────────────────────────────────────────────────────────────────────────────
@cli.group("preview")
def preview_group() -> None:
    """Publish a bundle of the assistant's real state."""


@preview_group.command("capture")
@click.option("--recipe", default="quick", show_default=True,
              type=click.Choice(sorted(preview.RECIPES)))
@_json_option
@click.pass_context
def preview_capture(ctx: click.Context, recipe: str, cmd_json: bool) -> None:
    """Publish a preview bundle of what the assistant really is."""
    _resolve_json(ctx, cmd_json)
    data = preview.capture(_app_root(ctx), _backend(ctx), recipe,
                            command="cli-anything-j4rv15 preview capture")
    session.record("preview capture", {"recipe": recipe}, outcome=data["bundle_id"])
    emit(ctx, data)


@preview_group.command("latest")
@_json_option
@click.pass_context
def preview_latest(ctx: click.Context, cmd_json: bool) -> None:
    """The most recent bundle."""
    _resolve_json(ctx, cmd_json)
    data = preview.latest()
    if data is None:
        raise click.ClickException("no bundle was published yet")
    emit(ctx, data)


@preview_group.command("recipes")
@_json_option
@click.pass_context
def preview_recipes(ctx: click.Context, cmd_json: bool) -> None:
    """What can be captured."""
    _resolve_json(ctx, cmd_json)
    emit(ctx, {"recipes": preview.RECIPES})


@preview_group.command("status")
@_json_option
@click.pass_context
def preview_status(ctx: click.Context, cmd_json: bool) -> None:
    """A cheap look: what was published, and when."""
    _resolve_json(ctx, cmd_json)
    emit(ctx, preview.status())


# ─────────────────────────────────────────────────────────────────────────────
#  call
# ─────────────────────────────────────────────────────────────────────────────
def _parse_value(raw: str) -> Any:
    """A parameter value: JSON when it parses, text otherwise."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


@cli.command("call")
@click.argument("tool")
@click.option("--set", "assignments", multiple=True, metavar="KEY=VALUE",
              help="A parameter. May be given more than once.")
@click.option("--dry-run", is_flag=True, help="Say what would happen; change nothing.")
@click.option("--yes", is_flag=True, help="Confirm a tool that is guarded.")
@_json_option
@click.pass_context
def call_cmd(ctx: click.Context, tool: str, assignments: tuple[str, ...],
             dry_run: bool, yes: bool, cmd_json: bool) -> None:
    """Run one tool of the assistant, with the assistant's own rules."""
    _resolve_json(ctx, cmd_json)
    backend = _backend(ctx)
    item = catalog.find_tool(backend.root, tool)
    if item is None:
        raise click.ClickException(f"no tool named '{tool}'")

    parameters: dict[str, Any] = {}
    for assignment in assignments:
        if "=" not in assignment:
            raise click.ClickException(f"--set wants KEY=VALUE, got '{assignment}'")
        key, _, value = assignment.partition("=")
        parameters[key.strip()] = _parse_value(value.strip())

    brake = backend.brake_status()
    if brake.get("stopped"):
        raise click.ClickException(
            "the emergency stop is engaged — the assistant's hands are off the "
            "desktop until it is released"
        )
    if item["guarded"] and not yes:
        raise click.ClickException(
            f"'{tool}' reads someone's private data or acts on the computer; "
            f"pass --yes to run it"
        )

    if dry_run:
        payload = {"tool": tool, "parameters": parameters, "would_run": True,
                   "guarded": item["guarded"]}
        emit(ctx, payload)
        return

    result = _run_tool(backend, item, parameters)
    session.record(f"call {tool}", parameters, outcome=str(result)[:120])
    emit(ctx, {"tool": tool, "parameters": parameters, "result": result})


def _run_tool(backend: j4rv15_backend.Backend, item: dict[str, Any],
              parameters: dict[str, Any]) -> str:
    """Run a tool through the assistant's own registries."""
    return backend.run_tool(item, parameters)


# ─────────────────────────────────────────────────────────────────────────────
#  the REPL
# ─────────────────────────────────────────────────────────────────────────────
REPL_HELP = {
    "status": "the assistant's state",
    "tools list": "every action and plugin",
    "tools show <name>": "one tool in full",
    "plugins list": "the plugins and their guarded flag",
    "agents list": "the background agents",
    "instructions list": "the guide, the prompt, the agents",
    "instructions show <name>": "one instruction file",
    "freio status": "is the brake on?",
    "freio engage": "put the brake on",
    "freio release --yes": "take the brake off",
    "audit": "the redacted audit log",
    "session show": "what this harness did",
    "session undo --yes": "take back the last reversible action",
    "preview capture": "publish a bundle of the real state",
    "flow run": "one complete pass through the assistant, in segments",
    "flow list": "the segments of that pass",
    "call <tool> --set k=v": "run one tool",
    "help": "this list",
    "exit": "leave",
}


@cli.command("repl")
@click.pass_context
def repl(ctx: click.Context) -> None:
    """The interactive session. The default when no command is given."""
    skin = ReplSkin("j4rv15", version=HARNESS_VERSION)
    # The skin's own hint points at the upstream repository, which does not
    # carry this skill: this harness lives in the J4RV15 project, and the
    # script that links it into the agents is here.
    skin.skill_install_cmd = "python tools/install_harness_skill.py"
    backend = _backend(ctx)
    skin.print_banner()
    skin.info(f"talking to {backend.root}")
    skin.hint("type 'help' for the commands, 'exit' to leave")

    pt_session = None
    try:
        pt_session = skin.create_prompt_session()
    except Exception:  # noqa: BLE001 - prompt_toolkit is optional
        pt_session = None

    while True:
        try:
            if pt_session is not None:
                line = skin.get_input(pt_session)
            else:
                line = input(skin.prompt())
        except (EOFError, KeyboardInterrupt):
            click.echo("")
            break
        line = line.strip()
        if not line:
            continue
        if line in ("exit", "quit", "q"):
            break
        if line == "help":
            skin.help(REPL_HELP)
            continue
        try:
            _run_repl_line(ctx, skin, line)
        except click.ClickException as exc:
            skin.error(str(exc))
        except Exception as exc:  # noqa: BLE001 - the REPL must not die
            skin.error(f"{type(exc).__name__}: {exc}")
    skin.print_goodbye()


def _run_repl_line(ctx: click.Context, skin: ReplSkin, line: str) -> None:
    """Run one line of the REPL through the same commands the shell uses.

    The line is handed to the group itself, so a REPL command is exactly the
    command a shell would type — including the nested ones like
    `tools list`. `--json` is added because a REPL session is mostly read by
    an agent, and a table is for a person.
    """
    parts = shlex.split(line)
    if not parts:
        return
    argv = list(parts)
    if "--json" not in argv:
        argv.append("--json")
    root = ctx.obj.get("app_root")
    if root and "--app-root" not in argv:
        argv += ["--app-root", str(root)]
    cli.main(args=argv, standalone_mode=False)


def main() -> None:
    """The entry point of `cli-anything-j4rv15`."""
    _wrap_errors(cli)
    cli(standalone_mode=True)


if __name__ == "__main__":  # pragma: no cover
    main()

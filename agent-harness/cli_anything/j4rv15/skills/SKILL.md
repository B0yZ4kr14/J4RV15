---
name: "cli-anything-j4rv15"
description: "Command-line interface for J4RV15 — the assistant's tools, its instructions (AGENTS.md, the prompt, the background agents), its emergency brake and its audit log. Use it to inspect what the assistant can do, to read the instructions the project runs on, to stop or release the emergency brake, and to run one of its tools with the assistant's own rules."
---

# cli-anything-j4rv15

The J4RV15 assistant, from a terminal. This is a command-line interface **to**
the assistant, not a copy of it: every answer comes from the assistant's own
modules and files.

## Installation

```bash
pip install -e ~/Projects/J4RV15/agent-harness
```

**Prerequisites:**
- Python 3.10+ (the assistant's own interpreter is the best choice)
- A J4RV15 tree: the source repository, or the installed copy under
  `~/.local/share/J4RV15/app`. The harness finds it through `--app-root`,
  `J4RV15_APP_ROOT`, the tree the harness lives in, or the installed copy —
  and refuses to start when there is none, because an empty catalogue would
  be a worse answer than a refusal.

## Usage

### Basic Commands

```bash
# Show help
cli-anything-j4rv15 --help

# Start interactive REPL mode
cli-anything-j4rv15

# Is the assistant running, and is the brake on?
cli-anything-j4rv15 status

# Run with JSON output (for agent consumption)
cli-anything-j4rv15 --json tools list
```

## Command Groups

### Cli

The J4RV15 assistant, from a terminal.

```
status              is it running, and is the brake on?
tools list          every action and plugin the assistant offers
instructions list   the guide, the prompt, the background agents
freio               the emergency stop: status, engage, release
call                run one tool, with the brake's rules
preview             publish a bundle of the assistant's real state
flow                one complete pass through the assistant, in segments
```

| Command | Description |
|---------|-------------|
| `status` | Is the assistant running, and is the brake on? |
| `audit` | The redacted audit log: the shape of every action, never its content. |
| `call` | Run one tool of the assistant, with the assistant's own rules. |
| `repl` | The interactive session. The default when no command is given. |

### Tools

The actions and the plugins the assistant offers.

| Command | Description |
|---------|-------------|
| `list` | Every tool, with its description and its parameters. |
| `show` | One tool: what it does, what it takes, whether it is guarded. |

### Plugins

The plugins, and what they are allowed to do.

| Command | Description |
|---------|-------------|
| `list` | Every plugin, with the guarded flag and where it lives. |
| `show` | One plugin, in full. |

### Agents

The background agents the assistant can delegate to.

| Command | Description |
|---------|-------------|
| `list` | Every background agent definition. |
| `show` | One agent definition, in full. |

### Instructions

The instructions the assistant runs on.

| Command | Description |
|---------|-------------|
| `list` | Every instruction file: the guide, the prompt, the agents, the docs. |
| `show` | One instruction file, in full. |

### Freio

The emergency stop: the file whose existence means 'hands off'.

| Command | Description |
|---------|-------------|
| `status` | Is the brake on? |
| `engage` | Put the brake on. Stopping is always safe. |
| `release` | Take the brake off. That is the person's decision. |

### Session

What this harness did, and what can be taken back.

| Command | Description |
|---------|-------------|
| `show` | The session at a glance. |
| `history` | Everything the harness did, newest last. |
| `undo` | Take back the last action that can be taken back. |
| `redo` | Do again the last action that was taken back. |

### Preview

Publish a bundle of the assistant's real state.

| Command | Description |
|---------|-------------|
| `capture` | Publish a preview bundle of what the assistant really is. |
| `latest` | The most recent bundle. |
| `recipes` | What can be captured. |
| `status` | A cheap look: what was published, and when. |

### Flow

One complete pass through the assistant, in segments. Each segment proves one
thing the previous one cannot, and leaves evidence that can be checked without
trusting the report.

| Command | Description |
|---------|-------------|
| `list` | The segments the flow is made of. |
| `run` | Run the flow against the real assistant. |

```bash
cli-anything-j4rv15 --json flow run
cli-anything-j4rv15 --json flow run --segment freio --segment repl
cli-anything-j4rv15 flow list
```

The segments, in order:

| Segment | What it proves |
|---------|----------------|
| `estado` | the harness reaches the running assistant and its own state folder |
| `catalogo` | the catalogue is read from the assistant's own source, not from a copy |
| `chamada_guidata` | a tool runs through the assistant's own registry and answers in its own vocabulary — and the harness's own brakes hold: a dry run changes nothing, a guarded tool refuses without `--yes` |
| `freio` | the brake file appears, refuses a second action, and is taken off again |
| `repl` | the interactive session answers the same questions an agent would type |

The `freio` segment is the only one that writes anything: it puts the brake
on, proves that a second action is refused while it is there, and takes it off
again before it returns. If the brake was already on when the flow started,
the segment does not touch it and says so — that brake belongs to whoever put
it there.

## Examples

### Look before you act

```bash
cli-anything-j4rv15 status
cli-anything-j4rv15 --json tools list
cli-anything-j4rv15 --json tools show open_app
```

### Read the instructions before changing anything

```bash
cli-anything-j4rv15 --json instructions list
cli-anything-j4rv15 --json instructions show AGENTS.md
cli-anything-j4rv15 --json agents list
```

### The brake

```bash
cli-anything-j4rv15 freio status
cli-anything-j4rv15 freio engage --reason "someone is using the computer"
cli-anything-j4rv15 freio release --yes      # the person's decision, so it asks
```

### Run one tool, with the assistant's own rules

```bash
cli-anything-j4rv15 --json call quiz --dry-run          # says what would happen
cli-anything-j4rv15 --json call disk_map --set path=/tmp --yes
```

A guarded tool — one that reads someone's private data or acts on the
computer — refuses without `--yes`, and every tool refuses while the brake
is engaged.

### Publish what you saw

```bash
cli-anything-j4rv15 --json preview capture --recipe full
cli-anything-j4rv15 --json preview latest
```

The producer surface is this CLI: `cli-anything-j4rv15 preview ...` writes a
`preview-bundle/v1` bundle (manifest, summary, artifacts) under
`$XDG_STATE_HOME/j4rv15/harness/previews`. The consumer surface is
`cli-hub previews ...`, which only looks — it inspects, renders, watches and
opens bundles that already exist:

```bash
cli-hub previews inspect /path/to/bundle
cli-hub previews html /path/to/bundle -o page.html
cli-hub previews open /path/to/bundle
```

`preview status --json` is the cheap introspection call: it says how many
bundles exist and which was the last one, without reading the bundles.

## For AI Agents

When using this CLI programmatically:

1. **Always use `--json`** — every command accepts it, including the ones
   inside a group (`cli-anything-j4rv15 tools list --json`).
2. **Check return codes** — 0 for success, non-zero for errors.
3. **Parse stderr** for error messages on failure. The refusal messages say
   what to do next ("pass `--yes`", "the emergency stop is engaged").
4. **`--dry-run` first** — `call --dry-run` says what would happen and
   changes nothing.
5. **The brake is the wall** — while it is engaged, no tool runs.
6. **The session is the history** — `session history` says what this harness
   did; `session undo --yes` takes back the last reversible action (today:
   engaging the brake).
7. **`flow run` is the rehearsal** — one command that walks the whole path
   (state, catalogue, a real action, the brake, the REPL) and answers with the
   evidence of each segment. Use it to find out whether the assistant is whole
   before you act on it.

## Version

1.0.0

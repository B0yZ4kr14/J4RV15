# cli-anything-j4rv15

The J4RV15 assistant, from a terminal. This is a command-line interface **to**
the assistant, not a copy of it: every answer comes from the assistant's own
modules and files.

## What it talks to

| Question | Where the answer comes from |
|---|---|
| Is the assistant running? | `core/app_process.py` |
| Is the emergency brake on? | `core/guard.py` |
| What can it do? | the `TOOL` and `PLUGIN` dicts in `actions/` and `plugins/` |
| What instructions does it run on? | `AGENTS.md`, `core/prompt.txt`, `agents/*.md` |
| What did it do? | `~/.local/state/j4rv15/audit.jsonl` |

The assistant's tree is found in this order: `--app-root`, `J4RV15_APP_ROOT`,
the tree this harness lives in, then `~/.local/share/J4RV15/app` (the
installed copy). When none of them has a `core/paths.py`, the harness refuses
to start and says so — a harness that answered from an empty catalogue would
be worse than one that refuses.

## Install

The assistant itself is the dependency:

```bash
# the assistant, installed
j4rv15 --start          # writes ~/.local/share/J4RV15/app

# this CLI
pip install -e ~/Projects/J4RV15/agent-harness
```

Without installing it, it runs from the source tree:

```bash
cd ~/Projects/J4RV15/agent-harness
python -m cli_anything.j4rv15 --help
```

## Use

```bash
cli-anything-j4rv15                       # the REPL
cli-anything-j4rv15 status                # is it running, is the brake on?
cli-anything-j4rv15 --json tools list     # every action and plugin, as JSON
cli-anything-j4rv15 tools show open_app   # one tool in full
cli-anything-j4rv15 instructions list     # the guide, the prompt, the agents
cli-anything-j4rv15 freio status          # the emergency stop
cli-anything-j4rv15 call disk_map --dry-run
cli-anything-j4rv15 preview capture       # a bundle of the real state
cli-anything-j4rv15 --json flow run       # one complete pass, in segments
```

Every command takes `--json`, so an agent never has to read a table.

### The flow

`flow run` walks the whole path in one pass and answers with the evidence of
each segment: what the assistant is, what it offers, one real action run
through its own registry, the brake engaged and given back, and the same
ground through the interactive session.

The `freio` segment is the only one that writes anything — the brake's own
file — and it gives the brake back before it returns. If the brake was
already on when the flow started, the segment does not touch it.

### The brake is the wall

`freio engage` puts the assistant's hands off the desktop;
`freio release --yes` hands them back. The second one asks for `--yes`
because taking the brake off is the person's decision, not the model's.

`call` refuses to run while the brake is engaged, and refuses to run a
guarded tool without `--yes` — the same rule the app applies to a voice that
is not recognised for sure.

## Tests

```bash
cd ~/Projects/J4RV15/agent-harness
python -m pytest cli_anything/j4rv15/tests -v
```

`TEST.md` in that folder holds the plan and the results.

## Layout

```
cli_anything/j4rv15/
├── j4rv15_cli.py     the Click CLI and the REPL
├── core/
│   ├── catalog.py    the tools, read from the assistant's own declarations
│   ├── instructions.py  the guide, the prompt, the agents, the docs
│   ├── session.py    what was done, and what can be taken back
│   ├── preview.py    preview-bundle/v1 bundles of the real state
│   └── flow.py       one complete pass through the assistant, in segments
└── utils/
    ├── j4rv15_backend.py  the real assistant, loaded
    ├── app_runner.py      one action, in the assistant's own interpreter
    └── repl_skin.py       the shared REPL skin
```

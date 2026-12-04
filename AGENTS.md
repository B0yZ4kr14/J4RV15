# AGENTS.md

J4RV15 — a real-time voice assistant that hears, sees, speaks and controls the
computer (Gemini Live API, Qt 6 window). Cross-platform: Windows, macOS, Linux.
Python 3.11–3.13.

The built-in coding agent (`actions/dev_agent.py`) reads this file before every
change it makes to this project, and so should any other agent or contributor.
Each rule below exists because breaking it produced code that looked right,
passed a syntax check and did nothing when used.

## Setup commands

- Install deps: `python setup.py` — OS-aware installer; pip filters
  `requirements.txt` by `sys_platform`, then fetches the Playwright browsers.
  It also checks the Python version and `core/face_model.obj`.
  It needs an interpreter that HAS pip: on a PEP 668 system
  (`EXTERNALLY-MANAGED`) the system Python refuses `pip install`, so run it
  inside a virtualenv — `uv venv --python 3.13 .venv`, then
  `.venv/bin/python setup.py`. Python 3.13 is the version this is tested on;
  `core/code_checks.py:_project_python()` looks for `.venv` first.
- Start dev: `python main.py` — voice session plus window; paste the Gemini
  API key in the setup screen that appears.
- Tray launcher: `clap_launcher.pyw` — a double clap starts the assistant.
- Installed copy: `j4rv15 --start | --stop | --restart | --status` — the
  command the installer writes into `~/.local/bin`. See "Running and stopping
  the app" below.
- Release: `python tools/make_release.py` — a clean copy to publish, with no
  keys, memory or logs.
- Test: `python core/_mark60_tests.py` — see "Testing instructions".
- On Linux, the accessibility bridge (reading a window's controls by name)
  comes from the **system** python: `sudo apt install python3-gi
  gir1.2-atspi-2.0` or `sudo pacman -S python-gobject`. `setup.py` also
  tries to build it into this environment, and carries on when it cannot —
  see "Reading a window by name" below.
- Lint / typecheck: none configured. There is no `pyproject.toml`, no linter
  config and no CI workflow in this project.

## Project layout

- `main.py` — the voice session: asyncio loop on a background thread, tool
  registry, conversation loop
- `ui.py` — `JarvisUI`: the one `QApplication` owner and the thread-safe
  `player` API the tools call
- `VERSION` — the version the packages ship (1.5). One file, because the
  launcher's `--version`, the `PKGBUILD`'s `pkgver` and the Debian
  `changelog` all have to say the same thing;
  `packaging/_packaging_tests.py` checks that they do.
- `gui/` — the window, Qt main thread only: `window.py` (MainWindow — columns,
  drawers, content panel), `widgets.py`, `overlays.py`, `hud.py`, `reactor.py`,
  `providers_panel.py`, `theme.py`, `style.py`, `metrics.py`, `lock_screen.py`,
  `intro.py`, `look.py`, `nutrition_card.py`
- `core/` — engine internals: `gemini.py` (the model ladder), `code_checks.py`
  (smoke harness and project-guide reader), `voiceid.py`, `clap.py`,
  `reverse.py` (REA CLI + Ghidra), `language.py`, `persona.py`, `audio_devices.py`,
  `resample.py`, `screenact.py`, `screeninput.py`, `screenview.py`,
  `atspi.py` (the accessibility bridge) and `atspi_probe.py` (the reader that
  runs under the system python), `app_process.py` (which instances are
  running, and how to stop one), `appidentity.py` (what an application is
  called here, and what must never be closed), `guard.py` (the emergency stop,
  the desktop lease and the audit log), `stopfile.py` (the question the brake
  is: where the STOP file is, and whether it is there — nothing but the
  standard library, so the brake cannot be swallowed by a broken import),
  `user_dirs.py` (the user's own folders, as this system keeps them),
  `tasks/` (background task
  engine), `routines/`, `qt/` (the Qt binding layer)
- `actions/` — bundled tools that drive the computer; each self-describes with
  a `TOOL` dict
- `plugins/` — optional user skills; a `_`-prefixed file is a shared driver,
  not a skill
- `agents/` — background agent definitions, one Markdown file each
  (`general.md`, `researcher.md`)
- `providers/` — optional engines: OpenAI-compatible LLM, Whisper STT,
  Piper / ElevenLabs TTS
- `memory/` — conversations, long-term store, and the `config/api_keys.json`
  accessor
- `dashboard/` — phone control over HTTP(S), paired by QR code
- `models/` — voiceprint, face and hand models (`voice/`, `face/`, `hands/`)
- `locales/` — translations (`en.json`, `names/language_names.json`)
- `tools/` — release packaging, the installer and small utilities:
  `make_release.py`, `install_j4rv15.py`, `j4rv15.py` (the `j4rv15`
  command), `validate_wayland.py`, `validate_computer_use.py`,
  `validate_microphone.py`, `validate_audio_output.py`,
  `configure_assistant.py`, `install_plugins.py`, `analyze_plugins.py`,
  `install_harness_skill.py` (links the harness's skill into the agents),
  `extras_manifest.json`
- `agent-harness/` — the CLI-Anything harness for the assistant:
  `cli-anything-j4rv15`, its own package (`setup.py`), its own tests
  (`cli_anything/j4rv15/tests/`), its analysis (`J4RV15.md`), the flow that
  walks the whole app in segments (`core/flow.py`) and its own venv
- `skills/` — the skills for the agents; `cli-anything-j4rv15/SKILL.md` is
  the harness's
- `packaging/` — Linux packaging: `debian/` and `arch/` build files plus
  `common/` (systemd units, `.desktop` entries, icons, man page)
- `Plugins_Extras/` — extra plugins deliberately kept out of the auto-loaded
  folder
- `holo_desk/` — sound assets for the holographic desk plugin
- `reports/` — generated reports and images (git-ignored)
- `cloud_state/` — cloud sync state (git-ignored)
- `config/` — API keys and certificates (git-ignored)

## How the app runs

- `main.py` holds the voice session on an asyncio event loop in a background
  thread. The window — the `gui/` package, built by `ui.py` — lives on the
  **Qt main thread**.
- Tools — `actions/*.py` and `plugins/*.py` — run on **worker threads**, never
  on the Qt main thread.
- There is exactly **one** `QApplication`, created by `ui.py`.
- Long work the user asks for in the background — research, drafting — is the
  task engine's job (`core/tasks/`, agents in `agents/*.md`), not a plugin's.

## Where the files live (`core/paths.py`)

**ONE MODULE DECIDES, AND EVERYBODY ASKS IT.** The program runs in two shapes,
and the files are in two places:

| | source run / user-local install | system package (Debian, Arch) |
|---|---|---|
| code | the project folder | `/usr/lib/j4rv15` (read-only) |
| settings | `<code>/config/` | `$XDG_CONFIG_HOME/j4rv15/` |
| data | the project folder | `$XDG_DATA_HOME/j4rv15/` |
| state | the project folder | `$XDG_STATE_HOME/j4rv15/` |

`core/paths.py` is where that decision is made, and the names it exports
(`config_dir()`, `data_dir()`, `state_dir()`, `api_keys_file()`) are the
answer. The system package leaves a `.system-install` marker in the code
folder, and the marker is what moves the files.

**A SECOND DEFINITION OF THE SAME PATH IS ONE DEFINITION TOO MANY.** This was
measured, not assumed. Three modules read `config/api_keys.json`:

| reader | how it found the file | in a system install |
|---|---|---|
| `memory/config_manager.py` | `core.paths.api_keys_file()` | ✓ `~/.config/j4rv15/` |
| `core/gemini.py` | `hardcoded: <code>/config/` | ✗ **no key at all** |
| `main.py` | `hardcoded: <code>/config/` | ✗ **raised on every read** |

The two hardcoded ones were right for a source run and wrong for the package,
whose own migration (`core/paths.py:migrate_system_data()`) **moves** the
settings out of the code folder. The measured result in a system install: the
model ladder found no key and called providers with nothing while the app
looked configured; the Live session could not open at all; and the intent
gate — whose `except Exception` fails open — **never ran**, so every guarded
action went through unchecked.

Both now ask `core/paths.py`. The rule for new code: **never build a path to
the settings by hand.** `from core.paths import api_keys_file`. The same
applies to the brake (`core/stopfile.py` computes its own, because a brake
that moved with the installation would only brake one copy of the program).

`core/_remote_tests.py` measures this, in a subprocess, with the system
install pretended.

## Running and stopping the app

- The installed copy is driven by **one command**, `j4rv15`, written into
  `~/.local/bin` by the installer:
  `j4rv15 --start | --stop | --restart | --status`.
  It is a real program (`tools/j4rv15.py`), not a shell alias: an alias
  does not take arguments, and a shell function only exists in the shell that
  defined it. `~/.local/bin` has to be on the `PATH`; the installer says so
  when it is not.
- `core/app_process.py` is the **single source** for "which instances are
  running" and "how to stop one" (`running_instances()`, `alive()`, `stop()`,
  `stop_all()`). The installer, the command and the uninstaller all go through
  it. Do not read `/proc` for this in a second place: the JARVIS CyberBot runs
  on this machine too, and a `pgrep -f` that matches the wrong process tree
  stops the user's other assistant.
- `alive()` reads `/proc/<pid>/stat` and treats a **zombie** as dead.
  `os.kill(pid, 0)` says a zombie is alive — the process is gone, only the
  entry has not been collected yet — and a "still running" answer built on it
  turns a stopped app into one that never stops.
- **The stop is graceful, and the way to make it graceful is a flag and a
  timer.** `main.py:_install_stop_handlers()` only sets `_stop_requested`;
  a `QTimer` inside the Qt event loop calls `QApplication.quit()`.
  Calling `quit()` from inside the signal handler segfaults the process —
  measured: exit code 139 on every stop — because the handler runs on the
  thread that delivered the signal, not on the thread that owns the event
  loop.
- Every stop leaves a trace: `~/.local/state/j4rv15/shutdown.trace`
  (via `XDG_STATE_HOME`) and a line in `j4rv15.log`. That is where to look
  when the app "did not close".
- The launcher takes a `flock`, so two starts cannot race.
- **THE SYSTEM PACKAGE'S COMMAND IS A DIFFERENT CONTRACT, AND THAT IS
  DELIBERATE.** The command in `~/.local/bin` is the *controller* —
  `tools/j4rv15.py`, with `--start`, `--stop`, `--restart`, `--status` and
  `--freio` — because it acts on an install laid out as
  `<prefix>/app` + `<prefix>/venv`. The command the Debian and Arch
  packages install in `/usr/bin` is the *launcher*
  (`packaging/common/j4rv15-launcher`): it starts the app, and it answers
  `--version`, `--check` and `--help`. The man page
  (`packaging/common/j4rv15.1`) is the launcher's, and it lists exactly
  those three.

  **A MAN PAGE IS A PROMISE, AND THE LAUNCHER HAS TO KEEP IT.** Measured
  2026-12-04, the first time the package was installed: the launcher
  passed **every** argument to `main.py`, which takes none. So `j4rv15
  --check` started the whole assistant instead of reporting anything —
  and the man page described a command that did not exist. The options
  are handled in the launcher, before anything else, so they never reach
  the application; `packaging/_packaging_tests.py` reads the options out
  of the man page and checks that the launcher has each one.

## Threading: the rule that breaks most generated code

Code in `actions/` and `plugins/` must **never create or touch a Qt widget**.
That means no `QApplication`, `QWidget`, `QMainWindow`, `QDialog`, `QThread` or
anything else from `PyQt6.QtWidgets` or `PyQt6.QtGui`. Creating a widget from a
worker thread prints `QObject::setParent: Cannot set parent, new parent is in a
different thread` and nothing appears on screen.

To show something, call the **thread-safe methods on `player`** (the `JarvisUI`
object passed to every tool). They hand the work to the Qt thread for you.
The list below is the one plugins usually need:

| Need | Call |
|---|---|
| A line in the activity log | `player.write_log("text")` |
| Text in the panel under the head | `player.show_content(title, text)` |
| A quiz the user answers on screen | `player.show_quiz(topic, questions, grade=None)` |
| A structured review | `player.show_review(title, summary, findings)` |
| Play a video in the HUD | `player.show_video(path_or_url, title)` |

The methods live in `ui.py` (`JarvisUI`), and the built-in agent reads them
from there. Nothing appends to this file — keep the table above current by hand.

`show_quiz` takes `questions` as a list of dicts:
`{"question": str, "options": [str, ...] (empty list for a typed answer),
"answer": str, "note": str (shown after answering, optional)}`.
`grade(question, given) -> True | False | None` is optional; `None` means
"let the assistant judge this answer". The user answers at their own pace and
the result comes back to the conversation by itself — `run()` returns at once.

Do **not** start a separate GUI program (`subprocess` running a Qt script)
to work around this rule. It hides every error from the user, and the app
already has a screen for it.

## The Qt binding (`core/qt/`)

`core/qt/` is the one place that knows which Qt binding is running. Import
through it — `from core.qt.QtWidgets import QApplication`,
`from core.qt.QtCore import QTimer` — and the same code runs on either
binding.

**THE APP RUNS ON PyQt6, AND THIS SECTION ONCE SAID OTHERWISE.** The two
distribution packages install it (`python3-pyqt6`, `python-pyqt6`), the
loader prefers it (`core/qt`: PyQt6 first, because `ui.py` and `gui/` import
it directly), and every install on this machine reports `binding = PyQt6`.
The old text here said *"The packaged build uses PySide6"*, citing two real
reasons — Nuitka warns that Qt threading is unsupported with its PyQt6
plugin, and this app fires Qt signals from worker threads everywhere; and
PySide6 is LGPL, which a closed binary may ship. Both reasons are about a
**closed binary built with Nuitka**, which this project does not ship: what
it ships is a folder of Python modules, a `.deb` and an Arch package.

The PySide6 case is still real and `core/qt` still accepts it: an install
that has it and not PyQt6 keeps working, `QT_API=pyside6` forces it, and the
loader aliases `PyQt6` onto it so a plugin written for the older binding
does not load a second copy of Qt. What was false is the claim about the
packages.

Two Qt copies in one process crash on the first widget they share, so while
PySide6 is the binding the loader aliases `PyQt6` onto it, including
`pyqtSignal` / `pyqtSlot` / `pyqtProperty` and `PyQt6.sip`. Older plugins
still write `from PyQt6.QtCore import ...` and keep working — but **new code
should import from `core.qt.*`**, and `core.qt.isdeleted()` /
`core.qt.image_buffer()` exist because the two bindings disagree on those
two calls.

## Plugins

A plugin is one file `plugins/<name>.py` (no leading underscore) with:

- `PLUGIN = {"name": ..., "description": ..., "parameters": {"type": "OBJECT", ...}}`
  — add `"guarded": True` when the plugin reads someone's private data or acts
  on the computer (messages, files, accounts): a voice that is not recognised
  for sure then has to be confirmed on screen first (`core/voiceid.py`).
- `def run(parameters: dict, player=None, session_memory=None) -> str`

`run()` must:

- return a **short string** — the assistant turns it into speech;
- **never raise** — catch errors and return a sentence saying what went wrong;
- return **within a few seconds** — put slow work on a `threading.Thread`
  and show its result through `player` when it is done;
- treat `player` as possibly `None` (tests and the phone dashboard).

Helper modules may live beside it with a leading underscore
(`plugins/_helper.py`); the loader skips those. See `plugins/_template.py`.

A new plugin is **enabled automatically** the moment its file exists — nothing
needs to be registered or switched on. Never edit `config/api_keys.json` to
"enable" one; that file holds the user's API keys and settings.

**A CORRECTION BELONGS IN THE ORIGIN, NOT ONLY IN `plugins/`.**
`tools/install_plugins.py` copies from `Plugins_Extras/` — including the
`.py` files inside the `*.zip` archives — and then adds the `guarded` flag.
So a fix made only in `plugins/` is deleted by the next installation. This
was measured, not assumed: six installed plugins had been corrected after
the install (`calorie_counter`, `chat_takeover`, `excel_writer` and
`spaced_repetition` now ask the model through `core.gemini`, `gods_eye`
writes its reports under the XDG data directory, and `whatsapp_guard` was
rewritten), while their copies in `Plugins_Extras/` were still the old ones.
The origins were brought back in line, and the installer is idempotent
again. The manifest (`tools/extras_manifest.json`) decides which files are
guarded, which are skipped and which version wins; the installer does
exactly what that record says.

**THE SMOKE HARNESS IS NOT A SANDBOX — RUN IT IN ONE.** `core/_smoke_harness.py`
loads every plugin the way the app loads it and calls `run()` on a worker
thread with the Qt event loop running, which is the only arrangement in which
a plugin that builds a widget off the Qt thread shows its fault. But it
executes the plugins for real: the `maps` plugin once opened a Chromium on
Google Maps during a verification run, and the camera plugins open the
camera. On a live desktop, run it inside a bubblewrap with no network, no
`XDG_RUNTIME_DIR` (no compositor), no `/dev/video*` (no camera) and a
private `HOME` — the plugins then report what is missing, which is the
truthful answer, and the desktop is untouched. The measured result of that
run: 40 plugins, 0 errors, 0 Qt warnings, and none of them returning `None`.

## The actions (`actions/`)

An action is one file in `actions/` with a `TOOL` dict: `name`,
`description`, `parameters`, `handler`. The loader picks them up by the
folder — a new file is a new tool, with nothing to register.

**A TOOL DESCRIPTION THAT NAMES ANOTHER TOOL MUST POINT AT A TOOL THAT
EXISTS.** Measured 2026-12-04: the description of `computer_settings` ended
with *"Volume, mute, brightness and dark mode can be reversed with the
`undo` tool"* — and there was no `undo` tool. The model was pointed at
nothing, and the readme promised a section's worth of behaviour that could
not happen. `actions/undo.py` exists now; `actions/_undo_tests.py` checks
that the tool a description names is in the registry.

**AN ACTION THAT CHANGES SOMETHING OWES THE USER A WAY BACK.**
`core/undo.py` is the stack: the action captures the "before" state and
pushes a closure that puts it back. `push_undo()` is the whole contract
from the action's side, and it is what the `undo` tool pops. An action
that moves a file, writes one or changes a setting and does not push one
is an action the user cannot take back — and the readme promises that
every such action can be.

## Asking a model for something

Always go through `core.gemini` — it has deadlines, a fallback ladder and the
user's chosen provider:

```python
from core import gemini
text = gemini.text(prompt, tier=gemini.FAST)       # short answers
data = gemini.as_json(prompt, tier=gemini.SMART)    # structured, may return None
```

Every call can fail or return `None`. Code must handle that — for example with
a small built-in fallback — instead of crashing.

### THE SECOND PROVIDER, AND WHAT IT IS FOR

**THE VOICE STAYS ON GEMINI. THE WORK BESIDE THE VOICE DOES NOT HAVE TO.**

The app makes two kinds of request. The **conversation** — speaking, listening,
the turn — goes through the Live session (`main.py`), and it is not touched by
anything below. The **side calls** — reading a document, working out what is
on screen, writing code, parsing a page, the background agents — go through
`core.gemini`, and those are the ones that spend the Gemini **text** quota,
which is a different pool from the conversation's and the first one to empty on
the free tier.

The project already had the slots for this, and they are the ones to use:

| Slot | Setting | What fills it |
|---|---|---|
| background requests | `providers.sidecar` | the service asked for one-shot calls |
| ...and whether it goes first | `providers.sidecar_first` | **on** = the side-car is tried **before** Gemini |
| writing code | `providers.coding` | the service `actions/dev_agent.py` writes with |

`sidecar_first` is the switch that decides "without delay": the side-car rung
is put **in front of** the Gemini rungs (`core/gemini.py:_provider_first()`),
so the side call is answered by the other provider and the Gemini text quota
is only spent when that one is down. The **task engine** honours the same
switch (`core/tasks/brain.py:152`) — a background agent that goes to Gemini
while a plugin does not would spend the quota the setting was chosen to save.

**ONE SERVICE CARRIES ONE MODEL, SO THE TWO SLOTS NEED TWO ENTRIES.**
`providers/llm_openai.py` gives each service its own address, model and key.
A gateway that routes by alias needs one entry per model, which is why the
catalogue has **OmniRoute** (`auto/best-chat`) and **OmniRoute (code)**
(`auto/best-coding`) side by side: one entry would force one of the two slots
to be wrong.

**A PROVIDER RUNG CARRIES ITS OWN DEADLINE.** `core/gemini.py`:
`PROVIDER_TIMEOUT_MS` (45 s), and the tier's ten seconds is not used for a
provider. Measured on the OmniRoute gateway: **0.7 – 1.8 s** warm, **23 s**
on the first call after it was idle (the router resolving an alias to a model
it then has to wake up). With the tier's deadline the first answer was cut
off and the request came back with nothing — a request made to **save** a
token that spent one instead. A rung that is slower than the others may not
also be the one that gives up first.

**WHAT DOES NOT MOVE: PICTURES.** `core/gemini.py` drops the provider rungs
when the request *is* a picture (`vision=True`), and that is still right:
measured, the models behind the gateway did not answer an image — one timed
out and `auto/best-vision` returned **503**. The screen-reading path spends
Gemini tokens, and that is said out loud rather than papered over.

**THE CREDENTIALS COME IN THROUGH THE WRITER.** `save_providers(creds=…,
sidecar=…, sidecar_first=…, coding=…)` — one write, one file. Never write
`config/api_keys.json` to set a provider up, and never build the path to it:
`core/paths.py` decides where it lives (see above), and
`memory/config_manager.py` is the only writer.

## Which language to answer in

`core/language.py` holds **the ladder** — the order in which the language is
decided, in one list, in one place:

| # | Rung | Where it comes from |
|---|---|---|
| 1 | what the user asked for right now | a direct request in this turn |
| 2 | the **Speaking language** setting | `speaking_language` in the config |
| 3 | what memory remembers them by | the language of their most recent message, or the `identity/language` memory |
| 4 | the interface's language | `ui_language` |

Rung 2 beats rung 3 because a choice the user made and can see beats a guess
the app made about them; rung 3 beats rung 4 because how somebody speaks is
more about them than how their menus are written.

**RUNG 4 HAS A WRITER NOW.** `ui_language` was read by `core/i18n.py` and by
nothing else — there was no `save_ui_language()`, so the last rung of the
ladder was decided by a value nobody could change. It is written by
`memory/config_manager.py:save_ui_language()` and chosen in the settings
panel. **The menus are still in English**: `ui_language` is the language the
assistant's own sentences fall back to and the one the plugins answer in, and
a plugin's own catalogue (`locales/<tag>.json`) is what a language needs to
have sentences of its own.

The rule in `core/prompt.txt` is a `{language_rule}` placeholder, and the
rendered text states the order **in full**, in both shapes:

- **Nothing chosen** (`speaking_language` unset, the default) — the reply
  follows the user's most recent message, and nothing else decides it.
- **A language chosen** (`speaking_language: "pt-BR"`) — that choice decides,
  and a message in another language is still answered in the chosen one.

`core/persona.py` says the persona's wishes never override `[LANGUAGE]`, so a
wish about language cannot fight the setting either.

**Every layer asks this same ladder** — `core/language.py:decided()` is the one
implementation, and these are its callers:

| What | Calls |
|---|---|
| the rule the model reads | `core/language.py:language_rule()` → `main._language_rule()` → `{language_rule}` in `core/prompt.txt` |
| the plugins that name a language in their own prompt | `core/language.py:current()` and `reply_language()` |
| the opening briefing | `core/briefing.py:language()` and `main.py` (`_send_startup_briefing`) |
| the news alerts | `main.py` (`_routine_news_watch`) |
| the **voice** that reads the answer aloud | `core/language.py:voice_language()` → `providers/engine_pipeline.py` |
| the **opening line** the assistant greets with | `core/language.py:greeting_line()` → `main.py:_greeting_line()` |

**THE OPENING LINE WAS THE ONE LAYER THAT NEVER ASKED.** The clap launcher's
welcome line has a default, and the default is an English sentence this
project made up — *"Welcome home, sir."* It is spoken **word for word** (the
model is told to say exactly that and nothing else), and the briefing then
continues *"in the same language as that line"*, so the time check after it is
English too.

Measured on 2026-12-04, with Brazilian Portuguese chosen and the whole
conversation in Portuguese, **every** start of the assistant began:

```
"Welcome home, sir."
"It is 10:53, sir, and I am fetching the news, after noting our fragmented chatter yesterday."
```

Two English sentences, before the news switched to Portuguese. The rule now:
**a line the user wrote is always spoken, word for word** (their words, their
language); **the default is spoken only when English is what the assistant
speaks**; otherwise the greeting is the model's own, in the language the
ladder decides — and the briefing already asks for it.

**Rung 3 needs `py3langid`.** The language of a *typed* message is told by
`py3langid` (`core/language.py:written()`), and `plausible()` asks whether
the words could be in the language being considered. Both are ordinary
dependencies now. The identifier is a 75 MB model and takes half a second to
load, so `core/language.py:warm()` loads it before the first conversation
rather than in the middle of a turn.

> **A second definition of the same name replaces the first, silently.**
> `core/language.py` once had two functions called `warm()`: one loaded the
> identifier, the other built the list of language names. The second one won,
> and the identifier was never loaded at startup — every typed message paid
> for the model. The first is now `_warm_identifier()`. When a module grows a
> function, check that the name is not already taken.

**Changing the language from a request.** "Fala inglês a partir de agora" is
caught twice, because the two halves fail differently:

- `actions/set_language.py` — the tool the model calls. The rule in
  `core/prompt.txt` tells it to call it in the same turn; the result says what
  to do from that answer on, because the instruction the conversation runs on
  is only rebuilt with the next conversation.
- `core/language.py:switch_request()` — the user's own words, read by a
  pattern, so a request is caught even when the model forgets the tool (the
  persona wishes needed the same safety net: `core/persona.py:catch_missed`).
  `main.py:_language_switch()` writes the setting and carries the change into
  the turn.

A language named alone is not a request: "translate this to English" and "how
do I say download in English?" are answered, not obeyed. The pattern wants
the NAME of a language **and** a word that says the change is permanent.

The choice is made in `config/api_keys.json` through
`memory/config_manager.py:save_speaking_language()`, never by writing the file
by hand.

## The character's wishes (`core/persona.py`)

The persona is a short list of wishes, each one an ASPECT and a HOW. The HOW
is a sentence, and often a sentence **with a list in it**, because that is
where the exceptions live:

    "... o vocabulário do Brasil: 'celular' (não 'telemóvel') ... — mas os
     termos técnicos continuam em inglês: Download, setup, browser, login,
     password, link, file, streaming, deploy, bug, script, build, server,
     screenshot, plugin, prompt, token; não os traduza, diga-os em inglês
     dentro da frase em português"

**A LIMIT THAT CUTS TEXT CUTS AT A WORD BOUNDARY, AND SAYS SO.**
`MAX_HOW` was 240 characters and `_clean()` cut with `[:limit]` — in the
middle of a word, silently. Measured on the live persona (2026-12-03): the
configurator's own default vocabulary instruction is 470 characters, so the
configurator truncated its own text and lost exactly the part that named the
terms. What was left read "... mas os termos técnicos conti", which reads
like a rule and says nothing at all.

The rule that gets eaten is the one at the end, and the end is where the
exceptions are. So now:

- one wish may be `MAX_HOW` (900) characters — a sentence with a list in it
  fits;
- the whole block may be `MAX_TOTAL` (4000) characters, because the block
  goes into the instruction, which is rebuilt on every conversation;
- a wish that does not fit is cut at a **word boundary** (`_fit()`), and the
  cut is **reported** — in the log, and to the user through the persona tool
  (`cut_notice()` → the `cut` fact of the outcome);
- a persona that no longer fits the total is **refused**, not trimmed: a wish
  quietly shortened is a wish the user believes is whole;
- what is stored is what is read back. `_valid()` does **not** shorten the HOW
  on load — a cut is made once, where the wish comes in, and it was reported
  there.

The same rule applies everywhere else the project cuts text the user wrote:
cut at a word boundary, and say that you did. `memory/conversations.py` and
`core/tasks/` already mark their cuts; the persona was the one that did not.

## Reading a binary (`core/reverse.py`)

- The REA CLI and Ghidra are **external tools**, not Python packages. `core/reverse.py`
  finds them on this machine — REA's Ghidra provider refuses a Ghidra older than
  12.2 and a JDK older than 25, and it does not say where it looked — then passes
  `GHIDRA_INSTALL_DIR` and `JAVA_HOME` to every REA call. Do not assume the
  shell that started the app has them.
- **The target is never executed.** REA and Ghidra read the bytes; running the
  analysed program is a separate, explicit decision. Ghidra's database is
  temporary and the original file is never written to.
- Every function there returns a dict with `ok` and `error` and **never raises**:
  a missing tool, a timeout and a REA failure all come back as `ok=False`.
- REA's command names change between versions (`analyze-native-target` does
  not exist in 7.x — it is `analyze` now). Check `rea --help` before assuming a
  command exists; a wrong name returns an error envelope, not a crash.
- Analysis takes minutes on a large binary, so `actions/reverse_engineering.py`
  runs it on a background thread and answers with one short sentence. Keep it
  that way: the conversation must not wait for Ghidra.

## Changing the window (`gui/`)

- The window is the `gui/` package: `window.py` (MainWindow — columns, drawers,
  content panel), `widgets.py`, `overlays.py`, `providers_panel.py`, `hud.py`.
  `ui.py` keeps only `JarvisUI` and re-exports every older name.
- Widgets are created and changed only on the Qt thread.
- To let other threads trigger a change: add a `pyqtSignal` to `MainWindow` in
  `gui/window.py`, connect it to a slot in its `__init__`, and add a thin public
  method on `JarvisUI` in `ui.py` that only emits the signal. `show_content` /
  `_content_sig` / `_show_content` is the pattern to copy.
- Colours come from the `C` palette in `gui/theme.py`; stylesheets use only its
  hex values, so the live re-theme can repaint them. Fonts come from
  `gui/style.py` — `hud_font(size)`, `px_font(px)` — never a
  hard-coded family.

## The settings, and who may write them (`memory/config_manager.py`)

- **ONE WRITER.** `config/api_keys.json` is written by
  `memory/config_manager.py` and by nothing else — never by a plugin, never
  by a module with the path built by hand, never by writing the file.
- **THE EXTENSION SURFACE ASKS; IT NEVER BUILDS.** An action or a plugin
  reads the settings through `memory/config_manager.py` — `get_gemini_key()`,
  `get_setting(key, default)`, `load_api_keys()`, `get_plugin_setting(ns,
  key)` — and it never writes the path `config/api_keys.json` itself. It used
  to: **seventeen modules** built `"<the code's folder> / config /
  api_keys.json"` themselves, and one of them (`actions/screen_processor.py`)
  was also a second **writer** of the file, with `write_text` and no lock.
  Measured in a subprocess with the system install pretended: the readers
  answered `KeyError: 'gemini_api_key'` — a file that exists, with nothing in
  it — because in a system package the settings live in
  `$XDG_CONFIG_HOME/j4rv15` and the code folder belongs to root.
  `core/_settings_tests.py` is the rule made executable: the literal may
  appear in a comment or a docstring, never in code, in `actions/`, in
  `plugins/`, in `gui/` **and in the origin they are installed from**
  (`Plugins_Extras/`) — a fix made only in `plugins/` is deleted by the next
  install. (`gui/` joined the rule when the window was caught joining
  `CONFIG_DIR / "api_keys.json"` by hand to read the camera index.)
- **THE RESOLVER IS TWO MODULES, NOT ONE.** `core/paths.py` decides **where**
  the files live (`api_keys_file()`, `data_dir()`, `config_dir()`,
  `state_dir()`); `memory/config_manager.py` is the only one that reads and
  writes **what is in them**. A third definition is one definition too many:
  the first version of this rule had three, and the audit measured the cost.
  A plugin that needs the data folder asks `core.paths.data_dir()` — the
  pattern `plugins/planet_watch.py` already used.
- **A SETTING NOBODY CAN WRITE IS NOT A SETTING.** `barge_in.mode` was in
  the readme — "auto", "on", "off" — and `main.py:_barge_allowed()` read
  it, and **there was no way to write it**: `save_barge_in()` existed and
  nothing called it, and no screen offered the choice. So the value was
  always "auto", and the two modes the readme promised could not happen. A
  setting needs three things: a writer, something that calls it (a screen
  or a tool), and a reader that honours it. One of the three is not a
  setting — it is a line in a readme.
- **TEN SETTINGS WERE READ AND NEVER WRITTEN. THEY HAVE A PANEL NOW.**
  `ui_scale`, `thinking_enabled`, `turn_tuning`, `proactive_audio`,
  `media_resolution`, `tasks_max_parallel`, `video_where`,
  `operator_contact`, `dashboard_https` and `ui_language` were read by the
  code and could not be written by anything: five of them had a writer
  nobody called, the other five had no writer at all. They are in one panel
  now — `gui/overlays.py:SettingsOverlay`, opened from
  **⚙ → 🎛 ASSISTANT SETTINGS** — and the panel does **not** write the file:
  it hands its values to the window, which asks `memory/config_manager.py`
  to write them (`MainWindow._apply_settings`). **A PANEL MUST NEVER BECOME
  A SECOND WRITER.** The five readers ask the manager for their setting too
  (`get_tasks_max_parallel()`, `get_video_where()`,
  `get_operator_contact()`, `get_dashboard_https()`, `get_ui_language()`),
  and `core/_settings_screen_tests.py` proves that none of them opens the
  settings file itself.
- **A SETTING THE SESSION WAS BUILT WITH NEEDS THE SESSION REBUILT.**
  `media_resolution`, `proactive_audio`, `thinking_enabled` and
  `turn_tuning` are baked into the Live connection, so a change to them
  counts only after a reconnect (`ui.on_settings_changed` →
  `main.py:_on_settings_changed()` → `request_reconnect(keep_context=True)`,
  because nothing about the voice or the device changed). Two settings
  cannot count at all — Qt takes the interface's scale at start-up, and the
  dashboard's certificate is made when the dashboard starts — and the panel
  says so instead of looking as if it had.
- **AN INSIDE-THE-CODE INSTRUCTION THAT SAYS "EDIT THE FILE BY HAND" IS THE
  WORST PLACE FOR IT.** Three of them existed: the comment above the
  thinking switch in `main.py`, the docstring of `get_turn_tuning()`, and the
  dashboard's own message on the screen at start-up. All three now point at
  the writer, and `core/_settings_screen_tests.py` keeps them gone.
- **AN UNKNOWN VALUE COLLAPSES TO THE DEFAULT; IT IS NEVER STORED.**
  `save_voice()`, `save_media_resolution()`, `save_hud_style()` and
  `save_barge_in_mode()` all do this: a value the reader does not know is a
  setting that silently became the default. The same goes for the settings
  the panel owns: `save_video_where()` collapses a place nobody knows to
  "display", and `save_tasks_max_parallel()` brings a number outside 1..4
  back inside it.
- **A CHOICE MADE ON SCREEN COUNTS AT ONCE.** `main.py` caches the barge-in
  mode for five seconds, so the file is not opened on every block of audio —
  and so a change the user has just made would wait for the cache to
  expire. The screen tells the session
  (`ui.on_barge_in_mode` → `main.py:_on_barge_in_mode()`) and the new mode
  goes into the cache straight away. The same holds for `barge_in.record`:
  the buffer of microphone is made when the session starts, so the screen
  tells the session (`ui.on_barge_in_record` →
  `main.py:_on_barge_in_record()`) and the buffer follows at once.
- **THE RECORDING WENT NEXT TO THE CODE, WHERE A SYSTEM PACKAGE CANNOT
  WRITE.** `barge_in.record` saves the room to `logs/aec/`, and the path was
  built by hand from `main.py`'s own folder. In a source run that is right;
  in a system package the code is `/usr/lib/j4rv15` and belongs to root, so
  the write failed with a permission error and the setting was a lie exactly
  where it mattered. Measured in a subprocess with the system install
  pretended: the recording went to `<code>/logs/aec` instead of the state
  folder. The path now comes from `core/paths.py:state_dir()` — a log goes
  to the state folder — and `core/_barge_tests.py` keeps it there.
- **A VOICE COMMAND HAS TWO HALVES, LIKE THE LANGUAGE.** The barge-in mode
  can be changed by saying it: *"don't interrupt me"*, *"always interrupt
  me"*, *"let it decide"*. Two halves, on purpose, and both are needed:
  `actions/set_barge_in.py` is the tool the model calls, and
  `core/bargein.py:switch_request()` reads the words directly, so it still
  happens when the model forgets the tool — the same safety net the language
  has (`core/language.py:switch_request()`). The direct reader runs in
  `main.py:_barge_in_switch()` on the **typed** path and on the **voice**
  path (in the microphone buffer, without cutting the answer off).
  **A QUESTION IS NOT A REQUEST**: *"could you not interrupt me?"* is
  answered, not obeyed, and the tell is the auxiliary in front (*could you*,
  *can you*), not the punctuation. `core/bargein.py` compares words without
  accents and without case, because the recogniser's spelling is not the
  user's. The modes come from `memory/config_manager.py` — one definition,
  imported, not a second list.

## Driving the computer (`core/screenact.py`, `core/screeninput.py`)

- On a **Wayland** session the computer is driven by the compositor's own
  tools — `grim` for pictures, `hyprctl` for windows and the pointer,
  `wtype` for typing, `ydotool` for the button — and never by `pyautogui`
  or `mss`, which speak X11 only. On a Wayland session they open the X
  display (and print `Xlib: extension "MIT-SCREEN-SAVER" missing` on every
  question) and **move nothing**: XWayland injects input into X clients, and
  the windows on a Wayland desktop are not X clients.
- So: type and click through `core/screenact.py` (`press`, `type_text`,
  `click`) or through `core/screeninput.py` (the same calls with the shape
  the plugins were written against). Capture through
  `core/screenview.capture()`, which picks `grim` on Wayland and `mss`
  on X11 by itself.
- **A PICTURE THAT GOES TO A MODEL IS MASKED; THE ONE THE USER ASKS FOR IS
  NOT.** The assistant's window shows the goal, the plan and a running log of
  what it believes it did. A model asked *"was this done"* that can read the
  assistant claiming it was is being asked a leading question — the answer is
  already written on the screen, in the assistant's own words.
  `core/screenview.masked_capture()` paints those windows over; the raw
  `capture()` stays raw, because "take a screenshot" is a request for what is
  on the screen and hiding a corner of it would be a lie. The three paths
  that send a picture to a model use the masked one:
  `actions/computer_control.py:_screen_png()`,
  `actions/screen_processor.py:_capture_screen()` and
  `plugins/build_guide.py:_grab_screen()` (with its origin in
  `Plugins_Extras/`).

  **THE MASK WAS NEVER PAINTED, AND ON WAYLAND THE WINDOW WAS NOT EVEN
  FOUND.** `own_window_rects()` and `own_visible_regions()` have been in
  `core/screenview.py` since the first commit, and nothing called them: the
  docstrings described a behaviour that did not exist. Worse, they went
  through Xlib, and on a Wayland session the assistant's window is a
  **native** Wayland one — not an X client, not in the X server's list.
  Measured 2026-12-04 on this desktop with the assistant running:
  `own_window_rects()` returned `[]` for a window that was plainly on the
  screen. The Wayland path asks the compositor instead
  (`core/wayland.py:windows()`) and recognises the window by the process
  that owns it, or by the assistant's own name.

  **WHAT IS IN FRONT, ON WAYLAND, IS AN APPROXIMATION — AND IT SAYS SO.**
  Wayland does not answer *"what is under this point"*: `hyprctl clients`
  lists the clients in **creation** order, not stacking order (measured: the
  window that had the focus was the *last* in the list). So the compositor's
  one true statement is used — the window that has the focus is the one in
  front: if the assistant's window is the focused one it is visible
  everywhere, and otherwise it is visible only where the focused window does
  not reach. The approximation errs towards **painting**, because leaving
  the assistant's own log readable is the one failure this exists to
  prevent. `core/_mask_tests.py` holds the properties.

  **THE WORKSPACE ON THE SCREEN IS THE ONE OF THE WINDOW'S OWN OUTPUT.**
  `hyprctl activeworkspace` answers for the **focused** output only, and each
  output has its own active workspace. Measured 2026-12-04 on this desktop:
  the eDP-1 showed workspace 1 — where the assistant's window was — while the
  focused HDMI-A-1 showed workspace 15. A single global answer therefore
  filtered the window out, and `own_window_rects()` returned `[]` **again**,
  with the Wayland branch already in place. The rule is per output now
  (`core/wayland.py:active_workspaces()`): a window is on the screen when it
  is on **its own** output's active workspace. Measured after the fix, on the
  running assistant: `own_window_rects()` → `[(11, 27, 1258, 682)]`, and the
  picture of the eDP-1 came back with 1 939 140 of 2 073 600 pixels painted —
  the other output, where the window is not, with **0** painted.

- **A picture is of ONE output; the mouse is driven in the whole desktop's
  space.** On a second monitor that output does not start at (0, 0) — on this
  desktop it starts at x=1280 — so a picture coordinate used as a click
  coordinate without the origin lands on the *first* monitor, 1280 pixels to
  the left of the thing that was found. `core/screenview.picture_point()` is
  the one conversion: picture pixels → logical units + the output's corner.
  The OCR path and the vision path (`actions/computer_control.py:_screen_find`)
  both go through it.
- **On Wayland, raising a window is the compositor's job, not xdotool's.**
  `core/appidentity.focus()` used `xdotool` and `wmctrl` for Linux, and both
  are X11 tools: on a Wayland session they search the XWayland server, which
  knows nothing about a native Wayland window, so they answered "no such
  window" for a window that was plainly on the screen. The consequence was
  "open X" for something already running reporting *no window could be
  raised*, and the assistant launching a **second copy** of it. The Wayland
  path is `appidentity._wayland_focus()`: find the window in
  `core/wayland.py`'s list (by pid, or by class when the window belongs to a
  child process) and ask the compositor. Accepted is not done — the window has
  to be the one in front afterwards.
- **An application the assistant OPENED is not the assistant.**
  `actions/open_app.py` notes the process it started
  (`appidentity.remember_opened()`), and the guard that ends processes asks
  that note before it refuses. Without the note, "open the editor" and then
  "close the editor" answered *"that process belongs to the assistant, so
  nothing was closed"* — because the application was a child of the
  assistant. The note has to be made on **every** launch path (the plain
  binary, the terminal, macOS, Windows), not only on some of them.
- **"I TYPED IT" IS THE KEYBOARD'S WORD, NOT THE FIELD'S.**
  `core/screenact.py:type_text()` reads the field back afterwards
  (`field_text()` → `text_landed()`) and says whether the text arrived.
  Measured harm of not doing that: in a beta log the agent typed into a
  search box, the text never arrived, and it went on as if it had. The
  reading was written, the comparison was written, and neither was ever
  called.
  Two limits, both on purpose: a field that **hides** what is typed in it
  (a password) is NOT read back — reading it would put the password in the
  user's clipboard — so the answer there is "could not check"; and on
  **Wayland** the read-back cannot work at all (the copy goes through X11),
  so it says so rather than reporting a failure that did not happen.
- **THERE IS ONE WAY TO TYPE TEXT, AND IT IS `core/screenact.py:type_text`.**
  `actions/computer_settings.py` had a second one, which put the text on the
  clipboard and pressed Ctrl+V. A Ctrl+V sent from an X11 program does not
  reach a native Wayland window, so on a Wayland session that action typed
  **nothing** and reported that it had. It now delegates.

## The brakes around the hands (`core/guard.py`)

Three brakes sit between the assistant and the user's desktop. They live in
one module because they are used together, at every action that changes
something.

- **The emergency stop** — a file whose existence means "hands off":
  `~/.local/state/j4rv15/STOP`. While it exists, no pointer moves, no key is
  pressed, no control is activated and no window is closed; the assistant may
  still LOOK and still talk, because "what can you see?" is often the answer
  to "why did it stop?". It is asked in `core/screenact.py:available()`,
  which every action already calls before it touches anything — one place,
  so the brake cannot be missing from one action and present in the next.
  **The file is the brake, not the tool.** `actions/emergency_stop.py` is
  the way to reach it in words; `touch ~/.local/state/j4rv15/STOP` — what a
  hotkey would do — is the way to reach it without the assistant's help.
  The folder is computed in `core/guard.py` and **not** through
  `core/paths.py`: `paths.state_dir()` follows the program's own layout
  (the source tree for a source run), and a brake that moved with the
  installation would only brake one copy of the program.
- **The desktop lease** — `flock` on `$XDG_RUNTIME_DIR/j4rv15/desktop.lock`,
  held for the length of one action. Two agents driving the same keyboard
  make every statement about the state of the screen meaningless, so the
  second one waits (5 s) and then says why it did nothing. It is a courtesy
  between agents, not a wall: the emergency stop is the wall. `flock()`
  belongs to the open file description, so a nested action in the same
  process is counted rather than locked — a lease that deadlocks the
  assistant is worse than no lease.
- **The audit log** — `~/.local/state/j4rv15/audit.jsonl`, one JSON object
  per line, for every action that changed something. It records the SHAPE
  of an action (tool, action, target, how it ended) and never its content:
  the text that was typed is the user's business, and its LENGTH is enough
  to answer "did it type anything?". Secrets are taken out on the way in
  (`guard.redact`), and the order of the rules matters — the bearer rule
  goes first, or "Authorization: Bearer <token>" keeps the token.

`actions/emergency_stop.py` is the tool: `stop` puts the brake on at once
(stopping is always safe), `resume` asks on the screen before taking it off
(a model that could lift the brake by itself would lift it in exactly the
conversation where lifting it is wrong), and `status` says where things
stand. A test that acts on the screen must point `XDG_STATE_HOME` somewhere
of its own — a log that says "the assistant activated Save" when only a test
did is worse than no log.

**THE BRAKE IS ALSO ON THE LIBRARY.** `core/screenact.py:available()` is
where every action asks, and that is the wall for the actions — but pyautogui
is a *library*, and a caller that reaches for the mouse directly never comes
through there. Measured, with the brake engaged: `actions/computer_control.py`
pressed a key through its pyautogui fallback (the path it takes when
screenact cannot be loaded — a broken install, which is exactly when a brake
matters most), and the WhatsApp and Netflix plugins drove the keyboard the
same way.

So the brake is also put **on the library**: `core/guard.py:brake_pyautogui()`
wraps every function that *moves* something (`click`, `typewrite`, `press`,
`hotkey`, `moveTo`, `dragTo`, `scroll`, the key down/up pair…), and they
raise `guard.BrakeEngaged` while the brake is on. The functions that only
*read* — `size()`, `position()`, `screenshot()` — are left alone: the brake
stops the hands, not the eyes.

**Where the wrap goes on.** `core/lazyimport.py` is the one door every
pyautogui in this project comes through, so that is where the module is
braked as it arrives — and the module object is shared by the whole process,
so the second file to resolve it finds it already braked. A plugin that
imports pyautogui by itself (the Netflix one does) has to say so
explicitly: `from core.guard import brake_pyautogui`. **A new plugin that
drives the desktop must go through `LazyModule`, or wrap the module itself** —
a brake that lives in one call site is a brake that is missing from the next.

**The parts that do not go through pyautogui.** Four kinds of change reach
the desktop by another road, and each of them asks the brake itself:
closing an application (`core/appidentity.py:request_close`), the window
actions of the tools (`actions/window_control.py`, and the three window
branches of `actions/computer_settings.py` that ask wmctrl or System Events
instead of the keyboard), focusing a window
(`core/appidentity.py:focus()` — asked THERE, in the function that does it,
and not in the callers, because `actions/open_app.py` reaches the same
mutation by another door), and **Playwright**.

**PLAYWRIGHT IS THE SECOND LIBRARY, AND THE BRAKE IS ON IT TOO.**
`core/guard.py:brake_playwright(module)` wraps the classes that move
something — `Mouse`, `Keyboard`, `Locator`, `Page` — in both
`playwright.sync_api` and `playwright.async_api`, and the async methods are
wrapped with an async wrapper so they stay awaitable. Measured: with the
brake engaged, `actions/browser_control.py` still clicked and typed in a
**visible** Chromium, and `plugins/_whatsapp_core.py` still sent a WhatsApp
message — both through Playwright, which neither `screenact` nor the
pyautogui wrap covers. The wrap is on the library, not on the call sites:
every page, every locator, present and future.

**THE QUESTION IS ASKED WHERE IT CANNOT BE SWALLOWED.**
`core/stopfile.py` holds the path of the STOP file and the question
`stopped()`, and it depends on **nothing but the standard library**. Every
action asks it through there, not through `core/guard.py`.

This is not tidiness. The question used to be asked like this, in five
places:

```python
try:
    from core import guard
    if guard.stopped():
        return False, guard.STOP_REASON
except Exception:
    pass                                # ← the brake disappeared
```

So when `core.guard` could not be imported — **a broken install, which is
exactly when the brake matters most** — the action carried on as if the
brake did not exist and said nothing. Measured, with the STOP file present
and `core.guard` made unimportable: `core/screenact.py:available()`
answered `(True, '')`. The emergency stop was **not** applied.

Now the question lives in `core/stopfile.py`, which cannot be broken that
way, and a caller that cannot import it **refuses the action** instead of
performing it. `core/guard.py` reads the path from there, so there is ONE
definition of it and not two. `core/_brakes_tests.py` measures this, in a
subprocess, with the import machinery broken on purpose.

**A BRAKE THAT IS MISSING IS A BRAKE THAT IS NOT THERE.** The same rule
applies to the library wraps: `core/lazyimport.py` and
`actions/browser_control.py` import `brake_pyautogui` / `brake_playwright`
WITHOUT swallowing the error, so a broken install fails loudly instead of
typing into somebody's window.

**The key that reaches the brake without the assistant.** The command
`j4rv15 --freio ligar|desligar|estado` (`tools/j4rv15.py`) is what a hotkey
calls, and the file it creates is the same one `core/guard.py` reads — one
path, computed in one place. On this desktop the binding is:

```lua
o.bind("SUPER + SHIFT + ESCAPE", "Freio de emergência (J4RV15)",
       "$HOME/.local/bin/j4rv15 --freio ligar")
```

`SUPER + ESCAPE` was NOT used: it is the system menu. The key only
**engages** the brake — putting it on is always safe, taking it off hands
the computer back to something that was moving the mouse on its own a
moment ago, and that is the person's decision (the assistant's "resume"
asks for it on the screen; the CLI does not have to). Measured end to end:
a synthetic `SUPER+SHIFT+ESCAPE` created the STOP file in the same second,
and `screenact.available()` answered *"the emergency stop is engaged — the
assistant's hands are off the desktop until it is released"*.

**The notice on the screen, and which notifier draws it.** The toast is
the compositor's own OSD — `hyprctl notify` — and that was measured, not
assumed:

- `omarchy-notification-send` returns "ok" and draws **nothing**: the
  shell's plugin list on this machine has no notifications plugin in it,
  so there is no surface for the toast to be drawn on.
- `hyprctl notify` refuses a colour without the `0x` prefix (`"ff5f5f"`
  → `invalid arg 3`) **and still exits 0**, so its answer has to be read,
  not its exit code.
- The OSD has a fixed width: a single long line is cut off at the edge of
  the screen. A newline is a second line, and the same words in two or
  three lines fit whole. That is why the notice is written as it is.

The OSD is drawn on the **focused** output, so the notice follows the
monitor the user is on.

## The confirmation gate (`core/confirm.py`)

The one thing in this project the **model cannot forge**. The old gate was a
tool parameter — `confirmed=yes`, written by the model, with nothing checking
that a human was ever involved. Here the token is issued by the *interface*:
the tool calls `confirm.request(...)`, the HUD shows a banner with CONFIRM /
CANCEL, and only a press on CONFIRM runs the action. The model is told "I have
put a confirmation on screen" and never gets to skip the question.

**THE GATE IS THE SESSION'S, AND THE PLUGIN'S.** A voice that is not
recognised for sure has the action confirmed on screen first
(`main.py:_voice_gate`, `core/voiceid.py`), and a plugin that reads somebody's
private data or acts on the computer declares `"guarded": True`, which puts it
in the same list. The action tools are in
`memory/config_manager.py:_VOICE_ID_DEFAULTS["guarded_tools"]`.

**THE OLD GATE WAS A PARAMETER, AND IT WAS STILL THERE.**
`plugins/whatsapp_call.py` decided *which contact* to ring with a parameter
the **model** wrote: `confirm=true` meant "the user agreed", and nothing
checked that a human ever did. That is exactly the anti-pattern this gate
was built to replace, and it was in the one place where a wrong tap rings a
**real person**. The question now goes on screen (`confirm.request`) and the
model is told the question is pending; the `confirm` parameter is gone from
the tool's vocabulary.

**A PLUGIN MAY NOT RUN A TOOL ON ITS OWN ACCOUNT.** `main.py` exposes
`player.run_tool` to the plugins, and that path does not go through the
intent gate or the voice gate. It has its own closed list —
`main.py:_PLUGIN_RUNNABLE` — because a path around both gates is a path
around the question. Today the list is `("reminder",)`, which is what
`plugins/cloud_agent.py` asks for.

**THE LIST IS A FLOOR, NOT A PREFERENCE.** A stored list can add to it; it
cannot take away from it. An install whose config was written by an older
version must not silently un-guard a tool that a later version decided to
guard — the same way a stale manifest once un-guarded a plugin.

**ONE QUESTION AT A TIME, AND THE REPLACED ONE IS TOLD.** The interface shows
one banner (`gui/window.py:_show_confirm_banner` hides the old one before
showing the new), so a second question replaces the first. The replaced one
used to be replaced *silently*: its asker was never told, so a plugin waiting
for the answer waited for ever, and the action it had asked for simply never
happened — while the assistant had already told the user it was on screen.

**THE OUTCOME IS SPOKEN.** The assistant asks the user to confirm and then
stops talking; when the user presses CONFIRM the action runs and the model
has to hear what happened. `core/confirm.py` announces the outcome itself
when the caller passed no `report` of its own, and `main.py` binds that
announcement to the voice (`_say_now`). A confirmation that resolves
silently is a promise the conversation never keeps.

**THE TIMEOUT IS REAL.** A question nobody answered goes off the screen when
it expires — a timer, not a passive check — and the asker is told. The
CONFIRM button used to stay on the HUD for the rest of the day, for a
question nobody could answer any more.

**WITH NO INTERFACE, NOTHING IRREVERSIBLE HAPPENS.** `request()` refuses
when no interface is bound: a headless run, or a call that arrives before the
HUD is wired, must not perform something irreversible in silence.

`core/_confirm_tests.py` measures all of it, with a fake interface and
actions that are lambdas: nothing runs without a CONFIRM, a cancelled or
expired question runs nothing, the replaced question tells its asker, and the
outcome reaches the model.

## The second gate: "did they actually ask?" (`core/intent.py`)

The confirmation gate asks a **person**. This one asks a **model**: before a
tool with consequences runs, a small fast model reads the words the user said
and the action the assistant is about to take, and answers whether they asked
for it. It sees only those words and the action, and it answers in about half
a second. Any language.

**NO ANSWER MEANS YES.** Offline, no key, an error, a slow network: the
action goes ahead, and the assistant works as it did before the gate — never
worse. That is the whole reason a gate that can fail is allowed to exist.

**THE BUDGET IS REAL.** The check has a budget for the **whole** thing, not
for one request, and the remaining budget is computed again for every
attempt. Measured: the gate used to be able to hold the conversation for
**24 seconds** — three models, two attempts each, four seconds each. A gate
that waits is a gate that makes the assistant slower than it was before the
gate. Now the budget *is* the timeout parameter, and the worst case is that.

**A "NO" IS NEVER TURNED INTO A "YES" BY THE SHAPE OF THE ANSWER.**
`bool("false")` is `True`, so a model that answered with the answer as a
string had its refusal **inverted** and the action ran. The answer is now
read in every shape it arrives in: a boolean, a string ("no", "false",
"não"), a JSON inside a markdown fence, a JSON that is not in the first
part.

**WHAT THE TOOL DOES REACHES THE PROMPT.** The prompt has a "what it does"
line and the caller never sent it: the judgement was made on the tool's name
and its arguments alone. `file_processor` with `{"action": "run"}` is not
obviously "run this file".

**A COMMAND TYPED ON THE PHONE IS A REQUEST.** The dashboard sends the
command as a user turn; without marking it, the intent gate compared it with
whatever was said in the room, and a remark heard a minute ago could refuse
the command the person actually typed.

**AND IT IS NOT A VOICE.** The verdict on the last voice heard
(`self._turn_voice`) belongs to that voice, and the phone's command has to
clear it — the same thing the typed path (`_on_text_command`) and the routine
path (`_routine_prompt`) do, for the same reason. Measured: the relay marked
the command as a request but left the voice verdict alone, and then

* a guest who had spoken ten minutes earlier **silently swallowed** the
  owner's own command from the phone — `save_memory` returned "ok, silent",
  so the person was told it worked and nothing was saved;
* an "unsure" verdict parked a guarded phone command on a **screen the
  person was not at**, waiting for a CONFIRM they could not see;
* the phone's request was not learned as a habit.

`_turn_voice = None` in the relay, with the reason written down next to it.

`core/_intent_tests.py` measures all of it, with the transport replaced: the
answer in every shape, a string that says no, the budget, and the fail-open.
`core/_remote_tests.py` measures the phone's half.

## The secrets on this machine (`core/secretstore.py`, `core/oskey.py`)

`config/api_keys.json` is a plain JSON file, so anything that copies it — a
backup, a sync folder, a support zip — carries the values in it. The values
that open something are **protected**: DPAPI on Windows, AES-256-GCM
elsewhere, with a key the operating system keeps (the Secret Service, or a
private key file, 0600 in a 0700 folder).

**A SECRET THAT CANNOT BE PROTECTED IS NOT STORED IN THE CLEAR.** This used to
be the other way round: `protect()` returned the value as it was when there
was no key, so a keyring that stayed locked turned a protected secret into a
readable one — silently, and on the next write. That is the whole reason the
module exists. `protect()` now **raises** `secretstore.Unavailable`, and the
caller decides.

**THE CALLER HAS TO HEAR ABOUT IT.** The only user is the face profile
(`plugins/_face_lock_core.py`), which is biometric data: it refuses to save
and says that the keyring is locked, and the face is not written down
readable.

**A LOCK THAT CANNOT OPEN ITS OWN PROFILE IS NOT ARMED.** `has_profile()`
used to mean "a file is on disk", so a profile this system could not open
counted as a profile. Now it means "a profile that opens **here**", and
`profile_file_present()` is the other question. The Face Lock says which one
it is: "the lock is armed" and "the lock is not armed" must never look alike.

`core/_remote_tests.py` measures all three.

## The routines, and the window that crosses midnight
(`core/routines/rules.py`)

A rule is data and every answer is "the first moment strictly after this
one", so a scheduler that was not running at 08:00 still knows at 08:20 that
an 08:00 routine is due. The kinds are `once`, `weekly`, `monthly` and
`interval`.

**A WINDOW THAT CROSSES MIDNIGHT IS A WINDOW THAT BELONGS TO THE DAY IT
STARTS.** "Every night, from 10pm to 2am" is the rule a person actually
writes, and the window runs from 22:00 on one day to 02:00 on the next. The
code compared `start <= cand <= end` with both ends on the SAME day, so for
that rule the comparison was never true and **the routine never fired** —
measured: zero firings in a whole simulated week, where the same rule with a
daytime window fired 420 times.

The fix has two halves, and the second is the one that is easy to forget:

- the end of the window is on the **next** day when the window crosses
  midnight;
- the search starts at **yesterday**, because at 01:30 the window that opened
  at 22:00 is still open, and a search that only looked at today would say
  "tomorrow at 22:00" and skip the 02:00 firing.

The day the window belongs to is the day it **starts**, so the list of days
applies to that day.

`core/_routines_tests.py` measures it, and the file also covers the rest of
the rules: the one-off, the weekly, the monthly on the 31st (which lands on
the last day of a short month), and what the model's own tool call becomes.

## The Hyprland playbook, and what this project does with it

A playbook for Hyprland agents (Omarchy, the Lua dispatchers, a `desktopctl`
broker, an MCP server for Codex / Hermes / OpenCode / MiniMax Code) was read
against this project. The honest result is that most of what it proposes is
**already here** — because it describes the upstream Mark LX, which drives
X11 with PyAutoGUI, and not this fork, which drives the compositor. What was
missing was measured, and only the measured gaps were closed.

| The playbook proposes | This project | Measured here |
|---|---|---|
| Dispatchers in Lua (`hl.dsp.*`) | `core/wayland.py` — `hl.dsp.cursor.move`, `hl.dsp.focus` | Hyprland 0.56.2: both names still work. Closing is `hl.dsp.window.close` |
| `hyprctl -j` for the window list | 4 calls with `-j` in `core/wayland.py` | `clients` 10 ms, `activewindow` 7 ms |
| The coordinate conversion per output | `core/screenview.picture_point()` | already there |
| Native Wayland input (`wtype`, `ydotool`, `grim`) | `core/screenact.py` | already there |
| Acting on a control by name | `core/atspi.py` | better than the proposal: the application performs its own control |
| ok / unverified / failed | `core/outcome.py` | already there |
| Observed content is data, not instruction | `outcome.untrusted()` | already there |
| An extension point for new actions | `core/action_loader.py` | already there |
| Discovery of the `.desktop` entries | `core/installed_apps.py` | 580 programs read |
| **Foot missing from the terminal list** | **fixed** — the terminal is found by its `TerminalEmulator` category, the way `xdg-terminal-exec` finds it | `installed_apps.terminal()` → `foot` |
| **A runner's name taken for the program's** | **fixed** — `xdg-terminal-exec` is a runner, not Docker | `find("terminal")` → *Docker* before, → *None* now |
| **Emergency stop** | **added** — `core/guard.py` | see above |
| **Desktop lease** | **added** — `core/guard.py` | see above |
| **Redacted JSONL audit** | **added** — `core/guard.py` | see above |
| **socket2 events instead of polling** | **not done — there is no polling loop to remove** | the compositor is asked on demand and the answer costs 10 ms; a socket would be a second thing to keep alive |
| **MCP for external agents** | **not done** | a second surface over the same actions, with its own permissions to get right; the playbook itself calls its own bundle "proposed reference, not tested software" |

What was **not** copied is the `desktopctl` bundle and the MCP adapter. The
playbook's own words are the reason: its implementation is "referência
proposta, não como software já testado no computador do usuário". A
broker that speaks a new protocol, holds its own lease, keeps its own audit
and has its own permissions is a second way of doing what this project
already does with one way of doing it — and the second one would be the one
that is wrong on the day it is used.

## Reading a window by name (`core/atspi.py`, `core/atspi_probe.py`)

- The assistant can act on a **control by name** — the "Save" button, the
  "Search" field — instead of on a coordinate a model guessed from a
  picture. That is the accessibility tree, and on Linux it is AT-SPI.
- **The coordinates AT-SPI reports are RELATIVE TO THE WINDOW on a Wayland
  session, and the window does not start at (0, 0).** Measured here: the
  compositor puts a window at x=1642, y=125 and AT-SPI reports that same
  window at x=0, y=0 — the size is right and the origin is gone. On X11 the
  same call returns the root window's coordinates, which *are* the
  desktop's. So `core/atspi.window_origin()` is the one place that knows
  whether the corner has to be added, and `core/screenview.py` adds it.
  A control read without that addition is clicked 1642 pixels to the left
  of itself.
- **The bridge belongs to the SYSTEM python, not necessarily to ours.** It
  is `gi` plus the `Atspi` typelib, and in this project's virtual
  environment PyGObject has to be *compiled* — it has no wheel, and most
  machines do not carry the headers. So the reading is done by
  `core/atspi_probe.py`, a self-contained program that imports nothing from
  `core/` and runs under whichever interpreter can reach the bridge. Both
  were checked against each other here: the same 318 elements, to the
  pixel.
- **The reader is a child process on purpose.** An AT-SPI query is answered
  by the target application's own event loop; if that application is busy,
  the query waits with it — and a thread of the assistant waits with it and
  cannot be interrupted. In a child process the wait can be killed.
  `core/audio_devices.py` learned the same thing about audio devices.
- **A path is relative to the window's CHILDREN** — "0", "0.1", "0.1.2" —
  and the window itself is "". Getting that wrong is not a small mistake:
  with the window counted as the first step, the path of a menu named
  "Arquivo" resolves one level too deep and lands on the item inside it, so
  "activate the File menu" creates a new document instead.
- **Acting on an element is not clicking it.** `core/screenact.py:
  activate()` asks the application to perform its own control over the
  accessibility bus: no pointer moves, nothing is synthesised, and there
  is no coordinate that could land on the wrong thing. It is the only
  exact way to act on a Wayland session. Where the platform publishes a
  control but offers no action for it, the rectangle is the fallback and
  the report says which one happened.
- The three tool actions are `list_elements` (what the window in front
  publishes), `click_element` and `type_in_element` (act on it by name).
  `screen_find` and `screen_click` stay for what the tree does not publish
  — a game, a canvas, a drawing of a button.
- `python tools/validate_accessibility.py` is the check that says whether
  this works on this desktop: it opens an application, reads its controls
  by name, checks that their rectangles are where the compositor says the
  window is, opens a menu by name and presses an item inside it by name —
  without a single coordinate.
- **A validator must not change the person's work.** The accessibility
  validator used to press the FIRST item of the first menu — measured here,
  in Mousepad's "Arquivo" menu, that item is "Novo" — so every run of it
  left another empty document in the person's editor, and the editor filled
  with "Sem título" tabs that nobody asked for. Two rules came out of it:
  - **what it presses changes nothing**: a menu, or an entry inside a menu
    that opens another menu. The platform says which is which by the ROLE:
    a submenu's role is "menu" and not "menu item". Measured here, the
    submenus Mousepad publishes are "Novo a partir do modelo", "Abrir
    recentes", "Colar especial", "Converter", "Mover" and others — every one
    of them carries the platform's own "click" action, so pressing one by
    name is the very mechanism the check is about.
  - **the application is opened AS ITS OWN INSTANCE** (`--disable-server`,
    GTK's own flag) **with a private XDG directory**, so the window the test
    acts on is a window nobody else has open — and the person's own files
    are never touched. That last part is not a precaution: Mousepad
    autosaves the open document to `~/.local/share/Mousepad/autosave-0`,
    and that file holds the person's work.
  - A GTK menu opened through the accessibility bus **cannot be closed
    again**: activating it a second time does nothing, and Escape does not
    reach it (measured: Alt+F did not even switch menus). The only thing
    that closes it is activating an item inside it — the thing being
    avoided. So the menu is left open in the window the test opened for
    itself, and dies with it.
  - Measured here: three runs in a row left the person's window — same pid,
    same title, same tabs — and their autosave file byte for byte
    identical. `tools/_validate_accessibility_tests.py` holds the rules in
    place.

- **The rate of the microphone is negotiated with the device**
  (`core/audio_devices.negotiate_rate`). The app speaks 16 kHz to the
  model, but a device whose driver only accepts 44.1 kHz must be opened at
  44.1 kHz and converted on the way in (`core/resample.py`). Opening it at
  16 kHz is a refusal, not a conversion — and the refusal is quiet: the
  fallback (the system default) can open and record pure silence, so the
  assistant ends up deaf with nothing wrong on the screen.
- **Every question asked of an audio device is asked in a CHILD PROCESS**
  (`core/audio_devices._probe_child`). Some drivers crash instead of
  failing, and a crash in the enumeration took the whole assistant down at
  startup.
- **A JACK output device is refused.** PortAudio's JACK blocking write copies
  eight bytes per frame whatever the stream asked for (`pa_jack.c`:
  `bytesPerFrame = sizeof(float) * 2`), and the app writes int16 mono — two
  bytes per frame. The backend reads four bytes past the end of every buffer
  it is given. Measured on the real device here: SIGSEGV or SIGABRT, every
  time. So `core/audio_devices.py:is_jack_output()` refuses one, and every
  path that opens a speaker asks first: the probe, the picker, `resolve()`,
  `main.py`'s playback, the greeting, the test tone. The MICROPHONE is not
  refused — it is opened with a callback, and the callback path converts the
  format properly.
- **The sound server owns the card, and the app must not take it.** On a
  machine with PipeWire (Omarchy) the server holds the playback device
  exclusively — `aplay -D hw:0,0` answers *"Device or resource busy"*. An
  application that opens the raw device is taking the card away from the
  server, and the server's sink is then never created. Measured here, with
  this project's own device enumeration running while the audio services
  restarted:

  | | |
  |---|---|
  | enumeration running | the sink never came back; only `auto_null` was left, and the default output was a hole |
  | enumeration idle | the sink came back normally, every time |

  The enumeration **alone** is harmless — measured on its own, it does not take
  the card. It is the **probing** that does: opening a raw ALSA device to see
  whether it works *is* opening the card. So
  `core/audio_devices.py:_addresses_a_server_card()` keeps a raw device that
  addresses a card the server owns out of the list and out of the probes.
  When the server is **not** working (its default output is a hole), the raw
  card stays — it is then the only route left to any sound at all.
- **The output goes THROUGH the sound server.** `resolve()` returns the
  server's own device — the ALSA `pipewire` plugin here, because this
  PortAudio has no PulseAudio host API (measured: the host APIs are ALSA, OSS
  and JACK) — so the user's own volume is in the path, and the app does not
  compete with the server for the card.
- **A null default sink is reported, not played into.** When the server's
  default output is the Dummy Output the sound has nowhere to go: the stream
  opens, the bytes are written, the app says it spoke and nothing comes out —
  the quietest failure there is, because nothing on the screen is wrong.
  `core/audio_devices.py:output_verdict()` says so, `main.py` puts it in the
  activity log, and the repair is the one Omarchy documents:
  `omarchy-restart-audio`.
- `python tools/validate_audio_output.py` is the check that proves the sound
  came out: it writes a tone through the very device the project opens and
  measures it on the **monitor of the server's sink** — the sink's own copy of
  what it played, which is the difference between "the bytes were written"
  and "the sound came out". On this machine it reports **8 ok, 0 failed**.
- **A child process is told WHICH device, not which number.** The device list
  is not the same in two processes: measured here, one child saw 16 devices
  and the next saw 11, with the same hardware, because the sound server's
  plug devices come and go. An index handed down then names a different
  device — or none at all ("Error querying device 11") — and the probe
  measures the wrong thing. So the child receives the NAME and the host API,
  and looks the device up in its own list.
- The window's identity comes from **the name of the executable**, not from
  Qt. On Wayland the compositor shows a window under the application id the
  client declares, and Qt derives that id from the executable's file name
  with the last dot-suffix removed — so `python3.13` arrives at the
  compositor as "python3", and the assistant was grouped with every other
  Python program in the launcher.
  - `QCoreApplication.setApplicationName()` changes no id at all.
  - `QGuiApplication.setDesktopFileName()` does change it, but only after the
    `QApplication` exists — which is too late: the connection to the
    compositor is already open and the portal then complains that the
    connection is "already associated with an application ID".
  - So the installer **hard-links** the interpreter under the app's own name
    (`~/.local/share/J4RV15/venv/bin/j4rv15`) and the launcher
    runs that one. A hard link, not a symlink: the kernel resolves a symlink,
    so `/proc/self/exe` — and the name the compositor reads — would still be
    the old one. The `.desktop` file's `StartupWMClass` says the same name.
  - `ui.py:_identify_app` still sets `applicationName`/`displayName`/
    `organizationName` before the `QApplication` exists, because that is
    what the X11 `WM_CLASS` and the taskbar read. Note that
    `setApplicationDisplayName` lives on `QGuiApplication`, not on
    `QCoreApplication` — asking the wrong class raises `AttributeError`, and
    a blanket `except` would silently skip the line below it too.

## Installing on a machine (`tools/install_j4rv15.py`)

- The installer owns `~/.local/share/J4RV15/`. It refuses to run
  while an instance is up (`running_instances()` reads `/proc`), because an
  install underneath a running app moves the folder the process writes the
  API key and the memory back to.
- The environment must stand on **this install's own runtime**
  (`~/.local/share/J4RV15/python/`). It used to lean on the portable
  CPython that JARVIS CyberBot brings along — a venv built on another
  program's files stops working the day that program is uninstalled. The
  runtime is copied (never moved) and `pyvenv.cfg` is rewritten; nothing of
  CyberBot's is touched.
- The old copies are pruned to the two newest, and the newest is the way
  back — so it is never pruned.
- The launcher takes a `flock`, clears `QT_QPA_PLATFORM`, rotates the log
  between sessions and runs the named interpreter.
- The uninstaller moves `app`, `venv` and `python` aside instead of
  deleting them, and removes nothing of CyberBot's.
- `python tools/install_j4rv15.py --check` reports what is installed without
  changing anything; `--dry-run` prints every step.
- The installer writes the `j4rv15` command into `~/.local/bin` (the
  XDG bin dir) and **enables** the user unit `ydotoold.service` in
  `~/.config/systemd/user/` — the button of the mouse comes from `ydotool`,
  which needs that daemon running. Both are removed by the uninstaller.
- `python tools/validate_wayland.py` is the real check: it captures the
  screen, moves the pointer, types and clicks through the compositor's own
  tools and starts the installed app.
- `python tools/validate_computer_use.py` asks the narrower question — *can
  the assistant really drive THIS desktop?* — and answers it with evidence:
  the picture, the coordinates against the output's corner, the pointer where
  the compositor says it ended up, a click that reaches a real button, text
  that arrives in a real field, an application opened **and closed** through
  the project's own tools, and the window list. It opens only an application
  it created, and it never closes a window the user already had.
- `packaging/` holds the distribution side of the same contract:
  `packaging/common/` (systemd units, `.desktop` entries, polkit rule,
  man page, icons), `packaging/debian/` and `packaging/arch/` (the two
  distributions). The `.desktop` `StartupWMClass` says `j4rv15`, and it
  has to say the name of the **executable**, because that is where the
  compositor reads the application id from — the same name the installer
  hard-links the interpreter under, and the same one the unit's
  `ExecStart` names.

## The two system packages (`packaging/`)

**A PACKAGE THAT WAS NEVER BUILT IS A DRAWING, NOT A PACKAGE.** The `.deb`
and the Arch package had never been built — only read. The first build
(2026-12-04) found six faults, each of them invisible to reading and
obvious to building:

1. **The `.deb` shipped without the program.** `dh prep` calls
   `dh auto clean`, and `dh binary` calls `dh prep` **again** — after
   `dh build` has run. Everything the build step had copied into the
   staging tree was wiped again before the package was assembled. The
   first `.deb` was 85 KB and carried no `/usr/lib/j4rv15` at all. The
   program is copied by `dh_auto_install`, which is the step that runs
   after the *last* clean.
2. **The Arch package looked for its launcher in the wrong place.**
   `packaging/common/` is a **sibling** of `packaging/arch/`, not a
   child: the path is `$startdir/../common`, and the build died on its
   first install line.
3. **The dependency lists named the OTHER distribution's packages.**
   `alsa-lib`, `libxkbcommon`, `xcb-util-*` are the Arch names; Debian
   ships `libasound2`, `libxkbcommon0`, `libxkbcommon-x11-0` and — all
   of them in one package — `libxcb-util1`. And Arch does not have
   `xcb-util-xinerama` or `xcb-util-icccm` either: there they are inside
   `xcb-util`. `apt` answered *"not installable"* for every one, and the
   package could not be installed at all.
4. **Debian has no `python3-sounddevice`.** The app takes `sounddevice`
   from pip and the C library it loads from `libportaudio2`. A
   distribution is not obliged to ship a Python package, and this one
   does not.
5. **A COMMENT INSIDE A FIELD OF THE `control` IS NOT A COMMENT.** In
   deb822 an indented line continues the field above it, and
   `dpkg-gencontrol` read the comment as one more dependency. A comment
   is only a comment at column 0.
6. **THE MAN PAGE DESCRIBED A COMMAND THAT DID NOT EXIST.** It lists
   `--version`, `--check` and `--help`; the launcher passed every
   argument to `main.py`, which takes none — so `j4rv15 --check` started
   the whole assistant. See "Running and stopping the app" above.

The same class of fault bit the libraries that go into the venv: the
names there are **PyPI** names, not distribution names
(`pdfplumber`, not `python-pdfplumber`), and a version specifier
written without quotes is a **shell redirection** —
`google-genai>=2.8.0,<3` makes the shell read the file `=2.8.0`.

**THE TWO LISTS ARE NOT THE SAME LIST, AND THAT IS CORRECT.** The pip list
is what the *distribution* does not ship, and Debian ships less of what
the app imports than Arch does (measured with `apt-cache` inside
`debian:bookworm` and with `pacman -Ss`): Debian's list is a superset of
Arch's. The two packages do not have to be identical; they have to each
carry what their own distribution is missing.

`packaging/_packaging_tests.py` holds the properties that catch these.
The end-to-end build (`J4RV15_DEB_BUILD=1`) needs debhelper and a
network, so it is opt-in; the static checks always run. On a machine
that is not Debian, `dpkg-buildpackage` does not exist — the `.deb` is
built inside `debian:bookworm`, and the Arch one with `makepkg`.

**A PACKAGE IS NOT PUBLISHED TO THE OFFICIAL REPOSITORIES.** The licence
is CC-BY-NC-4.0, which the Debian main archive and the Arch community
repositories both refuse. That is written in the `PKGBUILD` itself.

## The identity of this fork (J4RV15)

This repository is a fork of Mark LX (FatihMakes/Mark-LVII). The upstream
keeps its name; this fork renamed **everything that names the program** —
the app id, the compositor name, the command, the install prefix, the
systemd unit, the desktop entries, the package names, the icons. What was
NOT renamed is the assistant's persona: the name it answers to, the class
`JarvisUI`, the "Hey Jarvis" wake word. That is the user's setting, not
the program's identity, and changing it would change how the assistant
speaks rather than what it is called.

| What | Where it is decided |
|---|---|
| `j4rv15` — the app id, the compositor name, the `StartupWMClass` | `ui.py:APP_ID`, `core/paths.py:PRODUCT` |
| `~/.local/share/J4RV15/` — the install prefix | `tools/install_j4rv15.py:PREFIX_DEFAULT` |
| `j4rv15 --start \| --stop \| --restart \| --status` — the command | `~/.local/bin/j4rv15`, written by the installer |
| `j4rv15.service` — the unit | `packaging/common/j4rv15.service` |

**THE OLD ID IS STILL A VALID KEY.** `core/paths.py:APP_ID` is the scope
the OS keyring holds the settings key under, and the entry that holds the
user's API key was made under the id this program had before the rename —
"Jarvis". So `LEGACY_APP_IDS` keeps it, and a secret stored under an older
id still opens (core/oskey.py, core/secretstore.py). Dropping "Jarvis" from
that tuple would orphan the keyring entry, and the app would ask the user
for a key it already has.

**THE INSTALLED COPY KEEPS THE PREFIX INSIDE ITS BYTECODE.** Every compiled
module of an installed app has the install prefix baked into it as the
absolute path of its own source — `.../J4RV15/app/ui.py`. That is not
cosmetic: `shutil.copy2` preserves the mtime, so a `.pyc` carried over from
the previous prefix can still pass Python's freshness check and RUN THE OLD
CODE. The installer's copy step excludes `__pycache__` (the project's own
.gitignore decides), so a fresh install starts without any; an install that
MOVES the prefix has to take the old folder's bytecode with it.

**THE RENAME IS A PATCH, NOT A ONE-OFF.** `patches/` holds the rebrand as a
git patch and the guide for applying it to the next upstream release, so a
new upstream version is renamed the same way instead of by hand. See
`patches/README.md`.

## The CLI-Anything toolchain (on the host)

The host carries a full CLI-Anything installation: the upstream repository at
`~/.local/share/CLI-Anything`, the CLI-Hub package manager (`cli-hub`), and the
generator skills wired into Hermes Agent, OpenCode, Codex and MiniMax Code.
`~/.local/share/cli-anything-host/` holds the host-side installer
(`install-host.sh`) and the checker (`verify-host.sh`); both are idempotent, and
the checker prints one proof per item instead of a verdict.

| What | Where |
|---|---|
| upstream repository (the methodology's source of truth) | `~/.local/share/CLI-Anything/` |
| the hub (`cli-hub`, an isolated `uv` tool) | `~/.local/bin/cli-hub` |
| harnesses installed by `cli-hub install` | `~/.local/share/uv/tools/cli-anything-hub/bin/` |
| Hermes skill | `~/.hermes/skills/cli-anything-hermes/` |
| Codex skill (self-contained) | `~/.codex/skills/cli-anything/` |
| OpenCode commands | `~/.config/opencode/commands/cli-anything*.md` + `HARNESS.md` |
| MiniMax Code skill | `~/.minimax/skills/cli-anything/` |

**IT IS HOST TOOLING, NOT A DEPENDENCY OF THIS PROJECT.** Nothing here goes
into `requirements.txt`: the hub and the harnesses live in their own virtual
environments, and the assistants invoke them as commands.

**THE HARNESS FOR THIS PROJECT EXISTS, IN THIS REPOSITORY.**
`agent-harness/` holds a CLI-Anything harness for the assistant:
`cli-anything-j4rv15`, installed with `bash agent-harness/install.sh`, with
its own `setup.py`, its own tests (`agent-harness/cli_anything/j4rv15/tests/`)
and its own analysis (`agent-harness/J4RV15.md`). The command is symlinked
into `~/.local/bin` — the same place the installer puts `j4rv15` — so every
process finds it, including the agents that are already running. The skill
for the agents is `skills/cli-anything-j4rv15/SKILL.md`, linked into Hermes,
Codex, OpenCode and MiniMax Code by `tools/install_harness_skill.py`.

**A harness built here is a Click CLI over the REAL assistant.** The
methodology's own rule is to wrap the real backend instead of reimplementing
it, and for this project the backend is the app itself — the assistant's tools
(`actions/*.py`), its plugins (`plugins/`), its state (`core/app_process.py`,
`core/guard.py`, `core/paths.py`). So the harness for J4RV15 is a CLI that
reads the assistant's own files and calls the assistant's own modules: the
catalogue comes from the `TOOL` and `PLUGIN` dicts, the brake from
`core/guard.py`, the running instances from `core/app_process.py`, the
instructions from `AGENTS.md`, `core/prompt.txt` and `agents/*.md`. It
inherits the brakes: `call` refuses while the emergency stop is engaged, and
a guarded tool refuses without an explicit confirmation.

**THE FLOW IS THE WHOLE PATH, IN SEGMENTS.** `cli-anything-j4rv15 flow run`
walks the assistant from end to end and answers with the evidence of each
segment: `estado` (what the assistant is), `catalogo` (what it offers, read
from its own source), `chamada_guidata` (one real action, run through the
app's own registry, guided by the parameters that action declares — and the
harness's own brakes, a dry run that changes nothing and a guarded tool that
refuses without `--yes`),
`freio` (the brake: engaged, proved to refuse a second action, taken off
again) and `repl` (the same ground through the interactive session). Only
the `freio` segment writes anything, and it writes the brake's own file and
gives it back in a `finally` — if the brake was already on when the flow
started, the segment does not touch it and says so, because that brake
belongs to whoever put it there. Measured on the live desktop: the file
appeared at 00:24:51 and was gone at 00:24:52, seen by an observer process
that belongs to neither the flow nor the assistant, with the person's six
windows untouched — and the observer saw it appear once, because the dry run
of the brake changes nothing. Run with somebody else's brake engaged, the
flow reports the brake refusing the calls and leaves that brake exactly as it
found it.

**AN ACTION THE HARNESS CANNOT IMPORT IS RUN WHERE THE APP RUNS IT.** The
harness's own venv carries `click` and `pytest` and nothing else, so an
action that needs one of the app's dependencies — `browser_control` needs
playwright — cannot be imported into it. The answer has to be the one the
assistant would give, and that is the environment where the action really
works: `utils/app_runner.py` is run by the app's own interpreter
(`J4RV15_APP_PYTHON` overrides the search) and the answer comes back on a
marked line, because the app prints while it works.

## Code style

- Plain Python, standard library first; third-party packages come from
  `requirements.txt` and nowhere else.
- A module docstring says what the module is and, where it matters, what it
  deliberately does not do.
- Comments explain **why**, not what. The codebase favours long, honest
  explanations over clever brevity.
- Type hints on public functions; PEP 604 unions (`str | None`) are used
  freely.
- No linter or formatter is configured — match the style of the file you are
  in.

## The names in the code (`core/_names_tests.py`)

Two ways a name can lie, and both of them were measured here.

**THE SAME NAME DEFINED TWICE.** Python keeps the last definition and throws
the first away, silently. `core/screenview.py` had `foreground_pid()` twice:
the cross-platform one, and far below it a Windows-only one. The Windows one
won — so on Linux the function that answers *"does the assistant's own window
have the keyboard?"* always answered NO, and the guard that stops the
assistant from typing into its own window (`core/screenact.py:
_self_has_keyboard()`) never fired. `core/language.py` had the same accident
once, with two `warm()` functions.

**A NAME USED THAT DOES NOT EXIST.** `dashboard/server.py` used `port` in its
Linux firewall branch, where no such name exists: the phone could not reach
the panel. `tools/validate_accessibility.py` called a function that had never
been written, on the exact path where the validator was supposed to report
*"nothing was pressed"*.

`core/_names_tests.py` checks both over the assistant's own code, in four
checks and about a second. **It cannot give a false alarm**: a name is
reported only when it is USED and NEVER BOUND anywhere in the file. That is
not a scope analysis — a name bound in one function and used in another is
not reported, because this cannot tell the two apart. What it catches is the
name that does not exist at all: the case where the code reads as if it
worked, and does not.

A module with `import *` is left out of the undefined check entirely: the
names it brings in are not knowable from the file alone.

## Testing instructions

- The tests are plain scripts, not pytest: each file has a `check()` helper,
  prints `N passed, M failed` and exits non-zero on failure. Run them from the
  project root, one at a time:
  - `python core/_mark60_tests.py` — J4RV15 features (imports `main.py`)
  - `python core/_mark59_tests.py` — presence and conversation memory
  - `python core/_names_tests.py` — the names in the code: one defined twice,
    and one used that does not exist
  - `python core/_confirm_tests.py` — the confirmation gate: what runs, what
    does not, and who hears the outcome
  - `python core/_intent_tests.py` — the "did they actually ask?" gate: the
    answer in every shape, the budget, and the fail-open
  - `python core/_routines_tests.py` — when a rule fires, and the window that
    crosses midnight
  - `python core/_tasks_tests.py` — the background agent's wall: the paths it
    may not leave, and the code it may not run
  - `python core/_brakes_tests.py` — the brakes on the libraries, and the brake
    holding when its own module is broken
  - `python core/_remote_tests.py` — the surfaces no audit had looked at: the
    phone's command, the secrets, and the settings file in a system install
  - `python core/_aec_tests.py` — acoustic echo cancellation
  - `python core/_persona_tests.py` — the wishes: the cut at a word boundary, the
    limit that is reported, and the one that refuses
  - `python core/_greeting_tests.py` — the opening line, and the language it
    speaks in
  - `python core/_mask_tests.py` — the mask over the assistant's own windows:
    the picture a model reads is painted, the one the user asks for is not
  - `python core/_barge_tests.py` — the interruption by voice: the writer, the
    screen that offers it, the mode meaning something, and the recording of
    the room landing where the user can write
  - `python core/_audio_devices_tests.py` — which devices exist, which of them
    the app may open, and the route the sound takes through the sound server
  - `python -m core._clap_tests` — clap detection
  - `python core/_habits_tests.py` — habit learning
  - `python core/_voice_tests.py` — voiceprint matching
  - `python core/_reverse_tests.py` — REA/Ghidra reverse engineering
  - `python core/_code_checks_tests.py` — the coding agent's own checker
  - `python core/_release_files_tests.py` — what may leave the machine
  - `python core/_wayland_tests.py` — Wayland capture and input
  - `python core/_plugins_tests.py` — the extra plugins and the manifest
  - `python core/_language_tests.py` — which language to answer in
  - `python core/_resample_tests.py` — changing the rate of the audio
  - `python core/_install_tests.py` — the installer: guards, runtime, name
  - `python core/_app_process_tests.py` — which instances are running, and
    how to stop one
  - `python core/_appidentity_tests.py` — what may be closed, and what the
    compositor's own windows have to do with it
  - `python core/_atspi_tests.py` — reading a window by name, and acting on
    a control
  - `python core/_guard_tests.py` — the emergency stop, the desktop lease and
    the audit log
  - `python actions/_computer_control_tests.py` — driving the computer
  - `python actions/_open_app_tests.py` — opening an application, and noting
    the process it started
  - `python actions/_undo_tests.py` — the undo stack, and the tool that pops it
  - `python actions/_file_processor_tests.py` — running a script on the
    interpreter this app runs on
  - `python actions/_audio_output_tests.py` — where the voice goes, and how
    the sound is brought back
  - `python tools/_j4rv15_tests.py` — the `j4rv15` command
  - `python tools/_make_release_tests.py` — what may leave the machine, and the
    paths that must not
  - `python packaging/_packaging_tests.py` — the two system packages: the
    program reaches the `.deb`, the paths exist, and the names are the ones
    the distribution ships
  - `python tools/_validate_wayland_tests.py` — which window the Wayland
    validator is allowed to call the app's
  - `python tools/_validate_accessibility_tests.py` — what the accessibility
    validator is allowed to press, and which window it is allowed to open
  - `python -m providers._tests` — provider self-test
- **The harness's suite is pytest, and it lives in its own environment.**
  `agent-harness/` has one pytest suite, and it is NOT one of the script
  suites above:
  ```bash
  bash agent-harness/install.sh          # once: its own venv, click + pytest
  cd agent-harness
  CLI_ANYTHING_FORCE_INSTALLED=1 .venv/bin/python -m pytest cli_anything/j4rv15/tests -v
  ```
  **WHY IT IS NOT IN THE PROJECT'S VENV.** `core/code_checks.py` picks the
  project's test command by asking whether the project's interpreter has
  pytest. With pytest in `~/.venv`, it would pick pytest for the project's own
  script suites — which pytest does not see — and the coding agent would
  report "no tests ran" as a pass. That was measured: installing pytest in
  the project venv broke `core/_code_checks_tests.py` and would have hidden
  the whole script suite behind the harness's pytest files. The project's venv
  keeps `requirements.txt` and nothing else; the harness's venv keeps pytest.
- Two of them must run as modules (`-m`), not as file paths: `_clap_tests`
  imports `core.clap`, so `python core/_clap_tests.py` dies with
  `ModuleNotFoundError: No module named 'core'` — the script's own directory
  lands on `sys.path` instead of the project root.
- Run `python setup.py` first. Several of these import the app's own
  dependencies (`numpy`, `sounddevice`, `google-genai`) and stop with
  `ModuleNotFoundError` when they are missing. `_mark59_tests.py` and
  `_habits_tests.py` need nothing installed.
- The voiceprint test reads the **real** 29 MB model in `models/voice/` when
  `onnxruntime` is installed, and asserts on the real thing: a 512-dimension
  voiceprint of unit length, under 150 ms for three seconds of audio. Both
  `onnxruntime` and `py3langid` are ordinary dependencies now (`requirements.txt`),
  not extras — a 29 MB model with nothing to run it is dead weight, and a
  language detector that is never installed is a rung of the ladder that does
  not exist.
- `setup.py` needs an interpreter that has pip — see "Setup commands" above.
- **The reverse suite needs PyGhidra, and that is not a bug.** `core/_reverse_tests.py`
  has a check called *"and says which file"*: it asks for the functions of a file
  that does not exist, and the answer has to name the file. That answer only
  comes out of `core/reverse.py:list_functions()` if the **PyGhidra** check
  passes first — so the check can only pass on a machine where PyGhidra is
  importable. Without it the error is *"PyGhidra is not installed"*, the file is
  never named, and the suite reports one failure that looks like a bug in the
  code and is not. `pyghidra` is an optional extra on purpose (`requirements.txt`
  says so), so **install it when running that suite**:
  `.venv/bin/python -m pip install pyghidra`. The Ghidra it talks to is on this
  machine at `~/.local/opt/ghidra_12.2_PUBLIC`.
- A venv that was never installed makes **half the suites fail to import**, and
  the failure looks like a broken project: `ModuleNotFoundError: No module named
  'sounddevice'` from `main.py`, before a single check runs. The project's own
  checker looks for `.venv` first (`core/code_checks.py:_project_python()`), so
  a clone without one silently uses the system interpreter. Create it with
  `uv venv --seed --python 3.13 .venv` — **`--seed` matters**: `uv venv`
  without it creates a venv with no pip in it, and `setup.py` then dies on
  `No module named pip`.
- The baseline measured on 2026-12-04, after the brakes arrived, after
  the environment was rebuilt from scratch, after the CLI-Anything
  harness came with its own suite and its flow, and after the audit of the
  brakes, of the routines, of the code and of the surfaces that no audit
  had looked at — the phone dashboard, the secrets and the settings file:
  **1751 checks, 1751 passing** —
  54 (mark60) + 51 (mark59) + 4 (names) + 25 (confirm) + 21 (intent)
  + 56 (routines) + 33 (tasks) + 43 (brakes) + 25 (remote)
  + 22 (aec) + 26 (clap) + 29 (habits) + 83 (voice)
  + 74 (reverse) + 38 (code_checks) + 48 (release_files) + 48 (wayland)
  + 286 (plugins) + 89 (language) + 15 (resample) + 49 (install)
  + 19 (app_process) + 27 (appidentity) + 36 (atspi) + 57 (guard)
  + 29 (computer_control) + 17 (open_app) + 9 (file_processor) + 13 (audio_output)
  + 46 (j4rv15) + 9 (validate_wayland) + 14 (validate_accessibility)
  + 125 (providers) + 55 (audio_devices) + 176 (the harness, pytest).
  The `mark59` suite prints `ALL PASSED` instead of `N passed, M failed`, so
  a runner that counts by that line counts **zero** for it: its 51 are added
  by hand.
  The `routines` suite is the fifty-six checks of when a rule fires: the
  one-off, the weekly, the monthly on the 31st, and the window that crosses
  midnight — the one that never fired at all.
  The `tasks` suite is the thirty-three checks of the background agent's
  wall: a path that leaves the task's folder is refused, `file_processor`
  cannot run code, and a refusal is a refusal and not a crash.
  The `brakes` suite is the forty-three checks of the brakes on the
  libraries: the brake on Playwright, in both its APIs; the brake on
  raising a window; the brake on opening an application; and the brake
  holding when `core.guard` itself cannot be imported.
  The `names` suite is the four checks above: a name defined twice, and a name
  used that does not exist. It caught the three bugs the December refactoring
  fixed — the shadowed `foreground_pid()`, the `port` of the dashboard's
  firewall, and the `_close_the_menu` the accessibility validator called.
  The `guard` suite grew from 43 to 57 with the brake that now sits on the
  pyautogui library itself: the click that must not happen, the action layer
  that must not touch the desktop, and the window actions that must not move
  a window — each of them measured with a fake pyautogui, so the test never
  reaches the person's screen.
  The `confirm` suite is the twenty-five checks of the confirmation gate:
  what runs without a CONFIRM (nothing), what a cancelled or expired
  question does (nothing), who hears the outcome (the model), and what
  happens with no interface bound (a refusal).
  The `intent` suite is the twenty-one checks of the "did they actually ask?"
  gate: the answer read in every shape it arrives in (a boolean, a string, a
  JSON in a markdown fence, a JSON that is not in the first part), a string
  that says "no" not being turned into a "yes", the budget that keeps the
  gate from holding the conversation, and the fail-open when the check cannot
  answer.
  The `j4rv15` suite grew from 31 to 46 — the emergency stop and its command
  came with the brakes. The `file_processor` and `validate_wayland` suites came
  with the two bugs the December audit found, and the `open_app` suite grew
  from 8 to 17 with the rule that a terminal is never the one already open.
  The audio_devices suite was
  already there and was
  simply not counted; it
  grew by eight checks when the JACK rule arrived and by twenty-one more when
  the sound server's rules arrived — the route through the server, the null
  sink, the card the server owns, and the playback tap that is not a
  microphone. The `audio_output` suite came with the
  action that says where the voice goes and brings the sound back, and the
  `validate_accessibility` suite came with the rule that a validator does
  not change the person's work. The atspi suite counts
  31 or 36 depending on what is on the screen: its live part asks the
  accessibility bridge about the window in front, and a window with more
  controls publishes more of them. The harness's 176 are pytest, in the
  harness's own venv — see the testing instructions above for why they
  cannot live in the project's. Thirty of them are the flow's: the segments,
  the brake the flow engages and gives back, and the boundary that keeps the
  real brake of this desktop out of the tests. Four of them are the
  harness's own brakes: a dry run that changes nothing, a guarded tool that
  refuses, the refusal that names the brake, and the brake of somebody
  else left exactly as it was found.
- The suite used to carry one failure, and it was not "theirs": `core/_plugins_tests.py`
  failed "guarded and unguarded do not overlap", because
  `tools/extras_manifest.json` listed `shopping_list`, `spaced_repetition` and
  `water_reminder` in BOTH `guarded` and `unguarded`. The installed copies in
  `plugins/` carry `"guarded": True` and the manifest's own notes say the
  same, so the stale `unguarded` list was the wrong half — dropping those
  three names from it made the suite green.
- On a real desktop, `python tools/validate_computer_use.py` is the check that
  says whether the assistant can drive it: it opens an application through
  `actions/open_app.py`, closes it through `actions/computer_control.py`, and
  checks that the window appeared and went away. On this machine it reports
  **18 ok, 0 failed** — from the source tree and from the installed copy
  alike.
- `python tools/validate_accessibility.py` is the other one: it proves the
  assistant can act on a CONTROL BY NAME rather than on a coordinate. On
  this machine it reports **20 ok, 0 failed**.
- **A tap on the playback is not a microphone.** PipeWire publishes every
  stream's node and every sink's node as a JACK source, so one of them can be
  opened as a microphone — and what comes out is the music, not the room.
  Measured here: `"PipeWire ALSA [BestCine]/ALSA Playback [BestCine]"`
  measured 32767 (the music, at full scale) and `"Kuba Disco-78"` — the
  Bluetooth speaker's own sink node — measured the same, while the real
  microphone measured 10932. So `core/audio_devices.py:_is_a_playback_tap()`
  refuses them: a JACK device that names a playback, and a JACK device that
  carries the node id of a node the server does not publish as an input. The
  ids come from `pw-dump` (the whole graph in one JSON, about 20 ms), because
  `pactl` does not carry them.
- The **choice** of microphone is deliberately sensitive to the room, and the
  test says so instead of pretending otherwise: `_best_available()` picks
  another microphone when the default is deaf and another one hears, and
  gives the default back when the music starts and the default hears the
  music. A check that demanded the same choice twice used to fail about one
  time in three here — on the original code too — and it now asserts what is
  true instead: the microphone that is chosen opens, and it is not a tap.
- `python tools/validate_audio_output.py` proves the other half of the voice:
  the sound comes out. It writes a tone through the very device the project
  opens and measures it on the monitor of the sound server's sink. On this
  machine it reports **8 ok, 0 failed** — and it says so out loud when the
  server's default output is a hole where no sound can go.
- `actions/audio_output.py` is the way to reach that in words: `status` says
  where the sound is going, `repair` restarts the sound services the way
  Omarchy documents it — on a thread, so the conversation does not wait for
  it — and then says whether the sink came back. The repair is not this
  project's own: it calls `omarchy-restart-audio`, the command the Omarchy
  documentation names first, and it checks the sink afterwards instead of
  believing the command's exit code.
- Each module has a matching test file (`core/aec.py` → `core/_aec_tests.py`,
  `core/voiceid.py` → `core/_voice_tests.py`, `actions/computer_control.py` →
  `actions/_computer_control_tests.py`, `providers/` →
  `providers/_tests.py`). Add a `check()` for every new behaviour to the file
  that covers that module.
- The built-in agent **does** run these by itself: `detect_stack()` in
  `core/code_checks.py` recognises a script-style suite (a `*_tests.py` file
  with a `check()` helper) and runs it with the project's interpreter — the
  `unittest` command it would otherwise pick finds nothing here, and
  "no tests ran" used to be reported as a pass. A file inside a package is
  run as a module (`python -m core._thing_tests`), because running it as a
  path puts the package directory on `sys.path` instead of the project root.
- `core/code_checks.py` also imports changed modules and calls changed plugins
  on a worker thread with a Qt event loop (`core/_smoke_harness.py`) — the
  arrangement that exposes a plugin building widgets off the Qt thread.

## Version control and commits

- This workspace **is** a git repository: the history exists, the default
  branch is `main`, and `origin` points at `github.com/B0yZ4kr14/J4RV15` — the
  fork of `github.com/FatihMakes/Mark-LVII`. `upstream` points at the
  upstream, and `upstream/main` is fully merged: it is an ancestor of `main`,
  with no commit left outside. `.gitignore` and `.gitattributes` are in place
  and already exclude the keys, the memories, the generated reports and the
  cloud state — keep them that way.
- Commit `AGENTS.md` too — the file IS the agent-facing project definition,
  and a rule that only lives in one contributor's checkout is a rule that gets
  broken.
- Commit messages: one line, imperative, describing the change
  (`fix: negotiate the mic rate with the device`).
- Never commit keys, tokens, certificates, `config/api_keys.json`, the
  memories or `reports/`.

## The license, in two parts (`LICENSE`)

- This repository is a fork of Mark LX, and the upstream's license is
  **CC BY-NC 4.0**: attribution is due to FatihMakes, and commercial use of
  the inherited material is not permitted. That licence still governs
  everything this fork inherited.
- What this fork **wrote** — the J4RV15 rebrand, the native Wayland path,
  the three brakes, the JACK repair, the Hyprland playbook — is dedicated to
  the **public domain**, under the sovereignty declaration in `LICENSE`.
- A fork cannot hand a third party what the author did not hand over, so the
  two parts are separated by a line the git history already draws:
  `git log --follow -- <file>`. A file that is ours is public domain; a file
  that came from upstream is CC BY-NC 4.0.
- So: **do not restate the whole repository as public domain in a new file,
  a packaging script or a release note.** The inherited half is not ours to
  give away, and a claim that overstates it is worse than no claim.

## Security

- `config/api_keys.json` holds the user's keys and settings. Never write that
  file directly — go through `memory/config_manager.py`.
- `.gitignore` already excludes `config/api_keys.json`, `config/certs/`,
  `memory/long_term.json`, `memory/conversations/`, `providers/voices/`,
  `reports/`, `cloud_state/` and `.env*`. Keep it that way: never commit keys,
  tokens or certificates.
- Voiceprints, conversation history and the habit record stay on this machine
  in `memory/` — they are never part of an upload.
- A plugin that reads private data or acts on the computer must set
  `"guarded": True` in `PLUGIN` (see "Plugins" above).
- Background agents in `core/tasks/` get tools that observe, not tools that
  act (`core/tasks/tools.py`).

## General

- Never send a child process's output to `DEVNULL` without logging it, and
  never report success without checking that the thing actually happened.
- Settings and keys live in `config/api_keys.json` through
  `memory/config_manager.py`; never write that file directly.
- Keep to the libraries already in `requirements.txt`.
- **Never run a child process with a bare interpreter name.** `["python", …]`
  resolves against the PATH, and on this desktop that is the **system**
  interpreter: measured `/usr/bin/python` = **3.14.8**, while the project
  supports 3.11–3.13 and runs on **3.13.18** in its own venv, where numpy,
  sounddevice and google-genai are installed. So a script that imports numpy
  worked when the person ran it and **failed** through the tool with a
  `ModuleNotFoundError` that points at the script instead of at the real
  cause. Use **`sys.executable`** — the interpreter running *this* code. The
  same rule applies to `python3`, `sh` and `bash` when the project's own
  environment is what the child needs.
- **Never identify a window by a word in its title.** The compositor's title
  belongs to whatever the window is showing, and a browser tab carries the
  title of the page. Measured: `tools/validate_wayland.py` asked for a window
  whose title contained "J4RV15", matched a **Chromium tab showing this
  repository's own page**, and reported "the app is running" while the app was
  not running at all. A check that passes on the wrong window is worse than no
  check. Identify a window by its **class** (the app's own executable name) or
  by its **pid**, and when the answer is "not found", say what the compositor
  *does* have.
- **A terminal is never the one that is already open.** Everything else may be
  brought to the front when it is already running — there is only one of it.
  A terminal is a window onto a shell, and the open one may be running an
  editor, an `ssh` session, a build; whatever is typed into it goes into THAT
  program's standard input. Measured: "open the terminal" brought the terminal
  running this very session, and the command meant for the shell was typed
  into the **chat**. So `actions/open_app.py` starts a **new** terminal for a
  terminal, waits for it, raises it, and **checks that it is the window in
  front** (`core/screenview.py:active_window_pid()`, which — unlike
  `front_windows()` — counts the assistant's own windows) before answering.
  A command typed into the wrong window is worse than no terminal at all.

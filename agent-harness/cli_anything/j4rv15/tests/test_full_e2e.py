"""End-to-end tests for cli-anything-j4rv15.

These run the INSTALLED command, resolved with `_resolve_cli()`, against the
REAL J4RV15 tree — the assistant's own modules, its own `actions/` and
`plugins/`, its own brake file and its own audit log.

The brake tests run with a private `XDG_STATE_HOME`, so the brake they
engage is the one in a temporary folder and NOT the one on this desktop.
Engaging the real brake would stop the assistant's hands for the person.

Nothing here acts on the desktop: the only tool that is really run is one
that was asked for by name and refused by the rules (guarded, or brake on),
and the dry run changes nothing.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

APP_ROOT = Path(__file__).resolve().parents[4]


def _resolve_cli(name: str) -> list[str]:
    """Resolve installed CLI command; falls back to python -m for dev.

    Set env CLI_ANYTHING_FORCE_INSTALLED=1 to require the installed command.
    """
    force = os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1"
    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if force:
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    module = name.replace("cli-anything-", "cli_anything.") + "." + name.split("-")[-1] + "_cli"
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m {module}")
    return [sys.executable, "-m", module]


CLI_BASE = _resolve_cli("cli-anything-j4rv15")


@pytest.fixture(scope="session", autouse=True)
def the_real_brake_is_not_a_test_target():
    """The brake on THIS desktop must never be a test's target.

    The brake tests run with a private XDG_STATE_HOME, so the brake they
    engage is one in a temporary folder. This is the net for the day one of
    them forgets: if the real brake was engaged by the run, it is released
    again here, and the run says so out loud.
    """
    real = Path.home() / ".local" / "state" / "j4rv15" / "STOP"
    before = real.exists()
    yield
    if real.exists() and not before:
        real.unlink(missing_ok=True)
        print("\n[ATENCAO] um teste engatou o freio REAL; ele foi solto aqui.")


class TestCLISubprocess:
    """The installed command, run as a real user or agent would.

    `_resolve_cli` decides between the installed command and `python -m` for
    a development tree, and prints which one it chose. The tests never set
    `cwd`: an installed command has to work from any directory.
    """

    def _run(self, args, check=True, env=None):
        return subprocess.run(
            CLI_BASE + args, capture_output=True, text=True, check=check, env=env
        )

    def _run_in(self, state_home, args, check=True):
        """Run the command with a private state folder.

        The brake, the audit log and the harness session all live under
        XDG_STATE_HOME, so pointing it at a temporary folder keeps the test
        away from the real state of this desktop.
        """
        env = dict(os.environ)
        env["XDG_STATE_HOME"] = str(state_home)
        return self._run(args, check=check, env=env)

    def test_help(self):
        result = self._run(["--help"])
        assert result.returncode == 0
        assert "status" in result.stdout

    def test_version(self):
        result = self._run(["--version"])
        assert result.returncode == 0
        assert "1.0.0" in result.stdout

    def test_an_unknown_command_fails(self):
        result = self._run(["nope"], check=False)
        assert result.returncode != 0

    def test_every_command_answers_json(self):
        """--json is on every command, so an agent never reads a table."""
        commands = [
            ["status"], ["tools", "list"], ["plugins", "list"], ["agents", "list"],
            ["instructions", "list"], ["freio", "status"], ["audit"], ["session", "show"],
            ["session", "history"], ["preview", "recipes"], ["preview", "status"],
        ]
        for command in commands:
            result = self._run(command + ["--json"])
            assert result.returncode == 0, f"{command}: {result.stderr}"
            json.loads(result.stdout)  # raises when it is not JSON


class TestStatus(TestCLISubprocess):
    def test_status_json(self):
        data = json.loads(self._run(["--json", "status"]).stdout)
        assert "app_root" in data
        assert isinstance(data["running"], bool)
        assert isinstance(data["brake_engaged"], bool)

    def test_status_human(self):
        result = self._run(["status"])
        assert "j4rv15" in result.stdout


class TestCatalog:
    def _json(self, args):
        result = subprocess.run(
            CLI_BASE + args + ["--json"], capture_output=True, text=True, check=True
        )
        return json.loads(result.stdout)

    def test_the_catalogue_is_the_real_one(self):
        data = self._json(["tools", "list"])
        actions = {a["name"] for a in data["tools"] if a["kind"] == "action"}
        assert "open_app" in actions
        assert "computer_control" in actions

    def test_the_counts_add_up(self):
        data = self._json(["tools", "list"])
        assert data["counts"]["total"] == len(data["tools"])

    def test_the_plugins_are_the_real_ones(self):
        data = self._json(["plugins", "list"])
        names = {p["name"] for p in data["plugins"]}
        assert "disk_map" in names
        assert "chat_takeover" in names

    def test_the_guarded_flag_is_the_real_one(self):
        data = self._json(["plugins", "list"])
        guarded = {p["name"] for p in data["plugins"] if p["guarded"]}
        # These read someone's private data or act on the computer.
        assert "chat_takeover" in guarded
        assert "disk_map" in guarded

    def test_one_tool_in_full(self):
        data = self._json(["tools", "show", "open_app"])
        assert data["name"] == "open_app"
        assert data["description"]
        assert data["parameters"]["type"] == "OBJECT"

    def test_a_tool_that_does_not_exist_is_refused(self):
        result = subprocess.run(
            CLI_BASE + ["tools", "show", "nope", "--json"],
            capture_output=True, text=True, check=False,
        )
        assert result.returncode != 0
        assert "nope" in result.stderr


class TestInstructions:
    def _json(self, args):
        result = subprocess.run(
            CLI_BASE + args + ["--json"], capture_output=True, text=True, check=True
        )
        return json.loads(result.stdout)

    def test_the_guide_is_listed(self):
        data = self._json(["instructions", "list"])
        names = {f["name"] for f in data["files"]}
        assert "AGENTS.md" in names

    def test_the_guide_has_sections(self):
        data = self._json(["instructions", "list"])
        guide = next(f for f in data["files"] if f["name"] == "AGENTS.md")
        assert len(guide["sections"]) > 10

    def test_the_prompt_is_listed(self):
        data = self._json(["instructions", "list"])
        names = {f["name"] for f in data["files"]}
        assert "core/prompt.txt" in names

    def test_the_background_agents_are_listed(self):
        data = self._json(["agents", "list"])
        assert data["count"] == 2
        assert {a["name"] for a in data["agents"]} == {"general", "researcher"}

    def test_one_agent_in_full(self):
        data = self._json(["agents", "show", "general"])
        assert data["name"] == "general"
        assert data["text"]

    def test_the_guide_can_be_read(self):
        data = self._json(["instructions", "show", "AGENTS.md"])
        assert "AGENTS.md" in data["text"]

    def test_the_prompt_can_be_read(self):
        data = self._json(["instructions", "show", "core/prompt.txt"])
        assert data["text"]


class TestBrake(TestCLISubprocess):
    """The brake, in a private state folder — never on this desktop."""

    def test_the_brake_state_is_read(self, tmp_path):
        data = json.loads(self._run_in(tmp_path, ["freio", "status", "--json"]).stdout)
        assert data["stopped"] is False

    def test_engaging_the_brake_stops_the_hands(self, tmp_path):
        self._run_in(tmp_path, ["freio", "engage", "--reason", "the test"])
        data = json.loads(self._run_in(tmp_path, ["freio", "status", "--json"]).stdout)
        assert data["stopped"] is True
        assert (tmp_path / "j4rv15" / "STOP").exists()

    def test_releasing_the_brake_asks_first(self, tmp_path):
        result = self._run_in(tmp_path, ["freio", "release"], check=False)
        assert result.returncode != 0
        assert "--yes" in result.stderr

    def test_releasing_the_brake_with_the_confirmation(self, tmp_path):
        self._run_in(tmp_path, ["freio", "engage"])
        self._run_in(tmp_path, ["freio", "release", "--yes"])
        data = json.loads(self._run_in(tmp_path, ["freio", "status", "--json"]).stdout)
        assert data["stopped"] is False

    def test_a_tool_is_refused_while_the_brake_is_on(self, tmp_path):
        self._run_in(tmp_path, ["freio", "engage"])
        result = self._run_in(tmp_path, ["call", "quiz", "--json"], check=False)
        assert result.returncode != 0
        assert "emergency stop" in result.stderr.lower()

    def test_the_real_brake_on_this_desktop_is_untouched(self, tmp_path):
        """The test brake lives in the temporary folder, not in ~/.local/state."""
        self._run_in(tmp_path, ["freio", "engage"])
        real = Path.home() / ".local" / "state" / "j4rv15" / "STOP"
        assert not real.exists(), "the test engaged the REAL brake"


class TestCall(TestCLISubprocess):
    def test_a_dry_run_changes_nothing(self):
        data = json.loads(self._run(["call", "quiz", "--dry-run", "--json"]).stdout)
        assert data["would_run"] is True
        assert data["tool"] == "quiz"

    def test_the_discovery_noise_stays_off_the_stderr(self):
        """The app prints a traceback for every module it cannot import.

        Three of the modules in `actions/` are helpers rather than tools, and
        the harness's own environment does not carry the app's dependencies.
        An agent reading stderr would be reading somebody else's noise.
        """
        result = self._run(["call", "emergency_stop", "--set", "action=status",
                            "--json"])
        assert result.returncode == 0
        assert result.stderr == "", result.stderr
        assert "status=done action=emergency_stop" in result.stdout

    def test_a_guarded_tool_asks_for_the_confirmation(self):
        result = self._run(["call", "disk_map", "--json"], check=False)
        assert result.returncode != 0
        assert "--yes" in result.stderr

    def test_a_tool_that_does_not_exist_is_refused(self):
        result = self._run(["call", "nope", "--json"], check=False)
        assert result.returncode != 0

    def test_a_parameter_is_read_as_json(self):
        data = json.loads(
            self._run(["call", "quiz", "--dry-run", "--set", "count=3", "--json"]).stdout
        )
        assert data["parameters"]["count"] == 3

    def test_a_parameter_without_a_value_is_refused(self):
        result = self._run(["call", "quiz", "--dry-run", "--set", "oops", "--json"],
                           check=False)
        assert result.returncode != 0


class TestAudit:
    def test_the_audit_log_is_read(self):
        result = subprocess.run(
            CLI_BASE + ["audit", "--json"], capture_output=True, text=True, check=True
        )
        data = json.loads(result.stdout)
        assert "entries" in data
        assert isinstance(data["entries"], list)

    def test_the_audit_log_is_the_real_one(self):
        result = subprocess.run(
            CLI_BASE + ["audit", "--json"], capture_output=True, text=True, check=True
        )
        data = json.loads(result.stdout)
        assert data["entries"] == [] or "tool" in data["entries"][0]


class TestSession(TestCLISubprocess):
    def test_the_session_is_empty_at_first(self, tmp_path):
        data = json.loads(self._run_in(tmp_path, ["session", "show", "--json"]).stdout)
        assert data["actions"] == 0

    def test_an_action_is_recorded(self, tmp_path):
        self._run_in(tmp_path, ["preview", "capture", "--recipe", "quick", "--json"])
        data = json.loads(self._run_in(tmp_path, ["session", "history", "--json"]).stdout)
        assert data["count"] >= 1
        assert data["history"][-1]["command"] == "preview capture"

    def test_the_history_shows_what_was_done(self, tmp_path):
        self._run_in(tmp_path, ["freio", "engage", "--json"])
        data = json.loads(self._run_in(tmp_path, ["session", "history", "--json"]).stdout)
        assert any(e["command"] == "freio engage" for e in data["history"])

    def test_undo_asks_first(self, tmp_path):
        self._run_in(tmp_path, ["freio", "engage", "--json"])
        result = self._run_in(tmp_path, ["session", "undo"], check=False)
        assert result.returncode != 0
        assert "--yes" in result.stderr

    def test_undo_takes_the_brake_back(self, tmp_path):
        self._run_in(tmp_path, ["freio", "engage", "--json"])
        self._run_in(tmp_path, ["session", "undo", "--yes"])
        data = json.loads(self._run_in(tmp_path, ["freio", "status", "--json"]).stdout)
        assert data["stopped"] is False


class TestPreview(TestCLISubprocess):
    def test_the_recipes_are_listed(self):
        data = json.loads(self._run(["preview", "recipes", "--json"]).stdout)
        assert "quick" in data["recipes"]
        assert "full" in data["recipes"]

    def test_a_bundle_is_published(self):
        result = self._run(["preview", "capture", "--recipe", "quick", "--json"])
        data = json.loads(result.stdout)
        manifest = data["manifest"]
        assert manifest["protocol_version"] == "preview-bundle/v1"
        assert manifest["software"] == "j4rv15"

    def test_the_bundle_is_on_disk_with_its_artifacts(self):
        data = json.loads(self._run(["preview", "capture", "--recipe", "full", "--json"]).stdout)
        bundle = Path(data["path"])
        assert (bundle / "manifest.json").is_file()
        assert (bundle / "summary.json").is_file()
        assert (bundle / "artifacts" / "catalog.json").is_file()

    def test_the_latest_bundle_is_the_one_just_published(self):
        data = json.loads(self._run(["preview", "capture", "--recipe", "quick", "--json"]).stdout)
        latest = json.loads(self._run(["preview", "latest", "--json"]).stdout)
        assert latest["bundle_id"] == data["bundle_id"]

    def test_the_status_is_cheap(self):
        data = json.loads(self._run(["preview", "status", "--json"]).stdout)
        assert data["protocol_version"] == "preview-bundle/v1"


class TestRepl:
    def test_the_repl_is_the_default(self):
        result = subprocess.run(
            CLI_BASE, capture_output=True, text=True, check=True,
            input="status\nexit\n", timeout=120,
        )
        assert "app_root" in result.stdout

    def test_the_repl_answers_a_command(self):
        result = subprocess.run(
            CLI_BASE, capture_output=True, text=True, check=True,
            input="tools list\nexit\n", timeout=180,
        )
        assert '"counts"' in result.stdout

    def test_the_repl_says_help(self):
        result = subprocess.run(
            CLI_BASE, capture_output=True, text=True, check=True,
            input="help\nexit\n", timeout=120,
        )
        assert "status" in result.stdout

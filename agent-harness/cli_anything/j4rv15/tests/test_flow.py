"""Tests for the flow — one complete pass through the assistant.

Two halves. The unit half needs no assistant at all: the shape of the report,
the reading of a REPL's output, the refusal to invent a segment. The
end-to-end half runs the REAL command against the REAL J4RV15 tree — the
assistant's own modules, its own action registry, its own brake file.

THE BRAKE IS NEVER A TEST TARGET
    Every test that engages the brake runs with a private `XDG_STATE_HOME`,
    so the brake it engages is one in a temporary folder. The brake on this
    desktop belongs to the person in front of it: engaging it would stop the
    assistant's hands for them.

NOTHING HERE ACTS ON THE DESKTOP
    The flow's own brake segment writes one file — the brake's file — and
    takes it off again before it returns. No window is closed, no key is
    pressed, no pointer moves.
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

from cli_anything.j4rv15.core import flow  # noqa: E402
from cli_anything.j4rv15.core.catalog import load_catalog  # noqa: E402
from cli_anything.j4rv15.utils import j4rv15_backend  # noqa: E402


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

    The net for the day one of these forgets: if the real brake was engaged
    by the run, it is released again here, and the run says so out loud.
    """
    real = Path.home() / ".local" / "state" / "j4rv15" / "STOP"
    before = real.exists()
    yield
    if real.exists() and not before:
        real.unlink(missing_ok=True)
        print("\n[ATENCAO] um teste engatou o freio REAL; ele foi solto aqui.")


def _run_in(state_home: Path, args: list[str], check: bool = True):
    """The command, with a private state folder."""
    env = dict(os.environ)
    env["XDG_STATE_HOME"] = str(state_home)
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True,
                          check=check, env=env)


# ─────────────────────────────────────────────────────────────────────────────
#  Unit
# ─────────────────────────────────────────────────────────────────────────────
class TestTheShapeOfTheFlow:
    def test_the_segments_are_the_ones_that_were_planned(self):
        assert flow.segment_names() == [
            "estado", "catalogo", "chamada_guidata", "freio", "repl",
        ]

    def test_every_segment_says_what_it_proves(self):
        for segment in flow.SEGMENTS:
            assert segment["name"]
            assert segment["title"]
            assert segment["proves"]

    def test_an_unknown_segment_is_refused(self):
        with pytest.raises(j4rv15_backend.AppError) as caught:
            flow.run_flow(app_root=APP_ROOT, segments=["nope"])
        assert "nope" in str(caught.value)

    def test_the_repl_script_never_touches_the_brake(self):
        """The brake segment owns the brake; the REPL only looks at it."""
        assert not any("freio engage" in line for line in flow.REPL_SCRIPT)
        assert any("freio status" in line for line in flow.REPL_SCRIPT)


class TestReadingTheRepl:
    def test_the_first_json_object_is_found(self):
        text = 'noise {\n  "a": 1\n}\nmore noise {"b": 2}'
        assert flow._first_json(text) == {"a": 1}

    def test_text_without_json_gives_nothing(self):
        assert flow._first_json("just words") is None

    def test_broken_json_gives_nothing(self):
        assert flow._first_json('{"a": ') is None

    def test_the_output_is_split_by_the_prompt(self):
        from cli_anything.j4rv15.utils.repl_skin import ReplSkin

        prompt = ReplSkin("j4rv15").prompt()
        text = f"banner{prompt}first{prompt}second"
        assert flow._split_repl(text) == ["first", "second"]

    def test_output_without_a_prompt_is_kept_whole(self):
        assert flow._split_repl("nothing here") == ["nothing here"]


class TestTheBrakeFile:
    def test_the_payload_is_read(self, tmp_path):
        path = tmp_path / "STOP"
        path.write_text(json.dumps({"reason": "because"}), encoding="utf-8")
        assert flow._read_payload(path)["reason"] == "because"

    def test_a_missing_file_has_no_payload(self, tmp_path):
        assert flow._read_payload(tmp_path / "STOP") == {}

    def test_a_file_without_json_keeps_its_text(self, tmp_path):
        path = tmp_path / "STOP"
        path.write_text("just a touch", encoding="utf-8")
        assert flow._read_payload(path) == {"raw": "just a touch"}


# ─────────────────────────────────────────────────────────────────────────────
#  End to end, against the real assistant
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def report(tmp_path_factory):
    """One real pass of the flow, and the private state folder it ran in."""
    state = tmp_path_factory.mktemp("flow-state")
    finished = _run_in(state, ["--json", "flow", "run"])
    return json.loads(finished.stdout), state


class TestTheFlowAgainstTheRealAssistant:
    def test_the_answer_is_json_and_nothing_else(self, report):
        data, _ = report
        assert data["flow"] == "j4rv15"
        assert isinstance(data["segments"], list)

    def test_every_segment_ran_and_held(self, report):
        data, _ = report
        assert [item["segment"] for item in data["segments"]] == flow.segment_names()
        for item in data["segments"]:
            assert item["status"] == "ok", f"{item['segment']}: {item['detail']}"
        assert data["ok"] is True

    def test_the_assistant_tree_is_the_real_one(self, report):
        data, _ = report
        assert data["app_root"] == str(APP_ROOT)
        estado = data["segments"][0]
        assert estado["evidence"]["app_root"] == str(APP_ROOT)

    def test_the_catalogue_counts_the_real_tools(self, report):
        data, _ = report
        evidence = data["segments"][1]["evidence"]
        # The numbers are the APP's own, read from the real tree. A tool
        # added or removed moves them, and the harness has to follow: the
        # count was 26 actions until the "undo" tool arrived, and the
        # number in this test was the only thing that noticed.
        counts = load_catalog(APP_ROOT)["counts"]
        assert evidence["actions"] == counts["actions"]
        assert evidence["plugins"] == counts["plugins"]
        assert evidence["total_tools"] == counts["total"]
        assert evidence["guarded_plugins"] == counts["guarded"]
        # ...and the catalogue is not empty. A tree the harness cannot read
        # would report zero of everything and still agree with itself, so
        # the floor is what catches that.
        assert counts["actions"] >= 20, counts
        assert counts["plugins"] >= 30, counts
        assert counts["total"] == counts["actions"] + counts["plugins"]

    def test_the_guided_call_answered_in_the_assistant_vocabulary(self, report):
        data, _ = report
        evidence = data["segments"][2]["evidence"]
        assert evidence["tool"] == "emergency_stop"
        assert evidence["accepted_actions"] == ["stop", "resume", "status"]
        assert evidence["answer"].startswith("status=done action=emergency_stop")

    def test_the_dry_run_changed_nothing(self, report):
        """The dry run of the brake itself: it says it would, and it did not."""
        data, _ = report
        evidence = data["segments"][2]["evidence"]
        dry = evidence["dry_run"]
        assert dry["exit_code"] == 0
        assert '"would_run": true' in dry["stdout"]
        assert evidence["brake_after_dry_run"]["stopped"] is False

    def test_a_guarded_tool_refuses_without_the_confirmation(self, report):
        data, _ = report
        refusal = data["segments"][2]["evidence"]["guarded_refusal"]
        assert refusal["exit_code"] != 0
        assert "--yes" in refusal["stderr"]

    def test_the_brake_was_engaged_and_taken_off_again(self, report):
        data, state = report
        evidence = data["segments"][3]["evidence"]
        assert evidence["was_free"] is True
        assert evidence["stopped_while_engaged"] is True
        assert evidence["released"] is True
        assert evidence["stopped_after_release"] is False
        assert not (state / "j4rv15" / "STOP").exists()

    def test_the_brake_refused_a_second_action(self, report):
        data, _ = report
        refusal = data["segments"][3]["evidence"]["call_while_engaged"]
        assert refusal["exit_code"] != 0
        assert "emergency stop is engaged" in refusal["stderr"]

    def test_the_release_could_not_be_forged(self, report):
        data, _ = report
        resume = data["segments"][3]["evidence"]["resume_while_engaged"]
        assert resume["still_stopped"] is True
        assert "interface is not available" in resume["answer"]
        # Nothing was parked on a screen: the harness has no interface, so the
        # action refused instead of asking.
        assert resume["confirmation_withdrawn"] is False

    def test_the_repl_answered_every_question(self, report):
        data, _ = report
        evidence = data["segments"][4]["evidence"]
        assert evidence["answered"] == evidence["asked"] == 4
        assert evidence["exit_code"] == 0
        commands = [item["command"] for item in evidence["answers"]]
        assert commands == ["status", "tools list --kind action",
                            "freio status", "call emergency_stop --set action=status"]

    def test_the_repl_answers_were_readable_json(self, report):
        data, _ = report
        for item in data["segments"][4]["evidence"]["answers"]:
            assert isinstance(item["answer"], dict), item["command"]

    def test_the_brake_is_off_afterwards(self, report):
        data, _ = report
        assert data["brake_after"]["stopped"] is False


class TestTheFlowDoesNotTouchThisDesktop:
    def test_the_real_brake_is_the_same_after_the_run(self, tmp_path):
        real = Path.home() / ".local" / "state" / "j4rv15" / "STOP"
        before = real.exists()
        _run_in(tmp_path, ["--json", "flow", "run"])
        assert real.exists() == before

    def test_only_the_asked_segments_run(self, tmp_path):
        finished = _run_in(tmp_path, ["--json", "flow", "run",
                                     "--segment", "estado"])
        data = json.loads(finished.stdout)
        assert [item["segment"] for item in data["segments"]] == ["estado"]
        assert data["ok"] is True

    def test_the_flow_can_be_run_twice_in_a_row(self, tmp_path):
        """The brake is given back, so the second pass finds it free again."""
        first = json.loads(_run_in(tmp_path, ["--json", "flow", "run"]).stdout)
        second = json.loads(_run_in(tmp_path, ["--json", "flow", "run"]).stdout)
        assert first["ok"] and second["ok"]
        assert second["segments"][3]["evidence"]["was_free"] is True

    def test_the_segments_are_in_the_session_history(self, tmp_path):
        """An agent that asks "what did you do?" gets the segments."""
        _run_in(tmp_path, ["--json", "flow", "run"])
        history = json.loads(_run_in(tmp_path, ["--json", "session", "history"]).stdout)
        commands = [entry["command"] for entry in history["history"]]
        for name in flow.segment_names():
            assert f"flow {name}" in commands

    def test_a_brake_that_somebody_else_engaged_is_left_alone(self, tmp_path):
        """The brake the flow did not put on, the flow does not take off."""
        state = tmp_path / "j4rv15"
        state.mkdir(parents=True)
        stop = state / "STOP"
        stop.write_text(json.dumps({"reason": "outro"}), encoding="utf-8")

        data = json.loads(_run_in(tmp_path, ["--json", "flow", "run"]).stdout)
        freio = next(item for item in data["segments"] if item["segment"] == "freio")
        assert freio["status"] == "skipped"
        assert stop.exists(), "the flow took off a brake it did not put on"
        # And the rest of the flow still ran: the brake refusing everything
        # is the brake working, not the flow failing.
        assert data["ok"] is True


class TestTheFlowCommands:
    def test_the_segments_can_be_listed(self):
        finished = _run_in(Path(os.environ.get("XDG_STATE_HOME", "/tmp")),
                           ["--json", "flow", "list"])
        data = json.loads(finished.stdout)
        assert [item["name"] for item in data["segments"]] == flow.segment_names()

    def test_the_human_view_names_the_segments(self, tmp_path):
        finished = _run_in(tmp_path, ["flow", "run", "--segment", "estado"])
        assert "estado" in finished.stdout


class TestTheAssistantsOwnInterpreter:
    """An action the harness cannot import is run where the app runs it."""

    def test_the_bridge_answers_from_the_apps_interpreter(self):
        backend = j4rv15_backend.Backend(APP_ROOT)
        answer = backend._run_in_app("emergency_stop", {"action": "status"})
        assert answer.startswith("status=done action=emergency_stop")

    def test_the_bridge_says_so_when_there_is_no_interpreter(self, monkeypatch):
        backend = j4rv15_backend.Backend(APP_ROOT)
        monkeypatch.setattr(backend, "app_python", lambda: None)
        answer = backend._run_in_app("emergency_stop", {"action": "status"})
        assert "not available" in answer

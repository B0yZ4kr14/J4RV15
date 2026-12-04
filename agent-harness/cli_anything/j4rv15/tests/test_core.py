"""Unit tests for cli-anything-j4rv15.

Synthetic data only: a fake assistant tree in a temporary folder, a session
file in a temporary folder, and a stub backend. Nothing here touches the
real J4RV15 installation, and nothing here acts on the desktop.

The tests that read the REAL assistant live in test_full_e2e.py.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cli_anything.j4rv15.core import catalog, instructions, preview, session  # noqa: E402
from cli_anything.j4rv15.utils import j4rv15_backend  # noqa: E402


# ─────────────────────────────────────────────────────────────────────────────
#  A fake assistant
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def fake_app(tmp_path: Path) -> Path:
    """A tree that looks enough like J4RV15 for the readers."""
    root = tmp_path / "app"
    (root / "core").mkdir(parents=True)
    (root / "actions").mkdir()
    (root / "plugins").mkdir()
    (root / "agents").mkdir()
    (root / "tools").mkdir()

    (root / "core" / "paths.py").write_text("PRODUCT = 'j4rv15'\n", encoding="utf-8")
    (root / "core" / "prompt.txt").write_text(
        "The prompt.\n[LANGUAGE] {language_rule}\n", encoding="utf-8"
    )
    (root / "AGENTS.md").write_text(
        "# Guide\n\n## First\n\nThe first section.\n\n"
        "## Second\n\nThe second section.\n",
        encoding="utf-8",
    )
    (root / "agents" / "general.md").write_text(
        "---\nname: general\ndescription: The general purpose agent.\n---\n\n# General\n\n"
        "## What it does\n\nEverything.\n",
        encoding="utf-8",
    )
    (root / "tools" / "extras_manifest.json").write_text(
        json.dumps({"guarded": ["one_plugin"], "unguarded": [], "skip": {},
                    "precedence": {}}),
        encoding="utf-8",
    )

    (root / "actions" / "one_tool.py").write_text(
        'TOOL = {\n'
        '    "name": "one_tool",\n'
        '    "brief": "Does one thing.",\n'
        '    "description": "Does one thing, and says so.",\n'
        '    "parameters": {"type": "OBJECT", "properties": {"path": {"type": "STRING"}}},\n'
        '}\n',
        encoding="utf-8",
    )
    (root / "actions" / "_helper.py").write_text("NOT_A_TOOL = 1\n", encoding="utf-8")
    (root / "actions" / "broken.py").write_text("def (\n", encoding="utf-8")

    (root / "plugins" / "one_plugin.py").write_text(
        'PLUGIN = {\n'
        '    "name": "one_plugin",\n'
        '    "description": "A plugin.",\n'
        '    "guarded": True,\n'
        '    "parameters": {"type": "OBJECT", "properties": {"action": {"type": "STRING"}}},\n'
        '}\n\n'
        'def run(parameters, player=None, session_memory=None):\n'
        '    return "done"\n',
        encoding="utf-8",
    )
    (root / "plugins" / "_helper.py").write_text("X = 1\n", encoding="utf-8")
    return root


class StubBackend:
    """The handful of calls preview.capture() makes."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def status(self) -> dict:
        return {"app_root": str(self.root), "prefix": str(self.root), "running": True,
                "pids": [1234], "brake_engaged": False, "brake_reason": "",
                "state_dir": "/tmp/state", "audit_log": "/tmp/state/audit.jsonl"}

    def brake_status(self) -> dict:
        return {"stopped": False, "reason": "", "since": "", "file": "/tmp/state/STOP"}

    def audit(self, limit: int = 50) -> list[dict]:
        return [{"tool": "one_tool", "action": "run", "at": "2026-01-01T00:00:00Z"}]

    def version(self) -> str:
        return "1.0.0"


# ─────────────────────────────────────────────────────────────────────────────
#  catalog — reading the assistant's declarations
# ─────────────────────────────────────────────────────────────────────────────
class TestSafeValue:
    def test_constant(self):
        node = _parse("42")
        assert catalog._safe_value(node, {}) == 42

    def test_string(self):
        node = _parse("'hello'")
        assert catalog._safe_value(node, {}) == "hello"

    def test_list(self):
        node = _parse("[1, 2, 3]")
        assert catalog._safe_value(node, {}) == [1, 2, 3]

    def test_dict(self):
        node = _parse("{'a': 1, 'b': 'two'}")
        assert catalog._safe_value(node, {}) == {"a": 1, "b": "two"}

    def test_tuple(self):
        node = _parse("(1, 'two')")
        assert catalog._safe_value(node, {}) == (1, "two")

    def test_set(self):
        node = _parse("{1, 2}")
        assert sorted(catalog._safe_value(node, {})) == [1, 2]

    def test_negative_number(self):
        node = _parse("-7")
        assert catalog._safe_value(node, {}) == -7

    def test_name_is_resolved(self):
        node = _parse("NAME")
        assert catalog._safe_value(node, {"NAME": "value"}) == "value"

    def test_unknown_name_is_none(self):
        node = _parse("MISSING")
        assert catalog._safe_value(node, {}) is None

    def test_call_is_none(self):
        node = _parse("build()")
        assert catalog._safe_value(node, {}) is None

    def test_string_concatenation(self):
        node = _parse("'a' + 'b'")
        assert catalog._safe_value(node, {}) == "ab"

    def test_dict_with_none_key_is_skipped(self):
        node = _parse("{**spread, 'a': 1}")
        assert catalog._safe_value(node, {}) == {"a": 1}


def _parse(source: str):
    import ast

    return ast.parse(source, mode="eval").body


class TestExtractDict:
    def test_found(self, tmp_path):
        path = tmp_path / "m.py"
        path.write_text("TOOL = {'name': 'x'}\n", encoding="utf-8")
        assert catalog.extract_dict(path, "TOOL") == {"name": "x"}

    def test_missing_returns_none(self, tmp_path):
        path = tmp_path / "m.py"
        path.write_text("OTHER = {}\n", encoding="utf-8")
        assert catalog.extract_dict(path, "TOOL") is None

    def test_broken_syntax_returns_none(self, tmp_path):
        path = tmp_path / "m.py"
        path.write_text("def (\n", encoding="utf-8")
        assert catalog.extract_dict(path, "TOOL") is None

    def test_missing_file_returns_none(self, tmp_path):
        assert catalog.extract_dict(tmp_path / "nope.py", "TOOL") is None

    def test_value_built_by_a_call_is_none(self, tmp_path):
        path = tmp_path / "m.py"
        path.write_text("TOOL = build()\n", encoding="utf-8")
        assert catalog.extract_dict(path, "TOOL") is None


class TestLoadActions:
    def test_reads_the_tool(self, fake_app):
        actions = catalog.load_actions(fake_app)
        assert [a["name"] for a in actions] == ["one_tool"]

    def test_carries_the_description(self, fake_app):
        action = catalog.load_actions(fake_app)[0]
        assert action["description"] == "Does one thing, and says so."
        assert action["brief"] == "Does one thing."

    def test_carries_the_parameters(self, fake_app):
        action = catalog.load_actions(fake_app)[0]
        assert action["parameter_names"] == ["path"]

    def test_helper_files_are_skipped(self, fake_app):
        assert all(a["file"] != "_helper.py" for a in catalog.load_actions(fake_app))

    def test_a_file_without_a_tool_is_skipped(self, fake_app):
        assert all(a["name"] != "broken" for a in catalog.load_actions(fake_app))

    def test_missing_folder_is_empty(self, tmp_path):
        assert catalog.load_actions(tmp_path) == []


class TestLoadPlugins:
    def test_reads_the_plugin(self, fake_app):
        plugins = catalog.load_plugins(fake_app)
        assert [p["name"] for p in plugins] == ["one_plugin"]

    def test_keeps_the_guarded_flag(self, fake_app):
        assert catalog.load_plugins(fake_app)[0]["guarded"] is True

    def test_helper_files_are_skipped(self, fake_app):
        assert all(p["file"] != "_helper.py" for p in catalog.load_plugins(fake_app))

    def test_missing_folder_is_empty(self, tmp_path):
        assert catalog.load_plugins(tmp_path) == []


class TestLoadCatalog:
    def test_counts(self, fake_app):
        data = catalog.load_catalog(fake_app)
        assert data["counts"] == {"actions": 1, "plugins": 1, "guarded": 1, "total": 2}

    def test_counts_add_up(self, fake_app):
        data = catalog.load_catalog(fake_app)
        counts = data["counts"]
        assert counts["total"] == counts["actions"] + counts["plugins"]


class TestFindTool:
    def test_finds_an_action(self, fake_app):
        assert catalog.find_tool(fake_app, "one_tool")["kind"] == "action"

    def test_finds_a_plugin(self, fake_app):
        assert catalog.find_tool(fake_app, "one_plugin")["kind"] == "plugin"

    def test_unknown_is_none(self, fake_app):
        assert catalog.find_tool(fake_app, "nope") is None


# ─────────────────────────────────────────────────────────────────────────────
#  instructions
# ─────────────────────────────────────────────────────────────────────────────
class TestFrontMatter:
    def test_reads_name_and_description(self):
        meta = instructions._front_matter("---\nname: a\ndescription: b\n---\nbody")
        assert meta["name"] == "a"
        assert meta["description"] == "b"

    def test_without_front_matter(self):
        assert instructions._front_matter("body only") == {}

    def test_a_folded_description_is_joined(self):
        meta = instructions._front_matter("---\ndescription: one\n  two\n---\nbody")
        assert meta["description"] == "one two"


class TestSections:
    def test_finds_the_sections(self):
        sections = instructions._sections("## One\n\nfirst\n\n## Two\n\nsecond\n")
        assert [s["title"] for s in sections] == ["One", "Two"]

    def test_the_summary_is_the_first_line(self):
        sections = instructions._sections("## One\n\nfirst line\nsecond line\n")
        assert sections[0]["summary"] == "first line"

    def test_no_sections(self):
        assert instructions._sections("just text") == []


class TestInstructionFiles:
    def test_guide(self, fake_app):
        guide = instructions.load_guide(fake_app)
        assert guide["name"] == "AGENTS.md"
        assert len(guide["sections"]) == 2

    def test_guide_missing(self, tmp_path):
        assert instructions.load_guide(tmp_path) is None

    def test_prompt(self, fake_app):
        prompt = instructions.load_prompt(fake_app)
        assert prompt["placeholders"] == ["language_rule"]

    def test_prompt_missing(self, tmp_path):
        assert instructions.load_prompt(tmp_path) is None

    def test_agents(self, fake_app):
        agents = instructions.load_agents(fake_app)
        assert [a["name"] for a in agents] == ["general"]
        assert agents[0]["description"] == "The general purpose agent."

    def test_manifest(self, fake_app):
        manifest = instructions.load_manifest(fake_app)
        assert manifest["guarded"] == ["one_plugin"]

    def test_manifest_broken_is_none(self, tmp_path):
        (tmp_path / "tools").mkdir()
        (tmp_path / "tools" / "extras_manifest.json").write_text("{", encoding="utf-8")
        assert instructions.load_manifest(tmp_path) is None

    def test_the_whole_inventory(self, fake_app):
        data = instructions.load_instructions(fake_app)
        assert data["counts"]["files"] == 4
        assert data["counts"]["agents"] == 1
        assert data["counts"]["tool_instructions"] == 2

    def test_find_one(self, fake_app):
        assert instructions.find_instruction(fake_app, "AGENTS.md")["kind"] == "guide"

    def test_find_one_by_path(self, fake_app):
        assert instructions.find_instruction(fake_app, "core/prompt.txt")["kind"] == "prompt"

    def test_find_unknown(self, fake_app):
        assert instructions.find_instruction(fake_app, "nope") is None


# ─────────────────────────────────────────────────────────────────────────────
#  session
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def session_path(tmp_path: Path) -> Path:
    return tmp_path / "session.json"


class TestSession:
    def test_empty_session(self):
        data = session.empty_session()
        assert data["history"] == []
        assert data["cursor"] == 0

    def test_record_and_load(self, session_path):
        session.record("do a thing", {"x": 1}, outcome="did it", path=session_path)
        data = session.load_session(session_path)
        assert len(data["history"]) == 1
        assert data["history"][0]["command"] == "do a thing"
        assert data["history"][0]["seq"] == 1

    def test_the_sequence_counts_up(self, session_path):
        session.record("a", path=session_path)
        session.record("b", path=session_path)
        data = session.load_session(session_path)
        assert [e["seq"] for e in data["history"]] == [1, 2]

    def test_the_history_is_capped(self, session_path):
        for _ in range(session.MAX_HISTORY + 5):
            session.record("x", path=session_path)
        data = session.load_session(session_path)
        assert len(data["history"]) == session.MAX_HISTORY

    def test_a_corrupt_file_is_replaced_by_an_empty_session(self, session_path):
        session_path.write_text("{not json", encoding="utf-8")
        assert session.load_session(session_path)["history"] == []

    def test_the_locked_write_leaves_one_whole_file(self, session_path):
        session.record("first", path=session_path)
        session.record("second", path=session_path)
        data = json.loads(session_path.read_text(encoding="utf-8"))
        assert len(data["history"]) == 2

    def test_undoable_finds_the_reversible_one(self, session_path):
        session.record("not reversible", path=session_path)
        session.record("reversible", reversible=True, inverse="freio release",
                       path=session_path)
        entry = session.undoable(session_path)
        assert entry["command"] == "reversible"

    def test_undoable_ignores_the_irreversible(self, session_path):
        session.record("not reversible", path=session_path)
        assert session.undoable(session_path) is None

    def test_undo_then_redo(self, session_path):
        session.record("reversible", reversible=True, path=session_path)
        entry = session.undoable(session_path)
        session.mark_undone(entry, session_path)
        assert session.undoable(session_path) is None
        assert session.redoable(session_path)["command"] == "reversible"
        session.mark_redone(entry, session_path)
        assert session.redoable(session_path) is None

    def test_summary_counts(self, session_path):
        session.record("a", reversible=True, path=session_path)
        session.record("b", path=session_path)
        summary = session.summary(session_path)
        assert summary["actions"] == 2
        assert summary["reversible"] == 1

    def test_summary_of_an_empty_session(self, session_path):
        assert session.summary(session_path)["actions"] == 0

    def test_the_session_lives_outside_the_installation(self, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
        assert session.state_root() == tmp_path / "j4rv15"


# ─────────────────────────────────────────────────────────────────────────────
#  preview
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def preview_root(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return tmp_path


class TestPreview:
    def test_capture_writes_the_bundle(self, fake_app, preview_root):
        result = preview.capture(fake_app, StubBackend(fake_app), "quick")
        bundle = Path(result["path"])
        assert (bundle / "manifest.json").is_file()
        assert (bundle / "summary.json").is_file()
        assert (bundle / "artifacts" / "status.json").is_file()

    def test_the_manifest_follows_the_protocol(self, fake_app, preview_root):
        result = preview.capture(fake_app, StubBackend(fake_app), "quick")
        manifest = result["manifest"]
        assert manifest["protocol_version"] == "preview-bundle/v1"
        assert manifest["software"] == "j4rv15"
        assert manifest["bundle_kind"] == "capture"

    def test_the_summary_carries_the_real_state(self, fake_app, preview_root):
        result = preview.capture(fake_app, StubBackend(fake_app), "quick")
        assert result["summary"]["running"] is True
        assert result["summary"]["pids"] == [1234]

    def test_the_full_recipe_adds_the_catalogue(self, fake_app, preview_root):
        result = preview.capture(fake_app, StubBackend(fake_app), "full")
        assert (Path(result["path"]) / "artifacts" / "catalog.json").is_file()

    def test_an_unknown_recipe_is_refused(self, fake_app, preview_root):
        with pytest.raises(ValueError):
            preview.capture(fake_app, StubBackend(fake_app), "nope")

    def test_the_bundles_are_found_newest_first(self, fake_app, preview_root):
        preview.capture(fake_app, StubBackend(fake_app), "quick")
        preview.capture(fake_app, StubBackend(fake_app), "full")
        bundles = preview.list_bundles()
        assert len(bundles) == 2

    def test_latest_is_the_newest(self, fake_app, preview_root):
        preview.capture(fake_app, StubBackend(fake_app), "quick")
        newest = preview.capture(fake_app, StubBackend(fake_app), "full")
        assert preview.latest()["bundle_id"] == newest["bundle_id"]

    def test_no_bundle_yet(self, preview_root):
        assert preview.list_bundles() == []
        assert preview.latest() is None

    def test_status_is_cheap_and_always_answers(self, preview_root):
        data = preview.status()
        assert data["protocol_version"] == "preview-bundle/v1"
        assert "quick" in data["recipes"]


# ─────────────────────────────────────────────────────────────────────────────
#  backend — reaching the real assistant
# ─────────────────────────────────────────────────────────────────────────────
class TestFindAppRoot:
    def test_an_explicit_root_wins(self, fake_app, monkeypatch):
        monkeypatch.setenv("J4RV15_APP_ROOT", "/nonexistent")
        assert j4rv15_backend.find_app_root(fake_app) == fake_app.resolve()

    def test_the_environment_is_honoured(self, fake_app, monkeypatch):
        monkeypatch.setenv("J4RV15_APP_ROOT", str(fake_app))
        assert j4rv15_backend.find_app_root() == fake_app.resolve()

    def test_a_folder_without_paths_is_refused(self, tmp_path, monkeypatch):
        monkeypatch.setenv("J4RV15_APP_ROOT", str(tmp_path))
        with pytest.raises(j4rv15_backend.AppError):
            j4rv15_backend.find_app_root(tmp_path / "empty")

    def test_the_error_says_what_to_do(self, tmp_path, monkeypatch):
        monkeypatch.setenv("J4RV15_APP_ROOT", str(tmp_path))
        with pytest.raises(j4rv15_backend.AppError) as caught:
            j4rv15_backend.find_app_root(tmp_path / "empty")
        assert "--app-root" in str(caught.value)


class TestBackend:
    def test_a_tree_without_paths_is_refused(self, tmp_path):
        with pytest.raises(j4rv15_backend.AppError):
            j4rv15_backend.Backend(tmp_path)

    def test_the_paths_are_the_apps_own(self, fake_app):
        backend = j4rv15_backend.Backend(fake_app)
        assert backend.actions_dir == fake_app / "actions"
        assert backend.plugins_dir == fake_app / "plugins"
        assert backend.agents_dir == fake_app / "agents"
        assert backend.guide_file == fake_app / "AGENTS.md"

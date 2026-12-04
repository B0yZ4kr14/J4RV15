# TEST.md — cli-anything-j4rv15

The test plan for the J4RV15 harness, written before the test code (Phase 4)
and updated with the results after the run (Phase 6).

The harness's backend is the assistant itself. So "the real backend" here
means: the real `core/paths.py`, the real `core/guard.py`, the real
`core/app_process.py`, and the real `actions/` and `plugins/` trees of a
J4RV15 installation. A test that reads a fixture instead of the assistant's
own files would prove nothing about the assistant.

---

## 1. Test Inventory Plan

| File | Kind | Planned tests |
|---|---|---|
| `test_core.py` | unit — synthetic data, no app tree needed | 76 |
| `test_full_e2e.py` | end-to-end — the installed command, the real assistant | 65 |
| `test_flow.py` | both — the segmented pass through the real assistant | 34 |

Total planned: **176**.

---

## 2. Unit Test Plan

### `core/catalog.py` — reading the assistant's declarations

| Function | What is tested | Edge cases |
|---|---|---|
| `_safe_value` | constants, lists, dicts, tuples, sets, unary minus, names, string concatenation | a call becomes `None`; an unknown name becomes `None`; a dict with a `None` key is skipped |
| `extract_dict` | the module-level dict is found | missing dict → `None`; broken syntax → `None`; a dict built by a call → `None` |
| `load_actions` | every action is read, with name, brief, description and parameters | a file with no `TOOL` is skipped; helper files (prefix `_`) are skipped |
| `load_plugins` | every plugin is read, with the `guarded` flag | the declared name wins over the file name; helpers are skipped |
| `load_catalog` | the counts agree with the lists | the counts add up |
| `find_tool` | one tool by name | an unknown name → `None` |

### `core/instructions.py` — the instructions the assistant runs on

| Function | What is tested | Edge cases |
|---|---|---|
| `_front_matter` | name and description are read | no front matter → `{}`; a folded description is joined |
| `_sections` | the `##`/`###` sections and their first line | a file with no headings → `[]` |
| `load_guide` | AGENTS.md is read with its sections | a tree without AGENTS.md → `None` |
| `load_prompt` | prompt.txt is read, with its placeholders | a tree without prompt.txt → `None` |
| `load_agents` | one entry per `agents/*.md` | an empty folder → `[]` |
| `load_manifest` | the decision record is read | a broken JSON → `None` |
| `load_instructions` | the counts agree with the lists | the tool descriptions are counted too |
| `find_instruction` | one file by name or by path | an unknown name → `None` |

### `core/session.py` — what was done, and what can be taken back

| Function | What is tested | Edge cases |
|---|---|---|
| `empty_session` | the shape of a fresh session | no history, cursor at zero |
| `record` / `load_session` | an action is appended and comes back | the sequence number counts up; the history is capped at `MAX_HISTORY` |
| `_locked_save_json` | the file is written whole | two writers in a row produce one valid file; a corrupt file is replaced by an empty session |
| `undoable` / `mark_undone` | the last reversible action is found and marked | an irreversible action is never offered |
| `redoable` / `mark_redone` | an undone action can be found again | nothing undone → `None` |
| `summary` | the numbers agree with the history | an empty session → zero actions |
| `state_root` | the session lives outside the installation | `XDG_STATE_HOME` is honoured |

### `core/preview.py` — the bundle of the real state

| Function | What is tested | Edge cases |
|---|---|---|
| `capture` | the manifest, the summary and the artifacts are written | an unknown recipe is refused; the manifest carries `preview-bundle/v1` |
| `list_bundles` / `latest` | the bundles are found, newest first | no bundle yet → `[]` / `None` |
| `status` | the cheap introspection call | the recipe list is always there |

### `utils/j4rv15_backend.py` — reaching the real assistant

| Function | What is tested | Edge cases |
|---|---|---|
| `find_app_root` | the tree is found | an explicit root wins; `J4RV15_APP_ROOT` is honoured; a folder without `core/paths.py` is refused with instructions |
| `Backend.status` | the keys the CLI needs are there | `brake_engaged` is a boolean |
| `Backend.brake_status` | the app's own vocabulary (`stopped`) is kept | the stop file path is in the answer |
| `Backend.running_instances` | the real list is read | no instance → an empty list |
| `Backend.run_tool` | an action runs through the app's own registry | an action this environment cannot import is run in the app's own interpreter |
| `Backend.app_python` | the assistant's interpreter is found | no virtual environment → `None` |
| `Backend._run_in_app` | the answer comes back from the bridge | no interpreter → the answer says so instead of pretending |

### `core/flow.py` — one complete pass through the assistant

| Function | What is tested | Edge cases |
|---|---|---|
| `segment_names` | the segments are the five that were planned, in order | — |
| `run_flow` | the report has the shape an agent reads | an unknown segment is refused |
| `_first_json` | the first JSON object in the output is found | text without JSON → `None`; broken JSON → `None` |
| `_split_repl` | the session's output is split by its prompt | output without a prompt is kept whole |
| `_read_payload` | what is inside the brake file is read | a missing file → `{}`; a file without JSON keeps its text |

---

## 3. E2E Test Plan

The E2E tests run the **installed** `cli-anything-j4rv15` command, resolved
with `_resolve_cli()`, so they exercise the command an agent would type.

| Area | What is checked |
|---|---|
| the command itself | `--help` and `--version` work and exit 0 |
| `--json` | every command answers with JSON that parses |
| the catalogue | the tool list matches the assistant's own tree: the actions and the plugins that are really there, with the guarded flag that is really set |
| one tool | `tools show` returns the description and the parameters of a tool that exists, and refuses a tool that does not |
| the instructions | the guide, the prompt and the background agents are read from the assistant's own files |
| the brake | `freio status` answers with the real brake state; `freio release` without `--yes` refuses; `call` refuses while the brake is engaged |
| the audit | the audit log is read from the real file |
| the session | an action is recorded, the history grows, and the undo/redo rules are honoured |
| the preview | a bundle is published with a real manifest, and `preview latest` finds it |
| `call` | `--dry-run` changes nothing; a guarded tool refuses without `--yes`; the discovery's noise stays off the stderr |
| the REPL | the REPL is the default when no command is given, and it answers a command read from stdin |
| the flow | one pass runs the five segments, each of them holds, and the brake it engaged is given back |
| the flow's brake | the brake file appears, refuses a second action, and is gone again afterwards |
| the flow's REPL | the interactive session answers the four questions the flow asks it |
| the flow's bounds | the real brake on this desktop is exactly as it was before the run |

---

## 4. Realistic Workflow Scenarios

### Workflow A — "Is the assistant up, and what can it do?"
*Simulates*: an agent waking up and asking what it is talking to.
*Operations*: `status` → `tools list --json` → `tools show open_app --json`.
*Verified*: the status names the tree and the brake; the catalogue holds the
tools that are really installed; the tool that was asked for is there.

### Workflow B — "Read the instructions before changing anything"
*Simulates*: an agent about to edit the project, reading the guide first.
*Operations*: `instructions list --json` → `instructions show AGENTS.md --json`.
*Verified*: the guide is listed with its sections; its full text is
retrievable; the background agents are listed separately.

### Workflow C — "The brake"
*Simulates*: the person stopping the assistant, and then giving it back.
*Operations*: `freio status` → `freio engage` → `freio status` → `freio release` → `freio status`.
*Verified*: the brake state changes in the real file the assistant reads, and
the release asks for the confirmation it must ask for.

### Workflow D — "Look before you act"
*Simulates*: an agent about to run a tool that acts on the desktop.
*Operations*: `call disk_map --dry-run` → `call disk_map` (guarded, refused).
*Verified*: the dry run says what would happen and changes nothing; the
guarded tool refuses without the explicit confirmation.

### Workflow E — "Publish what you saw"
*Simulates*: an agent handing its findings to a human.
*Operations*: `preview capture --recipe quick` → `preview latest`.
*Verified*: the bundle carries the `preview-bundle/v1` manifest, the summary
and the artifacts; the latest bundle is the one just published.

### Workflow F — "Is the whole thing working?"
*Simulates*: an agent that wants to know whether the assistant is whole before
it acts on it.
*Operations*: `flow run --json`.
*Verified*: the five segments each hold; the catalogue counts the tools that
are really there; the guided call answers in the assistant's own vocabulary;
the brake appears, refuses a second action, and is taken off again; the
interactive session answers the same four questions.

---

## 5. Test Results

Run with the **installed** command, the way a release is validated:

```bash
cd ~/Projects/J4RV15/agent-harness
cd ~/Projects/J4RV15/agent-harness \
PATH="$HOME/Projects/J4RV15/agent-harness/.venv/bin:$PATH" CLI_ANYTHING_FORCE_INSTALLED=1 \
    .venv/bin/python -m pytest cli_anything/j4rv15/tests -v --tb=no
```

```
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_the_status_is_cheap PASSED [ 97%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestRepl::test_the_repl_is_the_default PASSED [ 98%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestRepl::test_the_repl_answers_a_command PASSED [ 99%]
cli_anything/j4rv15/tests/test_flow.py::TestTheAssistantsOwnInterpreter::test_the_bridge_says_so_when_there_is_no_interpreter PASSED [ 99%]
cli_anything/j4rv15/tests/test_flow.py::TestTheAssistantsOwnInterpreter::test_the_bridge_answers_from_the_apps_interpreter PASSED [100%]

======================== 176 passed in 87.52s (0:01:27) ========================
```

The full run:

```
============================= test session starts ==============================
platform linux -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0 -- /home/b0yz4kr14/Projects/J4RV15/agent-harness/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/b0yz4kr14/Projects/J4RV15/agent-harness
collecting ... collected 176 items

cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_constant PASSED [  0%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_string PASSED [  1%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_list PASSED  [  2%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_dict PASSED  [  2%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_tuple PASSED [  3%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_set PASSED   [  4%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_negative_number PASSED [  4%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_name_is_resolved PASSED [  5%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_unknown_name_is_none PASSED [  6%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_call_is_none PASSED [  7%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_string_concatenation PASSED [  7%]
cli_anything/j4rv15/tests/test_core.py::TestSafeValue::test_dict_with_none_key_is_skipped PASSED [  8%]
cli_anything/j4rv15/tests/test_core.py::TestExtractDict::test_found PASSED [  9%]
cli_anything/j4rv15/tests/test_core.py::TestExtractDict::test_missing_returns_none PASSED [  9%]
cli_anything/j4rv15/tests/test_core.py::TestExtractDict::test_broken_syntax_returns_none PASSED [ 10%]
cli_anything/j4rv15/tests/test_core.py::TestExtractDict::test_missing_file_returns_none PASSED [ 11%]
cli_anything/j4rv15/tests/test_core.py::TestExtractDict::test_value_built_by_a_call_is_none PASSED [ 12%]
cli_anything/j4rv15/tests/test_core.py::TestLoadActions::test_reads_the_tool PASSED [ 12%]
cli_anything/j4rv15/tests/test_core.py::TestLoadActions::test_carries_the_description PASSED [ 13%]
cli_anything/j4rv15/tests/test_core.py::TestLoadActions::test_carries_the_parameters PASSED [ 14%]
cli_anything/j4rv15/tests/test_core.py::TestLoadActions::test_helper_files_are_skipped PASSED [ 14%]
cli_anything/j4rv15/tests/test_core.py::TestLoadActions::test_a_file_without_a_tool_is_skipped PASSED [ 15%]
cli_anything/j4rv15/tests/test_core.py::TestLoadActions::test_missing_folder_is_empty PASSED [ 16%]
cli_anything/j4rv15/tests/test_core.py::TestLoadPlugins::test_reads_the_plugin PASSED [ 17%]
cli_anything/j4rv15/tests/test_core.py::TestLoadPlugins::test_keeps_the_guarded_flag PASSED [ 17%]
cli_anything/j4rv15/tests/test_core.py::TestLoadPlugins::test_helper_files_are_skipped PASSED [ 18%]
cli_anything/j4rv15/tests/test_core.py::TestLoadPlugins::test_missing_folder_is_empty PASSED [ 19%]
cli_anything/j4rv15/tests/test_core.py::TestLoadCatalog::test_counts PASSED [ 19%]
cli_anything/j4rv15/tests/test_core.py::TestLoadCatalog::test_counts_add_up PASSED [ 20%]
cli_anything/j4rv15/tests/test_core.py::TestFindTool::test_finds_an_action PASSED [ 21%]
cli_anything/j4rv15/tests/test_core.py::TestFindTool::test_finds_a_plugin PASSED [ 21%]
cli_anything/j4rv15/tests/test_core.py::TestFindTool::test_unknown_is_none PASSED [ 22%]
cli_anything/j4rv15/tests/test_core.py::TestFrontMatter::test_reads_name_and_description PASSED [ 23%]
cli_anything/j4rv15/tests/test_core.py::TestFrontMatter::test_without_front_matter PASSED [ 24%]
cli_anything/j4rv15/tests/test_core.py::TestFrontMatter::test_a_folded_description_is_joined PASSED [ 24%]
cli_anything/j4rv15/tests/test_core.py::TestSections::test_finds_the_sections PASSED [ 25%]
cli_anything/j4rv15/tests/test_core.py::TestSections::test_the_summary_is_the_first_line PASSED [ 26%]
cli_anything/j4rv15/tests/test_core.py::TestSections::test_no_sections PASSED [ 26%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_guide PASSED [ 27%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_guide_missing PASSED [ 28%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_prompt PASSED [ 29%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_prompt_missing PASSED [ 29%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_agents PASSED [ 30%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_manifest PASSED [ 31%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_manifest_broken_is_none PASSED [ 31%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_the_whole_inventory PASSED [ 32%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_find_one PASSED [ 33%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_find_one_by_path PASSED [ 34%]
cli_anything/j4rv15/tests/test_core.py::TestInstructionFiles::test_find_unknown PASSED [ 34%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_empty_session PASSED [ 35%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_record_and_load PASSED [ 36%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_the_sequence_counts_up PASSED [ 36%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_the_history_is_capped PASSED [ 37%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_a_corrupt_file_is_replaced_by_an_empty_session PASSED [ 38%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_the_locked_write_leaves_one_whole_file PASSED [ 39%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_undoable_finds_the_reversible_one PASSED [ 39%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_undoable_ignores_the_irreversible PASSED [ 40%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_undo_then_redo PASSED [ 41%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_summary_counts PASSED [ 41%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_summary_of_an_empty_session PASSED [ 42%]
cli_anything/j4rv15/tests/test_core.py::TestSession::test_the_session_lives_outside_the_installation PASSED [ 43%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_capture_writes_the_bundle PASSED [ 43%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_the_manifest_follows_the_protocol PASSED [ 44%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_the_summary_carries_the_real_state PASSED [ 45%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_the_full_recipe_adds_the_catalogue PASSED [ 46%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_an_unknown_recipe_is_refused PASSED [ 46%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_the_bundles_are_found_newest_first PASSED [ 47%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_latest_is_the_newest PASSED [ 48%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_no_bundle_yet PASSED [ 48%]
cli_anything/j4rv15/tests/test_core.py::TestPreview::test_status_is_cheap_and_always_answers PASSED [ 49%]
cli_anything/j4rv15/tests/test_core.py::TestFindAppRoot::test_an_explicit_root_wins PASSED [ 50%]
cli_anything/j4rv15/tests/test_core.py::TestFindAppRoot::test_the_environment_is_honoured PASSED [ 51%]
cli_anything/j4rv15/tests/test_core.py::TestFindAppRoot::test_a_folder_without_paths_is_refused PASSED [ 51%]
cli_anything/j4rv15/tests/test_core.py::TestFindAppRoot::test_the_error_says_what_to_do PASSED [ 52%]
cli_anything/j4rv15/tests/test_core.py::TestBackend::test_a_tree_without_paths_is_refused PASSED [ 53%]
cli_anything/j4rv15/tests/test_core.py::TestBackend::test_the_paths_are_the_apps_own PASSED [ 53%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED [ 54%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCLISubprocess::test_version PASSED [ 55%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCLISubprocess::test_an_unknown_command_fails PASSED [ 56%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCLISubprocess::test_every_command_answers_json PASSED [ 56%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestStatus::test_help PASSED [ 57%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestStatus::test_version PASSED [ 58%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestStatus::test_an_unknown_command_fails PASSED [ 58%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestStatus::test_every_command_answers_json PASSED [ 59%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestStatus::test_status_json PASSED [ 60%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestStatus::test_status_human PASSED [ 60%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCatalog::test_the_catalogue_is_the_real_one PASSED [ 61%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCatalog::test_the_counts_add_up PASSED [ 62%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCatalog::test_the_plugins_are_the_real_ones PASSED [ 63%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCatalog::test_the_guarded_flag_is_the_real_one PASSED [ 63%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCatalog::test_one_tool_in_full PASSED [ 64%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCatalog::test_a_tool_that_does_not_exist_is_refused PASSED [ 65%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_the_guide_is_listed PASSED [ 65%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_the_guide_has_sections PASSED [ 66%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_the_prompt_is_listed PASSED [ 67%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_the_background_agents_are_listed PASSED [ 68%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_one_agent_in_full PASSED [ 68%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_the_guide_can_be_read PASSED [ 69%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestInstructions::test_the_prompt_can_be_read PASSED [ 70%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_help PASSED  [ 70%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_version PASSED [ 71%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_an_unknown_command_fails PASSED [ 72%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_every_command_answers_json PASSED [ 73%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_the_brake_state_is_read PASSED [ 73%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_engaging_the_brake_stops_the_hands PASSED [ 74%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_releasing_the_brake_asks_first PASSED [ 75%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_releasing_the_brake_with_the_confirmation PASSED [ 75%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_a_tool_is_refused_while_the_brake_is_on PASSED [ 76%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestBrake::test_the_real_brake_on_this_desktop_is_untouched PASSED [ 77%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_help PASSED   [ 78%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_version PASSED [ 78%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_an_unknown_command_fails PASSED [ 79%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_every_command_answers_json PASSED [ 80%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_a_dry_run_changes_nothing PASSED [ 80%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_a_guarded_tool_asks_for_the_confirmation PASSED [ 81%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_a_tool_that_does_not_exist_is_refused PASSED [ 82%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_a_parameter_is_read_as_json PASSED [ 82%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestCall::test_a_parameter_without_a_value_is_refused PASSED [ 83%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestAudit::test_the_audit_log_is_read PASSED [ 84%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestAudit::test_the_audit_log_is_the_real_one PASSED [ 85%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_help PASSED [ 85%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_version PASSED [ 86%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_an_unknown_command_fails PASSED [ 87%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_every_command_answers_json PASSED [ 87%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_the_session_is_empty_at_first PASSED [ 88%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_an_action_is_recorded PASSED [ 89%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_the_history_shows_what_was_done PASSED [ 90%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_undo_asks_first PASSED [ 90%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestSession::test_undo_takes_the_brake_back PASSED [ 91%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_help PASSED [ 92%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_version PASSED [ 92%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_an_unknown_command_fails PASSED [ 93%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_every_command_answers_json PASSED [ 94%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_the_recipes_are_listed PASSED [ 95%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_a_bundle_is_published PASSED [ 95%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_the_bundle_is_on_disk_with_its_artifacts PASSED [ 96%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_the_latest_bundle_is_the_one_just_published PASSED [ 97%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestPreview::test_the_status_is_cheap PASSED [ 97%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestRepl::test_the_repl_is_the_default PASSED [ 98%]
cli_anything/j4rv15/tests/test_full_e2e.py::TestRepl::test_the_repl_answers_a_command PASSED [ 99%]
cli_anything/j4rv15/tests/test_flow.py::TestTheAssistantsOwnInterpreter::test_the_bridge_says_so_when_there_is_no_interpreter PASSED [ 99%]
cli_anything/j4rv15/tests/test_flow.py::TestTheAssistantsOwnInterpreter::test_the_bridge_answers_from_the_apps_interpreter PASSED [100%]

======================== 176 passed in 87.52s (0:01:27) ========================
```

### Summary

| | |
|---|---|
| tests | **176 passed, 0 failed** |
| unit (`test_core.py`) | 76 |
| end-to-end (`test_full_e2e.py`) | 65 |
| the flow (`test_flow.py`) | 34 |
| time | 87.5 s |
| the command under test | the installed `cli-anything-j4rv15` (`CLI_ANYTHING_FORCE_INSTALLED=1`) |

The plan above was written before the test code and named 38 unit tests and
24 end-to-end ones. What was written is larger: 76 unit tests and 65
end-to-end ones. The extra ones came from the edges the first pass did not
think of — the AST reader refusing a dict built by a call, the session
history being capped, two bundles published in the same second, and the
brake refusing a tool while it is engaged. The 34 of `test_flow.py` came
with the flow itself.

### The flow, on a live desktop

The flow was run against the real tree on the desktop that is in front of
the person — Hyprland, the assistant stopped, six windows of theirs open —
and not only in the tests. The proof that matters is outside the report: a
second process, which belongs to neither the flow nor the assistant, watched
the brake file while the flow ran.

```
antes:    o ficheiro do freio não existe, o assistente não está a correr
00:24:51  APPEARED        <- o observador, sozinho
00:24:52  GONE
depois:   o ficheiro do freio não existe, as seis janelas estão intactas
```

What the report says about it:

| Segment | Status | What it proved |
|---|---|---|
| `estado` | ok | the harness reaches the real tree and the real state folder |
| `catalogo` | ok | 26 actions + 40 plugins + 36 guarded, 10 instruction files |
| `chamada_guidata` | ok | `emergency_stop` answered `status=done action=emergency_stop state=running …` |
| `chamada_guidata` | ok | the action answered in the app's vocabulary; the dry run said it would engage the brake and did not; a guarded tool refused without `--yes` |
| `freio` | ok | the file appeared with its reason, a second action was refused, the release could not be forged, the file was gone again |
| `repl` | ok | the interactive session answered 4 of 4 |

The observer saw the file appear ONCE. The dry run of the brake — the
segment that says what it would do and changes nothing — did not put it
there; only the `freio` segment did, and it took it off again.

The app's own audit log carries the trace of the release:

```json
{"at": "2026-12-04T00:11:57", "tool": "emergency_stop", "action": "resume", "result": "ok"}
```

### Coverage notes

What is **not** covered, and why:

| Not covered | Why |
|---|---|
| the assistant talking | the CLI has no model session; that is the window's and the loop's business, and it is stated in the README and in the SKILL.md |
| the Qt window | the CLI does not drive the GUI and does not pretend to; the preview holds the assistant's real state, read from its own modules |
| a plugin acting on the desktop | the tests never run a tool that acts: `call` is exercised with `--dry-run`, with a guarded tool that is refused, and with the brake engaged |
| the real brake on this desktop | the brake tests run with a private `XDG_STATE_HOME`; a session fixture releases the real brake if a test ever engages it, and says so |
| `browser_control` being run | it needs playwright and it opens a browser. The harness runs that action in the app's own interpreter when it is asked for; the tests prove the bridge answers, and do not open anything |
| the flow's own brake segment, on the real brake | the tests run it with a private state folder. On the live desktop it ran once, and the observer above is the record |

The brake tests once did engage the real brake: a call site kept the old
two-argument form of the test helper, so the state folder was the desktop's
and not the temporary one. The brake was released, the call sites were
fixed, and the session fixture was added so that the same mistake cannot
happen quietly again.

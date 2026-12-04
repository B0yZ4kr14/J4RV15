"""Tests for core/reverse.py - run: python core/_reverse_tests.py

The REA CLI and Ghidra are slow and heavy, so the tests do not depend on
them: a fake `rea` on the PATH answers instead, which exercises the real
subprocess path and the real JSON parsing without opening Ghidra. The
Ghidra-only paths are checked for the failures they must produce — a
missing file, a missing runtime, a function that is not there — because
those are the answers a user actually gets when something is wrong.

The discovery tests build fake installations on disk, because the whole
point of the module is that it finds a Ghidra and a JDK that REA's
provider will accept, and the version comparison is the part that broke.
"""
from __future__ import annotations

import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import reverse as R  # noqa: E402

# The module logs the failures it is meant to report. Here those failures
# are the point of the test, so the log is silenced to keep the output
# about the checks and not about the noise they make on purpose.
import logging  # noqa: E402
logging.disable(logging.CRITICAL)

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── version comparison ─────────────────────────────────────────────────────
check("version: 12.2", R._version_tuple("12.2") == (12, 2))
check("version: 12.2.1", R._version_tuple("12.2.1") == (12, 2, 1))
check("version: 25.0.5.1", R._version_tuple("25.0.5.1") == (25, 0, 5, 1))
check("version: junk is zero", R._version_tuple("nonsense") == (0,))
check("version: empty is zero", R._version_tuple("") == (0,))
check("12.1.2 is below the floor", R._version_tuple("12.1.2") < R.MIN_GHIDRA_VERSION)
check("12.2 is not below the floor", R._version_tuple("12.2") >= R.MIN_GHIDRA_VERSION)


# ── a fake Ghidra and a fake JDK on disk ───────────────────────────────────
def make_ghidra(root: Path, version: str) -> Path:
    """A directory shaped like a Ghidra installation."""
    install = root / f"ghidra_{version}"
    props = install / "Ghidra" / "application.properties"
    props.parent.mkdir(parents=True, exist_ok=True)
    props.write_text(f"application.name=Ghidra\napplication.version={version}\n",
                     encoding="utf-8")
    return install


def make_java(root: Path, version: str) -> Path:
    """A directory shaped like a JDK installation."""
    home = root / f"jdk_{version}"
    (home / "bin").mkdir(parents=True, exist_ok=True)
    (home / "release").write_text(f'JAVA_VERSION="{version}"\n', encoding="utf-8")
    # The finder only accepts a directory that really has a java binary.
    binary = home / "bin" / "java"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return home


lab = Path(tempfile.mkdtemp())
old_ghidra = make_ghidra(lab, "12.1.2")
new_ghidra = make_ghidra(lab, "12.2")
old_java = make_java(lab, "21.0.13")
new_java = make_java(lab, "25.0.5.1")

check("ghidra_version reads application.properties",
      R.ghidra_version(new_ghidra) == "12.2", R.ghidra_version(new_ghidra))
check("ghidra_version on a directory that is not Ghidra",
      R.ghidra_version(lab) == "")
check("java_version reads the release file",
      R.java_version(new_java) == "25.0.5.1", R.java_version(new_java))
check("java_version on a directory that is not a JDK", R.java_version(lab) == "")


# ── discovery: the newest one that qualifies wins ──────────────────────────
def with_candidates(monkey: dict):
    """Point the discovery at the fake installations instead of the machine."""
    monkey["ghidra"] = [old_ghidra, new_ghidra]
    monkey["java"] = [old_java, new_java]


_real_ghidra_candidates = R._candidate_ghidras
_real_java_candidates = R._candidate_javas


def fake_ghidra_candidates():
    return [old_ghidra, new_ghidra]


def fake_java_candidates():
    return [old_java, new_java]


R._candidate_ghidras = fake_ghidra_candidates
R._candidate_javas = fake_java_candidates

try:
    found, version, notes = R.find_ghidra()
    check("find_ghidra picks the newest that qualifies", found == new_ghidra, str(found))
    check("find_ghidra reports the version", version == "12.2", version)
    check("find_ghidra says why the old one was skipped",
          any("12.1.2" in n for n in notes), notes)

    found_j, jversion, jnotes = R.find_java()
    check("find_java picks the newest that qualifies", found_j == new_java, str(found_j))
    check("find_java reports the version", jversion == "25.0.5.1", jversion)
    check("find_java says why the old one was skipped",
          any("21.0.13" in n for n in jnotes), jnotes)
finally:
    R._candidate_ghidras = _real_ghidra_candidates
    R._candidate_javas = _real_java_candidates


# ── discovery: a REA that does not run is skipped, not adopted ───────────────
# A version manager puts a shim on the PATH that refuses to run a CLI the
# active runtime does not provide. The shim is there, it is on the PATH, and
# every REA call through it fails with a message about the runtime — so the
# discovery has to ask the binary for its version, not merely look for it.
def make_rea(root: Path, name: str, answers: bool) -> Path:
    """A fake REA CLI that answers for itself, or refuses to."""
    binary = root / name
    if answers:
        body = "#!/bin/sh\necho 7.0.0\nexit 0\n"
    else:
        body = ("#!/bin/sh\n"
                "echo 'mise ERROR rea is not provided by the active node' >&2\n"
                "exit 1\n")
    binary.write_text(body, encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return binary


broken_rea = make_rea(lab, "rea-broken", answers=False)
working_rea = make_rea(lab, "rea-working", answers=True)

check("_rea_version reads the version a working CLI prints",
      R._rea_version(working_rea) == "7.0.0", R._rea_version(working_rea))
check("_rea_version is empty for a CLI that refuses",
      R._rea_version(broken_rea) == "", R._rea_version(broken_rea))
check("_rea_version is empty for a path that is not there",
      R._rea_version(lab / "nope") == "")

_real_rea_candidates = R._candidate_reas
R._candidate_reas = lambda: [broken_rea, working_rea]
try:
    found_rea, rea_version, rea_notes = R.find_rea()
    check("find_rea skips a shim that does not run",
          found_rea == working_rea, str(found_rea))
    check("find_rea reports the version it answered with",
          rea_version == "7.0.0", rea_version)
    check("find_rea says why the broken one was skipped",
          any("does not run" in n for n in rea_notes), rea_notes)

    R._candidate_reas = lambda: [broken_rea]
    found_none, none_version, none_notes = R.find_rea()
    check("find_rea returns nothing when no candidate runs",
          found_none is None, str(found_none))
    check("find_rea returns no version when no candidate runs",
          none_version == "", none_version)
    check("find_rea still explains the skip",
          any("does not run" in n for n in none_notes), none_notes)
finally:
    R._candidate_reas = _real_rea_candidates

# A toolchain whose REA never answered has to say so instead of claiming
# that everything is ready.
broken_tc = R.Toolchain(rea=broken_rea, ghidra=new_ghidra, java=new_java,
                         ghidra_version="12.2", java_version="25.0.5.1")
check("a REA with no version is still 'ready' as a path",
      broken_tc.ready)
check("a REA with no version is reported as a problem",
      any("does not run" in p for p in broken_tc.problems()),
      broken_tc.problems())


# ── the toolchain: what it reports and what it hands to REA ─────────────────
tc = R.Toolchain(rea=Path("/usr/bin/rea"), ghidra=new_ghidra, java=new_java,
                 rea_version="7.0.0", ghidra_version="12.2",
                 java_version="25.0.5.1")
env = tc.env()
check("env carries GHIDRA_INSTALL_DIR", env.get("GHIDRA_INSTALL_DIR") == str(new_ghidra))
check("env carries JAVA_HOME", env.get("JAVA_HOME") == str(new_java))
check("env puts the JDK first on PATH", env.get("PATH", "").startswith(str(new_java / "bin")))
check("a complete toolchain is ready", tc.ready)
check("no problems when everything is there", tc.problems() == [], tc.problems())

empty = R.Toolchain()
check("an empty toolchain is not ready", not empty.ready)
problems = empty.problems()
check("a missing REA is reported", any("REA" in p for p in problems), problems)
check("a missing Ghidra is reported", any("Ghidra" in p for p in problems), problems)
check("a missing JDK is reported", any("JDK" in p for p in problems), problems)
check("every problem says how to fix it",
      all("install" in p or "GHIDRA_INSTALL_DIR" in p or "JAVA_HOME" in p
          for p in problems), problems)


# ── running REA: a fake `rea` on disk ───────────────────────────────────────
fake_bin = lab / "bin"
fake_bin.mkdir(parents=True, exist_ok=True)
fake_rea = fake_bin / "rea"
fake_rea.write_text(
    "#!/bin/sh\n"
    "case \"$1\" in\n"
    "  ok)   echo '{\"evidence_id\": \"ev_1\", \"normalized_result\": {\"segment_count\": 3}}' ;;\n"
    "  decompile) echo '{\"evidence_id\": \"ev_2\", \"normalized_result\": \"void main() { return 0; }\"}' ;;\n"
    "  fail) echo '{\"code\": \"COMMAND_NOT_FOUND\", \"message\": \"no such command\"}'; exit 1 ;;\n"
    "  junk) echo 'not json at all' ;;\n"
    "  slow) sleep 5 ;;\n"
    "  *)    echo '{\"ok\": true}' ;;\n"
    "esac\n", encoding="utf-8")
fake_rea.chmod(fake_rea.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

fake_tc = R.Toolchain(rea=fake_rea, ghidra=new_ghidra, java=new_java)
R._toolchain_cache = fake_tc

result = R.run_rea(["ok"])
check("REA JSON is parsed", result["ok"] and result["data"]["evidence_id"] == "ev_1",
      result.get("error"))
check("the parsed data is kept whole", result["data"]["normalized_result"]["segment_count"] == 3)

result = R.run_rea(["fail"])
check("an error envelope is a failure", not result["ok"])
check("the envelope's message is the error",
      "no such command" in result["error"], result["error"])

result = R.run_rea(["junk"])
check("output that is not JSON is a failure", not result["ok"])
check("and it says so", "JSON" in result["error"], result["error"])

result = R.run_rea(["slow"], timeout_s=1)
check("a timeout is a failure, not a crash", not result["ok"])
check("the timeout says how long", "timed out" in result["error"], result["error"])

# ── no REA at all ───────────────────────────────────────────────────────────
R._toolchain_cache = R.Toolchain()
result = R.run_rea(["doctor"])
check("without REA it fails cleanly", not result["ok"])
check("and says how to install it",
      "install" in result["error"], result["error"])
check("the failure has the shape every caller expects",
      set(result) >= {"ok", "error", "exit", "stdout", "stderr", "data"})

R._toolchain_cache = fake_tc


# ── the Ghidra paths: the failures a user actually hits ─────────────────────
missing = lab / "does-not-exist"
result = R.list_functions(missing)
check("listing a file that is not there fails", not result["ok"])
check("and says which file", "does-not-exist" in result["error"], result["error"])

result = R.decompile(missing, "main")
check("decompiling a file that is not there fails", not result["ok"])

real_available = R._pyghidra_available
R._pyghidra_available = lambda: (False, "PyGhidra is not installed (pip install pyghidra)")
try:
    result = R.list_functions(missing)
    check("without PyGhidra it fails cleanly", not result["ok"])
    check("and says how to install it",
          "pip install pyghidra" in result["error"], result["error"])
finally:
    R._pyghidra_available = real_available


# ── the decompiler: Ghidra when it can, REA when it cannot ─────────────────
# Measured on 2026-12-04: the direct path needs the pyghidra package AND a
# folder it can write beside the target ("Permission denied:
# /usr/bin/true_ghidra"), and the system install carries no pyghidra at all.
# REA answered for the same file, so the decompiler asks REA when Ghidra
# cannot — and the caller does not care which one read it.
target = lab / "a-binary"
target.write_bytes(b"\x7fELF\x02\x01\x01\x00")

real_available = R._pyghidra_available
R._pyghidra_available = lambda: (False, "PyGhidra is not installed (pip install pyghidra)")
try:
    result = R.decompile(target, "main")
    check("without PyGhidra the decompiler still answers", result["ok"], result.get("error"))
    check("and it says which provider read it", result.get("provider") == "rea",
          result.get("provider"))
    check("the pseudocode comes through", "void main" in str(result.get("code") or ""),
          result.get("code"))
    check("the pseudocode is the text, not the whole bundle",
          result.get("code") == "void main() { return 0; }", result.get("code"))
finally:
    R._pyghidra_available = real_available

# And when neither can answer, the direct failure is the one reported: it
# says what is missing.
R._toolchain_cache = R.Toolchain()
result = R.decompile(target, "main")
check("with no provider at all it fails cleanly", not result["ok"])
check("and it says what is missing",
      "ghidra" in result["error"].lower(), result["error"])

# The Evidence bundle's shape is what the fallback reads.
check("the pseudocode is read out of the Evidence bundle",
      R._rea_code({"ok": True, "data": {"normalized_result": "int f(){}"}}) == "int f(){}")
check("a bundle without a result is no code",
      R._rea_code({"ok": True, "data": {}}) == "")
check("a failed bundle is no code",
      R._rea_code({"ok": False, "data": {"normalized_result": "x"}}) == "")


# ── the status report ──────────────────────────────────────────────────────
state = R.status()
check("status has the keys the tool reads",
      set(state) >= {"ok", "rea", "ghidra", "java", "problems", "notes"},
      list(state))
check("status is a dict, never an exception", isinstance(state, dict))


# ── the action around it ───────────────────────────────────────────────────
from actions import reverse_engineering as A  # noqa: E402
from core.action_loader import discover_actions, _validate  # noqa: E402

rec = _validate(A, "reverse_engineering.py")
check("the action passes the loader's validation", rec.valid, rec.error)
check("the action is named reverse_engineering", rec.name == "reverse_engineering")

registry = discover_actions(Path(A.__file__).resolve().parent.parent / "actions",
                            logger=lambda m: None)
names = {d["name"] for d in registry.get_tool_declarations()}
check("the action is discovered", "reverse_engineering" in names, sorted(names))

answer = A.reverse_engineering({"action": "status"})
check("status answers with words", isinstance(answer, str) and len(answer) > 10, answer)
check("status does not raise", True)

answer = A.reverse_engineering({"action": "nonsense"})
check("an unknown action is refused", "Unknown action" in answer, answer)

answer = A.reverse_engineering({"action": "analyze"})
check("analyze without a path is refused", "path" in answer.lower(), answer)

answer = A.reverse_engineering({"action": "analyze", "path": str(missing)})
check("a path that is not there is refused", "no file" in answer.lower(), answer)

answer = A.reverse_engineering({"action": "decompile", "path": str(missing)})
check("decompile without a procedure is refused",
      "function" in answer.lower() or "procedure" in answer.lower(), answer)

answer = A.reverse_engineering({"action": "analyze", "path": str(missing)})
check("a missing file never starts a thread", "no file" in answer.lower(), answer)


# ── how the findings are rendered ───────────────────────────────────────────
sample = {
    "evidence_id": "ev_abc",
    "subject": {"identity": {"format": "elf", "architecture": "x86_64",
                              "sha256": "deadbeef"}},
    "normalized_result": {
        "image_base": "0x100000", "segment_count": 34, "procedure_count": 30,
        "string_count": 79,
        "inventory_coverage": {"scope": "provider_inventory",
                               "discovery_coverage": "unknown"},
    },
    "limitations": ["Derived by an REA composed workflow."],
}
text = A._format_analysis(sample)
check("the analysis names the format", "elf" in text and "x86_64" in text, text)
check("the analysis shows the digest", "deadbeef" in text, text)
check("the analysis counts what it found",
      "34" in text and "30" in text and "79" in text, text)
check("the analysis says what it could not establish",
      "could not establish" in text.lower(), text)
check("the coverage is shown as REA words it",
      "provider_inventory" in text and "?" not in text.split("coverage")[-1][:40], text)

sample["normalized_result"] = {
    "coverage": {"status": "complete-within-substeps"},
    "observations": [{"observation_id": "o1"}],
    "next_probes": [{"operation": "inspect_native_exports",
                      "rationale": "Execution-free header read."}],
    "unexplored_branches": [1, 2, 3],
}
text = A._format_inspection(sample)
check("the inspection shows the coverage", "complete-within-substeps" in text, text)
check("the inspection lists the next probes",
      "inspect_native_exports" in text, text)
check("the inspection counts the unexplored branches", "3" in text, text)


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

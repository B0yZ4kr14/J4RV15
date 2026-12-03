"""reverse_engineering - reading a binary with REA and Ghidra.

WHAT THIS TOOL DOES
    It answers questions about a compiled program without running it: what
    the file is, how it is laid out, which functions it has, and what one
    of those functions does. Two engines do the reading, and the tool is
    honest about which one answered:

      analyze     REA reads the whole target and returns an overview with
                  the evidence attached: format, architecture, segments,
                  function count, string count, and what it could not
                  establish.
      inspect     REA's closer look: observations, the branches it did not
                  explore, and the probes it would run next.
      functions   Ghidra, opened directly, lists the functions it found.
      decompile   Ghidra turns one function into C-like pseudocode.
      status      Whether any of this can run on this machine at all.
      doctor      REA's own health report, provider by provider.

WHAT IT WILL NOT DO
    * It does not run the target. The bytes are read; the program is never
      executed.
    * It does not install anything. When a piece is missing, the tool says
      which one and what would fix it.

The work happens on a background thread: a Ghidra analysis of a large
binary takes minutes, and the conversation must not wait for it.
"""
from __future__ import annotations

import threading
from pathlib import Path

# Ghidra's analysis of a big binary takes minutes. The ceiling keeps a
# decompiler that hangs from outliving the session that asked for it.
_TIMEOUT_S = 900


def _line(text: str) -> str:
    return (text or "").strip()


def _format_analysis(data: dict) -> str:
    """REA's binary overview, in a few readable lines."""
    result = data.get("normalized_result") or {}
    identity = ((data.get("subject") or {}).get("identity") or {})
    lines = [
        f"file      : {identity.get('format', '?')} / {identity.get('architecture', '?')}",
        f"sha256    : {identity.get('sha256', '?')}",
        f"image base: {result.get('image_base', '?')}",
        f"segments  : {result.get('segment_count', '?')}",
        f"functions : {result.get('procedure_count', '?')}",
        f"strings   : {result.get('string_count', '?')}",
    ]
    coverage = result.get("inventory_coverage")
    if isinstance(coverage, dict):
        # REA reports the scope it covered, not a single verdict: show what
        # it actually said rather than a field that may not exist.
        parts = [f"{key}={value}" for key, value in coverage.items()]
        if parts:
            lines.append("coverage  : " + ", ".join(parts))
    limitations = data.get("limitations") or []
    if limitations:
        lines.append("")
        lines.append("What it could not establish:")
        for item in limitations[:4]:
            lines.append(f"  - {_line(str(item))}")
    return "\n".join(lines)


def _format_inspection(data: dict) -> str:
    """REA's inspection: what it saw, and what it would look at next."""
    result = data.get("normalized_result") or {}
    identity = ((data.get("subject") or {}).get("identity") or {})
    coverage = result.get("coverage") or {}
    lines = [
        f"file      : {identity.get('format', '?')} / {identity.get('architecture', '?')}",
        f"sha256    : {identity.get('sha256', '?')}",
        f"coverage  : {coverage.get('status', '?')}",
        f"observations: {len(result.get('observations') or [])}",
    ]
    probes = result.get("next_probes") or []
    if probes:
        lines.append("")
        lines.append("Probes it would run next:")
        for probe in probes[:8]:
            if isinstance(probe, dict):
                lines.append(f"  - {probe.get('operation', '?')}: "
                             f"{_line(str(probe.get('rationale', '')))}")
            else:
                lines.append(f"  - {probe}")
    branches = result.get("unexplored_branches") or []
    if branches:
        lines.append("")
        lines.append(f"Unexplored branches: {len(branches)}")
    return "\n".join(lines)


def _format_functions(result: dict) -> str:
    """The list of functions Ghidra found."""
    functions = result.get("functions") or []
    lines = [f"{result.get('count', len(functions))} functions in {result.get('path', '')}",
             ""]
    for func in functions[:120]:
        lines.append(f"  {func.get('address', '?'):>12}  {func.get('name', '?')}")
    if len(functions) > 120:
        lines.append(f"  ... and {len(functions) - 120} more")
    return "\n".join(lines)


def _run_analysis(action: str, path: str, procedure: str) -> tuple[str, str]:
    """Do the work. Returns (title, text) — never raises."""
    from core import reverse as R

    if action == "status":
        state = R.status()
        lines = []
        if state.get("rea"):
            lines.append(f"REA      : {state['rea_version'] or 'installed'} "
                         f"({state['rea']})")
        if state.get("ghidra"):
            lines.append(f"Ghidra   : {state['ghidra_version']} ({state['ghidra']})")
        if state.get("java"):
            lines.append(f"JDK      : {state['java_version']} ({state['java']})")
        for problem in state.get("problems") or []:
            lines.append(f"missing  : {problem}")
        for note in state.get("notes") or []:
            lines.append(f"note     : {note}")
        if not lines:
            lines.append("Nothing found: no REA, no Ghidra, no JDK.")
        return "Reverse engineering — status", "\n".join(lines)

    if action == "doctor":
        result = R.doctor()
        if not result.get("ok"):
            return "Reverse engineering — doctor", f"REA's doctor failed: {result.get('error')}"
        data = result.get("data") or {}
        lines = [f"healthy: {data.get('healthy')}"]
        for inspection in data.get("providerInspections") or []:
            state = "available" if inspection.get("available") else "missing"
            lines.append(f"  {inspection.get('id', '?'):10} {state}")
        for check in data.get("checks") or []:
            if not check.get("ok"):
                lines.append(f"  ! {check.get('name', '?')}: {check.get('detail', '')}")
        return "Reverse engineering — doctor", "\n".join(lines)

    if action == "functions":
        result = R.list_functions(path)
        if not result.get("ok"):
            return "Reverse engineering — functions", f"Ghidra could not list it: {result.get('error')}"
        return "Reverse engineering — functions", _format_functions(result)

    if action == "decompile":
        result = R.decompile(path, procedure)
        if not result.get("ok"):
            return "Reverse engineering — decompile", f"Ghidra could not decompile it: {result.get('error')}"
        header = (f"{result.get('procedure')} at {result.get('address')} "
                  f"({result.get('path')})\n")
        return "Reverse engineering — decompile", header + str(result.get("code", ""))

    # analyze / inspect — the long ones, through REA.
    if action == "inspect":
        result = R.inspect_artifact(path, timeout_s=_TIMEOUT_S)
        title = "Reverse engineering — inspection"
        formatter = _format_inspection
    else:
        result = R.analyze(path, timeout_s=_TIMEOUT_S)
        title = "Reverse engineering — analysis"
        formatter = _format_analysis

    if not result.get("ok"):
        return title, f"REA could not analyse it: {result.get('error')}"
    data = result.get("data") or {}
    evidence = data.get("evidence_id", "")
    body = formatter(data)
    if evidence:
        body += f"\n\nevidence: {evidence}"
    return title, body


def _report(player, title: str, text: str) -> None:
    """Put the result on screen. The player may be None."""
    if player is None:
        return
    try:
        player.write_log(f"Reverse: {title}")
    except Exception:
        pass
    try:
        player.show_content(title, text)
    except Exception:
        pass


def _background(player, action: str, path: str, procedure: str) -> None:
    """The slow part, off the conversation's thread."""
    try:
        title, text = _run_analysis(action, path, procedure)
    except Exception as exc:
        title, text = "Reverse engineering", f"Failed: {exc}"
    _report(player, title, text)


def reverse_engineering(parameters: dict, player=None) -> str:
    """Entry point for the tool. Returns a short sentence, never raises."""
    try:
        from core import reverse as R
        R.enable_logging()
    except Exception:
        pass

    args = dict(parameters or {})
    action = str(args.get("action") or "status").strip().lower()
    path = str(args.get("path") or "").strip()
    procedure = str(args.get("procedure") or "").strip()

    if action == "status":
        # Cheap enough to answer straight away: no analysis, no Ghidra.
        try:
            title, text = _run_analysis("status", path, procedure)
        except Exception as exc:
            return f"Reverse engineering could not report its status: {exc}"
        _report(player, title, text)
        return text.replace("\n", "; ")

    # What is wrong with the request comes before what is wrong with the
    # machine: "unknown action" is a different answer from "no such file",
    # and the user has to be told which one it is.
    if action not in ("analyze", "inspect", "functions", "decompile", "doctor"):
        return (f"Unknown action '{action}'. Use analyze, inspect, functions, "
                "decompile, doctor or status.")
    if not path:
        return "Give the path of the binary to analyse."
    if action == "decompile" and not procedure:
        return "Give the name or address of the function to decompile."

    if action == "doctor":
        return "Checking REA's providers - the result will appear shortly."

    if not Path(path).expanduser().exists():
        return f"There is no file at {path}."

    threading.Thread(target=_background, args=(player, action, path, procedure),
                     daemon=True, name="reverse-engineering").start()
    if action == "analyze":
        return "Analysing it with REA and Ghidra - this takes a moment; the result will appear on screen."
    if action == "inspect":
        return "Inspecting it with REA - the result will appear on screen."
    if action == "functions":
        return "Listing its functions with Ghidra - the result will appear on screen."
    return f"Decompiling {procedure} with Ghidra - the result will appear on screen."


TOOL = {
    "name": "reverse_engineering",
    "description": (
        "Reverse engineers a compiled program without running it: reads a binary, "
        "executable, library or firmware image and reports what it is and what is "
        "inside. analyze: full overview via REA and Ghidra (format, architecture, "
        "segments, function and string counts). inspect: closer look - observations, "
        "unexplored branches and the probes that come next. functions: the list of "
        "functions Ghidra found. decompile: the C-like pseudocode of one function "
        "(give its name or address). doctor: whether the analysis engines are "
        "working here. status: what is installed. NEVER executes the target."),
    "brief": (
        "Reads a binary without running it: analyze, inspect, functions, decompile, "
        "doctor, status."),
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["analyze", "inspect", "functions", "decompile", "doctor", "status"],
                "description": "What to do with the target.",
            },
            "path": {
                "type": "STRING",
                "description": "Full path of the binary to read.",
            },
            "procedure": {
                "type": "STRING",
                "description": "Function name or address, for the decompile action.",
            },
        },
        "required": ["action"],
    },
    "handler": reverse_engineering,
}

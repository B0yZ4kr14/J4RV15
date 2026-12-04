#!/usr/bin/env bash
# The whole path, in one pass.
#
# `flow run` walks the assistant from end to end — what it is, what it
# offers, one real action through its own registry, the brake engaged and
# given back, and the same ground through the interactive session — and
# answers with the evidence of each segment.
#
#   bash examples/run_the_flow.sh
#
# The `freio` segment is the only one that writes anything: it puts the
# brake's file on and takes it off again before it returns. If the brake was
# already on when this started, that segment leaves it alone and says so.

set -uo pipefail
CLI="cli-anything-j4rv15"

${CLI} --json flow run > /tmp/j4rv15-flow.json || {
    echo "the flow did not finish; its answer is in /tmp/j4rv15-flow.json"
    exit 1
}

python3 - <<'PY'
import json

report = json.load(open("/tmp/j4rv15-flow.json"))
print("tree    : %s" % report["app_root"])
print("state   : %s" % report["state_dir"])
print("result  : %s" % ("everything held" if report["ok"] else "something did not hold"))
print()
for segment in report["segments"]:
    print("[%-7s] %-16s %s" % (segment["status"], segment["segment"], segment["detail"]))

freio = next((s for s in report["segments"] if s["segment"] == "freio"), None)
if freio:
    evidence = freio["evidence"]
    refusal = evidence.get("call_while_engaged", {}).get("stderr", "")
    print()
    print("brake file      : %s" % evidence.get("stop_file"))
    print("refused a call  : %s" % refusal[:90])
    print("brake at the end: %s" % ("on" if report["brake_after"]["stopped"] else "off"))
PY

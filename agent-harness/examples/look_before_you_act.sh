#!/usr/bin/env bash
# Look before you act.
#
# The order an agent should follow before it touches the assistant: what is
# running, what it can do, what it is allowed to do, and then — only then —
# the tool itself.
#
#   bash examples/look_before_you_act.sh

set -uo pipefail
CLI="cli-anything-j4rv15"

echo "== 1. is it running, and is the brake on? =="
${CLI} status

echo
echo "== 2. what can it do? =="
${CLI} --json tools list | python3 -c '
import json, sys
data = json.load(sys.stdin)
print("counts:", data["counts"])
for tool in data["tools"][:5]:
    name = tool["name"]
    kind = tool["kind"]
    guarded = tool["guarded"]
    print(f"  {name:<22} {kind:<8} guarded={guarded}")
'

echo
echo "== 3. what would this tool do? (dry run: changes nothing) =="
${CLI} --json call quiz --dry-run

echo
echo "== 4. what did it do? =="
${CLI} audit --limit 5

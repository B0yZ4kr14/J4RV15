"""core/_persona_tests.py — the character's wishes must arrive WHOLE.

Run: python core/_persona_tests.py

The persona is a short list of wishes the user gives their assistant. Each
one is an ASPECT and a HOW, and the HOW is a sentence — often a sentence
with a list in it, because that is where the exceptions live:

    "... o vocabulário do Brasil: 'celular' (não 'telemóvel') ... — mas os
     termos técnicos continuam em inglês, como são usados por quem trabalha
     com eles: download, setup, browser, login, password, link, file,
     streaming, deploy, bug, script, build, server, screenshot, plugin,
     prompt, token; não os traduza, diga-os em inglês dentro da frase em
     português"

WHAT IS MEASURED HERE
  * a wish written whole comes back whole: saved, then loaded, the same
    text. A limit that cuts an instruction is a limit that EATS a rule —
    and the rule that gets eaten is the one at the end, which is where the
    exceptions are;
  * a cut happens at a WORD boundary, never in the middle of a word;
  * a cut is SAID OUT LOUD. A silent cut is how "keep the technical terms
    in English" became "keep the technical terms conti";
  * the whole block stays inside a size the instruction can carry, and a
    persona that no longer fits is REFUSED, not quietly trimmed;
  * what the model reads is what the user wrote.

Nothing here touches the real settings: the config file is redirected to a
temporary one for the length of the test.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


from core import persona  # noqa: E402
from memory import config_manager as CM  # noqa: E402

# ── a temporary settings file, so the real one is never touched ─────────────
_tmp = Path(tempfile.mkdtemp(prefix="j4rv15-persona-"))
_real_dir, _real_file = CM.CONFIG_DIR, CM.CONFIG_FILE
CM.CONFIG_DIR = _tmp
CM.CONFIG_FILE = _tmp / "api_keys.json"

# The configurator's own vocabulary instruction: it names the words that stay
# in English and forbids translating them. It is longer than the old limit of
# 240 characters, and the limit ate exactly the part that says which terms,
# leaving "os termos técnicos conti".
LONG = (
    "o vocabulário do Brasil: 'celular' (não 'telemóvel'), 'time' (não "
    "'equipa'), 'ônibus' (não 'autocarro'), 'matemática' (não 'maths'), "
    "'parafuso' (não 'prego'), 'celular' para telemóvel, 'faturar' para "
    "render-se — mas os termos técnicos continuam em inglês, como são "
    "usados por quem trabalha com eles: Download, setup, browser, login, "
    "password, link, file, streaming, deploy, bug, script, build, server, "
    "screenshot, plugin, prompt, token; não os traduza, diga-os em inglês "
    "dentro da frase em português"
)

try:
    persona.save([])

    # ── a wish written whole comes back whole ───────────────────────────────
    check("the instruction is longer than the old limit of 240",
          len(LONG) > 240, len(LONG))

    persona.set_aspect("vocabulário", LONG)
    loaded = {p["aspect"]: p["how"] for p in persona.load()}
    got = loaded.get("vocabulário", "")
    check("a wish written whole comes back whole", got == LONG,
          f"lost {len(LONG) - len(got)} characters")
    check("the list of English technical terms survived",
          "prompt, token" in got, got[-90:])
    check("the rule that forbids translating them survived",
          "não os traduza" in got, got[-90:])

    # ── and what the model reads is what the user wrote ────────────────────
    block = persona.prompt_block()
    check("the prompt carries the whole instruction", LONG in block,
          "the instruction block does not carry it")
    check("the prompt carries the terms in English", "prompt, token" in block)

    # ── a cut happens at a WORD boundary ───────────────────────────────────
    # A word of seven characters, so that neither the old limit of 240 nor
    # the new one of 900 falls on a word boundary by accident: the cut has to
    # be MADE at one, not land on one by luck.
    over = ("janela " * 200).strip()
    words = set(over.split())
    items, _ = persona.set_aspect("longa", over)
    got = next((i["how"] for i in items if i["aspect"] == "longa"), "")
    check("an over-long wish is cut", len(got) < len(over), len(got))
    check("the cut is at a word boundary", got.endswith("janela"), got[-30:])
    check("the cut does not leave half a word",
          bool(got.split()) and got.split()[-1] in words, got[-30:])

    # ── and the cut is SAID OUT LOUD ───────────────────────────────────────
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        persona.set_aspect("silenciosa", "palavra " * 200)
    said = buf.getvalue().lower()
    check("a cut is reported, not silent",
          ("cut" in said or "cort" in said or "long" in said), said[:200])
    check("the report names the wish", "silenciosa" in said, said[:200])

    # ── and the USER is told, through the tool that answers them ───────────
    from actions.persona import persona_action
    answer = persona_action({"action": "set", "aspect": "grande",
                             "how": "janela " * 200})
    check("the tool tells the user the wish was cut",
          "cut" in answer.lower() and "grande" in answer.lower(), answer[:220])
    check("the tool still says what was kept", "wishes=" in answer, answer[:220])
    persona.remove_aspect("longa")
    persona.remove_aspect("silenciosa")
    persona.remove_aspect("grande")

    # ── the whole block stays inside a size ────────────────────────────────
    limit = getattr(persona, "MAX_TOTAL", 0)
    check("the persona declares a size for the whole block", limit > 0, limit)

    # Only the vocabulary wish is left, so what refuses the list below is the
    # SIZE and not the number of wishes.
    refused = ""
    for i in range(20):
        try:
            persona.set_aspect(f"aspecto {i}", "palavra " * 100)
        except ValueError as e:
            refused = str(e).lower()
            break
    total = sum(len(i["how"]) for i in persona.load())
    check("the block stays inside its size", bool(limit) and total <= limit,
          f"{total} > {limit}")
    check("a persona that no longer fits is refused, not quietly trimmed",
          "limit" in refused, refused[:160])
    check("there is still more than one wish", len(persona.load()) >= 2,
          len(persona.load()))

    # ── and the file on disk is what comes back ────────────────────────────
    on_disk = json.loads(CM.CONFIG_FILE.read_text(encoding="utf-8"))
    check("the file holds the persona", "persona" in on_disk, sorted(on_disk))
    check("the file's vocabulary wish is the whole one",
          any(i.get("aspect") == "vocabulário" and i.get("how") == LONG
              for i in on_disk.get("persona") or []))

except Exception as e:  # a crash is a failure, not an excuse to stay silent
    FAIL += 1
    print(f"FAIL the suite ran to the end {type(e).__name__}: {e}")
finally:
    CM.CONFIG_DIR, CM.CONFIG_FILE = _real_dir, _real_file

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

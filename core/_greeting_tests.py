"""core/_greeting_tests.py — the opening line must not be in a language the
user did not choose.

Run: python core/_greeting_tests.py

THE PROBLEM
    The clap launcher's welcome line has a default, and the default is an
    ENGLISH sentence: "Welcome home, sir." It is spoken word for word — the
    model is told to say exactly that and nothing else — and the briefing
    then continues "in the same language as that line", so the time check
    after it is English too.

    Measured on 2026-12-04, with Brazilian Portuguese chosen and the whole
    conversation in Portuguese, every start of the assistant began:

        "Welcome home, sir."
        "It is 10:53, sir, and I am fetching the news, after noting our
         fragmented chatter yesterday."

    Two English sentences, before the news switched to Portuguese. The
    language ladder in core/language.py decides every other layer — the
    reply, the briefing's language clause, the voice, the news — and the
    greeting was the one layer that never asked it.

WHAT IS MEASURED HERE
  * the line the USER wrote is always spoken, word for word: it is their
    words, in their language;
  * the DEFAULT line is spoken only when English is what the assistant
    speaks;
  * with nothing chosen at all, the project's own language keeps the
    default — an English install must not lose its greeting;
  * a greeting switched off stays switched off;
  * main.py asks core/language.py for the line, in every place that speaks
    it, and never reads the English default on its own.

Nothing here touches the real settings: the config file is redirected to a
temporary one for the length of the test.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


from core import language  # noqa: E402
from memory import config_manager as CM  # noqa: E402

# ── a temporary settings file, so the real one is never touched ─────────────
_tmp = Path(tempfile.mkdtemp(prefix="j4rv15-greeting-"))
_real_dir, _real_file = CM.CONFIG_DIR, CM.CONFIG_FILE
CM.CONFIG_DIR = _tmp
CM.CONFIG_FILE = _tmp / "api_keys.json"

try:
    # ── the default line is English, and it says that it is the default ─────
    clap = CM.get_clap_launcher()
    check("the default line is the English one",
          clap.get("welcome") == "Welcome home, sir.", clap.get("welcome"))
    check("the line says whether it is the default",
          clap.get("welcome_default") is True, clap.get("welcome_default"))

    # ── a language the user chose: the English default is not spoken ────────
    CM.save_speaking_language("pt-BR")
    check("with Brazilian Portuguese, the English default is not spoken",
          language.greeting_line() == "", language.greeting_line())

    # ── English chosen: it is the language of the line, so it is spoken ────
    CM.save_speaking_language("en")
    check("with English, the default line is spoken",
          language.greeting_line() == "Welcome home, sir.", language.greeting_line())

    # ── nothing chosen: the project's own language keeps the greeting ──────
    CM.save_speaking_language("")
    check("with nothing chosen, the default line is still spoken",
          language.greeting_line() == "Welcome home, sir.", language.greeting_line())

    # ── a line the USER wrote is always spoken, word for word ──────────────
    CM.update_config(clap_launcher={"welcome": "Bem-vindo de volta, Sir."})
    CM.save_speaking_language("en")
    check("a line the user wrote is spoken",
          language.greeting_line() == "Bem-vindo de volta, Sir.",
          language.greeting_line())
    CM.save_speaking_language("pt-BR")
    check("a line the user wrote is spoken whatever the language",
          language.greeting_line() == "Bem-vindo de volta, Sir.",
          language.greeting_line())

    # ── and a greeting switched off stays off ──────────────────────────────
    CM.update_config(clap_launcher={"welcome": "Bem-vindo de volta, Sir.", "greet": False})
    check("a greeting switched off is not spoken", language.greeting_line() == "",
          language.greeting_line())
    CM.update_config(clap_launcher={"greet": True})

    # ── main.py asks the ladder, in every place that speaks the line ───────
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    check("main.py never reads the line from the settings on its own",
          '["welcome"]' not in src,
          [ln.strip() for ln in src.splitlines() if '["welcome"]' in ln][:3])
    check("main.py asks core/language.py for the line",
          src.count("_greeting_line()") >= 3, src.count("_greeting_line()"))

    # ── and an empty line is skipped, not spoken as an empty sentence ──────
    body = src.split("async def _welcome_home", 1)[-1].split("async def _send_startup_briefing", 1)[0]
    check("an empty line is skipped",
          "if not line:" in body,
          [ln.strip() for ln in body.splitlines() if "line" in ln][:4])

except Exception as e:  # a crash is a failure, not an excuse to stay silent
    FAIL += 1
    print(f"FAIL the suite ran to the end {type(e).__name__}: {e}")
finally:
    CM.CONFIG_DIR, CM.CONFIG_FILE = _real_dir, _real_file

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

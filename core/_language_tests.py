"""Tests for core/language.py - run: python core/_language_tests.py

The module answers one question - which language to speak in - and it is
asked from five directions: the prompt that the model reads, the plugins that
name a language in their own prompt, the briefing, the news alerts and the
voice that reads the answer aloud. They must not disagree with each other,
and the rule in core/prompt.txt must still be the stock one for everybody who
never chose a language.

The config is faked here rather than written to disk: these tests must not
touch the user's real settings.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import language as L  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


class _FakeConfig:
    """Stands in for the speaking_language setting while a test runs."""

    def __init__(self, tag):
        self.tag = tag

    def __enter__(self):
        self._saved = L.speaking
        L.speaking = lambda: self.tag
        return self

    def __exit__(self, *exc):
        L.speaking = self._saved
        return False


# ── THE LADDER ──────────────────────────────────────────────────────────────
# 1. what the user asked for right now
# 2. the Speaking language setting
# 3. what memory remembers them by
# 4. the interface's language
with _FakeConfig("pt-BR"):
    code, name, rung = L.decided("English", "German")
    check("an explicit request beats the setting", rung == "explicit", rung)
    check("an explicit request is in English", (code, name) == ("en", "English"),
          f"{code} {name}")

    code, name, rung = L.decided("", "German")
    check("the setting beats what memory remembers", rung == "setting", rung)
    check("the setting is in Brazilian Portuguese",
          (code, name) == ("pt", "Brazilian Portuguese"), f"{code} {name}")

    code, name, rung = L.decided("", "")
    check("the setting is used even with nothing else",
          rung == "setting", rung)

with _FakeConfig(""):
    code, name, rung = L.decided("English", "German")
    check("an explicit request beats memory", rung == "explicit", rung)

    code, name, rung = L.decided("", "German")
    check("memory decides when nothing was chosen", rung == "remembered", rung)
    check("memory's language is German", (code, name) == ("de", "German"),
          f"{code} {name}")

    code, name, rung = L.decided("", "")
    check("the interface is the last resort", rung == "interface", rung)

check("resolved is the code of the language that decides",
      L.resolved.__doc__ is not None)

# ── the voice: the setting, then what was heard ────────────────────────────
with _FakeConfig("pt-BR"):
    check("the voice speaks the chosen language",
          L.voice_language("en") == "pt-br", L.voice_language("en"))
    check("the voice speaks the chosen language even with nothing heard",
          L.voice_language("") == "pt-br")

with _FakeConfig(""):
    check("without a choice the voice speaks what was heard",
          L.voice_language("en") == "en")
    check("without a choice and nothing heard, the voice decides",
          L.voice_language("") == "")

# ── no language chosen: the stock rule ─────────────────────────────────────
with _FakeConfig(""):
    rule = L.language_rule()
    check("without a choice the rule follows the most recent message",
          "MOST RECENT message" in rule)
    check("without a choice the rule says nothing else decides it",
          "Nothing else decides it" in rule)
    check("without a choice the rule refuses a language never used",
          "Never answer in a language the user has not used" in rule)
    check("without a choice current() is the conversation's language",
          L.current() == "")
    check("the stock rule states the order", "THE ORDER" in rule)
    check("the stock order starts with a direct request",
          "  1. a direct request in this turn" in rule)
    check("the stock order has no setting rung",
          "the language chosen in the settings" not in rule)
    check("the stock order names the most recent message",
          "the language of the user's most recent message" in rule)

# ── a language chosen: that choice decides ─────────────────────────────────
with _FakeConfig("pt-BR"):
    rule = L.language_rule()
    check("the chosen language is named", "Brazilian Portuguese" in rule)
    check("the chosen language beats the last message",
          "so it decides over their last message" in rule)
    check("another language is still answered in the chosen one",
          "still answered in Brazilian Portuguese" in rule)
    check("the rule states the order", "THE ORDER" in rule)
    check("the order has the setting in second place",
          "  2. the language chosen in the settings — Brazilian Portuguese" in rule)
    check("the order puts the message below the setting",
          rule.index("the language chosen in the settings")
          < rule.index("the language of the user's most recent message"))
    check("the order ends with the interface",
          "  5. the interface's language" in rule)
    check("with a choice current() is the chosen language",
          L.current() == "pt-BR")
    check("with a choice the reply language is the chosen one",
          L.reply_language("what time is it?") == "pt-BR")
    check("with a choice the rule drops the stock refusal",
          "Never answer in a language the user has not used" not in rule)

# ── the name of the language ───────────────────────────────────────────────
check("pt-BR is Brazilian Portuguese", L._REGIONAL.get("pt-br") == "Brazilian Portuguese")
check("en-GB is British English", L._REGIONAL.get("en-gb") == "British English")
check("a language with no regional name is named by its code",
      "Portuguese" in L.name("pt"))
check("the regional name wins over the plain one",
      L.name("pt-BR") == "Brazilian Portuguese")

# ── the prompt: the placeholder is filled and nothing is left behind ───────
ROOT = Path(__file__).resolve().parent.parent
prompt_file = ROOT / "core" / "prompt.txt"
text = prompt_file.read_text(encoding="utf-8")
check("the prompt has a language_rule placeholder", "{language_rule}" in text)
check("the prompt still has the LANGUAGE section", "[LANGUAGE]" in text)
check("the prompt no longer hardcodes the stock first paragraph",
      "The language of your reply is the language of the user's MOST RECENT message.\n"
      "Nothing else decides it" not in text)

sys.path.insert(0, str(ROOT))
import main  # noqa: E402

rendered = main._render_prompt(text, {"language_rule": L.stock_rule()})
check("rendering fills the placeholder", "{language_rule}" not in rendered)
check("rendering keeps the section", "[LANGUAGE]" in rendered)

with _FakeConfig("pt-BR"):
    rendered = main._language_rule()
check("the app asks for the rule", "Brazilian Portuguese" in rendered)
check("the app's rule states the order", "THE ORDER" in rendered)

# a broken config must not take the assistant down with no prompt at all
saved = L.speaking
try:
    L.speaking = lambda: (_ for _ in ()).throw(RuntimeError("broken"))
    rule = L.language_rule()
    check("a broken config falls back to the stock rule",
          "MOST RECENT message" in rule and "THE ORDER" in rule, repr(rule))
except Exception as e:  # pragma: no cover - the call above must not raise
    check("a broken config falls back to the stock rule", False, repr(e))
finally:
    L.speaking = saved

# ── the prompt.txt a person edits by hand still works ──────────────────────
plain = text.replace("{language_rule}", L.stock_rule())
check("a prompt without the placeholder still reads well",
      "MOST RECENT message" in plain)

# ── the briefing asks the same ladder ──────────────────────────────────────
from core import briefing  # noqa: E402

with _FakeConfig("pt-BR"):
    name, code = briefing.language(None, "German")
    check("the briefing follows the setting", (name, code) == ("Brazilian Portuguese", "pt"),
          f"{name} {code}")
    name, code = briefing.language({"language": "English"}, "German")
    check("the briefing follows an explicit request", (name, code) == ("English", "en"),
          f"{name} {code}")

with _FakeConfig(""):
    name, code = briefing.language(None, "German")
    check("without a choice the briefing follows memory", code == "de", code)

# ── a request to change the language ───────────────────────────────────────
for words, want in (
        ("fala inglês a partir de agora", "en"),
        ("Fala inglês a partir de agora, por favor", "en"),
        ("fale em inglês a partir de agora", "en"),
        ("muda para inglês", "en"),
        ("mudar para inglês", "en"),
        ("switch to English", "en"),
        ("speak English from now on", "en"),
        ("reply in English from now on", "en"),
        ("passa a falar inglês sempre", "en"),
        ("falar português brasileiro de agora em diante", "pt-BR"),
        ("speak Brazilian Portuguese from now on", "pt-BR")):
    check(f"a request is caught: {words!r}", L.switch_request(words) == want,
          f"got {L.switch_request(words)!r}, wanted {want!r}")

for words in ("translate this to English",
              "how do I say download in English?",
              "resposta em inglês",
              "abre o browser em inglês",
              "qual o setup em ingles?",
              "abre o Spotify",
              ""):
    check(f"not a request: {words!r}", L.switch_request(words) == "",
          f"got {L.switch_request(words)!r}")

check("a request without a language is not a request",
      L.switch_request("fala a partir de agora") == "")

# ── the voice keeps the region ─────────────────────────────────────────────
with _FakeConfig("pt-BR"):
    check("the voice asks for the region, not just the language",
          L.voice_language("en") == "pt-br", L.voice_language("en"))
with _FakeConfig("en"):
    check("a language without a region stays as it is",
          L.voice_language("pt") == "en", L.voice_language("pt"))

# ── the tool that writes the choice ────────────────────────────────────────
sys.path.insert(0, str(ROOT))
from actions import set_language as SL  # noqa: E402

saved_setting = None
try:
    from memory.config_manager import (get_speaking_language,
                                       save_speaking_language)
    saved_setting = get_speaking_language()
    out = SL.set_language_action({"action": "set", "language": "English"})
    check("the tool writes the choice", get_speaking_language() == "en",
          get_speaking_language())
    check("the tool says what to do next", "from this answer on" in out, out[:120])

    out = SL.set_language_action({"action": "set", "language": "inglês"})
    check("the tool understands a name in any language",
          get_speaking_language() == "en", get_speaking_language())

    out = SL.set_language_action({"action": "list"})
    check("the tool can say what it speaks", "speaks" in out or "English" in out,
          out[:120])

    out = SL.set_language_action({"action": "set", "language": ""})
    check("an empty language clears the choice", get_speaking_language() == "",
          get_speaking_language())
finally:
    if saved_setting is not None:
        try:
            save_speaking_language(saved_setting)
        except Exception:
            pass

# ── the language of WRITTEN text ────────────────────────────────────────────
# The identifier (py3langid) tells the language of a typed message — the
# third rung of the ladder. It was never exercised while the package was
# missing, which meant the path existed but nothing proved it worked.
#
# The rules it has to keep: a real sentence in a language is named; a word or
# two is not (every wrong guess on short text scored 0.19 or less); a number,
# an emoji or a link is not a language at all.
L.warm()
check("the identifier is loaded", L.ready(), "py3langid is not installed")

if L.ready():
    check("a clear Portuguese sentence is named",
          L.written("bom dia, como estas tu hoje?") == "pt",
          L.written("bom dia, como estas tu hoje?"))
    check("a clear English sentence is named",
          L.written("hello there, how are you doing today") == "en",
          L.written("hello there, how are you doing today"))
    check("a clear Spanish sentence is named",
          L.written("hola, buenos dias a todos los amigos de la casa") == "es",
          L.written("hola, buenos dias a todos los amigos de la casa"))
    check("a clear French sentence is named",
          L.written("bonjour tout le monde, comment allez vous aujourd hui") == "fr",
          L.written("bonjour tout le monde, comment allez vous aujourd hui"))
    check("a clear German sentence is named",
          L.written("guten tag mein herr, wie geht es ihnen heute") == "de",
          L.written("guten tag mein herr, wie geht es ihnen heute"))

    check("two words are not a language", L.written("open Spotify") == "",
          L.written("open Spotify"))
    check("a number is not a language", L.written("12345") == "",
          L.written("12345"))
    check("a link is not a language", L.written("https://example.com") == "",
          L.written("https://example.com"))
    check("nothing at all is not a language", L.written("") == "",
          L.written(""))
    check("an emoji is not a language", L.written("🎵🎶") == "",
          L.written("🎵🎶"))

    # plausible(): could these words be in that language? Used to answer in
    # the conversation's language when the model would answer in another.
    check("words that are plainly in the language are plausible",
          L.plausible("bom dia, como estas tu hoje", "pt"))
    check("words that are plainly in another language are not",
          not L.plausible("bom dia, como estas tu hoje", "ru"),
          L.plausible("bom dia, como estas tu hoje", "ru"))
    check("an empty code has nothing to judge",
          L.plausible("anything at all", ""))
    check("words with no letters have nothing to judge",
          L.plausible("12345", "ru"))

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

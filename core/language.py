"""
core/language.py — which language to answer in, for any language, offline.

Speech arrives with the language it was heard in. Typed words, a phone message
and a plugin's request arrived with nothing, and the model then took the
language from memory or settings: typed English questions were answered in
Turkish 8 times in 102 turns, an English "summarize <link>" was summarized in
Turkish (bench 2026-10-25). With the language NAMED in the request, 0.

    written(text)        the language `text` is written in, "" when unsure
    note(code, words)    a language the user just WROTE in (typed, phone)
    heard(code, p, text) a language speech was recognised in -> the language
                         to answer this turn in, and whether to recognise it
                         again in that language (see "THE CONVERSATION'S
                         LANGUAGE" below)
    current()            the conversation's language
    reply_language(words) written(words), else the conversation's, else the
                         interface language the user chose
    name(code)           "German", "Japanese" ... for a prompt

THE CONVERSATION'S LANGUAGE (2026-10-27)
    One language per conversation, kept between sessions, changed only on
    real evidence. Measured on the subscription's speech server (bench
    lang_flip.py, 105 recognitions, 5 languages, 3 noise levels): Whisper
    names the wrong language for 36 of them - one-word replies ("Ja" ->
    English, "Evet" -> English "Have it"), short commands with a brand name
    ("Spiel Spotify" -> English 0.91, "Ouvre Spotify" -> English 0.97), and
    sentences with loanwords ("Check mal meine E-Mails" -> English "Check my
    minor emails") - while a real change of language ("Can you answer me in
    English from now on?") was named at 0.98-0.998 with many words. The old
    rule switched on 0.65 and 12 characters: a German speaker was answered in
    English after "Spiel Spotify" (members, 2026-10-27).
    Now a sentence in another language counts only when it is sure
    (_SURE_P) AND long enough (_SURE_WORDS); it is answered in that language,
    but the conversation moves to it only when the next one is in it too (a
    German speaker naming an English song gets that one answer in English,
    and "Lauter bitte" after it is German again). Anything less is recognised
    again in the conversation's language - the words come out right as well
    ("Check mal meine e-mails", "Evet"). Replayed on the same 105: wrong
    reply language 34 -> 0.
    Before any sure sentence (a new install) the conversation's language is
    the interface's, held loosely: never forced on the user's words, and
    their first sentence of a few words (_LOOSE_P, _FIRST_WORDS) in another
    language takes over at once.

The identifier is py3langid (97 languages, deterministic, under a millisecond
a message, ~0.5 s and ~75 MB to load - once, see warm()). Below _MIN it
abstains: on short real messages every wrong guess ("ok", "merci", "open
Spotify", "summarize") scored 0.19 or less, every right one 0.30 or more;
and the first language must be 1.3 times as likely as the second (34
sentences, 26 languages: 32 named right, 0 wrong, only near neighbours held).
"""
from __future__ import annotations

import re
import threading

_MIN = 0.30
_MARGIN = 1.3          # the first language this many times as likely as the second
_SURE_P = 0.95         # speech in another language counts from this probability...
_SURE_WORDS = 3        # ...and this many words (every measured flip had fewer, or less)
_AGAIN_P = 0.90        # the next sentence in that language, however short, moves the conversation
_FIRST_P = 0.80        # with nothing sure yet, a clear sentence sets the language at once
_FIRST_WORDS = 2
_LOOSE_P = 0.50        # ...and over the interface's language, which nobody has said yet
_WRITE_WORDS = 3       # typed words in another language move the conversation from this many
_LINKS = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+")
_lock = threading.Lock()
_ident = None
_failed = False
_current = ""
_sure = False          # the conversation's language was confirmed by the user's own words
_pending = ""          # another language heard surely once; the next sentence decides
_loaded = False

# The stock [LANGUAGE] opening of core/prompt.txt, word for word. It is
# reproduced here so that a prompt.txt with no {language_rule} in it still
# behaves the way it always did.
_STOCK_LEAD = (
    "The language of your reply is the language of the user's MOST RECENT message.\n"
    "Nothing else decides it — not what is stored in memory, not the language of\n"
    "these instructions, not the language a tool answered in.\n"
    "Memory may record which language this person has used before. That is history,\n"
    "not an instruction: if they speak another language today, answer in that one.\n"
)

# Kept for the callers that want the whole stock rule in one piece (the
# fallback in main.py, and the tests).
def stock_rule() -> str:
    """The whole stock [LANGUAGE] block: no language chosen, so the order
    starts at the user's most recent message."""
    return (_STOCK_LEAD
            + _ladder()
            + "\nNever answer in a language the user has not used in this "
              "conversation.")

# The name an English speaker uses for a regional variant. Babel says
# "Portuguese (Brazil)"; a person says "Brazilian Portuguese", and the model
# reads the second one faster and answers in it more consistently.
_REGIONAL = {
    "pt-br": "Brazilian Portuguese",
    "pt-pt": "European Portuguese",
    "en-us": "American English",
    "en-gb": "British English",
    "en-au": "Australian English",
    "en-ca": "Canadian English",
    "en-ie": "Irish English",
    "en-in": "Indian English",
    "zh-cn": "Simplified Chinese",
    "zh-tw": "Traditional Chinese",
    "zh-hk": "Traditional Chinese",
    "nb-no": "Norwegian Bokmål",
    "sr-rs": "Serbian",
}


def _identifier():
    global _ident, _failed
    if _ident is None and not _failed:
        with _lock:
            if _ident is None and not _failed:
                try:
                    from py3langid.langid import MODEL_FILE, LanguageIdentifier
                    _ident = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
                except Exception as e:
                    _failed = True
                    print(f"[Language] the language of typed text cannot be told here: {type(e).__name__}")
    return _ident


def _warm_identifier() -> None:
    """Load the identifier now (a background thread at start), not on the
    first typed message.

    It is NOT called warm() on purpose: there is another warm() further down
    this module, and a second definition of the same name silently replaces
    the first — which is exactly what happened. The identifier was therefore
    never loaded at startup, and every typed message paid for the model.
    """
    _identifier()


def ready() -> bool:
    """The identifier is loaded (or cannot be): asking now does not wait."""
    return _ident is not None or _failed


def written(text: str) -> str:
    """The ISO 639-1 code of the language `text` is written in, "" when unsure.
    Links and addresses are not words of any language and are left out."""
    words = _LINKS.sub(" ", str(text or ""))
    if not re.search(r"[^\W\d_]", words):
        return ""                                    # no letters: numbers, emoji, a link
    ident = _identifier()
    if ident is None:
        return ""
    try:
        ranked = ident.rank(words)[:2]
    except Exception:
        return ""
    if not ranked:
        return ""
    (code, prob), runner = ranked[0], (ranked[1][1] if len(ranked) > 1 else 0.0)
    # Sure, and clearly ahead: near neighbours (Indonesian 0.46 / Malay 0.53)
    # are not named - "Malay" for Indonesian words got Malaysian lines.
    return str(code) if prob >= _MIN and prob >= _MARGIN * runner else ""


def plausible(words: str, code: str, top: int = 5) -> bool:
    """Could `words` be in language `code`? Among the identifier's `top`
    candidates for them, even when it is unsure: Turkish is 3rd for
    "listeme 2 kilo domates ekle", Spanish 19th - a Spanish reply to it is not
    plausible. True when there is nothing to judge by."""
    code = str(code or "").split("-")[0].lower()
    text = _LINKS.sub(" ", str(words or ""))
    if not code or not re.search(r"[^\W\d_]", text):
        return True
    ident = _identifier()
    if ident is None:
        return True
    try:
        return code in [c for c, _ in ident.rank(text)[:top]]
    except Exception:
        return True


def _word_count(text: str) -> int:
    return len(re.findall(r"[^\W\d_]+", _LINKS.sub(" ", str(text or ""))))


def _load() -> None:
    """The conversation's language as the last session left it."""
    global _loaded, _current, _sure
    if _loaded:
        return
    _loaded = True
    try:
        from memory.config_manager import load_api_keys
        saved = str(load_api_keys().get("conversation_language") or "").strip().lower()
    except Exception:
        saved = ""
    if saved and not _current:
        _current, _sure = saved, True


def _set(code: str, sure: bool = True) -> None:
    global _current, _sure, _pending
    code = str(code or "").strip().lower()
    if not code:
        return
    changed = code != _current
    _current, _pending = code, ""
    _sure = _sure or sure if not changed else sure
    if changed and sure:
        try:
            from memory.config_manager import update_config
            update_config(conversation_language=code)
        except Exception:
            pass


def note(code: str, words: int | str | None = None) -> None:
    """The user just WROTE in `code` (typed, a phone message). Writing is
    deliberate, but "ok" or "open Spotify" says little: the conversation
    moves only for _WRITE_WORDS words or more (`words`: a count or the text),
    or when nothing is sure yet."""
    _load()
    code = str(code or "").strip().lower()
    if not code or code == _current:
        return
    n = _word_count(words) if isinstance(words, str) else (_WRITE_WORDS if words is None else int(words))
    if n >= _WRITE_WORDS or not _sure:
        _set(code)


def heard(code: str, probability: float, text: str) -> tuple[str, bool]:
    """Speech was recognised as `code` with `probability` ("text" = its
    words). Returns (the language to answer this turn in, recognise again in
    it?) and moves the conversation's language when the evidence says so -
    see "THE CONVERSATION'S LANGUAGE" above."""
    global _pending, _sure
    _load()
    code = str(code or "").strip().lower()
    p = float(probability or 0.0)
    n = _word_count(text)
    if not _current:
        base = interface()
        if not base:
            if code:
                _set(code, sure=p >= _FIRST_P and n >= _FIRST_WORDS)
            return code, False
        _set(base, sure=False)
    if not code or code == _current:
        _pending = ""
        if code and p >= _FIRST_P and n >= _FIRST_WORDS:
            _sure = True
        return _current, False
    if not _sure:
        # Nothing the user said has confirmed it yet (a new install: the
        # interface's language). A guess is never forced on their words: a
        # Spanish question recognised again as English came out as English
        # ("What time will tomorrow in Madrid?") and held the conversation
        # there (bench 2026-10-27). Their own sentence takes over.
        if p >= _LOOSE_P and n >= _FIRST_WORDS:
            _set(code, sure=p >= _FIRST_P or n >= _SURE_WORDS)
        return code, False
    if p >= _SURE_P and n >= _SURE_WORDS or (_pending == code and p >= _AGAIN_P):
        if _pending == code:
            print(f"[Language] the conversation moves to {code} ({p:.0%}, {n} words, twice)")
            _set(code)
        else:
            _pending = code
            print(f"[Language] this sentence is {code} ({p:.0%}, {n} words); "
                  f"the conversation stays {_current} unless the next one is too")
        return code, False
    print(f"[Language] heard as {code} ({p:.0%}, {n} words) - taken as {_current}, recognised again")
    return _current, True


# ── A REQUEST TO CHANGE THE LANGUAGE ────────────────────────────────────────
# "Fala inglês a partir de agora" has to be caught in the user's own words,
# because the setting it writes is the only thing that makes the assistant
# speak that language from then on. Two things must be there: the NAME of a
# language, and a word that says the change is permanent.
#
# The second one is what keeps this honest. "Translate this to English" and
# "how do I say download in English?" name a language and mean nothing else —
# without the marker they are answered, not obeyed.

_PERMANENT = re.compile(
    r"(?i)\b(from\s+now\s+on|henceforth|permanently|permanent|"
    r"a\s+partir\s+de\s+agora|de\s+agora\s+em\s+diante|daqui\s+em\s+diante|"
    r"para\s+sempre|sempre|always|going\s+forward)\b")

_SWITCH = re.compile(
    r"(?i)\b(switch\s+to|switch\s+language\s+to|change\s+(?:the\s+)?language\s+to|"
    r"change\s+to|muda(?:r)?\s+para|mudar\s+para|troca(?:r)?\s+para|trocar\s+para|"
    r"passa(?:r)?\s+a\s+falar|passar\s+a\s+falar)\b")

# The regional names, which say more than the language's plain name.
_REGIONAL_TAGS = {
    "brazilian portuguese": "pt-BR", "portugues brasileiro": "pt-BR",
    "portuguese brazil": "pt-BR", "portugues do brasil": "pt-BR",
    "american english": "en-US", "british english": "en-GB",
    "australian english": "en-AU", "canadian english": "en-CA",
    "european portuguese": "pt-PT", "portugues europeu": "pt-PT",
}


def _plain(text: str) -> str:
    """The text without case or accents: "Inglês" and "ingles" are one word."""
    import unicodedata
    folded = unicodedata.normalize("NFD", str(text or ""))
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).casefold()


_names_cache: list[tuple[str, str]] | None = None


def _language_names() -> list[tuple[str, str]]:
    """[(the name as a person would say it, the tag it means)].

    Every name the app knows in every language it knows, plus the regional
    ones — "inglês" and "English" are the same request, and both must be
    caught.

    Built once and kept: the table is a file on disk and babel parses thirty
    locales to name them, and this runs on every turn."""
    global _names_cache
    if _names_cache is not None:
        return _names_cache
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(name: str, tag: str) -> None:
        key = _plain(name)
        if not key or key in seen:
            return
        seen.add(key)
        out.append((key, tag))

    try:
        from core import speech_languages as SL
        for names in SL._table().values():
            if not isinstance(names, dict):
                continue
            for code, name in names.items():
                if isinstance(name, str):
                    add(name, str(code).lower())
    except Exception:
        pass
    try:
        from core.i18n import english_name
        from core.speech_languages import DEFAULT_CODES
        for code in DEFAULT_CODES:
            add(english_name(code), code)
    except Exception:
        pass
    for name, tag in _REGIONAL_TAGS.items():
        add(name, tag)
    # The longer names first, so "brazilian portuguese" is never read as
    # "portuguese" with "brazilian" left over.
    out.sort(key=lambda pair: -len(pair[0]))
    _names_cache = out
    return out


def warm() -> None:
    """Get everything ready before anybody asks: the names every language is
    called by, and the identifier that tells the language of typed text.

    Both are expensive to build — close to a tenth of a second for the names,
    which come from a file and from babel, and about half a second for the
    identifier, which is a 75 MB model — and both belong before a
    conversation starts and not in the middle of one."""
    try:
        _language_names()
    except Exception:
        pass
    try:
        _warm_identifier()
    except Exception:
        pass


def switch_request(text: str) -> str:
    """The language the user asked to speak from now on, "" when they did not.

    "fala inglês a partir de agora" -> "en". "speak English from now on" ->
    "en". "translate this to English" -> "" (it is not a request to change)."""
    words = str(text or "")[:400]
    if not words.strip():
        return ""
    plain = _plain(words)

    marks = [m.start() for m in _PERMANENT.finditer(plain)]
    switches = [m.start() for m in _SWITCH.finditer(plain)]
    if not marks and not switches:
        return ""

    # The language that matters is the one nearest a marker: "switch to
    # English" names it after the marker, "speak English from now on" before.
    best = None
    for name, tag in _language_names():
        for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", plain):
            distance = min((abs(m.start() - p) for p in marks + switches), default=10 ** 6)
            if best is None or distance < best[0]:
                best = (distance, tag)
        if best is not None and best[0] == 0:
            break
    if best is None:
        return ""
    tag = best[1]
    # A name that says the region wins: "Brazilian Portuguese" is pt-BR, not pt.
    for name, regional in _REGIONAL_TAGS.items():
        if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", plain):
            return regional
    return tag


def current() -> str:
    _load()
    return speaking() or _current


def speaking() -> str:
    """The language the user chose the assistant to speak, "" when unset.

    An explicit choice beats both a guess and an accident — that is the whole
    point of the setting (memory/config_manager.py). It is read here, and not
    in the plugins that need it, so that there is ONE place where "which
    language" is answered."""
    try:
        from memory.config_manager import get_speaking_language
        return str(get_speaking_language() or "").strip()
    except Exception:
        return ""


# ── THE LADDER ───────────────────────────────────────────────────────────────
# Which language decides, in order. One list, one place, one answer:
#
#   1. what the user asked for right now — a direct request, this turn
#   2. the Speaking language setting — a choice the user made and can see
#   3. what the caller knows: the language of their most recent message, or
#      the language memory remembers them by
#   4. the interface's language — the menus' language, the last resort
#
# The order is not a preference. 2 beats 3 because a choice the user made
# beats a guess the app made about them; 3 beats 4 because how somebody
# speaks is more about them than how their menus are written; and 4 is last
# because the menus are translated independently of the speech.

def decided(explicit: str = "", remembered: str = "") -> tuple[str, str, str]:
    """(the code that decides, the name to put in a prompt, which rung decided).

    The code and the name come from the same rung, so they can never
    disagree: "pt" and "Brazilian Portuguese" always describe the same
    language. The rung is "explicit", "setting", "remembered" or "interface" —
    a caller that treats the last one differently (the greeting, which fires
    before anybody has spoken) can tell the difference.

    The code is "" when the language is one the app has no code for: the
    user's own words are then better than a wrong guess."""
    rungs = (("explicit", explicit),
             ("setting", speaking()),
             ("remembered", remembered),
             ("interface", interface()))
    for rung, value in rungs:
        text = " ".join(str(value or "").split())[:60]
        if not text:
            continue
        code = code_of(text)
        if code:
            return code, _display(text, code), rung
        return "", text, rung
    return "", "", ""


def resolved(explicit: str = "", remembered: str = "") -> str:
    """The code of the language that decides ("pt"), "" when nothing decides."""
    return decided(explicit, remembered)[0]


def resolved_name(explicit: str = "", remembered: str = "") -> str:
    """The name of the language that decides, for a prompt."""
    return decided(explicit, remembered)[1]


def greeting_line() -> str:
    """The fixed opening line, or "" when the greeting must be the model's own.

    WHY THIS IS HERE
        The clap launcher's welcome line has a default, and the default is an
        ENGLISH sentence this project made up: "Welcome home, sir." It is
        spoken word for word — the model is told to say exactly that and
        nothing else — and the briefing then continues "in the same language
        as that line", so the time check after it is English too.

        Measured on 2026-12-04, with Brazilian Portuguese chosen and the whole
        conversation in Portuguese, every start of the assistant began:

            "Welcome home, sir."
            "It is 10:53, sir, and I am fetching the news, after noting our
             fragmented chatter yesterday."

        Two English sentences, before the news switched to Portuguese. The
        ladder in this module decides every other layer — the reply, the
        briefing's language clause, the voice, the news — and the greeting
        was the one layer that never asked it.

    THE RULE
        A line the USER wrote is always spoken, word for word: it is their
        words, in their language, and a project that second-guesses it is the
        thing this project is against. The DEFAULT is spoken only when
        English is what the assistant speaks; otherwise the greeting is the
        model's own, in the language the ladder decides — and the briefing
        already asks for it, so nothing is lost but the fixed sentence.
    """
    try:
        from memory.config_manager import get_clap_launcher
        clap = get_clap_launcher()
    except Exception:
        return ""
    if not clap.get("greet"):
        return ""
    line = str(clap.get("welcome") or "").strip()
    if not line:
        return ""
    if not clap.get("welcome_default"):
        return line                       # the user's own words
    code = (decided()[0] or "").lower()
    if not code:
        return line                       # nothing decides: the project's own
    return line if code.startswith("en") else ""


def code_of(text: str) -> str:
    """A language code ("pt") from a tag ("pt-BR"), a name ("Portuguese") or a code."""
    try:
        from core import speech_languages as SL
    except Exception:
        return ""
    try:
        found = SL.from_name(text)
        if found:
            return found
        return SL.code(text)
    except Exception:
        return ""


def _display(text: str, code: str) -> str:
    """The name to put in a prompt: the regional one when there is one."""
    regional = _REGIONAL.get(text.lower())
    if regional:
        return regional
    return name(code)


def language_rule() -> str:
    """The [LANGUAGE] paragraph of core/prompt.txt, decided by the setting.

    Both shapes state the ORDER, because an order nobody can read is not a
    precedence. Without a chosen language the order is the stock one: the
    reply follows the user's most recent message. With one, that choice takes
    its place in the order, above the message. The stock rule was written for
    an assistant whose menus and whose speech are in the same language; for
    somebody whose menu is in English and whose speech is in Brazilian
    Portuguese it is simply wrong, and no amount of persona wishes can
    overrule it — core/persona.py says so itself."""
    try:
        tag = speaking()
    except Exception:
        tag = ""
    if not tag:
        return stock_rule()
    try:
        label = _REGIONAL.get(tag.lower()) or name(tag)
    except Exception:
        label = f"the language with ISO code '{tag}'"
    return (
        f"The language of your reply is {label}. The user chose this language in "
        "the settings, and a choice the user made and can see beats any guess the "
        "app made about them — so it decides over their last message, over "
        "memory, and over the interface's language.\n"
        + _ladder(label)
        + f"\nA message written or spoken in another language is still answered in "
          f"{label}: quote the user's own words only where the words themselves "
          "matter, and translate the rest."
    )


def _ladder(setting: str = "") -> str:
    """THE ORDER, as the prompt states it — the same order the code follows.

    Written out here so that the model, the plugins, the briefing and the
    voice are all reading the same list, and a change to it is a change in
    one place."""
    rows = ["  1. a direct request in this turn (\"answer me in English\") — call the "
            "language tool with the language they asked for, in that same turn, and "
            "answer that turn in the language they asked for"]
    n = 2
    if setting:
        rows.append(f"  {n}. the language chosen in the settings — {setting}")
        n += 1
    rows.append(f"  {n}. the language of the user's most recent message")
    n += 1
    rows.append(f"  {n}. what you remember about how they speak")
    n += 1
    rows.append(f"  {n}. the interface's language")
    return ("THE ORDER, and it holds for every reply, greeting, briefing, routine "
            "and message:\n" + "\n".join(rows))


def reset() -> None:
    """Forget the conversation's language (tests; nothing in the app)."""
    global _current, _sure, _pending, _loaded
    _current, _sure, _pending, _loaded = "", False, "", True


def interface() -> str:
    try:
        from core import i18n
        return str(i18n.current() or "").split("-")[0].lower()
    except Exception:
        return ""


def reply_language(words: str = "") -> str:
    """The language to answer `words` in, "" when it is better not to name one.

    A language the user CHOSE comes first, and short-circuits everything
    else: asking the identifier what a sentence is in only to answer in
    another language would be work for nothing. Without a choice: theirs when
    it can be told; else the conversation's; else - only when there is next
    to nothing to read ("ok", "summarize <link>") - the interface's.
    Real words the identifier cannot place ("listeme 2 kilo domates ekle": no
    letter only one language has) name nothing: the model reads them better
    than a guess, and the interface's language there was a wrong one."""
    chosen = speaking()
    if chosen:
        return chosen
    found = written(words) or current()
    if found:
        return found
    return interface() if len(_LINKS.sub(" ", str(words or "")).split()) <= 2 else ""


def voice_language(detected: str = "") -> str:
    """The language the VOICE speaks, by the ladder.

    The language the user was heard speaking is the right answer when nobody
    chose one. When they did, their choice is the right answer: Portuguese
    words read by an English voice are wrong in a way nobody can fix
    afterwards.

    The tag keeps its REGION, because a voice is regional too: "pt-BR" asks
    for a Brazilian voice and not for a European one — they are not the same
    language to the ear, and the difference is exactly what "natively" means
    here.

    The interface's language is NOT a rung here: it says how the menus are
    written, not how the voice talks, and a voice that was told nothing picks
    better than one told the wrong thing."""
    tag = speaking()
    if tag:
        return tag.replace("_", "-").lower()
    return str(detected or "").strip().lower()


def name(code: str) -> str:
    """The English name of a language code, for a prompt; the ISO code itself
    (which a model reads as well) when there is no name for it."""
    code = str(code or "").strip()
    if not code:
        return ""
    regional = _REGIONAL.get(code.lower())
    if regional:
        return regional
    found = ""
    try:
        from core.i18n import english_name
        found = english_name(code) or ""
        if not found or found.lower() == code.lower():
            from core.speech_languages import english_name as speech_name
            found = speech_name(code) or ""
    except Exception:
        found = ""
    if not found or found.lower() == code.lower():
        return f"the language with ISO code '{code}'"
    return found

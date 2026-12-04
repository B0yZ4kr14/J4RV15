"""core/bargein.py — the interruption by voice, as a setting the user changes.

core/aec.py is the signal: the canceller and the detector that work out a
person is talking over the assistant. This is the other half — the three
modes the setting takes, what each of them means, and the request that
changes it.

WHY THE WORDS ARE READ HERE AND NOT ONLY BY THE MODEL
    The model's own tool call (actions/set_barge_in.py) catches the phrasings
    a pattern does not know, and the answer says what changed. But a model
    forgets to call a tool often enough that the persona wishes needed a
    safety net under them too (core/persona.py:catch_missed). A person who
    says "don't interrupt me" and is ignored says it again louder.

WHAT COUNTS AS A REQUEST
    The imperative, and only the imperative: "don't interrupt me" asks for
    the mode to go off, and "can you not interrupt me?" is a question about
    it — answered, not obeyed. The question forms are told apart by the
    auxiliary in front of them ("can you", "podes"), not by the punctuation:
    a request spoken with a rising tone ends in a question mark, and a
    question without one is still a question.
"""
from __future__ import annotations

import re
import unicodedata

# The three modes are named in one place only: memory/config_manager.py, which
# writes them. A second list here is a second truth.
from memory.config_manager import BARGE_IN_MODES as MODES   # noqa: F401 — re-exported

# What each mode means, in words the user hears.
MEANING = {
    "auto": "it decides for itself, and waits until it has heard this room",
    "on": "it always stops when you talk over it",
    "off": "it does not stop when you talk over it",
}

# The same, as a sentence the assistant can say.
SENTENCE = {
    "auto": "I decide myself: I wait until I have heard this room.",
    "on": "I always stop when you talk over me.",
    "off": "I do not stop when you talk over me.",
}

# The words, in the plain text (no case, no accents).
_OFF = re.compile(
    r"\b(?:nao\s+me\s+interromp\w*|nao\s+me\s+corte|nao\s+me\s+interrompa|"
    r"para\s+de\s+me\s+interromper|pare\s+de\s+me\s+interromper|"
    r"deixa\s+de\s+me\s+interromper|sem\s+me\s+interromper|"
    r"don'?t\s+interrupt\s+me|do\s+not\s+interrupt\s+me|never\s+interrupt\s+me|"
    r"stop\s+interrupting\s+me|don'?t\s+cut\s+me\s+off|stop\s+cutting\s+me\s+off)\b")

_ON = re.compile(
    r"\b(?:sempre\s+me\s+interromp\w*|pode(?:s)?\s+me\s+interromper|"
    r"pode(?:s)?\s+interromper[\s-]*me|interrompe[\s-]*me\s+sempre|"
    r"me\s+interrompa\s+sempre|"
    r"always\s+interrupt\s+me|you\s+can\s+interrupt\s+me|"
    r"you\s+may\s+interrupt\s+me|interrupt\s+me\s+whenever|"
    r"always\s+stop\s+when\s+i\s+talk|stop\s+when\s+i\s+talk\s+over\s+you)\b")

_AUTO = re.compile(
    r"\b(?:deixa\s+decidir|deixa\s+com\s+ele|como\s+antes|"
    r"volta\s+ao\s+automatico|de\s+volta\s+ao\s+automatico|modo\s+automatico|"
    r"let\s+it\s+decide|let\s+yourself\s+decide|as\s+it\s+was|"
    r"back\s+to\s+automatic|the\s+automatic\s+way)\b")

# The auxiliary that makes the sentence a question about it.
_ASKING = re.compile(
    r"(?:pode|podes|poderia|podem|consegue|consegues|"
    r"can|could|would|will)\s+$")


def _plain(text: str) -> str:
    """The text without case or accents: "Não" and "nao" are one word."""
    folded = unicodedata.normalize("NFD", str(text or ""))
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).casefold()


def _is_a_question(plain: str, at: int) -> bool:
    """Is the phrase at this place the object of a question?

    "podes nao me interrompar?" asks whether it can be done; it does not ask
    for it to stop. The auxiliary in front is the tell — a request spoken
    with a rising tone ends in a question mark, and that is not enough.
    """
    before = plain[:at]
    return bool(_ASKING.search(before))


def switch_request(text: str) -> str:
    """The mode the user asked for: "auto", "on" or "off" — "" when they did not.

    "don't interrupt me" -> "off". "always interrupt me" -> "on". "let it
    decide" -> "auto".
    """
    plain = _plain(text)
    if not plain.strip():
        return ""
    best = None
    for mode, pattern in (("off", _OFF), ("on", _ON), ("auto", _AUTO)):
        for m in pattern.finditer(plain):
            if _is_a_question(plain, m.start()):
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), mode)
    return best[1] if best else ""


def describe(mode: str) -> str:
    """What the mode means, in words."""
    return MEANING.get(str(mode or "").strip().lower(), MEANING["auto"])

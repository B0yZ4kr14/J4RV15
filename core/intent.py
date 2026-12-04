"""
core/intent.py - did the user actually ask for this?

WHY
    A voice assistant hears everything said in the room. Measured on Mark 60
    (2026-11-28) with the real model: "Where is the gun? I'm still... Ah!",
    said while playing a game, made it phone the user (twice) and take a
    screenshot; "how am I going to close it?", said to nobody, made it close
    Discord. Telling the model in its prompt that not every remark is a
    request did not stop it. Doing the right thing for a real request and
    nothing for a passing remark needs a second look at the moment it matters.

WHAT
    Before a tool with consequences runs (the guarded tools - messages, calls,
    controlling the computer, files, settings - and looking at the screen or the
    camera), one short question goes to a small, fast model: here are the words
    the user said, here is what the assistant is about to do - did they ask for
    it? It sees only those words and the action, nothing else, and answers in
    about half a second. Any language.

    No answer (offline, no key, an error, slow) means yes: the assistant works
    as it did before, never worse.
"""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Optional

# Small and fast; not the model the conversation runs on, so a free key's
# per-model limit (15 requests a minute) is not shared with the conversation.
# Tried in order: one that is gone or busy falls through to the next.
MODELS = ("gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-2.5-flash-lite")

# The ways a model can say "no" without saying it in a boolean.
_NO = {"no", "not", "false", "0", "n", "nao", "não", "nein", "non", "nope"}
_YES = {"yes", "true", "1", "y", "sim", "ja", "já", "sí", "oui", "yep"}

_PROMPT = (
    "A voice assistant heard the user say the words below (speech recognition, any "
    "language). They may be a real request, or thinking aloud, an exclamation, a "
    "worry, a joke, something said to another person in the room, or half a "
    "sentence. The assistant now wants to run the action below. Decide whether the "
    "user clearly asked the assistant for this action - directly, or as an obvious "
    "part of what they asked (looking at the screen to answer a question about the "
    "screen counts). It is NOT a request when it is thinking aloud, an exclamation, "
    "a worry, a joke, a remark to someone else, a plan for later (\"I should text "
    "Ali\"), or the assistant guessing at what might help. When in doubt, it was "
    "not asked. Return JSON: asked (boolean), why (a few words)."
)


def _json_from_text(text: str) -> Optional[dict]:
    """The JSON the model sent, wherever in the answer it is.

    THE ANSWER IS NOT ALWAYS WHERE IT LOOKS
        A model asked for JSON usually sends it in the first part — but not
        always: it may put a sentence in front of it, and a proxy or a local
        engine may wrap it in a markdown fence. Both used to be read as "the
        check could not answer", which means the check fails OPEN and the
        action runs — so a model that had said "no" in a shape the code did
        not understand was overruled by the code.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.startswith("```"):
        body = raw.strip("`").strip()
        if body.lower().startswith("json"):
            body = body[4:].strip()
        raw = body
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start:end + 1]
    try:
        out = json.loads(raw)
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def _read_answer(payload: Any) -> Optional[dict]:
    """The judgement, from whatever shape the answer arrived in."""
    try:
        candidates = payload["candidates"]
    except (KeyError, TypeError, IndexError):
        return None
    if not isinstance(candidates, list):
        return None
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        parts = ((candidate.get("content") or {}).get("parts") or [])
        for part in parts:
            text = (part or {}).get("text") if isinstance(part, dict) else None
            if not isinstance(text, str):
                continue
            found = _json_from_text(text)
            if found is not None:
                return found
    return None


def _is_asked(value: Any) -> bool:
    """Did the model say the user asked for it?

    THE STRING "false" IS A NO
        `bool("false")` is True — so a model that answered with the answer as
        a string had its refusal INVERTED, and the action ran. The schema asks
        for a boolean, but a schema is a request, not a guarantee.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        word = value.strip().lower()
        if word in _NO:
            return False
        if word in _YES:
            return True
    return True          # a shape we do not know: fail open, as everywhere else


def asked(said: str, tool: str, args: Optional[dict] = None, *, api_key: str,
          description: str = "", model: str = "", timeout: float = 4.0) -> tuple[bool, str]:
    """(did the user ask for it, why). Never raises; (True, ...) when unsure
    of the CHECK itself, so a failure never blocks a real request.

    `timeout` is the budget for the WHOLE check, not for one request. The
    check is a gate on the way to an action: a gate that holds the
    conversation for half a minute is worse than no gate, and the model
    behind it is supposed to answer in about half a second.
    """
    said = (said or "").strip()
    if not said or not api_key:
        return True, "nothing to check against"
    action = f"tool: {tool}\narguments: {json.dumps(args or {}, ensure_ascii=False)[:600]}"
    if description:
        action += f"\nwhat it does: {description[:400]}"
    body = {
        "systemInstruction": {"parts": [{"text": _PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text":
            f"The user said:\n\"{said[:800]}\"\n\nThe assistant wants to run:\n{action}"}]}],
        "generationConfig": {
            "temperature": 0, "responseMimeType": "application/json",
            "responseSchema": {"type": "OBJECT", "properties": {
                "asked": {"type": "BOOLEAN"}, "why": {"type": "STRING"}},
                "required": ["asked", "why"]}},
    }
    err = None
    deadline = time.monotonic() + max(0.5, timeout)
    for m in ((model,) if model else MODELS):
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               f"{m}:generateContent?key={api_key}")
        for attempt in range(2):              # one retry on the same model: a busy moment
            left = deadline - time.monotonic()
            if left <= 0.2:
                # THE BUDGET IS GONE
                #     A judgement that arrives after the budget does not
                #     arrive at all: the action goes ahead (the check fails
                #     open) and the conversation keeps moving. A gate that
                #     waits is a gate that makes the assistant slower than it
                #     was before the gate. The remaining budget is computed
                #     again for every attempt, so the retry cannot spend what
                #     the first attempt already used.
                break
            try:
                req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                             headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=left) as r:
                    data = json.load(r)
                answer = _read_answer(data)
                if answer is None:
                    raise ValueError("the answer was not the JSON that was asked for")
                return _is_asked(answer.get("asked", True)), str(answer.get("why", ""))[:120]
            except Exception as e:
                err = e
                code = getattr(e, "code", 0)
                if code in (400, 403, 404):   # this model is not available: the next one
                    break
                if attempt == 0:
                    time.sleep(0.3)
    return True, f"check unavailable ({type(err).__name__})"

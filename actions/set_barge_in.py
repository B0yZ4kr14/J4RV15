"""
actions/set_barge_in.py — whether talking over the assistant stops it, changed
by voice.

"Don't interrupt me", "nao me interrompas", "always stop when I talk over
you", "let it decide": each is one request, and it is kept in the same place
the setting lives (config/api_keys.json, key "barge_in", "mode"), so the
assistant obeys it from this answer on and in every later conversation.

WHY A TOOL AND NOT ONLY A PATTERN
    The user's own words are also read by a pattern (core/bargein.py:
    switch_request), so a request is caught even when the model forgets to
    call anything — which it does often enough for the persona wishes that
    they had a safety net under them too (core/persona.py:catch_missed).
    The tool is the better half: it catches the phrasings the pattern does
    not know, and the model says the answer at once.

ONE ANSWER, NOT TWO
    The result says what to do from this answer on, and the pattern's half
    checks the setting before it acts: when the model already called this,
    the setting is already the wanted mode and the pattern keeps quiet.
"""
from core import bargein, outcome


def _current() -> str:
    """The mode in force, as it is written."""
    try:
        from memory.config_manager import get_barge_in
        mode = str(get_barge_in().get("mode") or "").strip().lower()
        return mode if mode in bargein.MODES else bargein.MODES[0]
    except Exception:
        return bargein.MODES[0]


def set_barge_in_action(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "list").strip().lower()

    if action == "list":
        mode = _current()
        return f"The interruption by voice is '{mode}': {bargein.describe(mode)}."

    if action == "toggle":
        try:
            from memory.config_manager import next_barge_in_mode
            want = next_barge_in_mode(_current())
        except Exception:
            want = bargein.MODES[0]
    elif action == "set":
        want = str(p.get("mode") or "").strip().lower()
        if want not in bargein.MODES:
            return outcome.ask("barge_in", "which mode the user wants it in")
    else:
        return outcome.failed("barge_in", f"unknown action '{action}'")

    try:
        from memory.config_manager import save_barge_in_mode
        save_barge_in_mode(want)
    except Exception as e:
        print(f"[Barge-in] not saved: {type(e).__name__}")
        return outcome.failed("barge_in", "it could not be saved")

    print(f"[Barge-in] now {want}")
    return outcome.done(
        "barge_in",
        mode=want,
        instruction=(f"the interruption by voice is now '{want}': "
                     f"{bargein.describe(want)}. Say that in one short sentence, in "
                     f"the language of the conversation, and do not mention this "
                     f"tool"),
    )


TOOL = {
    "name": "barge_in",
    "description": (
        "Whether the user can stop you by talking over you. Call it when the user "
        "asks you to STOP interrupting them - 'don't interrupt me', 'nao me "
        "interrompas', 'deixa de me interromper', 'stop cutting me off' - which "
        "means mode 'off'; when they ask you to ALWAYS stop when they talk over "
        "you - 'always interrupt me', 'sempre me interrompe' - which means mode "
        "'on'; or when they want it back to deciding by itself - 'let it decide', "
        "'como antes' - which means mode 'auto'. Call it in that same turn, before "
        "you answer. Also call it when they ask whether they can interrupt you, or "
        "ask you to move it to the next mode (action 'toggle')."
    ),
    "brief": "Whether talking over you stops you. set changes it; toggle moves it "
             "on; list says what it is.",
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["set", "toggle", "list"]},
            "mode": {"type": "STRING", "enum": ["auto", "on", "off"], "description": (
                "auto: it decides by itself, and waits until it has heard the room. "
                "on: it always stops when the user talks over it. off: it does not "
                "stop when the user talks over it.")},
        },
        "required": ["action"],
    },
    "handler": set_barge_in_action,
}

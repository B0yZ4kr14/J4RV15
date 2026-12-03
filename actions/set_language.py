"""
actions/set_language.py — the language the assistant speaks, changed by voice.

"Fala inglês a partir de agora", "speak English from now on", "muda para
alemão": each is one request, and it is kept in the same place the setting
lives (config/api_keys.json, key "speaking_language"), so the assistant
speaks that language from this answer on and in every later conversation.

WHY A TOOL AND NOT ONLY A PATTERN
    The user's own words are also read by a pattern (core/language.py:
    switch_request), so a request is caught even when the model forgets to
    call anything — which it does often enough for the persona wishes that
    they had a safety net under them too (core/persona.py:catch_missed).
    The tool is the better half: it catches the phrasings the pattern does
    not know, and the model says the answer in the new language at once.

ONE ANSWER, NOT TWO
    The result says what to do from this answer on, and the pattern's half
    checks the setting before it acts: when the model already called this,
    the setting is already the new language and the pattern keeps quiet.
"""
from core import language, outcome


def _saved_tag() -> str:
    """The tag as it is kept, and the name to say it by."""
    try:
        from memory.config_manager import get_speaking_language
        return str(get_speaking_language() or "").strip()
    except Exception:
        return ""


def set_language_action(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "set").strip().lower()
    wanted = str(p.get("language") or "").strip()

    if action == "list":
        current = _saved_tag()
        name = language.name(current) if current else ""
        return (f"The assistant speaks {name} ({current})." if current
                else "No language was chosen: the assistant follows the language "
                     "of the user's most recent message.")

    if action != "set":
        return outcome.failed("language", f"unknown action '{action}'")

    # An empty language means the opposite of a change: follow the user's own
    # messages again, as before.
    if not wanted:
        try:
            from memory.config_manager import save_speaking_language
            save_speaking_language("")
        except Exception as e:
            print(f"[Language] not saved: {type(e).__name__}")
            return outcome.failed("language", "it could not be saved")
        print("[Language] back to following the user's own messages")
        return outcome.done(
            "language",
            speaks="the user's own messages",
            instruction=("the assistant follows the language of the user's most "
                         "recent message again; do not mention this tool"),
        )

    # What the user named: "English", "inglês", "pt-BR", "português brasileiro".
    tag = language.code_of(wanted)
    if not tag:
        return outcome.ask("language", "which language the user wants it to speak")

    try:
        from memory.config_manager import save_speaking_language
        save_speaking_language(tag)
    except Exception as e:
        print(f"[Language] not saved: {type(e).__name__}")
        return outcome.failed("language", "it could not be saved")

    name = language.name(tag) or tag
    print(f"[Language] now speaking {name} ({tag})")
    # The instruction the conversation runs on is only rebuilt with the next
    # conversation, so the answer that follows this one has to carry the
    # change itself. Same rule the persona wishes follow.
    return outcome.done(
        "language",
        speaks=name,
        tag=tag,
        instruction=(f"from this answer on, every answer is in {name}; do not "
                     f"mention this tool and do not ask again"),
    )


TOOL = {
    "name": "language",
    "description": (
        "The language you speak. Call it when the user asks you to CHANGE the language "
        "you speak from now on - 'fala ingles a partir de agora', 'speak English from "
        "now on', 'muda para ingles', 'switch to German', 'fale em espanhol' - in any "
        "language, and in whichever language they named. Call it in that same turn, "
        "before you answer, and answer that turn in the language they asked for. Also "
        "call it when they ask which language you speak, or ask you to go back to "
        "following their own messages (that is: set it to empty). For ONE answer in "
        "another language ('write this in English', 'translate this') just answer in "
        "that language - do not call this."
    ),
    "brief": "The language you speak. set changes it for good; list says what it is.",
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["set", "list"]},
            "language": {"type": "STRING", "description": (
                "The language the user asked for, in their own words or as a tag "
                "('English', 'ingles', 'pt-BR'). Empty means: follow the user's own "
                "messages again, as before.")},
        },
        "required": ["action"],
    },
    "handler": set_language_action,
}

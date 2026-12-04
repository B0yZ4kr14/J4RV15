"""
actions/undo.py — take back what the assistant did.

WHY THIS TOOL EXISTS
    The stack behind it has been there all along: five actions push onto it
    (files moved, renamed, written, created; settings changed; the persona
    changed), and it costs nothing at runtime — a closure appended to a list.

    But nothing ever POPPED it. Measured 2026-12-04: `undo_last()` had no
    caller, `history()` had no caller, and the "undo" inside
    computer_settings is Ctrl+Z sent to the app in front — a different thing
    entirely. Meanwhile the computer_settings description ends with
    "Volume, mute, brightness and dark mode can be reversed with the `undo`
    tool", so the model was pointed at a tool that did not exist, and the
    readme promised a section's worth of behaviour that could not happen.

    So the tool is here now, and the promise and the registry agree.

WHAT IT IS NOT
    Undoing inside the application in front is a keyboard command:
    computer_settings(action="undo") sends Ctrl+Z. This one reverses what
    THE ASSISTANT did. The two are told apart in both descriptions, because
    a user saying "undo" means the assistant's own change far more often
    than the app's.
"""
from core import outcome


def undo_action(parameters: dict, player=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "undo").strip().lower()

    try:
        from core import undo as U
    except Exception as e:
        return outcome.failed("undo", f"the undo stack could not be read: {e}")

    if action == "list":
        history = U.history()
        if not history:
            return outcome.done(
                "undo",
                reversible="nothing yet",
                instruction="say there is nothing to undo; do not mention this tool",
            )
        return outcome.done(
            "undo",
            reversible="; ".join(history[:10]),
            instruction=("tell the user what can be taken back, most recent first; "
                         "do not mention this tool"),
        )

    if action != "undo":
        return outcome.failed("undo", f"unknown action '{action}'")

    if not U.can_undo():
        return outcome.failed(
            "undo",
            "there is nothing to undo — the assistant only tracks what it changed itself",
            instruction="say so plainly; do not claim anything was undone",
        )

    result = U.undo_now()
    if not result.get("ok"):
        return outcome.failed(
            "undo",
            str(result.get("error") or "it could not be undone"),
            undone_label=str(result.get("label") or ""),
            instruction="say it could not be undone and why; do not claim it worked",
        )

    return outcome.done(
        "undo",
        undone=str(result.get("label") or ""),
        detail=str(result.get("detail") or ""),
        instruction="say what was taken back, in the user's own language",
    )


TOOL = {
    "name": "undo",
    "description": (
        "Take back what the ASSISTANT did: the file it moved, renamed, created or wrote, "
        "the setting it changed. Call it when the user says undo, take that back, revert "
        "that, put that back, or undo your last change — in any language. It reverses ONE "
        "action, the most recent one the assistant did itself. NOT the same thing as undoing "
        "inside the application in front: that is Ctrl+Z, and it is computer_settings with "
        "action 'undo' — use that one only when the user means the app they are looking at."
    ),
    "brief": "Reverses the assistant's own last action: a file it moved or wrote, a setting it changed.",
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["undo", "list"], "description": (
                "'undo' reverses the assistant's last change. 'list' says what can be taken "
                "back, most recent first.")},
        },
    },
    "handler": undo_action,
}

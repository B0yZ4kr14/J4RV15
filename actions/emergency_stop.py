"""
actions/emergency_stop.py — the brake, and the hand that takes it off.

WHAT THIS IS
    A user who watches an assistant move the mouse on their desktop needs a
    way to say "stop" that does not depend on the assistant listening. The
    brake is a file — ~/.local/state/j4rv15/STOP — and its existence means
    the assistant's hands are off the computer: no pointer, no keystroke, no
    click, no window closed. The assistant may still LOOK (it has to, to say
    what it can see), and it may still talk.

    The file is the brake, not this tool. This tool is the way to reach it
    in words, and the way to take it off again.

WHY THE BRAKE IS A FILE AND NOT A FLAG IN MEMORY
    Three reasons, all of them practical.

    It survives the assistant. A flag in the running process dies with the
    process; a file on disk does not, so a crash during the mess does not
    take the brake with it.

    It is shared by every copy of the program. The assistant running from
    the source tree, the installed copy and a second instance all read the
    same file, so one brake stops all of them.

    It can be bound to a key. A hotkey that runs `touch
    ~/.local/state/j4rv15/STOP` is a brake the assistant cannot talk its way
    out of, because it does not go through the assistant at all.

WHY THE BRAKE IS TAKEN OFF BEHIND A CONFIRMATION
    Stopping is always safe, so it happens at once. RESUMING is the other
    way round: it gives the machine back to something that was, a moment
    ago, moving the mouse on its own, and the person at the keyboard is the
    one who decides that it may. So the resume asks on the screen
    (core/confirm.py), where the answer comes from a human and not from the
    model.

    A model that could lift the brake by itself would lift it in exactly the
    conversation where lifting it is wrong.

    The way out for somebody who cannot use the screen: delete the file.
        rm ~/.local/state/j4rv15/STOP
    That is the point of the brake being a file.

WHAT THIS DOES NOT DO
    It does not end the conversation, and it does not close anything. It
    stops the DESKTOP from being touched. The assistant keeps answering.
"""
from core import confirm, guard, outcome


def _player_log(player, message: str) -> None:
    if not player:
        return
    try:
        player.write_log(message)
    except Exception:
        pass


def _stop(reason: str, player=None) -> str:
    """Put the brake on. Always allowed: stopping is the safe direction."""
    try:
        payload = guard.engage(reason)
    except Exception as exc:
        return outcome.failed("emergency_stop",
                              f"the brake could not be engaged ({exc})")
    _player_log(player, "Emergency stop engaged - the assistant will not touch "
                         "the desktop until it is released.")
    return outcome.done(
        "emergency_stop",
        state="stopped",
        reason=payload.get("reason", ""),
        file=str(guard.stop_file()),
        instruction=("tell the user in one short sentence in their own language "
                     "that the assistant will not touch the computer from now on, "
                     "and that they can say 'resume' (or press the confirmation "
                     "on the screen) to give it back"),
    )


def _resume(player=None) -> str:
    """Give the computer back — after the person at the keyboard says so."""
    state = guard.stop_status()
    if not state.get("stopped"):
        return outcome.done("emergency_stop", state="running",
                            note="the brake was not on")
    if confirm.pending_title():
        return outcome.ask(
            "emergency_stop",
            "there is already a confirmation waiting on screen - the user has "
            "to answer that one first",
        )
    since = state.get("since") or "an unknown time"
    reason = state.get("reason") or ""
    detail = (f"The emergency stop is engaged since {since}"
              + (f" ({reason})." if reason else ".")
              + " Letting the assistant use the computer again.")
    return confirm.request(
        key="emergency_stop_resume",
        title="Let the assistant use the computer again",
        detail=detail,
        run=lambda: _do_resume(player),
    )


def _do_resume(player=None) -> str:
    """The work behind the confirmation, run on the UI's worker thread."""
    released = guard.release()
    _player_log(player, "Emergency stop released - the assistant may use the "
                         "computer again.")
    guard.record("emergency_stop", "resume",
                 result="ok" if released else "failed")
    return "the emergency stop was released" if released else \
        "there was no emergency stop to release"


def _status(player=None) -> str:
    """What the brake says, and who holds the desktop."""
    state = guard.stop_status()
    who = guard.holder()
    facts = {
        "state": "stopped" if state.get("stopped") else "running",
        "since": state.get("since", ""),
        "reason": state.get("reason", ""),
        "file": str(guard.stop_file()),
    }
    if who.get("pid"):
        facts["lease"] = f"held by pid {who.get('pid')} since {who.get('since', '?')}"
    recent = guard.read(5)
    if recent:
        facts["last_actions"] = ", ".join(
            f"{item.get('action', '?')}:{item.get('result', '?')}" for item in recent)
    _player_log(player, f"Emergency stop: {facts['state']}"
                        + (f" - {facts['reason']}" if facts.get("reason") else ""))
    return outcome.done("emergency_stop", **facts)


def emergency_stop(parameters=None, response=None, player=None,
                   session_memory=None) -> str:
    """The brake. stop / resume / status."""
    p = parameters or {}
    action = str(p.get("action") or "status").strip().lower()
    reason = str(p.get("reason") or "").strip()

    try:
        if action in ("stop", "halt", "pause"):
            return _stop(reason, player)
        if action in ("resume", "continue", "start", "release"):
            return _resume(player)
        if action in ("status", "state", "check"):
            return _status(player)
    except Exception as exc:
        print(f"[emergency_stop] {type(exc).__name__}: {exc}")
        return outcome.failed("emergency_stop", f"it failed ({exc})")

    return outcome.failed(
        "emergency_stop",
        f"'{action}' is not something this tool can do",
        valid_actions="stop, resume, status",
    )


TOOL = {
    "name": "emergency_stop",
    "tier": "core",
    "brief": ("The brake on the assistant's hands: stop, resume, status. While it "
              "is stopped the assistant does not touch the computer at all."),
    "description": (
        "Stops the assistant from touching the computer - the mouse, the keyboard, "
        "the windows - without ending the conversation. The assistant keeps talking "
        "and can still look at the screen, but it does not click, type, move "
        "anything or close anything until the brake is released.\n\n"
        "Call it with action='stop' the moment the user says anything like 'stop', "
        "'hands off', 'don't touch anything', 'stop clicking', 'para', 'pare tudo', "
        "'sai da frente' - or when they sound worried about what the assistant is "
        "doing to their screen. Do it straight away, in that same turn, and do not "
        "ask first: stopping is always safe. Say in one short sentence that the "
        "assistant will leave the computer alone.\n\n"
        "Call it with action='resume' only when the user asks for the computer back "
        "('resume', 'go ahead', 'continue', 'pode continuar', 'volta'). It asks them "
        "to confirm on the screen first, and it only resumes if they press CONFIRM "
        "there - never tell the user it has resumed before they have confirmed.\n\n"
        "Call it with action='status' when the user asks whether the assistant is "
        "stopped, or when you need to know before you act on the desktop. If it "
        "says state=stopped, do not try to click or type anything: tell the user "
        "the assistant is stopped and that they can say 'resume' to give the "
        "computer back."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["stop", "resume", "status"],
                "description": ("stop = the assistant's hands leave the computer; "
                                "resume = the person at the keyboard gives the "
                                "computer back (it asks on the screen first); "
                                "status = whether the brake is on."),
            },
            "reason": {
                "type": "STRING",
                "description": ("Why the brake is being put on, in a few words - "
                                "what the user said. Shown to the user later."),
            },
        },
        "required": ["action"],
    },
    "handler": emergency_stop,
}

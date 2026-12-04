"""
core/confirm.py — a confirmation the model cannot forge.

THE PROBLEM WITH THE OLD GATE
    computer_settings guarded shutdown and restart like this:

        confirmed = str(params.get("confirmed", "")).lower()
        if confirmed not in ("yes", "true", "1", "confirm"):
            return "Please confirm by calling again with confirmed=yes."

    `confirmed` is a tool parameter, which means the *model* writes it. Nothing
    stops it from sending confirmed=yes on the first call, and nothing checks
    that a human was ever involved. It is a convention, not a gate — and its
    coverage was two actions, so deleting files and switching off the WiFi the
    assistant is talking over went through with no gate at all.

THE DESIGN HERE
    The confirmation token is issued by the *interface*, never by the model:

      1. An action calls `request(...)` with a callable that does the real work.
      2. This module hands the UI a banner with CONFIRM / CANCEL and returns
         IMMEDIATELY with a sentence for the model to say out loud.
      3. If — and only if — the user presses CONFIRM, the UI calls `resolve()`,
         which runs the stored callable off the Qt thread.

    Nothing blocks. The model keeps talking while the banner is up, so this
    costs no latency at all; in fact it is cheaper than the old gate, which
    burned two tool round trips (reject, then re-call) on every shutdown.

WHAT BELONGS HERE AND WHAT DOES NOT
    Only genuinely irreversible things. Anything that can be reversed should be
    done at once and pushed onto core/undo.py instead — undo is faster than a
    question, and an assistant that asks before every action is one nobody uses.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

# A pending confirmation is abandoned after this long. Chosen to outlast a
# normal "hang on, let me look at the screen" pause without leaving a live
# shutdown button sitting on the HUD for the rest of the day.
TIMEOUT_SECONDS = 90.0


@dataclass
class _Pending:
    key:     str
    title:   str
    detail:  str
    run:     Callable[[], str]
    at:      float
    # Plugins written for Torvis (the same file runs in both) pass these:
    # what to do with the result once it ran, and what to do when it is
    # cancelled, expires or cannot be asked - a caller waiting on the answer
    # (plugins/screen_agent) is released at once.
    report:    Optional[Callable[[str], None]] = None
    on_cancel: Optional[Callable[[], None]] = None
    # The timer that takes this question off the screen when it expires. Kept
    # here so that whoever replaces or answers it can stop it.
    timer:     Optional[threading.Timer] = None


_pending: Optional[_Pending] = None
_lock = threading.Lock()

# Set once at startup by main.py. Signature: (title, detail) -> None for show,
# and () -> None for hide. Both are marshalled onto the Qt thread by the UI.
_show_cb: Optional[Callable[[str, str], None]] = None
_hide_cb: Optional[Callable[[], None]] = None
_log_cb:  Optional[Callable[[str], None]] = None
# (text) -> None: say the outcome out loud. main.py binds this to the voice,
# so a confirmation that resolves is spoken even when the caller passed no
# `report` of its own. Without it the assistant asks the user to confirm and
# then never says what happened.
_announce_cb: Optional[Callable[[str], None]] = None


def bind(show, hide, log=None, announce=None) -> None:
    """Wire this module to the HUD. Called once from main.py at startup."""
    global _show_cb, _hide_cb, _log_cb, _announce_cb
    _show_cb, _hide_cb, _log_cb = show, hide, log
    _announce_cb = announce


def _log(msg: str) -> None:
    if _log_cb:
        try:
            _log_cb(msg)
        except Exception:
            pass


def _announce(text: str) -> None:
    """Say the outcome, for the model to repeat to the user.

    Only where the caller said nothing: a caller that passes `report` (or
    `on_cancel`) knows the wording it wants, and this would talk over it.
    """
    if not _announce_cb:
        return
    try:
        _announce_cb(text)
    except Exception as e:
        print(f"[Confirm] announcement failed: {type(e).__name__}: {e}")


def _hide() -> None:
    if _hide_cb:
        try:
            _hide_cb()
        except Exception:
            pass


def _stop_timer(p: Optional[_Pending]) -> None:
    """Stop the expiry timer of a question that is no longer waiting."""
    if p is not None and p.timer is not None:
        try:
            p.timer.cancel()
        except Exception:
            pass


def _call(fn, *args) -> None:
    if fn is None:
        return
    try:
        fn(*args)
    except Exception as e:
        print(f"[Confirm] callback failed: {type(e).__name__}: {e}")


def _cancelled_text(p: _Pending) -> str:
    return (f"[SYSTEM] The confirmation for '{p.title}' was not given, so "
            f"nothing was done. Tell the user briefly.")


def _expire(key: str) -> None:
    """The question was never answered: take it off the screen and say so.

    THE BANNER USED TO STAY
        The timeout used to be passive: `pending_title()` simply stopped
        answering, and the CONFIRM button stayed on the HUD for the rest of
        the day — a live button for a question nobody could answer any more.
        The timer is what makes the timeout real: the question goes off the
        screen when it expires, and the person who was asked is told.
    """
    global _pending
    with _lock:
        p = _pending
        if p is None or p.key != key:
            return
        _pending = None
    _hide()
    _log(f"SYS: Confirmation expired — {p.title}")
    _call(p.on_cancel)
    _announce(_cancelled_text(p))


def request(key: str, title: str, detail: str, run: Callable[[], str],
            report: Optional[Callable[[str], None]] = None,
            on_cancel: Optional[Callable[[], None]] = None,
            always: Optional[Callable[[], None]] = None,
            on_behalf: bool = False) -> str:
    """Park an irreversible action behind the on-screen gate.

    `report(result)` receives what `run` returned once it ran; `on_cancel()`
    is called when it is cancelled, expires or cannot be asked. `always` and
    `on_behalf` are accepted for plugins written for Torvis: here every such
    step is simply asked, as a plain confirmation.

    Returns the sentence the tool should hand back to the model — phrased as an
    instruction so the assistant asks the user out loud in their own language,
    rather than reading an English string verbatim."""
    global _pending

    if _show_cb is None:
        # No interface bound (headless, or a very early call). Refuse rather
        # than silently performing something irreversible.
        _call(on_cancel)
        return (f"I cannot confirm '{title}' right now because the interface is "
                f"not available, so I have not done it.")

    with _lock:
        previous = _pending
        pending = _Pending(key=key, title=title, detail=detail,
                           run=run, at=time.monotonic(),
                           report=report, on_cancel=on_cancel)
        pending.timer = threading.Timer(TIMEOUT_SECONDS, _expire, args=(key,))
        pending.timer.daemon = True
        pending.timer.start()
        _pending = pending

    if previous is not None:
        # ONE QUESTION AT A TIME, AND THE REPLACED ONE IS TOLD
        #     The interface shows one banner: `gui/window.py:
        #     _show_confirm_banner` hides the old one before showing the new.
        #     So a second question replaces the first — and the first used to
        #     be replaced SILENTLY: its asker was never told, so a plugin
        #     waiting for the answer waited for ever, and the action it had
        #     asked for simply never happened.
        #
        #     The asker is now told it was cancelled, and the newest question
        #     is the one on screen — which is the one the person can see.
        _stop_timer(previous)
        _log(f"SYS: Confirmation replaced — {previous.title}")
        _call(previous.on_cancel)
        _announce(_cancelled_text(previous))

    try:
        _show_cb(title, detail)
    except Exception as e:
        with _lock:
            if _pending is pending:
                _pending = None
        _stop_timer(pending)
        _call(on_cancel)
        _announce(_cancelled_text(pending))
        return f"Could not ask for confirmation: {e}. Nothing was done."

    _log(f"SYS: Awaiting confirmation — {title}")
    return (
        f"[CONFIRMATION_PENDING] I have put a confirmation on screen for: {title}. "
        f"Say ONE short sentence in the user's own language telling them you need "
        f"them to confirm it on the HUD before you do it. Do not claim it is done."
    )


def resolve(accepted: bool) -> None:
    """Called by the UI when the user presses CONFIRM or CANCEL.

    Runs the stored callable on a worker thread — this is invoked from the Qt
    thread, and shutting the machine down from inside a button handler would
    freeze the interface on its way out."""
    global _pending

    with _lock:
        p, _pending = _pending, None

    _stop_timer(p)
    _hide()

    if p is None:
        return

    if time.monotonic() - p.at > TIMEOUT_SECONDS:
        _log(f"SYS: Confirmation expired — {p.title}")
        _call(p.on_cancel)
        _announce(_cancelled_text(p))
        return

    if not accepted:
        _log(f"SYS: Cancelled — {p.title}")
        _call(p.on_cancel)
        _announce(_cancelled_text(p))
        return

    def _worker():
        try:
            result = p.run() or "Done."
            _log(f"SYS: Confirmed — {p.title}. {result}")
        except Exception as e:
            result = f"It failed: {e}"
            _log(f"ERR: {p.title} failed — {e}")
        _call(p.report, str(result))
        if p.report is None:
            # THE PROMISED OUTCOME, SPOKEN
            #     The assistant told the user "I have put a confirmation on
            #     screen" and stopped there. When the user pressed CONFIRM the
            #     action ran and NOTHING came back: no caller of
            #     `request()` passes a `report`, so the model never learned
            #     what happened, and the conversation was left hanging on a
            #     promise. Here the module speaks for itself.
            _announce(f"[SYSTEM] '{p.title}' was confirmed on screen and carried "
                      f"out. Result: {str(result)[:400]}. Tell the user briefly.")

    threading.Thread(target=_worker, daemon=True,
                     name=f"confirm-{p.key}").start()


def pending_title() -> str:
    """'' when nothing is waiting. Lets an action avoid stacking two banners."""
    with _lock:
        if _pending is None:
            return ""
        if time.monotonic() - _pending.at > TIMEOUT_SECONDS:
            return ""
        return _pending.title


def withdraw(key: str) -> bool:
    """Take a waiting question of this `key` off the screen without running
    it (its asker stopped). True when there was one.

    THE ASKER IS RELEASED
        The asker stopped, so it is not waiting for an answer — but it may be
        holding a promise, and a promise that is never settled is the same
        silence this module had everywhere else. `on_cancel` is called, and
        nothing is announced: nobody asked the user anything, so there is
        nothing to tell them.
    """
    global _pending
    with _lock:
        if _pending is None or _pending.key != key:
            return False
        p, _pending = _pending, None
    _stop_timer(p)
    _hide()
    _log(f"SYS: Confirmation withdrawn — {p.title}")
    _call(p.on_cancel)
    return True


def pending_since() -> Optional[float]:
    """When (time.monotonic) the waiting question was put on screen, or None.
    An answer that is not a press - a gesture - must have begun after it."""
    with _lock:
        if _pending is None or time.monotonic() - _pending.at > TIMEOUT_SECONDS:
            return None
        return _pending.at

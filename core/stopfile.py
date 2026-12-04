"""core/stopfile.py — the brake, in the smallest piece it can be.

    from core.stopfile import stopped
    if stopped():
        ...                                    # do not touch the desktop

WHY THIS IS ITS OWN MODULE
    The brake is the wall. It has to be asked before every action that moves
    the desktop, and the answer has to be the same everywhere.

    It used to be asked through `core/guard.py`, and every caller wrapped the
    question in the same shape:

        try:
            from core import guard
            if guard.stopped():
                return False, guard.STOP_REASON
        except Exception:
            pass                                # ← the brake disappeared

    That `pass` is the bug: when the import failed — a broken install, which
    is exactly when the brake matters most — the action carried on as if the
    brake did not exist, and said nothing. Measured, with `core.guard` made
    unimportable: `core/screenact.py:available()` answered `(True, '')`. The
    emergency stop was not applied, and no one was told.

    So the question is asked here instead, in a module that depends on
    nothing but the standard library, and the answer cannot be lost:

    * the PATH lives here and nowhere else — `core/guard.py` reads it from
      here, so there is one definition and not two;
    * `stopped()` NEVER RAISES — a folder that cannot be read is a folder
      without a stop file in it, and that is the honest answer;
    * a caller that cannot import this module has an install so broken that
      the action should not run at all, and that failure is loud.

WHERE THE FILE LIVES
    `$XDG_STATE_HOME/j4rv15/STOP`, and NOT through `core/paths.py`: that
    module follows the program's own layout (the source tree for a source
    run), and a brake that moved with the installation would only brake one
    copy of the program. The folder is computed here, in one place, and
    nowhere else.
"""
from __future__ import annotations

import os
from pathlib import Path

# The name of the program's state folder. The same string core/paths.py uses
# for PRODUCT, written out here because this module must not depend on the
# program's own layout: a brake that moved with the installation would stop
# being a brake.
PRODUCT = "j4rv15"

# The sentence the user hears. It says what is happening and what to do.
STOP_REASON = ("the emergency stop is engaged - the assistant's hands are off "
               "the desktop until it is released")


def state_dir() -> Path:
    """$XDG_STATE_HOME/j4rv15 - the folder the stop file lives in."""
    raw = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(raw) if raw.startswith("/") else Path.home() / ".local" / "state"
    return root / PRODUCT


def stop_file() -> Path:
    """The sentinel whose existence stops the hands: ~/.local/state/j4rv15/STOP"""
    return state_dir() / "STOP"


def stopped() -> bool:
    """Is the brake on? One stat call, asked on every input action.

    This never raises. A state folder that cannot be read is a folder
    without a stop file in it, and saying "no" is the answer that lets the
    desktop be touched — so a failure here has to be loud somewhere else.
    The callers in this project treat an import failure as the action not
    running at all.
    """
    try:
        return stop_file().exists()
    except OSError:
        return False

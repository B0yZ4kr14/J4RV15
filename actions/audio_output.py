"""
actions/audio_output.py — where the voice goes, and how to bring it back.

WHAT THIS IS
    A voice assistant that speaks into a hole is not an assistant that speaks.
    When the sound server's default output is the Dummy Output, every word
    goes nowhere and nothing on the screen says so — the stream opens, the
    bytes are written, the app says it spoke. Measured on this machine: the
    server's ALSA sink had died with "Device or resource busy", the only sink
    left was "auto_null", and the assistant spoke into it with no error
    anywhere and nothing on any screen to say so.

    So the tool answers two questions in words: where does the sound go, and
    how does it come back.

THE REPAIR IS OMARCHY'S, NOT THIS PROJECT'S
    Omarchy documents the order of the fixes for audio, and the first one is
    `omarchy-restart-audio`: it restarts WirePlumber, PipeWire and
    pipewire-pulse, and clears most "it worked an hour ago" cases. Measured
    here, it is what brought the sink back after it died. So this tool calls
    that command rather than inventing a repair of its own — the same rule the
    rest of this project follows about the compositor, the accessibility bus
    and the sound server: use the system's own way, and measure whether it
    worked.

WHY THE REPAIR RUNS ON A THREAD
    `omarchy-restart-audio` stops and starts three services, and it takes
    seconds. The conversation must not wait for it, so the tool answers at
    once and the answer about the result arrives on the panel when it is
    known — the same shape every other slow action in this project uses.

WHAT IT DOES NOT DO
    It does not change the user's volume, and it does not choose an output for
    them. It says where the sound is going and it puts the sound server back
    together; which speaker plays is the person's decision.
"""
from __future__ import annotations

import shutil
import subprocess
import threading
import time

from core import audio_devices, outcome


def _player_log(player, message: str) -> None:
    if not player:
        return
    try:
        player.write_log(message)
    except Exception:
        pass


def _player_content(player, title: str, text: str) -> None:
    if not player:
        return
    try:
        player.show_content(title, text)
    except Exception:
        pass


# How long the sound server is given to settle after a restart, before its
# sinks are looked at.
_SETTLE_SECONDS = 2.0

# The repair runs on a thread so the conversation does not wait for it. The
# thread is kept here so that a test can wait for it to be finished.
_repair_thread = None


def _run(command, timeout: float = 90):
    """Runs the repair command.

    Split out from the tool so a test can stand in for it: a test that
    restarted the sound services for real would restart them for the whole
    machine while the rest of the suite was running.
    """
    return subprocess.run(command, capture_output=True, text=True,
                          timeout=timeout)


def _status(player=None) -> str:
    """Where the sound goes, and whether it goes anywhere."""
    verdict = audio_devices.output_verdict()
    sink = verdict.get("sink") or ""
    if not verdict.get("ok"):
        _player_log(player, f"Audio: {verdict.get('verdict')}")
        return outcome.failed(
            "audio_output",
            verdict.get("verdict") or "the sound has nowhere to go",
            sink=sink,
            repair="omarchy-restart-audio",
            instruction=("tell the user in one short sentence that the sound has "
                         "nowhere to go, and that the audio services are being "
                         "restarted if they want it fixed"),
        )
    _player_log(player, f"Audio: {verdict.get('verdict')}")
    return outcome.done(
        "audio_output",
        sink=sink,
        null_sink=False,
        instruction=("tell the user in one short sentence where the sound is "
                     "going, if they asked"),
    )


def _repair(player=None) -> str:
    """Put the sound server back together, the way Omarchy documents it."""
    if shutil.which("omarchy-restart-audio") is None:
        # Not an Omarchy machine: the sound server is restarted the plain way.
        command = ["systemctl", "--user", "restart",
                   "wireplumber.service", "pipewire.service",
                   "pipewire-pulse.service"]
    else:
        command = ["omarchy-restart-audio"]

    def _work() -> None:
        try:
            done = _run(command)
            ok = done.returncode == 0
        except Exception as exc:
            _player_log(player, f"Audio: the audio services could not be "
                                f"restarted ({exc})")
            return
        if not ok:
            _player_log(player, "Audio: the audio services did not restart "
                                "cleanly - the sound may still be missing")
            return
        # The command returning is not the sound coming back: the sink has to
        # be there afterwards, and it has to be a real one.
        time.sleep(_SETTLE_SECONDS)
        verdict = audio_devices.output_verdict()
        if verdict.get("ok"):
            _player_log(player, f"Audio: the sound server is back - "
                                f"{verdict.get('verdict')}")
            _player_content(player, "Audio", verdict.get("verdict") or "")
        else:
            _player_log(player, "Audio: the services restarted, but the sound "
                                "still has nowhere to go")

    global _repair_thread
    _repair_thread = threading.Thread(target=_work, daemon=True,
                                       name="audio-repair")
    _repair_thread.start()
    return outcome.started(
        "audio_output",
        sink=audio_devices.sound_server_default_sink(),
        note="the audio services are being restarted",
        instruction=("tell the user in one short sentence that the audio "
                     "services are being restarted and that the sound should "
                     "come back on its own"),
    )


def audio_output(parameters=None, response=None, player=None,
                 session_memory=None) -> str:
    """Where the sound goes / restart the audio services."""
    p = parameters or {}
    action = str(p.get("action") or "status").strip().lower()
    try:
        if action in ("repair", "restart", "fix", "restart_audio"):
            return _repair(player)
        if action in ("status", "state", "check", "where"):
            return _status(player)
    except Exception as exc:
        print(f"[audio_output] {type(exc).__name__}: {exc}")
        return outcome.failed("audio_output", f"it failed ({exc})")

    return outcome.failed(
        "audio_output",
        f"'{action}' is not something this tool can do",
        valid_actions="status, repair",
    )


TOOL = {
    "name": "audio_output",
    "tier": "core",
    "brief": ("Where the assistant's voice goes, and how to bring the sound "
              "back when it has nowhere to go."),
    "description": (
        "Says where the assistant's voice is going, and restarts the sound "
        "services when the sound has nowhere to go.\n\n"
        "Call it with action='status' when the user says the assistant is "
        "mute, silent, 'not speaking', 'no sound', 'nao fala', 'sem som' - or "
        "when you need to know before you speak. It answers with the sink the "
        "sound is going to, or explains that the sound has nowhere to go.\n\n"
        "Call it with action='repair' when the sound has nowhere to go. It "
        "restarts the sound services the way Omarchy documents it "
        "(omarchy-restart-audio) and the sound comes back on its own - tell "
        "the user that in one short sentence, and do not claim the sound is "
        "back before the tool has said so.\n\n"
        "Do not use it to change the volume or to pick a different speaker: "
        "which speaker plays is the user's decision."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["status", "repair"],
                "description": ("status = where the sound is going; repair = "
                                "restart the sound services so it goes "
                                "somewhere again."),
            },
        },
        "required": ["action"],
    },
    "handler": audio_output,
}

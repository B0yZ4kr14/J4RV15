"""Spotify search, playback controls and live track info on the Live Panels HUD.

Searching opens Spotify's desktop URI when available, with the Spotify web
player as a fallback. Spotify requires a signed-in account and a track
selection to start playback; the panel's media keys control the active system
player, which may be an app other than Spotify. On Windows, the panel also
shows the active player's current track title and artist.
"""
from __future__ import annotations

PLUGIN = {
    "guarded": True,
    "name": "spotify_music",
    "description": (
        "Opens Spotify search for a song, artist, album or playlist and shows "
        "the current track title and artist plus play/pause, stop, next and previous "
        "controls on the Live Panels HUD. On Windows, track details come from "
        "the active system media player, which may be an app other than Spotify. "
        "Use this for requests to play, find, search or control music on Spotify; do not "
        "use for YouTube or general video playback. action='play' or 'search' "
        "opens Spotify search for 'query'; action='open' opens Spotify; "
        "action='play_pause', 'stop', 'next' or 'previous' sends a system media key; "
        "action='close' closes the panel. Spotify may require the user to choose "
        "a result before playback starts, and system media keys may control "
        "another active player."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'play', 'search', 'open', 'play_pause', 'stop', 'next', 'previous' or 'close'",
            },
            "query": {
                "type": "STRING",
                "description": "Song, artist, album or playlist to search for in Spotify",
            },
        },
        "required": ["action"],
    },
}


def _load_core():
    try:
        from plugins import _spotify_music_core as core
    except ImportError:  # loaded outside the package
        import _spotify_music_core as core  # type: ignore
    return core


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action") or "").strip().lower()
    query = str(parameters.get("query") or "").strip()
    if action in ("play", "search") and not query:
        return "status=ask question=which song, artist, album or playlist to search for on Spotify"
    if action not in {
        "play", "search", "open", "play_pause", "stop", "next", "previous", "close",
    }:
        return f"status=failed reason=unsupported Spotify action '{action}'"

    try:
        core = _load_core()
        if action == "close":
            core.close()
            return "status=done closed=Spotify music panel"

        if action in ("play", "search", "open"):
            core.open_spotify(query if action != "open" else "")
            shown = bool(player) and core.show(player, query)
            if query:
                result = (
                    f"Opened Spotify search for '{query}'. "
                    "Choose a result in Spotify to start playback."
                )
            else:
                result = "Opened Spotify."
            result += (
                " The Live Panels Spotify controls are open; their media keys "
                "control the active system player."
                if shown else " The Spotify control panel could not be shown."
            )
            return result

        core.control(action)
        shown = bool(player) and core.show(player, query)
        outcome = {
            "play_pause": "Sent play/pause to the active system media player.",
            "stop": "Sent stop to the active system media player.",
            "next": "Sent next-track to the active system media player.",
            "previous": "Sent previous-track to the active system media player.",
        }[action]
        return outcome + (
            " The Spotify control panel is open."
            if shown else " The Spotify control panel could not be shown."
        )
    except Exception as exc:
        return f"status=failed reason=spotify_music: {type(exc).__name__}: {exc}"

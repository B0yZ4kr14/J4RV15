"""
Visual panel — whatever the assistant has to show, drawn live where the avatar
sits: numbers, a comparison, a chart, a list of results, a photo or several, a
checklist, a countdown, a video.

    "compare the iPhone 17 and the Galaxy S26"   → a table side by side
    "how did Bitcoin do this week?"                → the price as a line chart
    "show me pictures of the Northern Lights"      → a gallery, searched and loaded
    "plan my day"                                  → a checklist you can tick
    "top 5 films this week"                        → a list with their posters
    "how long until my meeting?"                   → a countdown that ticks

NOTHING HERE IS ABOUT ANY ONE THING
    The assistant describes the board as blocks of data (_visual_core.py lists
    them); this file only takes them in, checks them and hands them to the
    board. Whatever it found with any tool - a search, a plugin installed
    yesterday - can be shown the same way. A video block plays in the HUD's
    video player instead of the board.

    The system and weather boards (live_panels) stay as they are: they move by
    themselves; this board shows what the assistant gives it, and changes when
    it is given more (action 'update').

INSTALL
    visual_panel.py and _visual_core.py in plugins/, beside _live_panels_core.py
    (the frame they share). PyQt6 only; pictures come from the web search the
    assistant already has.
"""
from __future__ import annotations

PLUGIN = {
    "job": "see",       # core/jobs: how the plugin lists and first steps group it
    "level": "basic",
    "starts_on": True,
    "label": "Visual panel",
    "tier": "core",
    "summary": ("Shows what the assistant tells you on screen: tables, charts, numbers, "
                "pictures, lists, checklists and countdowns, where its logo is."),
    "setup": [
        "Say: \"Compare the three cheapest flights to Berlin\" - a table appears.",
        "Say: \"Show me pictures of Cappadocia\" - a gallery appears.",
        "Say: \"Make me a checklist for moving house\" - tick items with a click.",
        "Scroll with the mouse wheel when there is more; say \"close it\" to go back.",
    ],
    "name": "show_visual",
    "brief": ("Show anything on screen where the assistant's logo is: tables, comparisons, "
              "charts, big numbers, pictures, lists, checklists, countdowns, a video."),
    "description": (
        "Puts what you are telling the user ON SCREEN, live, in the middle of the HUD - use it "
        "whenever the answer has something to see: a comparison or timetable (table), numbers "
        "(stats), a trend (line), shares (pie), rankings (bars), search or shopping results "
        "(list, with pictures), photos of something (image / gallery with a search query), a "
        "plan or to-do list (checklist), time left (countdown), a video (video). First get the "
        "facts with your other tools when you need them, then show them here; afterwards say "
        "one or two sentences - never read the board aloud. "
        "action 'show' opens a board (replacing any other), 'update' changes the open one, "
        "'close' closes it. Blocks, each {type, title?, span? ('full' = whole width), ...}: "
        "text{text}; callout{text}; stats{items:[{label,value,detail?}]}; "
        "list{items:[{label,detail?,value?,image?,url?}]}; table{columns:[..], rows:['a | b | c']}; "
        "bars{items:[{label,value}], unit?}; line{points:[numbers], labels?:[x labels], unit?}; "
        "pie{items:[{label,value}]}; progress{items:[{label,value,max?}]}; "
        "image{url? | query (searched on the web), caption?}; gallery{query | items:[{image,label?}]}; "
        "checklist{items:[{label,done?}]}; countdown{seconds | until 'HH:MM', text?}; "
        "video{url | query} (plays in the video player instead). Values may carry units "
        "('21°C', '$1,299'). Keep a board to what fits a screen: up to about 6 blocks. "
        "For the computer's live load or a live weather board, live_panels draws those."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["show", "update", "close"]},
            "title": {"type": "STRING", "description": "The board's heading, short"},
            "subtitle": {"type": "STRING", "description": "One line under it: the source, the date, the city"},
            "blocks": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "type": {"type": "STRING", "enum": [
                            "text", "callout", "stats", "list", "table", "bars", "line", "pie", "progress",
                            "image", "gallery", "checklist", "countdown", "video"]},
                        "title": {"type": "STRING"},
                        "span": {"type": "STRING", "enum": ["half", "full"]},
                        "text": {"type": "STRING"},
                        "items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                            "label": {"type": "STRING"}, "value": {"type": "STRING"},
                            "detail": {"type": "STRING"}, "image": {"type": "STRING"},
                            "url": {"type": "STRING"}, "done": {"type": "BOOLEAN"},
                            "max": {"type": "NUMBER"}}}},
                        "columns": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "rows": {"type": "ARRAY", "items": {"type": "STRING"},
                                 "description": "One row per entry, cells separated by ' | '"},
                        "points": {"type": "ARRAY", "items": {"type": "NUMBER"}},
                        "labels": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "unit": {"type": "STRING"},
                        "url": {"type": "STRING"},
                        "query": {"type": "STRING", "description": "What to search pictures or a video for"},
                        "caption": {"type": "STRING"},
                        "seconds": {"type": "NUMBER"},
                        "until": {"type": "STRING", "description": "HH:MM"},
                    },
                    "required": ["type"],
                },
            },
        },
        "required": ["action"],
    },
}


def _core():
    try:
        from plugins import _visual_core as vc
    except ImportError:                    # loaded outside the package
        import _visual_core as vc          # type: ignore
    return vc


def _hook_close(player) -> None:
    """"Close it" (the UI's stop_video) closes this board too - once, on this UI."""
    if player is None or getattr(player, "_visual_hooked", False):
        return
    original = getattr(player, "stop_video", None)
    if not callable(original):
        return
    import types

    def stop_video(self, *a, **kw):
        try:
            _core().close()
        except Exception:
            pass
        return original(*a, **kw)
    try:
        player.stop_video = types.MethodType(stop_video, player)
        player._visual_hooked = True
    except Exception:
        pass


def _video(player, block: dict) -> str:
    """A video block is played by the HUD's own video player."""
    src = str(block.get("url") or "").strip()
    if not src and block.get("query"):
        try:
            from actions import web_search
            hits = web_search.search_results(f"{block['query']} site:youtube.com", max_results=5)
            src = next((h["url"] for h in hits if "youtube.com/watch" in h.get("url", "")
                        or "youtu.be/" in h.get("url", "")), "")
        except Exception:
            src = ""
    show = getattr(player, "show_video", None) if player is not None else None
    if not src or not callable(show):
        return "status=failed action=show_visual reason=\"no video to play was found\""
    try:
        show(src, str(block.get("title") or block.get("caption") or "")[:44], muted=False)
    except TypeError:
        show(src, str(block.get("title") or "")[:44])
    return f"status=done action=show_visual shown=video source={src!r}. Say one short sentence about it."


def run(parameters: dict, player=None, session_memory=None) -> str:
    a = dict(parameters or {})
    action = str(a.get("action") or "show").strip().lower()
    vc = _core()
    if action == "close":
        vc.close()
        return "status=done action=show_visual closed=true"
    raw_blocks = a.get("blocks") or []
    if isinstance(raw_blocks, str):
        # Written as JSON text instead of a list (subscription model, 1 call in
        # 4, 2026-11-07): read when it parses, told precisely when it does not.
        import json
        try:
            raw_blocks = json.loads(raw_blocks)
        except ValueError:
            return ("status=failed action=show_visual reason=\"blocks must be a list of objects, not "
                    "text - and each table row is ONE string, cells separated by ' | '\"")
        if isinstance(raw_blocks, dict):
            raw_blocks = [raw_blocks]
    raw = [b for b in (raw_blocks if isinstance(raw_blocks, list) else []) if isinstance(b, dict)]
    videos = [b for b in raw if str(b.get("type") or "").lower() == "video"]
    blocks = vc.clean(raw)
    if videos and not blocks:
        return _video(player, videos[0])
    if not blocks:
        return ("status=failed action=show_visual reason=\"nothing to show: give blocks, e.g. "
                "{type:'table', columns:[...], rows:['a | b']}\"")
    _hook_close(player)
    shown = vc.show(player, a.get("title") or "", a.get("subtitle") or "", blocks,
                    update=(action == "update"))
    if not shown:
        return "status=failed action=show_visual reason=\"the screen could not show it right now\""
    try:
        player.write_log(f"SYS: On screen — {a.get('title') or vc.describe(blocks)}")
    except Exception:
        pass
    note = f" A video was left out: show it on its own." if videos else ""
    return (f"status=done action=show_visual shown=\"{vc.describe(blocks)}\" on the screen.{note} "
            "The user can see it now: say one or two sentences about what matters - do not read it out.")

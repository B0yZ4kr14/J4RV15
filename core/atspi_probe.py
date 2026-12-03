#!/usr/bin/env python3
"""
core/atspi_probe.py — read a window's controls through AT-SPI.

    python core/atspi_probe.py windows
    python core/atspi_probe.py tree [--title TEXT] [--app TEXT] [--budget 1.2]
    python core/atspi_probe.py activate --path 0.3.1

It prints ONE JSON document on stdout and nothing else. It never raises:
a failure comes back as `{"ok": false, "error": "..."}`.

WHAT IT IS FOR
    A screen reader sees the screen as a tree of CONTROLS — a button named
    "Save", a field called "Search", a menu called "File". That tree is
    what the assistant needs to act on a thing BY NAME instead of on a
    coordinate a model guessed from a picture and got wrong.

WHY IT IS A SEPARATE PROGRAM AND NOT A MODULE
    Two reasons, and both of them have bitten this project before.

    1. IT MUST RUN WHERE THE BRIDGE IS, AND THE BRIDGE IS NOT ALWAYS HERE.
       The AT-SPI bridge is `gi` plus the `Atspi` typelib. On a stock Linux
       desktop that pair belongs to the SYSTEM python — it is what GNOME and
       every GTK application already use — and not to this project's virtual
       environment, where PyGObject has to be COMPILED against headers that
       most machines do not carry. A wheel does not exist for it.
       So this file is written to be SELF-CONTAINED: it imports nothing from
       `core/`, and it runs under whichever interpreter can reach the bridge.

    2. A CALL INTO ANOTHER PROCESS CAN HANG.
       An AT-SPI query is answered by the target application's own event
       loop. If that application is busy — saving, indexing, waiting on the
       network — the call waits with it, and a thread of the assistant waits
       with it. In a child process the wait can be killed; in the assistant
       itself it cannot. `core/audio_devices.py` learned the same lesson
       about audio devices, and does the same thing.

WHICH BRIDGE IT USES
    `pyatspi` when it is importable — it is the Python AT-SPI binding, and
    the one this project asks for. Otherwise the raw GObject introspection
    (`gi.repository.Atspi`), which is the same library underneath with the
    same method names. Both speak to the same bus, so the answers agree.

THE COORDINATES IT REPORTS ARE RELATIVE TO THE WINDOW
    This is the fact that cost the most to establish, and it is the one
    thing a caller MUST know:

        On an X11 session, AT-SPI's "screen" coordinates are the root
        window's, and the whole desktop starts at (0, 0).

        On a Wayland session they are the WINDOW's own, and the window does
        not start at (0, 0). Measured on this machine (Hyprland): the
        compositor puts a text editor at x=1642, y=125, and AT-SPI reports
        that same window at x=0, y=0 — the size is right and the origin is
        gone. A click computed from those numbers lands 1642 pixels to the
        left of the thing that was found.

    So this program never says where a thing is ON THE SCREEN. It says
    where it is INSIDE ITS WINDOW, and the caller — which knows where the
    window is — adds the window's corner. One place, in the caller, is
    where that arithmetic belongs.

WHAT IT DOES NOT DO
    It does not click, type, or move anything. It reads, and it can invoke
    an element's OWN action (`activate`), which is the target application
    doing the thing itself — not input injected from outside.
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
import time

# The same budgets core/screenview.py uses. A tree walk that runs long is a
# walk that has to be stopped, and the caller has to be able to say how far
# it got.
MAX_ELEMENTS = 900
MAX_DEPTH = 28

# AT-SPI reports the size of an element that is not laid out as -2147483648.
# Those are the collapsed items of a menu that is not open: real elements,
# with no place on the screen to be clicked.
NOWHERE = -2147483648


# ---------------------------------------------------------------------------
# The bridge
# ---------------------------------------------------------------------------
class Bridge:
    """One way to reach AT-SPI. The two differ in four places and nowhere else."""

    name = ""
    coords = 0
    states: dict = {}

    def desktop(self):
        raise NotImplementedError


def _pyatspi_bridge() -> Bridge:
    import pyatspi

    bridge = Bridge()
    bridge.name = "pyatspi"
    bridge.coords = pyatspi.DESKTOP_COORDS
    bridge.states = {
        "enabled": pyatspi.STATE_ENABLED,
        "sensitive": pyatspi.STATE_SENSITIVE,
        "focused": pyatspi.STATE_FOCUSED,
        "showing": pyatspi.STATE_SHOWING,
        "checked": pyatspi.STATE_CHECKED,
        "selected": pyatspi.STATE_SELECTED,
        "active": pyatspi.STATE_ACTIVE,
    }
    bridge.desktop = lambda: pyatspi.Registry.getDesktop(0)
    return bridge


def _gir_bridge() -> Bridge:
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    bridge = Bridge()
    bridge.name = "gir"
    bridge.coords = Atspi.CoordType.SCREEN
    bridge.states = {
        "enabled": Atspi.StateType.ENABLED,
        "sensitive": Atspi.StateType.SENSITIVE,
        "focused": Atspi.StateType.FOCUSED,
        "showing": Atspi.StateType.SHOWING,
        "checked": Atspi.StateType.CHECKED,
        "selected": Atspi.StateType.SELECTED,
        "active": Atspi.StateType.ACTIVE,
    }
    bridge.desktop = lambda: Atspi.get_desktop(0)
    return bridge


def _bridge():
    """The bridge that works here, or an exception explaining why none does."""
    try:
        return _pyatspi_bridge()
    except Exception as exc:
        first = exc
    try:
        return _gir_bridge()
    except Exception as exc:
        raise RuntimeError(
            "no AT-SPI bridge here: neither pyatspi nor gi.repository.Atspi "
            f"could be loaded ({first}; {exc})"
        ) from exc


# ---------------------------------------------------------------------------
# Reading one node
# ---------------------------------------------------------------------------
def _safe(call, default=None):
    """One AT-SPI call, isolated.

    EVERY CALL CAN FAIL ON ITS OWN. A GTK menu item that is not laid out
    refuses to give its rectangle; a widget without a text interface refuses
    to give its text. An exception from one of those must not take the rest
    of the node with it, and must not take the walk with it either — so
    every call here is wrapped, and the node is built from whatever answers.
    """
    try:
        return call()
    except Exception:
        return default


def _iface(node, *names):
    """The interface object, or None.

    The `*_iface` accessors are the ones that answer None when the object
    does not have that interface AT ALL, instead of raising — which is the
    difference between "this is a text field" and "this is a label, and
    asking it for its text is a question with no answer". The older names
    are tried after them, because the two bridges spell them differently.
    """
    for name in names:
        fn = getattr(node, name, None)
        if fn is None:
            continue
        got = _safe(fn, None)
        if got is not None:
            return got
    return None


def _text(node) -> str:
    def read():
        text = _iface(node, "get_text_iface", "queryText", "get_text")
        if text is None:
            return ""
        return str(text.get_text(0, -1) or "")

    return _safe(read, "") or ""


def _rect(node, bridge) -> tuple[int, int, int, int]:
    def read():
        component = _iface(node, "get_component_iface", "queryComponent",
                           "get_component")
        if component is None:
            return (0, 0, 0, 0)
        extents = component.get_extents(bridge.coords)
        return (int(extents.x), int(extents.y),
                int(extents.width), int(extents.height))

    return _safe(read, (0, 0, 0, 0))


def _actions(node) -> list[str]:
    """The actions this element can perform ITSELF.

    This is the part that is not a coordinate at all: a button with a
    'click' action is the application saying "activate me and I will do
    the thing", with no pointer involved. It is what makes interacting by
    element different from interacting by position.
    """
    action = _iface(node, "get_action_iface", "queryAction")
    count = 0
    if action is not None:
        count = int(_safe(lambda: action.get_n_actions(), 0) or 0)
    if not count:
        count = int(_safe(lambda: node.get_n_actions(), 0) or 0)
    names: list[str] = []
    for i in range(min(count, 16)):
        if action is not None:
            label = _safe(lambda i=i: str(action.get_action_name(i) or ""), "")
        else:
            label = _safe(lambda i=i: str(node.get_action_name(i) or ""), "")
        if label:
            names.append(label)
    return names


def _has(state_set, key: str, bridge: Bridge) -> bool:
    if state_set is None:
        return False
    wanted = bridge.states.get(key)
    if wanted is None:
        return False
    return bool(_safe(lambda: state_set.contains(wanted), False))


def _state_set(node):
    return _safe(lambda: node.get_state_set(), None)


def _element(node, bridge, depth: int, path: str) -> dict:
    role = str(_safe(lambda: node.get_role_name(), "") or "")
    name = str(_safe(lambda: node.get_name(), "") or "")
    description = str(_safe(lambda: node.get_description(), "") or "")
    x, y, width, height = _rect(node, bridge)

    states = _state_set(node)
    enabled = _has(states, "enabled", bridge) or _has(states, "sensitive", bridge)
    focused = _has(states, "focused", bridge)
    showing = _has(states, "showing", bridge)
    checked = _has(states, "checked", bridge) if _has(states, "checkable", bridge) else None
    selected = _has(states, "selected", bridge) if _has(states, "selectable", bridge) else None

    value = ""
    if role.strip().lower() != "password text":
        value = _text(node)

    actions = _actions(node)

    # AN ELEMENT WITH NO PLACE ON THE SCREEN
    #     GTK says "this is not laid out" with the position -2147483648 and
    #     the size 1x1 — the items of a menu that is not open. Some
    #     toolkits answer -1,-1 with the size -1,-1. Both are real controls
    #     that are simply not on the screen to be clicked, and both are
    #     reported with no rectangle rather than with a coordinate that
    #     would point at the top-left corner of the world.
    collapsed = (x <= NOWHERE // 2 or y <= NOWHERE // 2
                 or width <= 0 or height <= 0)
    if collapsed:
        x = y = width = height = 0

    return {
        "role": role,
        "name": name,
        "description": description,
        "value": value,
        "x": x, "y": y, "w": width, "h": height,
        "enabled": enabled,
        "focused": focused,
        "showing": showing,
        "checked": checked,
        "selected": selected,
        "actions": actions,
        "collapsed": collapsed,
        "depth": depth,
        "path": path,
    }


# ---------------------------------------------------------------------------
# Walking
# ---------------------------------------------------------------------------
def _walk(root, bridge, deadline: float, out: list) -> None:
    """Breadth first, so that when the budget runs out what is left is the
    window's shallow, big, obvious controls rather than one deep branch.

    THE PATH IS RELATIVE TO THE WINDOW
        The window's own children are "0", "0.1", "0.1.2" and so on, and the
        window itself is "". That is what makes a path mean the same thing
        when it is used again later to ask the application to perform an
        action — and getting that wrong is not a small mistake: with the
        window counted as the first step, the path of a MENU named "Arquivo"
        resolves one level too deep and lands on the menu ITEM inside it, so
        "activate the File menu" creates a new document instead.
    """
    frontier = [(root, 0, "")]
    while frontier and len(out) < MAX_ELEMENTS:
        if time.monotonic() > deadline:
            return
        node, depth, path = frontier.pop(0)
        record = _element(node, bridge, depth, path)
        out.append(record)
        if depth >= MAX_DEPTH:
            continue
        count = int(_safe(lambda: node.get_child_count(), 0) or 0)
        for i in range(count):
            child = _safe(lambda i=i: node.get_child_at_index(i), None)
            if child is None:
                continue
            frontier.append((child, depth + 1,
                             f"{path}.{i}" if path else str(i)))


def _desktop_windows(bridge):
    """Every window AT-SPI knows, as (app_name, title, pid, node)."""
    out = []
    desktop = bridge.desktop()
    count = int(_safe(lambda: desktop.get_child_count(), 0) or 0)
    for i in range(count):
        app = _safe(lambda i=i: desktop.get_child_at_index(i), None)
        if app is None:
            continue
        app_name = str(_safe(lambda: app.get_name(), "") or "")
        pid = int(_safe(lambda: app.get_process_id(), 0) or 0)
        n = int(_safe(lambda: app.get_child_count(), 0) or 0)
        for j in range(n):
            window = _safe(lambda j=j: app.get_child_at_index(j), None)
            if window is None:
                continue
            title = str(_safe(lambda: window.get_name(), "") or "")
            if not title.strip():
                continue
            out.append((app_name, title, pid, window))
    return out


def _windows(bridge) -> list[dict]:
    return [{"app": app, "title": title, "pid": pid}
            for app, title, pid, _window in _desktop_windows(bridge)]


def _active_window(bridge):
    """The window in front, as AT-SPI reports it."""
    fallback = None
    for app_name, title, pid, window in _desktop_windows(bridge):
        if fallback is None:
            fallback = (app_name, title, pid, window)
        states = _state_set(window)
        if _has(states, "active", bridge):
            return app_name, title, pid, window
    if fallback is not None:
        return fallback
    return "", "", 0, None


def _find_window(bridge, title: str = "", app: str = ""):
    for app_name, window_title, pid, window in _desktop_windows(bridge):
        if title and title.lower() not in window_title.lower():
            continue
        if app and app.lower() not in app_name.lower():
            continue
        return app_name, window_title, pid, window
    return "", "", 0, None


def _node_at_path(bridge, path: str):
    """The node the path names, or None.

    The path is relative to the window's CHILDREN, so the first step is
    the window's first child — not the window. The window itself is "".
    """
    _, _, _, window = _active_window(bridge)
    if window is None:
        return None
    node = window
    for step in str(path or "").split("."):
        if not step.isdigit():
            return None
        index = int(step)
        child = _safe(lambda i=index: node.get_child_at_index(i), None)
        if child is None:
            return None
        node = child
    return node


# ---------------------------------------------------------------------------
# The commands
# ---------------------------------------------------------------------------
def cmd_windows(bridge, _args) -> dict:
    """Every window, and which one is in front — WITHOUT walking any tree.

    The two are separate questions and the difference matters: the assistant
    skips its own window before reading it, because a tree walk of its own
    window costs a hundred times what any other window costs (it is
    answering its own message loop while it draws a face at fifty frames a
    second). So the identity of the front window has to be cheap.
    """
    entries = _windows(bridge)
    active = _active_window(bridge)
    front = {"app": active[0], "title": active[1], "pid": active[2]}
    return {"ok": True, "bridge": bridge.name, "windows": entries,
            "active": front}


def cmd_tree(bridge, args) -> dict:
    deadline = time.monotonic() + max(0.2, float(args.budget))
    if args.title or args.app:
        app, title, pid, window = _find_window(bridge, args.title, args.app)
    else:
        app, title, pid, window = _active_window(bridge)
    if window is None:
        return {"ok": False,
                "error": "no window is exposed through AT-SPI right now"}
    elements: list[dict] = []
    _walk(window, bridge, deadline, elements)
    return {"ok": True, "bridge": bridge.name, "app": app, "title": title,
            "pid": pid, "elements": elements,
            "complete": len(elements) < MAX_ELEMENTS}


def cmd_activate(bridge, args) -> dict:
    node = _node_at_path(bridge, args.path)
    if node is None:
        return {"ok": False,
                "error": f"no element at path {args.path!r} in the front window"}
    action = _iface(node, "get_action_iface", "queryAction")
    count = 0
    if action is not None:
        count = int(_safe(lambda: action.get_n_actions(), 0) or 0)
    if not count:
        count = int(_safe(lambda: node.get_n_actions(), 0) or 0)
    if count < 1:
        return {"ok": False,
                "error": "that element has no action of its own to perform"}
    index = max(0, min(int(args.action or 0), count - 1))
    if action is not None:
        name = str(_safe(lambda: action.get_action_name(index), "") or "")
        done = _safe(lambda: action.do_action(index), False)
    else:
        name = str(_safe(lambda: node.get_action_name(index), "") or "")
        done = _safe(lambda: node.do_action(index), False)
    if not done:
        return {"ok": False,
                "error": f"the application refused the action {name!r}"}
    return {"ok": True, "bridge": bridge.name, "action": name,
            "element": str(_safe(lambda: node.get_name(), "") or "")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("command", choices=("windows", "tree", "activate"))
    parser.add_argument("--title", default="")
    parser.add_argument("--app", default="")
    parser.add_argument("--path", default="")
    parser.add_argument("--action", type=int, default=0)
    parser.add_argument("--budget", type=float, default=1.2)
    args = parser.parse_args(argv)

    # The bridge's own accessors are marked deprecated in favour of the
    # *_iface ones, and the ones actually used ARE the new ones. The old
    # names are still here as a fallback for an older pyatspi, and their
    # warnings would otherwise land on stderr, where the caller reads JSON.
    warnings.filterwarnings("ignore", category=DeprecationWarning)

    try:
        bridge = _bridge()
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2

    handlers = {"windows": cmd_windows, "tree": cmd_tree, "activate": cmd_activate}
    try:
        payload = handlers[args.command](bridge, args)
    except Exception as exc:
        payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(payload))
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

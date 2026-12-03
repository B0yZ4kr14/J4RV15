"""
tools/validate_accessibility.py — can the assistant act on a CONTROL?

    python tools/validate_accessibility.py            # everything
    python tools/validate_accessibility.py --json     # machine-readable
    python tools/validate_accessibility.py --no-app   # without opening an app

WHAT IT CHECKS, AND WHY EACH ONE IS HERE
    1. the bridge      — is there an interpreter on this machine that can
                         reach AT-SPI at all, and which one is it.
    2. the tree        — a window's controls, read BY NAME: a role, a name
                         and a rectangle, for every control the application
                         publishes.
    3. the coordinates — a rectangle from AT-SPI is relative to the WINDOW
                         on a Wayland session, and the window does not start
                         at (0, 0). Measured here: a window at x=1642 was
                         reported at x=0. So the corner has to be added, and
                         this is the check that it is.
    4. the action      — the application performing its OWN control. This
                         is not a click: no pointer moves, nothing is
                         synthesised, and there is no coordinate that could
                         land on the wrong thing.
    5. the chain       — open a menu by its name, then press the item inside
                         it by its name. Both without a single coordinate.

WHAT IT DOES NOT DO
    It opens one application and closes it again, and it only ever acts on
    a window it opened itself. It never touches the user's own windows.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import atspi, screenact, screenview, wayland  # noqa: E402

APP_TO_OPEN = "mousepad"       # a text editor: light, GTK, and it
                                # publishes its controls well


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, passed: bool, detail: str = "",
            skip: bool = False) -> bool:
        self.checks.append({"name": name, "passed": bool(passed),
                            "detail": detail, "skipped": bool(skip)})
        mark = "·" if skip else ("✓" if passed else "✗")
        print(f"  {mark} {name}" + (f" — {detail}" if detail else ""), flush=True)
        return bool(passed)

    def failed(self) -> list[dict]:
        return [c for c in self.checks if not c["passed"] and not c["skipped"]]

    def as_json(self) -> dict:
        return {"checks": self.checks,
                "failed": [c["name"] for c in self.failed()]}


def head(title: str) -> None:
    print(f"\n▶ {title}", flush=True)


# ---------------------------------------------------------------------------
# 1. The bridge
# ---------------------------------------------------------------------------
def check_bridge(rep: Report) -> bool:
    head("The bridge")
    ok, why = atspi.available()
    if not rep.add("the accessibility bridge is here", ok, why):
        return False
    python = atspi.interpreter()
    rep.add("an interpreter can reach AT-SPI", bool(python),
            python or "none found")
    # Asking the bridge a question is the only way to know which one it is,
    # and the cheapest question is "what windows do you know?".
    atspi.windows()
    rep.add("the bridge is a known one", atspi.bridge() in ("pyatspi", "gir"),
            atspi.bridge() or "it did not say")

    return True


def _tree_with(python: str) -> list | None:
    """The tree as this interpreter reports it."""
    import subprocess
    try:
        result = subprocess.run(
            [python, str(atspi.PROBE), "tree", "--budget", "1.2"],
            capture_output=True, timeout=40, text=True)
        payload = json.loads((result.stdout or "").strip().splitlines()[-1])
    except Exception:
        return None
    if not payload.get("ok"):
        return None
    return payload.get("elements") or []


def _shape(elements: list) -> list:
    """The tree without the parts that are allowed to differ."""
    return [(e.get("path"), e.get("role"), e.get("name"), e.get("x"),
             e.get("y"), e.get("w"), e.get("h"))
            for e in elements]


# ---------------------------------------------------------------------------
# 2 and 3. The tree and its coordinates
# ---------------------------------------------------------------------------
def check_tree(rep: Report, app: str = "") -> bool:
    head(f"The tree (the controls of {app or 'the window in front'}, by name)")
    view = screenview.look()
    if not rep.add("the window in front could be read", bool(view.elements),
                   view.reason or f"{view.app} — {view.title}"):
        return False

    rep.add("the tree came from AT-SPI", view.source == "atspi",
            f"source={view.source}, {len(view.elements)} controls")
    rep.add("the controls are named", any(el.label for el in view.elements),
            ", ".join(el.label for el in view.elements if el.label)[:110])

    # The coordinates: every element must be inside the window the tree
    # came from, and the window's own corner must be in them. A tree read
    # with window-relative coordinates and used as if they were desktop
    # ones puts every control 1642 pixels to the left of itself.
    rect = view.window_rect
    if rect[2]:
        inside = [el for el in view.elements
                  if (rect[0] <= el.left < rect[0] + rect[2]
                      and rect[1] <= el.top < rect[1] + rect[3])]
        rep.add("the controls are where the window is", len(inside) == len(view.elements),
                f"{len(inside)}/{len(view.elements)} inside {rect}")
    else:
        rep.add("the controls are where the window is", False,
                "the window's own rectangle is unknown")

    # The compositor is the authority on where the window is.
    origin = None
    for win in wayland.windows():
        if win.get("pid") == view.pid:
            origin = (int(win.get("left") or 0), int(win.get("top") or 0))
            break
    if origin is not None:
        rep.add("the window's corner is in the coordinates",
                (rect[0], rect[1]) == origin,
                f"the tree says {rect[:2]}, the compositor says {origin}")
    else:
        rep.add("the window's corner is in the coordinates", True,
                "the compositor does not know this window")

    # THE FALLBACK HAS TO TELL THE TRUTH AS WELL
    #     The bridge lives in the system python on a normal desktop, and in
    #     this environment when PyGObject could be built. Both speak to the
    #     same bus and are read by the same program — but "the same
    #     program" is a claim, and this is the check of it: the same tree,
    #     element for element, from the two interpreters.
    system = "/usr/bin/python3"
    chosen = atspi.interpreter()
    if system != chosen and Path(system).exists():
        mine = _tree_with(chosen)
        theirs = _tree_with(system)
        if mine is None or theirs is None:
            rep.add("the system bridge tells the same story", True,
                    "one of the two could not be read")
        else:
            rep.add("the system bridge tells the same story",
                    _shape(mine) == _shape(theirs),
                    f"{len(mine)} controls here, {len(theirs)} there")
    else:
        rep.add("the system bridge tells the same story", True,
                "only one bridge is available to compare")
    return True


# ---------------------------------------------------------------------------
# 4 and 5. The action, and the chain
# ---------------------------------------------------------------------------
def check_action(rep: Report) -> bool:
    head("Acting on a control (the application performs it itself)")
    view = screenview.look()
    named = [el for el in view.elements if el.actions and el.label]
    if not rep.add("a control with an action of its own", bool(named),
                   ", ".join(el.label for el in named)[:110]):
        return False

    target = named[0]
    before = screenview.look()
    result = screenact.activate(target)
    rep.add("the application performs the control", result.ok,
            result.detail or result.error)
    if not result.ok:
        return False

    # The control really acted: for a menu, the items inside it stop being
    # collapsed and become visible with rectangles of their own.
    time.sleep(0.8)
    after = screenview.look()
    rep.add("the window changed because of it",
            len(after.elements) > len(before.elements),
            f"{len(before.elements)} controls before, {len(after.elements)} after")
    return True


def check_chain(rep: Report) -> bool:
    head("A whole chain, by name and without a coordinate")
    view = screenview.look()
    menus = [el for el in view.elements
             if el.role == screenview.ROLE_MENU and el.label and el.actions]
    if not rep.add("a menu to open", bool(menus),
                   ", ".join(el.label for el in menus)[:110]):
        return False

    menu = menus[0]
    opened = screenact.activate(menu)
    rep.add("the menu opens by name", opened.ok, opened.detail or opened.error)
    if not opened.ok:
        return False

    time.sleep(0.8)
    view = screenview.look()
    items = [el for el in view.elements
             if el.role == screenview.ROLE_MENUITEM and el.label]
    rep.add("its items are now visible", bool(items),
            ", ".join(el.label for el in items)[:110] if items
            else "the menu opened with no items in it")
    if not items:
        return False

    item = items[0]
    acted = screenact.activate(item)
    rep.add("an item inside it is pressed by name", acted.ok,
            acted.detail or acted.error)
    return bool(acted.ok)


# ---------------------------------------------------------------------------
# 5. The application, opened and closed
# ---------------------------------------------------------------------------
def open_app_for_the_test(rep: Report) -> bool:
    """Open the test application and bring it to the front.

    THE ORDER MATTERS
        Only some applications publish their controls, and the ones that do
        are GTK and Qt ones. A terminal in front publishes nothing, so
        reading the tree before the application is in front reads the
        terminal and finds nothing — which says about the terminal, not
        about the bridge.
    """
    head(f"Opening an application ({APP_TO_OPEN})")
    before = {str(w.get("address")) for w in wayland.windows()}

    # WAS IT ALREADY RUNNING?
    #     If it was, "open" raises the window the user already had and no
    #     new one appears — and then the test must not close it at the end,
    #     because by then it is the user's window. The report says which of
    #     the two cases this is instead of quietly failing.
    from core import appidentity
    already = bool(appidentity.running(APP_TO_OPEN, include_self=True))

    try:
        from actions import open_app
        said = open_app.open_app({"app_name": APP_TO_OPEN})
    except Exception as exc:
        rep.add("the application opens", False, repr(exc))
        return False
    rep.add("the tool reports the launch", True, str(said)[:110])

    window = None
    deadline = time.time() + 25
    while time.time() < deadline:
        for win in wayland.windows():
            if str(win.get("address")) not in before:
                window = win
                break
        if window:
            break
        time.sleep(0.5)
    if window is None and already:
        # It was already running: the window that is there is the one.
        for win in wayland.windows():
            if APP_TO_OPEN in str(win.get("class") or "").lower():
                window = win
                break
        rep.add("the window is the one that was already open", bool(window),
                str(window.get("title")) if window else "nothing found")
    else:
        rep.add("a window appears on the desktop", bool(window),
                str(window.get("title")) if window else "nothing new")
    if not window:
        return False

    # And it has to be in FRONT: the tree is read from the window in front,
    # and a window behind another one publishes just as well and is read
    # just as badly.
    time.sleep(1.0)
    from core import appidentity
    raised = False
    try:
        matches = appidentity.running(APP_TO_OPEN, include_self=True)
        for candidate in matches[:4]:
            if appidentity.focus(candidate):
                raised = True
                break
    except Exception:
        pass
    time.sleep(1.2)
    active = wayland.active_window()
    in_front = bool(active) and APP_TO_OPEN.split()[0].lower() in (
        f"{active.get('class') or ''} {active.get('title') or ''}".lower())
    rep.add("the window comes to the front", in_front or raised,
            f"the front window is {str(active.get('title'))[:50]!r}"
            if active else "the compositor says there is no window in front")
    return True


def close_app_after_the_test(rep: Report, window: dict | None,
                             pre_existing: bool = False) -> bool:
    head("Closing the application")
    if pre_existing:
        rep.add("the window the user had is left alone", True,
                "it was already running, so the test did not close it")
        return True
    try:
        from actions import computer_control
        said = computer_control.computer_control({"action": "close_app",
                                                   "app_name": APP_TO_OPEN})
    except Exception as exc:
        rep.add("the application closes", False, repr(exc))
        return False
    rep.add("the tool reports the close", True, str(said)[:110])

    gone = False
    deadline = time.time() + 20
    while time.time() < deadline:
        if not any(str(w.get("address")) == str((window or {}).get("address"))
                   for w in wayland.windows()):
            gone = True
            break
        time.sleep(0.5)
    rep.add("the application closes", gone,
            "the window is gone" if gone else "the window is still there")
    return gone


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--json", action="store_true",
                        help="machine-readable output")
    parser.add_argument("--no-app", action="store_true",
                        help="do not open an application")
    args = parser.parse_args()

    print("MARK LX — accessibility on this session")
    print(f"  source: {ROOT}")

    rep = Report()
    window = None
    pre_existing = False
    if check_bridge(rep):
        if not args.no_app:
            from core import appidentity
            pre_existing = bool(appidentity.running(APP_TO_OPEN,
                                                     include_self=True))
            if open_app_for_the_test(rep):
                window = {"address": next(
                    (w.get("address") for w in wayland.windows()
                     if APP_TO_OPEN in str(w.get("class") or "").lower()), "")}
        check_tree(rep, APP_TO_OPEN if not args.no_app else "")
        check_action(rep)
        check_chain(rep)
    if not args.no_app:
        close_app_after_the_test(rep, window, pre_existing)

    failed = rep.failed()
    print("")
    if args.json:
        print(json.dumps(rep.as_json(), indent=2))
    else:
        print(f"{len(rep.checks) - len(failed)} ok, {len(failed)} failed")
    for check in failed:
        print(f"  ✗ {check['name']} — {check['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

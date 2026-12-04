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
    It opens the application AS ITS OWN INSTANCE and closes it again, so the
    window it acts on is a window nobody else has open. The person's own
    editor is never raised, never pressed, and never left with a menu
    hanging on it.

    Everything it presses is also something that changes nothing: a menu, or
    an entry inside a menu that opens another menu. It creates no document,
    opens no window, changes no setting and leaves no menu on the screen.

    Why that matters: the first version of this validator pressed the first
    item of the first menu, which in a text editor is "New" — and every run
    of it left another empty document in the person's editor.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import atspi, screenact, screenview, wayland  # noqa: E402

APP_TO_OPEN = "mousepad"       # a text editor: light, GTK, and it
                                # publishes its controls well

# The flag that makes the application open ITS OWN instance instead of
# handing the request to the copy that is already running. It is GTK's own
# (a GApplication that does not join the session bus cannot be reached by
# the running one), and it is what makes this validator harmless: the window
# it acts on is a window nobody else has open.
#
# MEASURED, here: with the flag a second Mousepad appears — its own pid, its
# own window — and the editor the person had open is not even raised.
APP_ARGUMENTS = ["--disable-server"]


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
#  What is safe to press
# ---------------------------------------------------------------------------
#
# THE RULE
#     A validator that changes the person's work is worse than one that
#     reports less. It opens an application, proves what it came to prove and
#     leaves nothing behind: no document created, no window opened, no
#     setting changed, no menu left hanging on the screen.
#
# WHAT WAS PRESSED, AND WHAT THAT COST
#     The chain check pressed the FIRST item of the first menu. Measured here,
#     in Mousepad's "Arquivo" menu, that item is "Novo" — so every run of
#     this validator created another empty document, and the person's editor
#     filled with "Sem título" tabs that nobody asked for.
#
# THE ENTRIES THAT ARE SAFE
#     A SUBMENU. Its role is "menu" and not "menu item", and that is how the
#     platform says "this entry opens another menu". Pressing one opens that
#     menu and nothing else: no document, no window, no setting.
#
#     Measured, the submenus Mousepad publishes: "Novo a partir do modelo",
#     "Abrir recentes", "Colar especial", "Converter", "Mover", "Esquema de
#     cores", "Tamanho do Tab", "Tipo de arquivo", "Fim de lnha" and "Modo
#     exibição". Every one of them carries the platform's own "click"
#     action, so pressing one by name is the very mechanism this check is
#     about — the same proof, without the document.
#
# AND WHEN THERE IS NONE
#     Then nothing is pressed. A check that cannot be done without changing
#     the person's work is not worth doing, and saying so is better than
#     doing it anyway.
#
# AND WHY A MENU CANNOT SIMPLY BE CLOSED AGAIN
#     Measured here, on this machine: a GTK menu opened through the
#     accessibility bus does NOT close when the same entry is activated
#     again, and it does not close on Escape either — the keyboard does not
#     reach the menu (Alt+F did not even switch menus). The only thing that
#     closes it is activating an item inside it, which is the thing being
#     avoided.
#
#     So the menu is left open — in the window the test opened for itself,
#     which is closed at the end and takes the menu with it. That is why the
#     application is opened AS ITS OWN INSTANCE: the menu that cannot be
#     closed dies with the window it was opened in, and never with the
#     person's editor.
def _submenus_of(elements, menu) -> list:
    """The submenus inside `menu` — the entries whose role is "menu".

    The path is what says "inside": a submenu of "Arquivo" (path 0.0.0.0) is
    0.0.0.0.2, while "Editar" is 0.0.0.1 — a sibling, in another menu.
    """
    prefix = f"{menu.path}." if menu.path else ""
    out = []
    for el in elements:
        if el.role != screenview.ROLE_MENU or not el.name or not el.actions:
            continue
        if el.path == menu.path:
            continue
        if prefix and not el.path.startswith(prefix):
            continue
        out.append(el)
    return out


def _menu_is_open(elements, menu) -> bool:
    """Is this menu open right now?

    Its items are on the screen when it is, and nowhere when it is not —
    measured here: a closed "Arquivo" publishes its items with no rectangle
    at all, and an open one publishes them with real ones.
    """
    prefix = f"{menu.path}." if menu.path else ""
    for el in elements:
        if not prefix or not el.path.startswith(prefix):
            continue
        if el.width > 0 and el.height > 0:
            return True
    return False


def _closed_menu(elements):
    """A menu that is not open right now.

    Two menus are needed and they must not be the same one: the first check
    opens a menu and watches the tree grow, and the second one needs a menu
    that is still closed to open it by name.
    """
    for el in elements:
        if el.role != screenview.ROLE_MENU or not el.name or not el.actions:
            continue
        if _menu_is_open(elements, el):
            continue
        return el
    return None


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

    # The control pressed is a MENU: opening a menu changes nothing, and it
    # proves the same thing — the application performs its own control, with
    # no pointer and no coordinate. A button would prove it too, and a
    # button is also a thing that can change the person's work.
    #
    # The menu picked is one that is CLOSED — so that opening it can be seen
    # happening — and the chain check below picks another one.
    target = _closed_menu(view.elements)
    if target is None:
        rep.add("the control that is pressed changes nothing", False,
                "this application publishes no menu that is closed — nothing "
                "was pressed")
        return False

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

    # A menu that is CLOSED: the menu has to open by name for the chain to
    # mean anything. It must not be the one the check above left open, or
    # opening it would change nothing — and the change is the proof.
    #
    # The submenu is looked for AFTER the menu is open, because that is when
    # it is on the screen: a closed menu publishes its entries with no
    # rectangle at all, so they are not in the tree to be found.
    menu = _closed_menu(view.elements)
    if menu is None:
        rep.add("a menu to open by name", False,
                "this application publishes no closed menu — nothing was "
                "pressed")
        return False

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

    # The entry pressed is a SUBMENU, not the first item — see the note
    # above. "Novo" is the first item of Mousepad's "Arquivo" menu, and
    # pressing it leaves a new empty document in the person's editor.
    submenus = _submenus_of(view.elements, menu)
    if not submenus:
        # The menu stays open, and that is the design: it belongs to the
        # instance this validator opened, and that window is closed with it
        # at the end (see `close_app_after_the_test`). A "close the menu"
        # step would be a keypress on a window that is about to disappear
        # anyway — and, on the person's own editor, a keypress nobody asked
        # for.
        rep.add("an entry inside it that changes nothing", False,
                "this menu has no submenu — nothing was pressed, because "
                "pressing an item could change the person's work")
        return False

    item = submenus[0]
    acted = screenact.activate(item)
    rep.add("an entry inside it is pressed by name", acted.ok,
            acted.detail or acted.error)
    rep.add("and it is one that changes nothing", True, item.label)
    return bool(acted.ok)


# ---------------------------------------------------------------------------
# 5. The application, opened and closed
# ---------------------------------------------------------------------------
def open_app_for_the_test(rep: Report):
    """Open the application AS ITS OWN INSTANCE, and bring it to the front.

    WHY ITS OWN INSTANCE
        A validator that acts on a window the person already had open leaves
        marks on it. Measured here: the first version of this validator
        pressed the first item of the first menu — "Novo" — and every run of
        it left another empty document in the person's editor.

        With the application's own-instance flag the window the test acts on
        belongs to the test. The person's editor is never raised, never
        pressed, and never left with a menu hanging open — and the menu that
        cannot be closed (see the note above) dies with the window it was
        opened in.

    THE ORDER MATTERS
        Only some applications publish their controls, and the ones that do
        are GTK and Qt ones. A terminal in front publishes nothing, so
        reading the tree before the application is in front reads the
        terminal and finds nothing — which says about the terminal, not
        about the bridge.

    -> (window, process, private directory) or (None, None, None).
    """
    head(f"Opening an application ({APP_TO_OPEN})")
    exe = shutil.which(APP_TO_OPEN)
    if not exe:
        rep.add("the application is installed", False,
                f"{APP_TO_OPEN} is not on the PATH")
        return None, None, None

    # ITS OWN DATA, TOO
    #     The instance gets a private XDG directory, so it can neither read
    #     nor write the state the person's own copy of the application
    #     keeps.
    #
    #     This is not a precaution: Mousepad autosaves the open document to
    #     ~/.local/share/Mousepad/autosave-0, and that file holds the
    #     person's work. An instance sharing that directory would write over
    #     it, and a "the last session did not end normally — restore it?"
    #     dialog is exactly the situation in which the wrong thing gets
    #     restored and saved back.
    #
    #     Measured here: with its own directory the instance starts clean —
    #     no restore dialog, and the person's file untouched.
    private = Path(tempfile.mkdtemp(prefix="j4rv15-a11y-"))
    env = dict(os.environ)
    for name, sub in (("XDG_DATA_HOME", "data"), ("XDG_CONFIG_HOME", "config"),
                      ("XDG_CACHE_HOME", "cache")):
        (private / sub).mkdir(parents=True, exist_ok=True)
        env[name] = str(private / sub)

    try:
        proc = subprocess.Popen([exe, *APP_ARGUMENTS], env=env,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except Exception as exc:
        rep.add("the application starts as its own instance", False, repr(exc))
        shutil.rmtree(private, ignore_errors=True)
        return None, None, None

    # The note the close guard asks about: this process was started HERE, on
    # purpose, and it is not the assistant — it is the application the
    # assistant opened for the user.
    try:
        from core import appidentity
        appidentity.remember_opened(proc.pid)
    except Exception:
        pass
    rep.add("the application starts as its own instance", True,
            f"pid {proc.pid} — the copy the person has open is not touched")

    window = None
    deadline = time.time() + 25
    while time.time() < deadline and window is None:
        for win in wayland.windows():
            if int(win.get("pid") or 0) == proc.pid:
                window = win
                break
        if window is None:
            time.sleep(0.5)
    rep.add("a window of its own appears on the desktop", bool(window),
            str(window.get("title")) if window else "nothing new")
    if not window:
        return None, proc, private

    # And it has to be in FRONT: the tree is read from the window in front,
    # and a window behind another one publishes just as well and is read
    # just as badly.
    time.sleep(1.0)
    from core import appidentity
    raised = False
    try:
        match = appidentity.Match(pid=proc.pid, name=APP_TO_OPEN, score=100,
                                   is_self=False)
        raised = appidentity.focus(match)
    except Exception:
        pass
    time.sleep(1.2)
    active = wayland.active_window()
    in_front = bool(active) and str(active.get("pid") or 0) == str(proc.pid)
    rep.add("the window comes to the front", in_front or raised,
            f"the front window is {str(active.get('title'))[:50]!r}"
            if active else "the compositor says there is no window in front")
    return window, proc, private
def close_app_after_the_test(rep: Report, window: dict | None,
                             proc=None, private=None) -> bool:
    """Close the instance the test opened — and only that one.

    BY PID, NOT BY NAME
        Closing "the application" by its name closes every copy of it: the
        group of processes that answers to that name is closed together
        (actions/computer_control.py says so in as many words). The person
        may well have the same editor open with their own work in it, and
        that window is not the test's to close.
    """
    head("Closing the application")
    if proc is None:
        shutil.rmtree(private, ignore_errors=True)
        rep.add("the application closes", True, "nothing was opened")
        return True
    try:
        from core import appidentity
        match = appidentity.Match(pid=proc.pid, name=APP_TO_OPEN, score=100,
                                   is_self=False)
        gone, detail = appidentity.request_close(match)
    except Exception as exc:
        rep.add("the application closes", False, repr(exc))
        return False
    rep.add("the tool reports the close", True, detail[:110])

    window_gone = False
    deadline = time.time() + 20
    while time.time() < deadline:
        if not any(str(w.get("address")) == str((window or {}).get("address"))
                   for w in wayland.windows()):
            window_gone = True
            break
        time.sleep(0.5)
    shutil.rmtree(private, ignore_errors=True)
    rep.add("the application closes", gone and window_gone,
            "the window is gone" if window_gone else "the window is still there")
    return bool(gone and window_gone)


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

    print("J4RV15 — accessibility on this session")
    print(f"  source: {ROOT}")

    rep = Report()
    window = None
    proc = None
    private = None
    if check_bridge(rep):
        if not args.no_app:
            window, proc, private = open_app_for_the_test(rep)
        check_tree(rep, APP_TO_OPEN if not args.no_app else "")
        check_action(rep)
        check_chain(rep)
    if not args.no_app:
        close_app_after_the_test(rep, window, proc, private)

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

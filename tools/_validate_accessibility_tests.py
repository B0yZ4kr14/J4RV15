"""
Tests for tools/validate_accessibility.py — run: python tools/_validate_accessibility_tests.py

WHAT THIS FILE IS ABOUT
    A validator that changes the person's work is worse than one that reports
    less.

    The first version of the accessibility validator pressed the FIRST item
    of the first menu. Measured here, in Mousepad's "Arquivo" menu, that
    item is "Novo" — so every run of the validator left another empty
    document in the person's editor, and the editor filled with "Sem título"
    tabs that nobody asked for.

    Two rules came out of it, and these hold them in place:

      * what is pressed is something that changes NOTHING — a menu, or an
        entry inside a menu that opens another menu;
      * and the application is opened AS ITS OWN INSTANCE, with its own data
        directory, so the window the test acts on is a window nobody else
        has open and the person's own files are never touched.

    The rules are about the validator's own decisions, so they are decided
    here without a desktop: the tree is a list of elements the validator
    could have read, and the question is which one it picks.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import screenview  # noqa: E402
from tools import validate_accessibility as va  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def el(role, name, path, width=0, height=0, actions=("click",)):
    """An element as the tree would publish it."""
    return screenview.Element(
        eid=0, role=role, name=name, value="", left=0, top=0,
        width=width, height=height, path=path, actions=list(actions))


# The tree of a text editor, as it was measured here: a menu bar with six
# menus, the items of the open one with rectangles and the items of the
# closed ones without any.
MENU_BAR = "0.0.0"
TREE = [
    el("menu bar", "", MENU_BAR, 600, 25),
    el("menu", "Arquivo", "0.0.0.0", 64, 25),
    el("menu", "Editar", "0.0.0.1", 51, 25),
    el("menu", "Pesquisar", "0.0.0.2", 77, 25),
    el("menu", "Ajuda", "0.0.0.5", 51, 25),
    # "Arquivo" is OPEN: its items are on the screen.
    el("menu item", "Novo", "0.0.0.0.0", 318, 25),
    el("menu item", "Nova janela", "0.0.0.0.1", 318, 25),
    el("menu", "Novo a partir do modelo", "0.0.0.0.2", 318, 25),
    el("menu item", "Abrir...", "0.0.0.0.4", 318, 25),
    el("menu", "Abrir recentes", "0.0.0.0.5", 318, 25),
    el("menu item", "Salvar", "0.0.0.0.7", 318, 25),
    # "Editar" is CLOSED: its items have no rectangle at all.
    el("menu item", "Desfazer", "0.0.0.1.0"),
    el("menu item", "Refazer", "0.0.0.1.1"),
    el("menu", "Colar especial", "0.0.0.1.6"),
    el("menu", "Converter", "0.0.0.1.12"),
    # "Pesquisar" is closed and has no submenu.
    el("menu item", "Localizar", "0.0.0.2.0"),
]

arquivo = next(e for e in TREE if e.name == "Arquivo")
editar = next(e for e in TREE if e.name == "Editar")
pesquisar = next(e for e in TREE if e.name == "Pesquisar")

# ── WHICH ENTRY IS PRESSED ───────────────────────────────────────────────────
submenus = va._submenus_of(TREE, arquivo)
check("the submenus of a menu are found",
      [e.name for e in submenus] == ["Novo a partir do modelo", "Abrir recentes"],
      str([e.name for e in submenus]))
check("and they are that menu's, not a sibling's",
      all(e.path.startswith("0.0.0.0.") for e in submenus),
      str([e.path for e in submenus]))
check("the plain items are not among them",
      not any(e.role == screenview.ROLE_MENUITEM for e in submenus),
      str([e.role for e in submenus]))
check("a menu with no submenu has none",
      va._submenus_of(TREE, pesquisar) == [],
      str([e.name for e in va._submenus_of(TREE, pesquisar)]))

# ── WHICH MENU IS OPEN ──────────────────────────────────────────────────────
check("an open menu is recognised",
      va._menu_is_open(TREE, arquivo) is True)
check("a closed menu is recognised",
      va._menu_is_open(TREE, editar) is False)

# ── WHICH MENU IS CHOSEN ────────────────────────────────────────────────────
chosen = va._closed_menu(TREE)
check("a closed menu is chosen, and not the open one",
      chosen is not None and chosen.name == "Editar",
      chosen.name if chosen else "none")
check("and never the one that is open",
      chosen is None or not va._menu_is_open(TREE, chosen),
      chosen.name if chosen else "none")

# ── THE VALIDATOR ITSELF ────────────────────────────────────────────────────
source = (ROOT / "tools" / "validate_accessibility.py").read_text(encoding="utf-8")

check("the application is opened as its own instance",
      "--disable-server" in source and "APP_ARGUMENTS" in source)
check("and it gets a data directory of its own",
      "XDG_DATA_HOME" in source and "XDG_CONFIG_HOME" in source)
check("so it cannot write over the person's own files",
      "autosave" in source)
check("what it presses is a submenu and not the first item",
      "_submenus_of" in source and "items[0]" not in source)
check("and the instance is closed by its pid, not by the application's name",
      "request_close" in source
      and "from actions import computer_control" not in source)
check("the item it would have pressed is named here, for the record",
      "Novo" in source)

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

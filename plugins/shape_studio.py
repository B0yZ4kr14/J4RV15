"""
Plugin - Shape Studio: make 3D models with your hands on the Holo Desk.

    "Open shape studio"                     the modelling panel on the Holo Desk
    "Add a cylinder 20 mm wide, 40 high"    a new shape on the plate
    "Make it 50 mm wide"                    the chosen shape to that size
    "Pull that face out 12 mm"              the face chosen with a quick pinch
    "Put a 6 mm hole in it"                 a round hole through the chosen face
    "Cut it in half"                        across the chosen shape
    "Undo" / "Redo" / "Clear it"
    "Save it as phone stand"                an .stl in Documents\\Shape Studio
    "Print it"                              slices it for the 3D printer (it asks first)

With the hands (the strip under the picture picks the tool):
    Pull   pinch a face and pull it out or push it in; a shape drawn on a face
           grows out or digs in the same way
    Move   pinch a shape and slide it; fling it away to delete it
    Draw   draw a closed shape on a face (a circle comes out round)
    Cut    draw a line across a shape: it splits in two
    A pinch on empty space turns the view, two hands zoom, a quick pinch
    chooses a face. Throw the panel (by its title bar) at the printer panel
    to print what you made.

Needs the Holo Desk. The panel: _shape_studio.py; the solids: _shape_core.py.
"""
from __future__ import annotations

PLUGIN = {
    "guarded": True,
    "name": "shape_studio",
    "label": "Shape Studio",
    "job": "create",
    "needs": ["camera"],
    "level": "basic",
    "summary": "Make 3D models with your hands on the Holo Desk - pull faces, draw and cut - and print them.",
    "setup": [
        "Needs the Holo Desk and a webcam.",
        "Say: \"Open shape studio.\"",
        "Tap Cube, Cylinder, Ball or Cone to put a shape on the plate.",
        "Pull: pinch a face and pull it out or push it in.",
        "Draw: draw a closed shape on a face, then pull it out or push it in to make a hole.",
        "Cut: draw a line across a shape to split it.",
        "Pinch empty space to turn the view; two hands zoom; ↶ takes back the last change.",
        "Throw the panel at the printer panel, or say \"print it\".",
    ],
    "phrases": [
        "Shape Studio", "Pull", "Move", "Draw", "Cut", "Undo", "Cube", "Cylinder", "Ball", "Cone",
        "Pinch a face and pull it out or push it in",
        "Pinch a shape to slide it - fling it away to delete it",
        "Draw a closed shape on a face",
        "Draw a line across a shape to cut it",
        "Pinch inside the shape and pull it out or push it in",
        "Nothing to take back", "Taken back", "Thrown away", "Cut in two", "Cleared",
        "The line does not go through it",
    ],
    "description": (
        "Shape Studio: 3D modelling with the hands on the Holo Desk (pull faces, draw shapes on faces, "
        "cut, move) - and the same by voice. Use for 'open shape studio', 'let me model something', "
        "'make a cube / cylinder / ball / cone' and for changes to what is there: 'make it 40 mm "
        "wide', 'pull that face out 10 mm', 'put a 5 mm hole in it', 'cut it in half', 'turn it "
        "90 degrees', 'undo', 'clear it', 'save it as ...', 'print it', 'what did I make?'. "
        "'that face' / 'it' = the face or shape the user chose with a quick pinch (or the last made). "
        "action='show' opens it. action='add' shape=box|cylinder|sphere|cone with width/depth/height/"
        "diameter in mm (all optional). action='size' width/depth/height (mm) for the chosen shape. "
        "action='pull' mm (+ out, - in) for the chosen face. action='hole' diameter (mm), depth (mm, "
        "none = through). action='cut' axis=x|y|z (z = a horizontal cut). action='turn' axis, degrees. "
        "action='tool' tool=pull|move|draw|cut. action='undo'|'redo'|'clear'|'describe'. "
        "action='save' name -> an .stl file. action='print' prepares it for the 3D printer "
        "(the printer plugin asks the user before starting)."
    ),
    "brief": "Shape Studio: hand 3D modelling on the Holo Desk (add/size/pull/hole/cut/undo/save/print).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "show, add, size, pull, hole, cut, turn, tool, "
                                                        "undo, redo, clear, save, print or describe"},
            "shape": {"type": "STRING", "description": "add: box, cylinder, sphere or cone"},
            "width": {"type": "NUMBER", "description": "mm (left to right)"},
            "depth": {"type": "NUMBER", "description": "mm (front to back)"},
            "height": {"type": "NUMBER", "description": "mm (up)"},
            "diameter": {"type": "NUMBER", "description": "mm: cylinder, ball, cone or hole"},
            "mm": {"type": "NUMBER", "description": "pull: how far, + out / - in"},
            "axis": {"type": "STRING", "description": "cut / turn: x, y or z"},
            "degrees": {"type": "NUMBER", "description": "turn: how far"},
            "tool": {"type": "STRING", "description": "tool: pull, move, draw or cut"},
            "name": {"type": "STRING", "description": "save: the file's name"},
        },
        "required": ["action"],
    },
}

_SHAPES = {"box": "box", "cube": "box", "block": "box", "cylinder": "cylinder", "tube": "cylinder",
           "sphere": "sphere", "ball": "sphere", "cone": "cone"}


def holo_desk_panels(register_panel) -> None:
    """The Holo Desk asks each plugin for its own panels."""
    from plugins import _shape_studio
    _shape_studio.register(register_panel)


def _num(v):
    try:
        f = float(v)
        return f if f > 0 or f < 0 else None
    except (TypeError, ValueError):
        return None


def _panel(open_it: bool = True):
    """The studio panel on the desk (opened if asked) and the desk module."""
    from plugins import _holo_desk_core as D
    from plugins import holo_desk
    D.plugin_panels()
    if not holo_desk.is_open() or not any(p.kind == "studio" and not p.closing
                                          for p in holo_desk._desk["window"].panels):
        if not open_it:
            return None, D
        if not holo_desk.show("studio"):
            return None, D
    w = holo_desk._desk["window"]
    pn = next((p for p in reversed(w.panels) if p.kind == "studio" and not p.closing), None)
    return pn, D


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        return _run(parameters or {}, player)
    except Exception as e:                       # a tool never raises: say what went wrong
        return f"status=failed reason=Shape Studio hit a problem ({type(e).__name__}: {e})."


def _run(p: dict, player) -> str:
    action = str(p.get("action") or "show").strip().lower()
    try:
        from plugins import _holo_desk_core as D
        from plugins import holo_desk  # noqa: F401  (Shape Studio lives on the Holo Desk)
    except Exception as e:
        return f"status=failed reason=Shape Studio needs the Holo Desk plugin ({type(e).__name__})."
    say = getattr(player, "request_say", None) if player is not None else None
    if callable(say):
        D.SAY = say
    pn, D = _panel(open_it=True)
    if pn is None:
        return "status=failed reason=the Holo Desk could not be opened."

    def on_gui(fn):
        return D.on_gui(fn)

    if action == "show":
        return ("Shape Studio is open on the Holo Desk. In one short sentence: tap a shape to start, "
                "pinch a face and pull it.")
    if action == "add":
        shape = _SHAPES.get(str(p.get("shape") or "box").strip().lower(), "box")
        sizes = {k: _num(p.get(k)) for k in ("width", "depth", "height", "diameter")}
        b = on_gui(lambda: pn.add_shape(shape, **{k: v for k, v in sizes.items() if v}))
        return f"Added a {shape}, {pn.size_text(b)}." if b is not None else "status=failed"
    if action == "size":
        dims = {k: _num(p.get(k)) for k in ("width", "depth", "height")}
        if _num(p.get("diameter")) and not any(dims.values()):
            dims["width"] = dims["depth"] = _num(p.get("diameter"))
        if not any(dims.values()):
            return "status=failed reason=say the size in mm (width, depth or height)."
        ok = on_gui(lambda: pn.resize(**dims))
        return f"It is {pn.size_text(pn.chosen_body())} now." if ok else \
            "status=failed reason=no shape is chosen - make one or pinch one quickly first."
    if action == "pull":
        mm = _num(p.get("mm"))
        if mm is None:
            return "status=failed reason=say how many mm."
        ok = on_gui(lambda: pn.pull_face(mm))
        return f"Pulled the face {mm:+.0f} mm; it is {pn.size_text(pn.chosen_body())}." if ok else \
            "status=failed reason=no face is chosen - the user pinches a face quickly to choose it."
    if action == "hole":
        dia = _num(p.get("diameter")) or 5.0
        ok = on_gui(lambda: pn.hole(dia, _num(p.get("depth")) or _num(p.get("mm"))))
        return f"Made a {dia:g} mm hole." if ok else \
            "status=failed reason=no face is chosen - the user pinches a face quickly to choose it."
    if action == "cut":
        axis = str(p.get("axis") or "z").strip().lower()[:1]
        ok = on_gui(lambda: pn.cut_through(axis if axis in "xyz" else "z"))
        return "Cut it in two." if ok else "status=failed reason=no shape is chosen."
    if action == "turn":
        axis = str(p.get("axis") or "z").strip().lower()[:1]
        deg = _num(p.get("degrees")) or 90.0
        ok = on_gui(lambda: pn.turn(axis if axis in "xyz" else "z", deg))
        return f"Turned it {deg:g} degrees." if ok else "status=failed reason=no shape is chosen."
    if action == "tool":
        tool = str(p.get("tool") or "").strip().lower()
        if tool not in ("pull", "move", "draw", "cut"):
            return "status=failed reason=the tools are pull, move, draw and cut."
        on_gui(lambda: setattr(pn, "tool", tool))
        return f"The {tool} tool is on."
    if action == "undo":
        return "Taken back." if on_gui(pn.undo) else "There is nothing to take back."
    if action == "redo":
        return "Done again." if on_gui(pn.redo) else "There is nothing to do again."
    if action == "clear":
        on_gui(pn.clear)
        return "Cleared. Undo brings it back."
    if action == "describe":
        return on_gui(pn.describe) or ""
    if action == "save":
        path = on_gui(lambda: pn.save(str(p.get("name") or "")))
        return f"Saved as {path}." if path else "status=failed reason=nothing is made yet."
    if action == "print":
        path = on_gui(lambda: pn.save(str(p.get("name") or "")))
        if not path:
            return "status=failed reason=nothing is made yet."
        try:
            from plugins import printer_control
        except Exception:
            return f"Saved as {path}. The 3D printer plugin is not set up, so it cannot be printed from here."
        why = printer_control.begin_print(str(path), say=say if callable(say) else None, source="voice")
        if why:
            return f"Saved as {path}, but not sent: {why}."
        return ("It is being prepared for the printer; the printer will say when it is ready and ask "
                "before starting.")
    return f"status=failed reason=unknown action {action!r}."

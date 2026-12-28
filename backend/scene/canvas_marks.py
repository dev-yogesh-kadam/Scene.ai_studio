"""What a canvas's people put on it beside the layout (the board kind "canvas-marks", saved like the canvas with a
version of its own): the frames moved freely, each at its own x and y. A frame is named by its key on the canvas: a
library item's id, "kit:<id>" for a NeuralCore file, "stack:<key>" for a stack of takes moved as one.

The page sends the whole object; what is kept is checked here first. A body that is not an object (or whose "free" is
not one) is refused, as is one with more than MAX_OBJECTS places; a single place that doesn't fit (a key of another
shape, a number that isn't one or is out of bounds) is dropped, so one bad place never stops every later save. Places
of library items and NeuralCore files that are not in the project are dropped too (deleted while no canvas was open).
Fields the studio doesn't know are dropped.

"items": the texts and brush strokes people put on the canvas (notes for people: not library items), each under an id
made in the page. A text: where it is, the width it wraps at, its words (MAX_TEXT characters at most), size, font (one of
FONTS), colour (#rrggbb), bold, italic, underline and alignment. A stroke: its points (x and y, in canvas units, at
most MAX_POINTS numbers), colour and thickness. One that doesn't fit is dropped, as a place is. Places, texts and
strokes together: at most MAX_OBJECTS."""

import math
import re

KIND = "canvas-marks"
MAX_OBJECTS = 2_000     # free frames, texts and drawings together
COORD = 10_000_000      # canvas units either way: far beyond any canvas, short of what JSON loses precision on
ITEM_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
COLOUR = re.compile(r"^#[0-9a-f]{6}$")
FONTS = ("archivo", "poppins", "devanagari", "anton", "mono")   # apps/web/src/studio/pages/canvas/ink.ts FONTS
ALIGN = ("left", "center", "right")
MAX_TEXT = 5_000
MAX_POINTS = 4_000
FREE_KEY = re.compile(r"^(?:\d{1,12}|kit:\d{1,12}|stack:[^\x00-\x1f]{1,1000})$")


class Refused(ValueError):
    """What was sent is not a canvas's marks; `status` is the answer (400 a wrong shape, 413 too many)."""

    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


def _number(value, low, high):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and low <= value <= high


def _place(spot):
    """A free place as it is kept, or None when it doesn't fit."""
    if not isinstance(spot, dict):
        return None
    x, y, z, at, after = spot.get("x"), spot.get("y"), spot.get("z", 0), spot.get("at", 0), spot.get("after")
    if not (_number(x, -COORD, COORD) and _number(y, -COORD, COORD) and _number(z, 0, 1e9) and _number(at, 0, 1e11)):
        return None
    place = {"x": x, "y": y, "z": int(z), "at": at}
    if after is not None:
        if not (_number(after, 0, 1e12) and float(after).is_integer()):
            return None
        place["after"] = int(after)
    return place


def _ink(mark):
    """A text or a stroke as it is kept, or None when it doesn't fit."""
    if not isinstance(mark, dict):
        return None
    z, at, colour = mark.get("z", 0), mark.get("at", 0), mark.get("color")
    if not (_number(z, 0, 1e9) and _number(at, 0, 1e11) and isinstance(colour, str) and COLOUR.match(colour)):
        return None
    if mark.get("type") == "text":
        x, y, w, text, size, font = (mark.get(k) for k in ("x", "y", "w", "text", "size", "font"))
        if not (_number(x, -COORD, COORD) and _number(y, -COORD, COORD) and _number(w if w is not None else 0, 0, 20_000)
                and isinstance(text, str) and len(text) <= MAX_TEXT and _number(size, 8, 500) and font in FONTS):
            return None
        kept = {"type": "text", "x": x, "y": y, "w": w or 0, "text": text, "size": size, "font": font, "color": colour}
        for flag in ("bold", "italic", "underline"):
            if mark.get(flag) is True:
                kept[flag] = True
        if mark.get("align") in ("center", "right"):
            kept["align"] = mark["align"]
        return dict(kept, z=int(z), at=at)
    if mark.get("type") == "stroke":
        points, width = mark.get("points"), mark.get("width")
        if not (isinstance(points, list) and 2 <= len(points) <= MAX_POINTS and len(points) % 2 == 0
                and all(_number(v, -COORD, COORD) for v in points) and _number(width, 1, 200)):
            return None
        return {"type": "stroke", "points": points, "color": colour, "width": width, "z": int(z), "at": at}
    return None


def clean(data, items=None, files=None):
    """The marks as they are kept: {"free": {key: {x, y, z, at[, after]}}, "items": {id: text or stroke}}. `items` and `files`: the ids of
    the project's library items and NeuralCore files (None: not checked). Raises Refused."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise Refused("The canvas marks must be an object.")
    free_in = data.get("free")
    if free_in is None:
        free_in = {}
    if not isinstance(free_in, dict):
        raise Refused("free must be an object.")
    ink_in = data.get("items")
    if ink_in is None:
        ink_in = {}
    if not isinstance(ink_in, dict):
        raise Refused("items must be an object.")
    if len(free_in) + len(ink_in) > MAX_OBJECTS:
        raise Refused(f"A canvas holds at most {MAX_OBJECTS:,} moved frames, texts and drawings.", 413)
    free = {}
    for key, spot in free_in.items():
        if not isinstance(key, str) or not FREE_KEY.match(key):
            continue
        if key.startswith("kit:"):
            if files is not None and int(key[4:]) not in files:
                continue
        elif not key.startswith("stack:") and items is not None and int(key) not in items:
            continue
        place = _place(spot)
        if place is not None:
            free[key] = place
    ink = {}
    for key, mark in ink_in.items():
        kept = _ink(mark) if isinstance(key, str) and ITEM_ID.match(key) else None
        if kept is not None:
            ink[key] = kept
    return {"free": free, "items": ink}

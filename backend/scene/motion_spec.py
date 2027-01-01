"""Task 60: the motion plan, and a page's render compared with it.

The craft skill motion-director writes one object per piece (an ad's ending, a title, a whole motion film) at
/motion/spec/<piece>, the piece named by the page project it becomes. When a page or a project is rendered to a
video, the render is compared with its piece by code: the length, the shape, every line of "words" present and spelt
the same, and the route as planned. Each difference is told to the agent once, one line each, in the render's tool
result (never in the fixed prompt). Nothing here reads or writes the database: the caller gives what it found.
"""

import hashlib
import html as htmllib
import json
import re
from pathlib import Path

PATH = "/motion/spec"
FIELDS = ("purpose", "seconds", "shape", "level", "motif", "ground", "product", "brand_in", "words", "transition_in",
          "hold", "route", "moments")
REQUIRED = ("purpose", "seconds", "shape")
ROUTES = ("built-in card", "template", "library item", "html page", "HyperFrames project")
PROJECT_ROUTES = ("HyperFrames project", "library item", "template")   # each is rendered as a page project
TOLD = "motion_spec_told"   # runs.mark name: {piece: {"told": [keys of lines told], "renders": n, "rounds": level}}
SOURCE_SUFFIXES = (".html", ".htm", ".js", ".json", ".svg")   # a project's files whose text can hold its words
SHAPES = {"portrait": 9 / 16, "vertical": 9 / 16, "landscape": 16 / 9, "horizontal": 16 / 9, "wide": 16 / 9, "square": 1.0}
LINE_CHARS = 80   # of a line of words quoted back
TOLD_MOST = 500   # lines kept as told per piece (short keys, oldest first): none is told again before that many
NOTE_LINES = 8    # differences said in one render's result; the rest as "and N more" (said on a later render)
NOTE_CHARS = 1600   # the most the note adds to a render's result
FILE_BYTES = 200_000   # read of one project file for its words
TOTAL_BYTES = 1_000_000   # read of a project's files in all, for its words
REVIEWS_MOST = 3   # motion reviews (motion_opinion) one run may ask for, retries counted
REVIEWS = "motion_reviews"   # runs.mark name: {"count": reviews asked in the run, "failed": [films whose review failed twice]}
LEAVES = 100      # leaves of /motion/spec read at once (runs.PAGE, the most one read gives)


# ---------------------------------------------------------------------------------------------- reading the spec

def pieces(found):
    """The pieces of a state read of /motion/spec (runs.read: a leaf or a folder of leaves) as {piece: {field: value}}.
    A piece is one object at /motion/spec/<piece>, or its fields as leaves under it; a single object at /motion/spec
    with a "purpose" is one piece named ""."""
    if not isinstance(found, dict) or found.get("missing"):
        return {}
    if not found.get("folder"):
        value = found.get("value")
        if not isinstance(value, dict):
            return {}
        if "purpose" in value:
            return {"": value}
        return {str(k): v for k, v in value.items() if isinstance(v, dict)}
    out = {}
    for leaf in found.get("leaves") or []:
        parts = [p for p in str(leaf.get("path") or "")[len(PATH):].split("/") if p]
        if not parts:
            continue
        piece = out.setdefault(parts[0], {})
        if len(parts) == 1 and isinstance(leaf.get("value"), dict):
            piece.update(leaf["value"])
        elif len(parts) == 2:
            piece[parts[1]] = leaf.get("value")
    return {k: v for k, v in out.items() if v}


def number(value):
    """A number of seconds from 6, 6.5, "6", "6 s", "about 6 seconds"; None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    found = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return float(found.group()) if found else None


def ratio(shape):
    """The width over height a spec's shape says: "9:16", "16 x 9", "1080x1920", "portrait", "square"; or None."""
    text = str(shape or "").strip().lower()
    found = re.search(r"(\d+(?:\.\d+)?)\s*[:x×/]\s*(\d+(?:\.\d+)?)", text)
    if found and float(found.group(2)) > 0:
        return float(found.group(1)) / float(found.group(2))
    return next((r for word, r in SHAPES.items() if word in text), None)


def route_of(said):
    """One of ROUTES from the spec's words ("a designed page" is an html page, "hyperframes" a project), or ""."""
    text = str(said or "").strip().lower()
    for word, route in (("hyperframes", "HyperFrames project"), ("project", "HyperFrames project"), ("library", "library item"),
                        ("template", "template"), ("built-in", "built-in card"), ("built in", "built-in card"),
                        ("html", "html page"), ("designed", "html page"), ("page", "html page"), ("card", "built-in card")):
        if word in text:
            return route
    return ""


def lines_of(words):
    """The exact lines of a spec's "words": a list of {"at", "text"} (or "line"), of texts, or one text by line."""
    if isinstance(words, str):
        words = words.splitlines()
    if isinstance(words, dict):
        words = list(words.values())
    out = []
    for entry in words if isinstance(words, list) else []:
        text = entry.get("text") or entry.get("line") or entry.get("words") if isinstance(entry, dict) else entry
        text = " ".join(str(text or "").split())
        if text:
            out.append(text)
    return out


def _letters(text):
    """Text as only its letters and digits, case folded: how a line is found whatever its spans, breaks or capitals."""
    return "".join(ch for ch in str(text).casefold() if ch.isalnum())


def page_text(source):
    """The words of a page's source: tags taken out, entities read; what a script holds stays (a line set by GSAP)."""
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", str(source or "")))


# ---------------------------------------------------------------------------------------------- the comparison

def piece_for(spec, project, route):
    """(name, fields) of the piece a render builds: the one named as its project; else the only piece; else the only
    piece planned as a single html page when the render is one; else (None, None)."""
    if project and project in spec:
        return project, spec[project]
    if len(spec) == 1 and (not project or "" in spec):   # a project of another name is not this piece
        return next(iter(spec.items()))
    if route == "html page":
        pages = [(k, v) for k, v in spec.items() if route_of(v.get("route")) == "html page"]
        if len(pages) == 1:
            return pages[0]
    return None, None


def differences(piece, render):
    """Each way a render differs from its piece, one line each. render: {"seconds", "width", "height", "route", "text"}
    (the page's source text). A field the piece leaves open is not checked."""
    out = []
    planned, made = number(piece.get("seconds")), number(render.get("seconds"))
    if planned and made and abs(planned - made) > max(0.5, planned * 0.1):
        out.append("Length: planned {:g} s, rendered {:g} s.".format(planned, made))
    want, width, height = ratio(piece.get("shape")), render.get("width") or 0, render.get("height") or 0
    if want and width and height and abs(want - width / height) > want * 0.03:
        out.append("Shape: planned {}, rendered {}x{}.".format(" ".join(str(piece.get("shape")).split())[:20], width, height))
    if piece.get("words"):
        source = _letters(page_text(render.get("text")))
        for line in lines_of(piece["words"]):
            if _letters(line) and _letters(line) not in source:
                out.append("Words: “{}” is not on the page as planned (missing, or spelt differently).".format(line[:LINE_CHARS]))
    planned_route, made_route = route_of(piece.get("route")), render.get("route") or ""
    if planned_route and made_route and planned_route != made_route \
            and not (planned_route in PROJECT_ROUTES + ("html page",) and made_route in PROJECT_ROUTES):   # a designed page may be a project
        out.append("Route: planned {}, made as {}.".format(planned_route, "a " + made_route if made_route != "html page" else "an html page"))
    return out


def _key(line):
    return hashlib.sha1(line.encode("utf-8")).hexdigest()[:10]


def report(spec, project, render, told, making=None, said_now=None, frame=None, room=NOTE_CHARS):
    """The note for a render's tool result, and the marks after it: ("" when there is nothing new to say, marks).
    spec: pieces(); told: {piece: {"told": [short keys of lines told, oldest first], "renders": video renders before,
    "rounds": the level whose used-up fix rounds were said}} (runs.mark TOLD). A line told is never told again; at
    most NOTE_LINES are said at once (the rest on a later render), in at most `room` characters. The spec's own words
    (lines, shape) are framed as data (frame: agent.external). The level is piece_level's."""
    name, piece = piece_for(spec or {}, project, render.get("route"))
    if piece is None:
        return "", told
    told = dict(told) if isinstance(told, dict) else {}
    kept = dict(told.get(name)) if isinstance(told.get(name), dict) else {}
    before = [k for k in kept.get("told") or [] if isinstance(k, str)]
    renders = (kept.get("renders") if isinstance(kept.get("renders"), int) else 0) + 1
    fresh = [line for line in differences(piece, render) if _key(line) not in set(before)]
    shown = fresh[:NOTE_LINES]
    level = piece_level(piece, making, said_now)
    if level and kept.get("level") != level:   # a new level counts its fix rounds from here
        kept.update(level=level, since=renders - 1)
        kept.pop("rounds", None)
    since = kept.get("since") if isinstance(kept.get("since"), int) else 0
    rounds = rounds_note(level, renders - since) if level and kept.get("rounds") != level else ""
    kept.update(told=(before + [_key(line) for line in shown])[-TOLD_MOST:], renders=renders)
    if rounds:
        kept["rounds"] = level
    told[name] = kept
    if not shown and not rounds:
        return "", told
    where = "{}/{}".format(PATH, name) if name else PATH
    parts = []
    if shown:
        more = len(fresh) - len(shown)
        listed = "\n".join("- " + line for line in shown) + ("\n- and {} more".format(more) if more else "")
        head = "Studio compared this render with its plan ({}):".format(where)
        tail = ("Tell the user what differs from the plan." if level and LEVELS[level]["fix_rounds"] == 0
                else "Fix the render to the plan, or change the plan with the user's yes.")
        framing = len(frame("", "motion plan")) if frame else 0
        most = max(120, room - len(head) - len(tail) - framing - len(rounds) - 4)
        if len(listed) > most:   # cut first, then frame: the frame is never cut
            listed = listed[:most - 30].rsplit("\n", 1)[0] + "\n- (more on the next render)"
        parts.append("\n".join([head, frame(listed, "motion plan") if frame else listed, tail]))
    if rounds:
        parts.append(rounds)
    return "\n".join(parts), told


def project_text(folder):
    """The text of a page project's files that can hold its words (SOURCE_SUFFIXES), at most FILE_BYTES of each and
    TOTAL_BYTES in all; spec.md and other notes are not the page."""
    folder, texts, left = Path(folder), [], TOTAL_BYTES
    if not folder.is_dir():
        return ""
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in SOURCE_SUFFIXES):
        if left <= 0:
            break
        with open(path, "rb") as handle:
            data = handle.read(min(FILE_BYTES, left))
        left -= len(data)
        texts.append(data.decode("utf-8", errors="replace"))
    return "\n".join(texts)


# ---------------------------------------------------------------------------------------------- Task 60 Part 2: levels

# What Draft, Standard and Final mean for motion: the motion block of Task 51B's table. The server fills these where
# the plan leaves them open, never over what the user set.
#
# |                                  | Draft               | Standard                         | Final                       |
# | Ending and titles                | built-in card ok    | designed page, library items ok  | designed page or HyperFrames |
# |                                  |                     |                                  | project, from the film's shots |
# | Product in an ad's ending        | when it fits        | yes, when there is a product     | yes                         |
# | Stills before the video render   | the lockup only     | the spec's moments               | the spec's moments          |
# | The motion review (motion_opinion) | off               | as the Guardrails switch says    | always on                   |
# | Fix rounds after the first render | none               | at most one                      | at most two                 |
# | Other concepts                   | no                  | no                               | offered in one line         |
LEVELS = {
    "draft": {"card": True, "routes": ROUTES, "product": "when it fits", "stills": "the lockup only",
              "review": "off", "fix_rounds": 0, "concepts": False},
    "standard": {"card": False, "routes": ("html page", "library item", "template", "HyperFrames project"),
                 "product": "yes, when there is a product", "stills": "the spec's moments", "review": "switch",
                 "fix_rounds": 1, "concepts": False},
    "final": {"card": False, "routes": ("html page", "HyperFrames project"), "product": "yes",
              "stills": "the spec's moments", "review": "on", "fix_rounds": 2, "concepts": True},
}
LEVEL_DEFAULT = "standard"
LEVEL_LINES = {
    "draft": ("Motion at Draft: the built-in card may end it; the product when it fits; before the video, a still of "
              "the lockup only; no automatic review; no fix round after the first render; the hand-over says it is a "
              "draft (\"A plain end card for now. Say if you want it designed.\")."),
    "standard": ("Motion at Standard: a designed page (library items allowed), never the built-in card; the product in "
                 "an ad's ending when there is one; before the video, stills at the spec's moments; at most one fix "
                 "round after the first render."),
    "final": ("Motion at Final: a designed page or HyperFrames project made from the film's own shots; the product in "
              "the ending; before the video, stills at the spec's moments; the motion review always runs; at most two "
              "fix rounds after the first render; offer a second one in one line (\"Want a second ending to choose "
              "from?\"), never made unasked."),
}


SAID_LEVELS = (("final", re.compile(r"\b(final|premium|director|best|highest|high[\s-]*quality|full[\s-]*quality)\b", re.I)),
               ("draft", re.compile(r"\b(draft|rough|quick|test|sketch)\b", re.I)),
               ("standard", re.compile(r"\b(standard|normal|regular|usual)\b", re.I)))


def said_level(value):
    """draft, standard or final from a level in words ("Final", "premium", "high quality", "rough"), or None."""
    word = str(value or "").strip().lower()
    if not word:
        return None
    if word in LEVELS:
        return word
    return next((level for level, words in SAID_LEVELS if words.search(word)), None)


def level_of(said, making=None):
    """draft, standard or final: the level a piece says (its "level", the user's), else the run's (Task 51B's choice),
    else Standard."""
    return said_level(said) or said_level(making) or LEVEL_DEFAULT


def piece_level(piece, making=None, said_now=None):
    """The level a piece is made at now, or None when nothing says one: the message's own word (said_now) wins; then a
    level the piece names itself; then the run's (making); last one the studio filled in (level_by "studio")."""
    own = None if piece.get("level_by") == "studio" else said_level(piece.get("level"))
    return said_level(said_now) or own or said_level(making) or said_level(piece.get("level"))


def settings(level, own=None):
    """The motion settings of a level (LEVELS), with what the user set (own: any of its keys) kept over them."""
    out = dict(LEVELS[level_of(level)])
    out.update({k: v for k, v in (own or {}).items() if k in out and v is not None})
    return out


def filled(value, making, before=None):
    """A piece as written to /motion/spec/<piece>, with its "level" filled from the run's level where it has none,
    marked level_by "studio" (the run's level beats it later, piece_level). A level it names, in any words, is left
    alone; a rewrite that keeps the studio's level as it was keeps its mark (before: the piece as it was). Anything
    that is not one object is given back as it is."""
    if not isinstance(value, dict):
        return value
    if str(value.get("level") or "").strip():
        if isinstance(before, dict) and before.get("level_by") == "studio" and "level_by" not in value \
                and str(value.get("level")).strip().lower() == str(before.get("level") or "").strip().lower():
            return dict(value, level_by="studio")
        return value
    return dict(value, level=level_of(None, making).capitalize(), level_by="studio")


def review_on(level, switch):
    """Whether the motion review (motion_opinion) runs at this level: never at Draft, always at Final, at Standard as
    the Guardrails switch (creative_auto_review) says."""
    said = LEVELS[level_of(level)]["review"]
    return said == "on" or (said == "switch" and switch != "off")


def rounds_note(level, renders):
    """What the agent is told after a piece's video render number `renders` (1 is the first): once the level's fix
    rounds are used up, one line to hand it over; else "". report says it once a level (its "rounds")."""
    rounds = LEVELS[level_of(level)]["fix_rounds"]
    if renders - 1 < rounds:
        return ""
    if rounds == 0:
        return "Draft: no fix round after the first render. Hand it over as it is, said to be a draft."
    return "{}: the {} fix round{} after the first render {} used. Hand it over; more only if the user asks.".format(
        level_of(level).capitalize(), "one" if rounds == 1 else "two", "" if rounds == 1 else "s", "is" if rounds == 1 else "are")


PIECE_PATH = re.compile(r"^/motion/spec/([^/*]+)$", re.IGNORECASE)


def on_write(path, value, making, before=None):
    """A state_write of one piece (/motion/spec/<piece>, one object): (the value with its level filled where open,
    the line its tool result adds: what that level means for motion). Any other write: (value, "")."""
    if not PIECE_PATH.match(str(path or "").strip()) or not isinstance(value, dict):
        return value, ""
    value = filled(value, making, before)
    return value, LEVEL_LINES[piece_level(value, making) or LEVEL_DEFAULT]


COUNT_FILE = "second-opinion.count"   # beside second-opinion.md: the film's reviews, through restarts and any run id


def film_reviews(folder):
    """The review marks kept in a film's folder ({"count", "failed": [film]}): {} when there is none yet; a file that
    cannot be read counts as the cap reached, never as none."""
    path = Path(folder) / COUNT_FILE
    if not path.is_file():
        return {}
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"count": REVIEWS_MOST}
    return found if isinstance(found, dict) and isinstance(found.get("count", 0), int) else {"count": REVIEWS_MOST}


def keep_film_reviews(folder, marks):
    folder = Path(folder)
    if folder.is_dir():
        (folder / COUNT_FILE).write_text(json.dumps(marks), encoding="utf-8")


def review_allowed(marks, film):
    """Whether a motion review may be asked for this film now (marks: the film's own, film_reviews, or the run's,
    runs.mark REVIEWS): fewer than REVIEWS_MOST, and the film's review has not failed already (two tries)."""
    marks = marks if isinstance(marks, dict) else {}
    return int(marks.get("count") or 0) < REVIEWS_MOST and film not in (marks.get("failed") or [])


def review_counted(marks, film, failed=False):
    """The marks after one review asked for; failed: it failed and has had its retry, so the film gets no more."""
    marks = dict(marks) if isinstance(marks, dict) else {}
    marks["count"] = int(marks.get("count") or 0) + 1
    if failed:
        marks["failed"] = sorted(set(marks.get("failed") or []) | {film})
    return marks

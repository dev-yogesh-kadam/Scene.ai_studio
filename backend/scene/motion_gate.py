"""Task 62 Part 2: a motion piece is checked before it is shown.

What the studio keeps of each piece of /motion/spec (in the runs.mark motion_spec.TOLD, beside Task 60's "told" and
"renders"): "item" (its last video render), "p0" (that render's must-fix faults), "stills" (stills renders of it),
"seconds" (render time spent on its videos), "look_told", "gate_told" (items held once at a cut), "stopped" (the turn
in which its fixes ran out). Nothing here reads or writes the database: the caller gives the marks and keeps them.

- Looked at, not only rendered: at Standard and Final the first video render of a piece is refused once when no
  stills of it were rendered (a project's stills come back to the agent as pictures, so it has looked at them).
- Hand-over gate: a cut does not end on a piece's last render while it has a P0 fault; held once, as a tool result.
  When the level's fix rounds (or TIME_CEILING of render time) are used up, the agent shows it with the fault named
  in one line and asks: Keep it · Try once more · Use a plain card.
- Ceiling: once used up, another video render of the piece in the same turn is refused; the user's next message
  (Try once more) allows one more.
- Draft is never held.
"""

from . import motion_check, motion_spec

TIME_CEILING = 240   # seconds of video render time spent on one piece's fixes
ITEMS_KEPT = 10      # renders of a piece whose must-fix faults are kept
CHOICES = "Keep it · Try once more · Use a plain card"
SPEC_P0 = {"Length": "wrong frame", "Shape": "wrong frame", "Words": "words differ"}


def spec_faults(lines):
    """motion_spec.differences lines as faults: length, shape (Wrong frame) and words (Words differ) are P0; the route P1."""
    out = []
    for line in lines:
        head = str(line).split(":", 1)[0]
        check = SPEC_P0.get(head)
        out.append(motion_check.fault(0 if check else 1, check or "route", None, str(line)))
    return out


def block(faults, skipped=""):
    """The check notes of a render, one line each (P0 "must fix" first), or "" when nothing was checked."""
    if not faults and not skipped:
        return "Studio's checks by code (free): no fault found."
    lines = [motion_check.said(f) for f in motion_check.ordered(faults)]
    head = "Studio's checks by code (free){}:".format(" (" + skipped + ")" if skipped else "")
    if not lines:
        return head + " no fault found."
    tail = ("Fix every \"must fix\" before you show it or cut it in; fix the \"should fix\" ones in the same pass."
            if any(f["p"] == 0 for f in faults) else "Fix these in your fix pass if you can.")
    return "\n".join([head] + ["- " + l for l in lines] + [tail])


def used_up(kept, level):
    """Whether a piece's fixes are used up: the level's fix rounds after the first render, or TIME_CEILING seconds."""
    rounds = motion_spec.LEVELS[motion_spec.level_of(level)]["fix_rounds"]
    since = kept.get("since") if isinstance(kept.get("since"), int) else 0   # Task 60: a new level counts from there
    return int(kept.get("renders") or 0) - since - 1 >= rounds or float(kept.get("seconds") or 0) >= TIME_CEILING


def before_video(kept, level, turn, project_render=True):
    """(refusal or "", kept): a piece's video render may go ahead? Refused once when it has no stills at Standard or
    Final (project renders only: a single page has no stills), and in the turn its fixes ran out."""
    kept = dict(kept or {})
    level = motion_spec.level_of(level)
    if level == "draft":
        return "", kept
    if kept.get("stopped") and kept["stopped"] == turn:
        return ("Not rendered: the fixes for this piece are used up ({}). Show the last render with its fault named in one "
                "line and ask the user (ask, its options in the popup): {}.".format(_why(kept, level), CHOICES)), kept
    if project_render and not int(kept.get("renders") or 0) and not int(kept.get("stills") or 0) and not kept.get("look_told"):
        kept["look_told"] = True
        return ("Not rendered yet: at {} look at stills of the spec's moments before the first video render. Render them "
                "first (render_html with \"frames\" at the moments), fix what they show, then render the video.").format(
                    level.capitalize()), kept
    return "", kept


def after_video(kept, item, faults, seconds, level, turn):
    """(note or "", kept) after a piece's video render (Task 60's report has counted it in "renders"): its P0 faults
    kept, the time added; when its fixes are used up with a P0 left, the hand-over line (and the turn marked)."""
    kept = dict(kept or {})
    level = motion_spec.level_of(level)
    kept["item"], kept["gate_level"] = item, level   # ("level" is Task 60's: where its fix rounds count from)
    kept["p0"] = [f["line"] for f in faults if f["p"] == 0][:8] if level != "draft" else []   # Draft is never held
    kept["seconds"] = round(float(kept.get("seconds") or 0) + float(seconds or 0), 1)
    by_item = {k: v for k, v in (kept.get("p0_by_item") or {}).items() if isinstance(v, list)}
    by_item[str(item)] = kept["p0"]
    kept["p0_by_item"] = dict(list(by_item.items())[-ITEMS_KEPT:])   # an earlier render's faults too (a cut may name it)
    if level == "draft" or not used_up(kept, level) or not kept["p0"]:
        return "", kept
    kept["stopped"] = turn
    return ("The fixes for this piece are used up ({}), and a must-fix fault is left. Do not render it again: show it with "
            "the fault named in one line (\"{}\") and ask the user (ask, its options in the popup): {}.").format(
                _why(kept, level), kept["p0"][0][:120], CHOICES), kept


def at_cut(marks, item, level, turn):
    """(refusal or "", marks): a cut that ends on `item`, a piece's last render with a P0 fault. While its fixes are not
    used up it is held every time (the whole reason once, then a short one). Once they are used up it is held once, as
    the agent is to ask the user (Keep it · Try once more · Use a plain card); the cut is let through in a later turn
    (the user's answer). The piece's own level (kept at its render) wins over `level` (the run's). Draft is never held."""
    if not isinstance(marks, dict):
        return "", marks
    for name, kept in marks.items():
        if not isinstance(kept, dict):
            continue
        p0 = kept.get("p0") if kept.get("item") == item else (kept.get("p0_by_item") or {}).get(str(item))
        if not p0:
            continue
        kept = dict(kept, p0=p0)
        level = motion_spec.level_of(kept.get("gate_level") or level)
        if level == "draft":
            return "", marks
        told = list(kept.get("gate_told") or [])
        fault = kept["p0"][0][:120]
        if used_up(kept, level):
            if item in told and kept.get("gate_turn") != turn:
                return "", marks   # asked in an earlier turn: the user's answer decides
            if item in told:
                return "its ending (item {}) still has a must-fix fault; ask the user first: {}.".format(item, CHOICES), marks
            marks = dict(marks, **{name: dict(marks[name], gate_told=(told + [item])[-10:], gate_turn=turn)})
            return ("its ending (item {}) still has a must-fix fault: {}. Its fixes are used up: show it with the fault named "
                    "in one line and ask the user (ask, its options in the popup): {}. Plan the cut again with their "
                    "answer.").format(item, fault, CHOICES), marks
        if item in told:
            return "its ending (item {}) still has a must-fix fault ({}): fix it first.".format(item, fault), marks
        marks = dict(marks, **{name: dict(marks[name], gate_told=(told + [item])[-10:])})
        return ("its ending (item {}) still has a must-fix fault: {}. Fix the ending and render it again, then plan the cut "
                "with the new render.").format(item, fault), marks
    return "", marks


def time_left(kept):
    """Seconds of TIME_CEILING a piece has left for its renders."""
    return max(0.0, TIME_CEILING - float((kept or {}).get("seconds") or 0))


def _why(kept, level):
    rounds = motion_spec.LEVELS[level]["fix_rounds"]
    if float(kept.get("seconds") or 0) >= TIME_CEILING:
        return "{:.0f} minutes of render time".format(TIME_CEILING / 60)
    return "{} allows {} fix round{}".format(level.capitalize(), rounds, "" if rounds == 1 else "s")

"""Task 51B: how to make it, Draft, Standard (the default) or Final, from the brief ("make") or the message.

| | Draft | Standard | Final |
| Resolution | lowest the model lists | as today | highest the model lists for that length |
| Quality setting | low | as today | high |
| Automatic check (Task 50) | off | shots that can be compared | every picture and clip |
| Variations | one | as asked | as asked |

The server fills these in where a step leaves them open (fill): a resolution or quality the step names (the user's
words, or set by hand on the card) is never changed. Stills first (Draft) and shots from approved stills (Final) are
the agent's to plan: it is told the choice in the message (part). The choice goes with each job (settings "making"),
where the automatic check reads it (aftercare.after)."""

import re

MAKES = ("draft", "standard", "final")
DEFAULT = "standard"
# A message wins for that message, in its own words. "final cut" (the cut of the film) is no choice of quality.
# "draft" as a noun only ("as a draft", "draft quality"): "draft a script and make the video" is no choice.
DRAFT_WORDS = re.compile(r"\b(quick\s+test|just\s+a\s+test|test\s+run|rough\s+(draft|version|pass)|"
                         r"(a|as|in)\s+(quick\s+|rough\s+|first\s+)?draft\b(?!\s+(a|an|the|my|our|this)\b)|"
                         r"draft\s+(version|quality|mode)|quick\s+and\s+cheap|cheap\s+version)\b", re.IGNORECASE)
FINAL_WORDS = re.compile(r"\b(this\s+is\s+the\s+final|final\s+(version|render|quality|take)|make\s+it\s+final|"
                         r"for\s+the\s+client|best\s+quality|highest\s+quality|full\s+quality)\b", re.IGNORECASE)
QUALITY = re.compile(r"quality", re.IGNORECASE)
SIZE = re.compile(r"(\d{3,5})\s*[x×]\s*(\d{3,5})")
LOW = re.compile(r"\b(low|fast|draft|quick|turbo|lite|standard)\b", re.IGNORECASE)
HIGH = re.compile(r"\b(high|best|max|pro|ultra|fine|quality)\b", re.IGNORECASE)


def choice(fields=None, instruction=""):
    """Draft, Standard or Final for this message: the message's own words win, then the brief's "make", else Standard."""
    said = str(instruction or "")
    if _said(FINAL_WORDS, said):
        return "final"
    if _said(DRAFT_WORDS, said):
        return "draft"
    made = str((fields or {}).get("make") or "").strip().lower()
    return made if made in MAKES else DEFAULT


def _said(words, text):
    """Words found with no negation just before them ("no need for best quality" is no Final: agent.NOT_BEFORE)."""
    from .agent import NOT_BEFORE
    return any(not NOT_BEFORE.search(text[:found.start()]) for found in words.finditer(text))


def _named_resolution(value):
    """A resolution a step names, as a number: 1080, "1080", "1080p"; "1920x1080" is its shorter side (1080); 0 when
    it names none the studio reads as a number."""
    if isinstance(value, bool) or value is None:
        return 0
    size = SIZE.search(str(value))
    if size:
        return min(int(size.group(1)), int(size.group(2)))
    from .api.plan_steps import _resolution_of
    return _resolution_of(value)


def _quality_setting(schema):
    """(setting id, [values in order]) of the workflow's quality setting, or None."""
    for option in schema.get("options") or []:
        if QUALITY.search("{} {}".format(option.get("id"), option.get("label"))) and option.get("choices"):
            return option["id"], [str(c["id"]) for c in option["choices"]]
    for control in schema.get("controls") or []:
        if not control.get("role") and control.get("choices") and QUALITY.search("{} {}".format(control.get("id"), control.get("label"))):
            return control["id"], [str(v) for v in control["choices"]]
    return None


def _pick(values, words, last):
    hit = [v for v in values if words.search(v)]
    if hit:
        return hit[-1] if last else hit[0]
    return values[-1] if last else values[0]


def fill(schema, proposed, making):
    """The step with what Draft or Final sets where it leaves it open: its resolution and its quality setting. Standard,
    or a step that names them, is given back as it is."""
    if making not in ("draft", "final") or not isinstance(proposed, dict):
        return proposed
    out = dict(proposed)
    resolutions = sorted(r for r in schema.get("resolutions") or [] if isinstance(r, int) and not isinstance(r, bool))
    named = _named_resolution(out.get("resolution"))
    if named:
        out["resolution"] = named   # named: kept, as the number the step's settings read
    elif out.get("resolution") not in (None, "", False):
        pass   # named in words the studio does not read as a number ("4k"): never overwritten
    elif resolutions:
        out["resolution"] = resolutions[0] if making == "draft" else resolutions[-1]   # settings_for keeps a long shot smaller
    quality = _quality_setting(schema)
    choices = [c for c in out.get("choices") or [] if isinstance(c, dict)] if isinstance(out.get("choices"), list) else []
    if quality and quality[1] and not any(c.get("setting") == quality[0] for c in choices):
        value = _pick(quality[1], HIGH, True) if making == "final" else _pick(quality[1], LOW, False)
        out["choices"] = choices + [{"setting": quality[0], "value": value}]
    if making == "draft":
        out["variations"] = 1
    return out


def part(making, from_message):
    """What the agent is told of the choice, one short part of the message: None for Standard (as usual)."""
    if making not in ("draft", "final"):
        return None
    what = {"draft": "Draft: plan stills first for a yes before any clip; the studio makes each at the lowest resolution, "
                     "low quality, one variation, with no automatic check",
            "final": "Final: make the film's shots from approved stills; the studio makes each at the highest resolution "
                     "for its length, high quality, and checks every picture and clip"}[making]
    return ("making", "How to make it ({}): {}.".format("this message says" if from_message else "the brief", what))

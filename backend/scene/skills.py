"""Skills: how the agent does one kind of work (a short film, an ad, a character sheet), written as text, not code.

Each skill is a Markdown file in skills/ that starts with a few "key: value" lines and a line of three dashes:

    id: short-film
    title: A short film or a story
    version: 1
    words: \\b(film|story|scene)\\b
    ---
    The steps, in plain words.

A skill is given to the agent only when the user picks it (/<id>, or the panel), the run already follows it, or the
skill in use hands on to it or calls for it. A message that asks for a video, with no skill picked, gets the default
skill (DEFAULT, story-to-screen), which hands on to the craft skills. "words" is a regular expression: the user naming
a skill in words ("use the director skill") is found by it, and the console keeps it. The files are read on every
message, so a change to one counts at once.

Four more keys a skill may have:

    next: director, sound-pass     the skills it hands on to when its own steps are done (read_skill loads them)
    craft: true                    a craft skill (directing, coverage, continuity, the sound pass): never picked by its
                                   words alone, only loaded by a skill that names it, or by the user with /<id>
    only: user                     loaded only when the user picks or names it: never by another skill, even a craft
                                   skill's caller (location-plates, whose look would clash with story-to-screen's)
    auto: story                    loaded on its own for multi-shot film and story work (wants_directing): the
                                   director, beside whatever else the message has. Never for a single shot, an edit or
                                   motion graphics, and never beside a long skill the user named (that skill calls it)

Task 37A (28 December): Studio's own skills (C:\\Scene\\Sceneai skills, README.md there) carry more keys:

    owner: Scene.ai Studio         a file without it is not ours and is not loaded as a Studio skill (OWNER)
    mark: SAI-XX-0000              Studio's watermark, also in the first line of the text: part of the hidden text
    stage: 5 Plan                  where it sits in a film run (1 Input ... 10 Cut), "header" or "any"
    uses: a, b, every model prompter    the skills it may load (read_skill gives a craft skill only when a skill in use
                                   lists it, may_read); "every model prompter" and "scene notes" name groups (USES_GROUPS)
    note: true                     a scene note: read only by the Script Writer (narrative)
    replaces: product-ad           the old ids it took over (RENAMED says which, for runs and typed /commands)

A craft skill, a scene note and a guide are hidden (hidden): never on the Skills page, the / menu, the skill panel or
a list of the API, and never found by a typed /id or name, except by the Studio admin. "words" is no longer used to
pick a skill; it is still read so old files do not break.

Task 37B (29 December): with no skill picked by the user, the agent picks one by the "Use when" descriptions of the
skills a user may see (by_description: Agent.pick_skill reads them with the message, in any language), or none; the
English rules of wants_video and wants_motion are the fallback only when the model is not asked. A craft skill is never
picked that way: it is loaded when the skill in use calls for it at its stage, or, with no skill in use, when the user
asks for exactly the work its description names (craft_catalogue gives the agent the descriptions, never the text). A
user's own skill may name a Studio skill (a "uses:" line, or its title in a step: names_in), which it may then load.
After a compaction only the header skill and the craft skills of the stage its status path says are sent again
(STATUS_PATHS, stage_crafts, resume_note).

Since Task 37C, "make this a skill" (skill_draft) makes the user's own private skill at once (user_skills.py), never a
draft. Drafts made before then wait in skills/drafts/ until an admin publishes or discards one; before it is published
it is checked again for a Studio skill's mark, text or hidden titles (user_skills.studio_copy). The agent never reads a
draft.
"""

import os
import re
import textwrap
import time
import unicodedata
from pathlib import Path

FOLDER = Path(__file__).parent / "skills"
DRAFTS = "drafts"   # the folder under FOLDER where drafts wait for an admin
MAX_CHARS = 150_000   # the most of one skill that goes to a hosted model (about 40,000 tokens); a longer one is cut here, and the agent says so
PRIVATE = "my-"   # how a skill a user uploaded is named (/my-cafe-reel, user_skills.py): never a studio skill's id
ORG = "org-"   # how a skill shared with an organization is named (/org-cafe-reel, org_skills.py, Task 37D): never a studio skill's id either
DEFAULT = "story-to-screen"   # the skill of a message that asks for a video when the user picked none
# A message that asks for a video to be made: a verb of making, then within a few words a video, film, reel... that is
# not one already there ("make the video shorter" is an edit, not a new video).
MAKES_VIDEO = re.compile(
    r"\bscript[- ]to[- ]video\b"
    r"|\b(make|making|create|creating|generate|produce|shoot|build|turn|convert|animate|want|need|like|do)\b[^.?!\n]{0,60}?"
    r"(?<!\bthis )(?<!\bthat )(?<!\bthe )(?<!\bthese )(?<!\bthose )(?<!\bit )(?<!\bmy )"
    r"\b(video|videos|film|films|movie|movies|reel|reels|animation|cartoon|episode|trailer|short film)\b",
    re.IGNORECASE)
# ...said as a request now: an order ("make…", also after a comma: "here is my script, turn it…", after the files
# attached: "[1] [2] make…", or after "and"/"then": "use these images as they are and create a similar video"), or
# "can you", "please", "I want", "let's"...
REQUEST = re.compile(
    r"(^|[.,;:!?\n]\s*|^(\s*(\[\d+\]|@\d+))+\s*|\b(and|then|now|just|so)\s+)(please\s+)?"
    r"(make|create|generate|produce|shoot|build|turn|convert|animate|do|direct)\b"
    r"|\bscript[- ]to[- ]video\b|\b(can|could|would|will) you\b|\bplease\b|\b(i|we) (want|need)\b|\b(i|we)('d| would) like\b"
    r"|\blet'?s\b|\bhelp me\b|\bi'?m (trying|looking) to\b",
    re.IGNORECASE)
# ...not what the user does as a rule, or did ("I always make Reels", "I made a film last week")
HABIT = re.compile(r"\b(i|we)\s+(always|usually|often|sometimes|never|generally|normally|mostly|typically|mainly)\b"
                   r"|\b(i|we)\s*('ve| have)?\s+(made|created|shot|produced)\b", re.IGNORECASE)
# ...and more than one clip: a length of a clip at most (15 s), or "a clip" / "one shot", is made without the skill
ONE_CLIP_SECONDS = 15
SECONDS = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s*-?\s*(s|sec|secs|second|seconds)\b", re.IGNORECASE)
ONE_CLIP = re.compile(r"\b(a|one|single|quick|short) (short |quick |little )?(clip|shot)\b", re.IGNORECASE)
LONGER = re.compile(r"\b(minutes?|mins?|scenes|episodes?|story|script|series|several|many)\b", re.IGNORECASE)
MATERIAL = ("audio", "text")   # an attached sound or script: the work of this skill, whatever the length said
# ...and not a video of words and shapes: motion graphics are pages the agent designs (the render_html tool), not a
# film of shots made from a script.
MOTION_DEFAULT = "motion-graphics"   # the skill of a message that asks for a brand's motion graphics, when the user picked none
# A message that asks for a brand's motion graphics: a logo reveal, an ident, a brand reel, a promo, a teaser, an
# explainer of words and shapes, anything made "with HyperFrames".
BRAND_MOTION = re.compile(
    r"\bhyper\s?frames?\b|\bmotion[- ]?graphic\w*|\blogo (reveal|animation|intro|outro|sting|build)s?\b"
    r"|\b(animate|animated) (the |our |my |a )?logo\b|\b(ident|sting|sizzle( reel)?|brand (reel|video|film|promo|teaser|story))s?\b"
    r"|\b(launch|product|app|service) (teaser|promo|video)s?\b|\bteaser\b|\bpromo\b|\b(services?|product) explainer\b"
    r"|\bexplainer (video|animation)\b",
    re.IGNORECASE)
MOTION_GRAPHICS = re.compile(
    r"\bhyper\s?frames?\b|\bmotion[- ]?graphic\w*|\bkinetic (type|typography|text)\b|\btypograph\w* (video|animation)\b"
    r"|\b(animated|moving) (text|titles?|typography|infographics?|charts?)\b|\btext animation\b|\btitle (card|sequence)s?\b"
    r"|\blower[- ]thirds?\b|\blyric video\b|\binfographic (video|animation)\b|\bexplainer (animation|motion)\b|\bhtml\b",
    re.IGNORECASE)


def _unquoted(value):
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


BLOCK = re.compile(r"^[>|][+-]?\d?$")   # a YAML block value: "description: >" (folded) or "|" (kept as lines)
LIST_ITEM = re.compile(r"^\s*-\s+(.*)$")


def _header(block):
    """A header's "key: value" lines as {key: value} (keys lower-cased, values without the quotes a YAML header puts
    round them), or None when the block is not a header. Beside one-line values it reads what Claude skills write:
    folded and block text ("description: >" or "|" and the indented lines under it, folded into one line or kept as
    lines), a list under a key ("- one" lines, or "[one, two]", given as "one, two"), and a plain value that goes on
    on indented lines. No YAML library: nothing else of YAML is needed."""
    rows = [line for line in block.splitlines() if line.strip()]
    if all(":" in line for line in rows) and not any(BLOCK.match(line.partition(":")[2].strip()) for line in rows):
        return _plain_pairs(rows)   # one "key: value" a line: read as it always was
    meta, key, how, lines, items = {}, None, "", [], []

    def close():
        if key is None:
            return
        if how in (">", "|"):
            text = textwrap.dedent("\n".join(lines)).strip("\n")
            if how == ">":   # folded: one line, a blank line kept as a break
                text = "\n".join(" ".join(p.split()) for p in re.split(r"\n\s*\n", text))
            meta[key] = text
        elif items:
            meta[key] = ", ".join(items)
        elif lines:   # a plain value that goes on below its key
            meta[key] = " ".join([meta[key], *(l.strip() for l in lines)]).strip()

    for line in block.splitlines():
        if how in (">", "|") and (not line.strip() or line[:1] in " \t"):
            lines.append(line.strip() if how == ">" else line)
            continue
        listed = LIST_ITEM.match(line)
        if key is not None and how == "" and not meta[key] and listed and not lines:
            items.append(_unquoted(listed.group(1)))
            continue
        if not line.strip():
            continue
        name, colon, value = line.partition(":")
        if colon and name.strip() and " " not in name.strip() and not (line[:1] in " \t" and key is not None and lines):
            close()
            key, how, lines, items = name.strip().lower(), "", [], []
            value = value.strip()
            if BLOCK.match(value):
                how, meta[key] = value[0], ""
            elif value.startswith("[") and value.endswith("]"):
                meta[key] = ", ".join(_unquoted(v) for v in value[1:-1].split(",") if v.strip())
            else:
                meta[key] = _unquoted(value)
            continue
        if colon and line[:1] not in " \t" and name.strip():
            continue   # "Use when: …" at the start of a line: kept out, as it always was
        if key is not None and line[:1] in " \t" and not items:
            lines.append(line)   # a plain value going on
            continue
        return None
    close()
    return meta


def _plain_pairs(rows):
    """Header lines that are each "key: value": a key with a space in it ("Use when") is left out."""
    meta = {}
    for line in rows:
        key, colon, value = line.partition(":")
        if colon and key.strip() and " " not in key.strip():
            meta[key.strip().lower()] = _unquoted(value)
    return meta


def _pairs(block):
    """The "key: value" lines of a header (_header), {} when it can't be read."""
    return _header(block) or {}


def parse(raw):
    """A skill file as (meta, steps). The header is "key: value" lines, then a line of three dashes. Skills written for
    other tools come as a YAML header between two lines of dashes, sometimes twice in a row; every header is read, the
    first value of a key wins (name, label, description, user_description are understood as id, title and desc)."""
    text = raw.replace("\r\n", "\n").lstrip("\ufeff")
    meta = {}
    if text.startswith("---\n"):
        text = text[4:]
    head, sep, rest = text.partition("\n---\n")
    if sep and _header(head) is not None:
        meta = _header(head)
        text = rest
    elif not sep:
        return {}, text.strip()
    # more headers straight after the first (a nested "---" block), or a lone separator
    while True:
        text = text.lstrip("\n")
        if text.startswith("---\n"):
            body = text[4:]
            block, sep, rest = body.partition("\n---\n")
            if sep and block.strip() and _header(block) is not None:
                for key, value in _header(block).items():
                    meta.setdefault(key, value)
                text = rest
                continue
            text = body
            continue
        break
    return meta, text.strip()


QUOTED = re.compile(r"[\"“]([^\"”]{4,60})[\"”]")


def triggers_from(description):
    """A pattern for the phrases a description puts in quotes ('when the user says "pocket motion v2"'), or "" when it has none."""
    phrases = []
    for phrase in QUOTED.findall(description or ""):
        phrase = " ".join(phrase.split()).strip(" .")
        if len(phrase.split()) >= 2 and phrase.lower() not in (p.lower() for p in phrases):
            phrases.append(phrase)
    return r"\b(" + "|".join(r"\s+".join(re.escape(w) for w in p.split()) for p in phrases) + r")\b" if phrases else ""


def _short(text, limit=160):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(",;:. ") + "…"


def ids_in(value):
    """The skill ids of a "next:" line ("director, sound-pass"), in order, each once."""
    return list(dict.fromkeys(w for w in re.split(r"[\s,;]+", str(value or "").lower()) if SLUG.match(w)))


def is_on(value):
    return str(value or "").strip().lower() in ("true", "yes", "1", "on")


OWNER = "Scene.ai Studio"   # the owner line of every Studio skill: a file without it is not loaded as one
# The groups a "uses:" line may name instead of ids: every model prompter (the craft prompters of stage 8, not their
# shared rules) and the scene notes (note: true, read only by narrative).
USES_GROUPS = {"every model prompter": "prompters", "scene notes": "notes"}
NOTE_READER = "narrative"   # the only skill a scene note is given to


def _uses(value):
    """A "uses:" line as [id or group name], in order: "scene notes (scene-<kind>)" is the group "notes"."""
    found = []
    for item in str(value or "").split(","):
        said = " ".join(re.sub(r"\(.*?\)", " ", item).lower().split())
        group = USES_GROUPS.get(said)
        if group or SLUG.match(said):
            found.append("@" + group if group else said)
    return list(dict.fromkeys(found))


def _is_prompter(skill):
    return (skill["craft"] and skill["id"] != "prompter-base" and skill["stage"].startswith("8")
            and (skill["id"].endswith("-shots") or skill["id"] == "prompter-general"))


def _expand(found):
    """Each skill's "uses" with its groups written out as ids (the group's skills that are there)."""
    groups = {"@prompters": [s["id"] for s in found if _is_prompter(s)], "@notes": [s["id"] for s in found if s["note"]]}
    for s in found:
        s["uses"] = [i for u in s["uses_said"] for i in (groups.get(u, []) if u.startswith("@") else [u]) if i != s["id"]]
    return found


def hidden(skill):
    """Whether a skill is the agent's only: a craft skill, a scene note or a guide. It is never listed to a user, never
    found by a typed /id or name (only the Studio admin may call one by id), and never shown but by its title."""
    return bool(skill.get("craft") or skill.get("note") or skill.get("guide")) and not skill.get("private")


def uses_text(skill):
    """A skill's "uses" as its file says it, groups by their names ("prompter-base, every model prompter")."""
    named = {"@" + v: k for k, v in USES_GROUPS.items()}
    return ", ".join(named.get(u, u) for u in skill.get("uses_said") or [])


def shown_to_users(found=None, folder=None):
    """The Studio skills a user may see and pick (not hidden): the Skills page, the / menu, the panel, the API's lists."""
    return [s for s in ((load() if folder is None else load(folder)) if found is None else found) if not hidden(s)]


def may_read(skill, in_use, found):
    """Whether read_skill may give this hidden skill now: a skill in use (in_use: the skills given or loaded so far)
    lists it in "uses", or lists one that does, and so on down (the Script to Video run of earlier messages loaded
    shot-planner, which uses director-horror, which uses director-shots). A scene note only on the way through narrative.
    A skill that is not hidden is not decided here."""
    if not hidden(skill):
        return True
    every = {s["id"]: s for s in found}
    # a user's own skill in use reaches what it names (Lookup: names_in), as a Studio skill reaches its "uses"
    every.update({s["id"]: s for s in in_use if s.get("private")})
    seen, todo = set(), [s["id"] for s in in_use]
    while todo:
        sid = todo.pop()
        if sid in seen or sid not in every:
            continue
        seen.add(sid)
        listed = every[sid].get("uses") or []
        if skill["id"] in listed and (not skill.get("note") or sid == NOTE_READER):
            return True
        todo.extend(listed)
    return False


def load(folder=None):
    """Every Studio skill in the folder: [{"id", "title", "version", "desc", "description", "words", "text", "next",
    "craft", "note", "guide", "stage", "uses", "mark", "replaces"...}], in file-name order. A file without the owner
    line (OWNER) is not one, nor a draft (in DRAFTS)."""
    found = []
    for path in sorted(Path(folder or FOLDER).glob("*.md")):
        meta, text = parse(path.read_text(encoding="utf-8"))
        if _line(meta.get("owner")) != OWNER:
            continue   # not a Studio skill: someone else's file is never loaded as ours
        slug = re.sub(r"[^a-z0-9]+", "-", (meta.get("id") or meta.get("name") or path.stem).lower()).strip("-") or path.stem
        title = meta.get("title") or meta.get("label") or path.stem
        if title == slug and meta.get("label"):
            title = meta["label"]
        pattern = meta.get("words") or ""
        if not pattern.strip() or pattern.strip() == "(?!)":
            pattern = triggers_from(meta.get("description") or "")   # a skill that says when it applies, in quotes, is found by those words
        try:
            words = re.compile(pattern or r"(?!)", re.IGNORECASE)
        except re.error:
            continue   # a skill whose words can't be read is left out rather than breaking the agent
        found.append({"id": slug, "title": title, "version": meta.get("version") or "1",
                      "desc": meta.get("desc") or _short(meta.get("user_description") or meta.get("description")), "words": words, "text": text,
                      "next": [n for n in ids_in(meta.get("next")) if n != slug], "craft": is_on(meta.get("craft")),
                      "guide": is_on(meta.get("guide")), "loads_for": str(meta.get("auto") or "").strip().lower(),
                      "only": str(meta.get("only") or "").strip().lower(), "note": is_on(meta.get("note")),
                      "description": _line(meta.get("description")), "stage": _line(meta.get("stage")),
                      "uses_said": _uses(meta.get("uses")), "mark": _line(meta.get("mark")),
                      "replaces": _line(meta.get("replaces")), "words_said": _line(meta.get("words"))})
    return _expand(found)


CRAFT_PREFIX = "craft-"   # how the skills once named each other ("craft-director"): read as the id after it
# The skills renamed on 2026-11-22 (docs/skill-names.md), old id -> new id, so a run, a saved pick or a typed /command
# from before still finds its skill.
RENAMED = {"script-to-video": "story-to-screen", "script-writer": "narrative", "asset-designer": "look-book",
           "director": "shot-planner", "anchor": "blocking", "continuity-board": "still-grid",
           "continuity-chain": "clip-relay", "continuity-recall": "callback-frames",
           "prompter-seedance-2": "seedance-2-shots", "prompter-seedance-2-5": "seedance-2-5-shots",
           "prompter-wan-3": "wan-3-shots", "prompter-minimax-h3": "minimax-h3-shots",
           "mvd-scene-craft": "location-plates",   # 24 December: the source's MVD-Scene-Craft is Location Plates here
           # Task 37A (28 December): Studio's own skills took these over (their "replaces:" lines)
           "brand-motion": "motion-graphics", "product-ad": "ad-film", "social-video": "reel", "sound-pass": "sound-voice"}


# Their titles from 22 November to 27 December (docs/skill-names.md): on 27 December the original titles came back, on
# the user's word, and the ids did not change. Typing either title, or an old id, still finds the skill in the menu.
NEWER_TITLES = {"story-to-screen": "Story to Screen", "narrative": "Narrative Draft", "look-book": "Look Book",
                "shot-planner": "Shot Planner", "blocking": "Blocking Frames", "still-grid": "Still Grid",
                "clip-relay": "Clip Relay", "callback-frames": "Callback Frames",
                "seedance-2-shots": "Seedance 2.0 Shot Writer", "seedance-2-5-shots": "Seedance 2.5 Shot Writer",
                "wan-3-shots": "Wan 3 Shot Writer", "minimax-h3-shots": "MiniMax H3 Shot Writer",
                "copyright-guard": "Copyright Guard", "location-plates": "Location Plates"}


def aka(skill_id):
    """The other names a studio skill is found by in the menu: its title before 27 December, and its old ids."""
    return [t for t in [NEWER_TITLES.get(skill_id)] if t] + sorted(old for old, new in RENAMED.items() if new == skill_id)


def find(skill_id, folder=None, found=None):
    """The one skill with this id, or None. Used when the user asks for a skill by name with /<id>. An old name
    ("director", "craft-director": RENAMED) finds the skill it became when no skill has that whole name. found: the
    skills to look in (a Lookup's); the studio's, from the folder, when not given."""
    found = load(folder) if found is None else found
    for wanted in (skill_id, canonical(skill_id)):
        for skill in found:
            if skill["id"] == wanted:
                return skill
    return None


def canonical(skill_id):
    """A skill's id as this studio names it now: "craft-anchor" and "anchor" are "blocking" (RENAMED)."""
    said = str(skill_id or "").strip().lower()
    said = said[len(CRAFT_PREFIX):] if said.startswith(CRAFT_PREFIX) else said
    return RENAMED.get(said, said)


SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _line(value):
    """A header value kept to one line: newlines would break the "key: value" format."""
    return " ".join(str(value or "").split())


def save(meta, folder=None):
    """Write a skill file from fields (id, title, desc, version, words, text, and next and craft) and return the saved
    skill. Admin only (the caller checks). Raises ValueError on a bad id or a words pattern that is not a valid regular
    expression. A skill saved again without "next" or "craft" (the console's form has neither) keeps the ones it had."""
    sid = _line(meta.get("id")).lower()
    if not SLUG.match(sid):
        raise ValueError("The id must be lower-case letters, numbers and hyphens, and start with a letter or number.")
    if sid.startswith((PRIVATE, ORG)):
        raise ValueError(MY_REFUSED)
    before = next((s for s in load(folder) if s["id"] == sid), None) or {}   # this id itself, never one it was renamed to
    # Task 37A review: a file is Studio's only when it was already (its owner line) or the admin says so now (meta
    # "owner", from an imported file's header or the console's explicit choice). A file of this id that is not a
    # Studio skill (no owner line) is never written over.
    if not before and file_there(sid, folder):
        raise ValueError(NOT_OURS.format(sid))
    if not before and _line(meta.get("owner")) != OWNER:
        raise ValueError(NEEDS_OWNER)
    # the console's form has no trigger words any more (Task 37A): a skill saved without them keeps the ones it had
    words = _line(meta["words"]) if "words" in meta else before.get("words_said") or ""
    try:
        re.compile(words or r"(?!)", re.IGNORECASE)
    except re.error as err:
        raise ValueError("The trigger words are not a valid regular expression: {}".format(err))
    head = "id: {}\ntitle: {}\nversion: {}\nowner: {}\n".format(sid, _line(meta.get("title")) or sid,
                                                                 _line(meta.get("version")) or "1", OWNER)
    # Studio's own keys (Task 37A) are the skill file's: the console shows them, and a save keeps them as they were
    for key in ("mark", "replaces"):
        if before.get(key):
            head += "{}: {}\n".format(key, before[key])
    desc = _line(meta.get("desc"))
    if desc:
        head += "desc: {}\n".format(desc)
    for key in ("description", "stage"):
        value = _line(meta[key]) if key in meta else before.get(key)
        if value:
            head += "{}: {}\n".format(key, value)
    said = meta["uses"] if "uses" in meta else uses_text(before)
    said = ", ".join(said) if isinstance(said, list) else _line(said)
    if said:
        head += "uses: {}\n".format(said)
    if words:
        head += "words: {}\n".format(words)
    for key in ("note", "guide"):
        if before.get(key):
            head += "{}: true\n".format(key)
    given = meta.get("next")
    after = ids_in(", ".join(given) if isinstance(given, list) else given if isinstance(given, str) else ", ".join(before.get("next") or []))
    if after:
        head += "next: {}\n".format(", ".join(after))
    if is_on(meta["craft"]) if "craft" in meta else before.get("craft"):
        head += "craft: true\n"
    loads = _line(meta["auto"]) if "auto" in meta else before.get("loads_for")   # the console's form has no "auto": kept
    if loads:
        head += "auto: {}\n".format(loads)
    only = _line(meta["only"]) if "only" in meta else before.get("only")   # the console's form has no "only": kept
    if only:
        head += "only: {}\n".format(only)
    path = Path(folder or FOLDER) / (sid + ".md")
    # written whole or not at all: a new file beside it, then put in its place (a failed write leaves the old one)
    part = path.with_name(path.name + ".part")
    try:
        part.write_text(head + "---\n" + str(meta.get("text") or "").strip() + "\n", encoding="utf-8")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return find(sid, folder)


MY_REFUSED = ("A studio skill's id may not start with “my-” or “org-”: that is how a skill a user uploaded, or one shared "
              "with an organization, is named.")
NOT_OURS = "A file “{}.md” is in the skills folder and is not a Studio skill (it has no owner line). Pick another id."
NEEDS_OWNER = ("This file is not marked as a Studio skill (no “owner: Scene.ai Studio” line). Make it one "
               "explicitly, or add that line to the file.")


def file_there(skill_id, folder=None):
    """Whether a skill file of this id is in the folder, Studio's or not (load() leaves out a file with no owner line,
    so a check of an id with find() alone would miss it)."""
    sid = _line(skill_id).lower()
    return bool(SLUG.match(sid)) and (Path(folder or FOLDER) / (sid + ".md")).is_file()


def remove(skill_id, folder=None):
    """Delete a skill file. Returns True when one was there to delete."""
    if not SLUG.match(_line(skill_id)):
        return False
    path = Path(folder or FOLDER) / (_line(skill_id) + ".md")
    if path.is_file():
        path.unlink()
        return True
    return False


def pick(instruction, history=(), folder=None, force=(), found=None):
    """The skills of a message: the ones the user chose (`force`: from a /command, the panel, or the run's own skill),
    in that order. A message's words never pick a skill. found: the skills to pick from (a Lookup's).

    `instruction` and `history` are kept for the callers; the default skill is wants_video()'s to decide."""
    found = {s["id"]: s for s in (load(folder) if found is None else found)}
    named = [i if i in found else canonical(i) for i in force or []]
    chosen = [found[i] for i in dict.fromkeys(named) if i in found]
    # the one exception to "only the user picks": a skill marked "auto: story" (the director) comes on its own for
    # multi-shot film and story work, marked "auto" so the route treats it as a craft beside the work, never a run's skill
    # (never a hidden skill: a craft skill is not picked by a message's words, Task 37B)
    if wants_directing(instruction, history):
        chosen += [dict(s, auto=True) for s in found.values()
                   if s.get("loads_for") == "story" and s["id"] not in named and not hidden(s)]
    return chosen


# Multi-shot film and story work, which the director plans (wants_directing): a story, a script, a scene of several
# shots, a short film, a music video, a shot list...
STORY = re.compile(
    r"\b(story|stories|script|screenplay|short film|film|movie|episode|drama|music video|trailer|scenes|shot list|"
    r"storyboard|direct(ing)? (this|the|my|it|a)|plan the shots|break (it|this|the script) down|breakdown|narrative)\b",
    re.IGNORECASE)
# ...not work on what is there already: an edit, a retake, a new shape, captions
EDITING = re.compile(r"\b(trim|split|cut (it|this|the)|join|merge|shorten|halve|retake|upscale|reframe|crop|subtitles?|"
                     r"captions?|lip ?sync)\b", re.IGNORECASE)
ONE_SHOT = re.compile(r"\b(a|one|single) (single |quick |short )?(shot|still|picture|image|photo|frame)\b", re.IGNORECASE)


def wants_directing(instruction, history=()):
    """Whether a message is multi-shot film or story work, which the director skill plans: a story, a script, a short
    film, a scene of several shots (STORY), and not a single shot (a clip of 15 s at most, "one shot", "a picture"), an
    edit of what exists (EDITING) or motion graphics. A short follow-up is about the work of the message before; a
    greeting, thanks or a small question is not one (small_talk)."""
    if small_talk(instruction):
        return False
    said = _with_before(instruction, history)
    if not STORY.search(said) or HABIT.search(said) or MOTION_GRAPHICS.search(said) or BRAND_MOTION.search(said):
        return False
    if EDITING.search(str(instruction or "")):
        return False
    lengths = [float(n) for n, _ in SECONDS.findall(said)]
    single = (lengths and max(lengths) <= ONE_CLIP_SECONDS) or ONE_CLIP.search(said) or ONE_SHOT.search(said)
    return not (single and not LONGER.search(said))


# Small talk (Task 29 Fix 14): a short message made only of a greeting, thanks, praise, a refusal or a question about
# the studio or the agent, in English, Hindi or Hinglish, Latin letters or Devanagari, with or without marks. It is
# never a short answer about the work of the message before, so it never takes that message over ("hi" after the
# Scene Director's long text started a video skill), and a refusal ("no", "nahi", "wait") is never read as a yes. The
# agent then answers it as it is. A message is read as words (marks and emoji taken out) and is small talk when every
# word belongs to one of these phrases, at least one of them is not a filler, and it has at most SMALL_TALK_WORDS.
SMALL_TALK_WORDS = 8
_PHRASES = {
    "hello": ["h+i+", "h+e+l+o+", "hlo+", "helo+", "hel+o+w*", "hey+", "heya", "hiya", "yo", "namaste", "namaskar",
              "namaskaar", "salaam", "salam", "ram ram", "jai shri krishna", "sat sri akal", "good morning",
              "good afternoon", "good evening", "good night", "good day", "morning", "evening", "gm", "gn",
              "bye", "goodbye", "see you", "see ya", "take care",
              "नमस्ते", "नमस्कार", "हाय", "हेलो", "हैलो", "राम राम", "सुप्रभात", "शुभ प्रभात", "अलविदा"],
    "thanks": ["thanks?", "thank you", "thank u", "thanku", "thankyou", "thx", "thnx", "thnks", "thnk you", "tnx", "tx",
               "ty", "tysm", "shukriya", "shukria", "dhanyavaa?d", "dhanyawaa?d", "cheers", "much appreciated",
               "धन्यवाद", "शुक्रिया", "थैंक्स", "थैंक यू"],
    "praise": ["good job", "great job", "nice job", "nice work", "great work", "good work", "well done", "awesome work",
               "amazing work", "bahut badhiya", "bahut accha", "shabash", "बहुत बढ़िया", "बढ़िया", "शाबाश"],
    "refusal": ["no", "nope", "nah", "no thanks", "not now", "not yet", "nahi+", "nahin", "na", "mat karo", "stop",
                "cancel", "wait", "hold on", "ruko", "ruk jao", "abhi nahi", "नहीं", "ना", "रुको", "रुक जाओ", "मत करो",
                "बस"],
    "asked": ["how are (?:you|u)", "how r (?:you|u)", "how are things", "how is it going", "hows it going",
              "whats up", "what is up", "wh?ats (?:this|that|it|here)", "wh?at is (?:this|that|it|here)",
              "what is scene", "whats scene", "what is studio", "what is this studio", "who are (?:you|u)",
              "who r (?:you|u)", "what can (?:you|u) do", "what do (?:you|u) do", "how does (?:this|it) work",
              "how do i use (?:this|it)", "are (?:you|u) there", "(?:you|u) there", "help", "help me",
              "(?:ye|yeh|yah|yaha) kya hai", "kya hai (?:ye|yeh)", "kaise ho", "kaise hain", "kaise hai", "kaun ho",
              "(?:aap|tum) kaun (?:ho|hain|hai)", "kya h[a]{1,2}l hai", "kya h[a]{1,2}l chal", "kya chal raha hai",
              "kya kar sakte (?:ho|hain|hai)", "(?:aap|tum) kya kar sakte (?:ho|hain|hai)", "kya karte (?:ho|hain|hai)",
              "(?:aap|tum) kya karte (?:ho|hain|hai)",
              "ये क्या है", "यह क्या है", "क्या है ये", "क्या है यह", "कैसे हो", "कैसे हैं", "आप कैसे हैं", "आप कौन हैं",
              "तुम कौन हो", "क्या हाल है", "आप क्या कर सकते हैं", "मदद"],
}
# words that go with one of them ("ok thanks", "thanks a lot", "hello scene.ai", "kya hal hai bhai"), never one alone:
# "ok", "great" and "haan" are short answers
_FILLERS = ["ok", "okay", "okk*", "cool", "great", "nice", "wow", "lol", "a lot", "so much", "very much", "again", "too",
            "and", "you", "u", "there", "all", "everyone", "guys", "bhai", "bro", "ji", "sir", "madam", "team", "friend",
            "dost", "yaar", "buddy", "dear", "studio", "claude", "scene", "ai", "scene ai", "sceneai", "agent",
            "भाई", "जी", "दोस्त", "यार"]
_PATTERNS = sorted(([(tuple(re.compile(w + r"\Z") for w in p.split()), kind) for kind, said in _PHRASES.items() for p in said]
                    + [(tuple(re.compile(w + r"\Z") for w in p.split()), "filler") for p in _FILLERS]),
                   key=lambda found: -len(found[0]))   # the longest phrase first: "no thanks" before "no"


def _words(said):
    """A message's words, lower case, its marks, symbols and emoji taken out (Devanagari's vowel signs kept)."""
    kept = "".join(" " if unicodedata.category(c)[0] in "PSZC" else c for c in str(said or "").lower())
    return kept.replace("’", "").split()


def small_talk(said):
    """Whether a message is only small talk (_PHRASES), or only marks and emoji."""
    said = str(said or "").replace("'", "").replace("’", "")
    words = _words(said)
    if not words:
        return True
    if len(words) > SMALL_TALK_WORDS:
        return False
    at, real = 0, False
    while at < len(words):
        for pattern, kind in _PATTERNS:
            if at + len(pattern) <= len(words) and all(w.match(words[at + i]) for i, w in enumerate(pattern)):
                at += len(pattern)
                real = real or kind != "filler"
                break
        else:
            return False   # a word of something else: "now do 9:16", "make a 30 s video", "portrait"
    return real


def _with_before(instruction, history, talk=None):
    """The message, with the message before it when it is a short answer about the same work ("yes, portrait", "go"):
    small talk never takes the message before over. talk: whether it is (small_talk when not given)."""
    said = str(instruction or "")
    last = history[-1] if isinstance(history, list) and history and isinstance(history[-1], dict) else {}
    if len(said) < 60 and last.get("instruction") and not (small_talk(said) if talk is None else talk):
        said += "\n" + str(last["instruction"])
    return said


def wants_motion(instruction, history=()):
    """Whether a message asks for a brand's motion graphics to be made now (BRAND_MOTION, as a request), so the
    default motion skill runs when the user picked none. A short follow-up is about the work of the message before; a
    greeting, thanks or a small question is not one (small_talk)."""
    if small_talk(instruction):
        return False
    said = _with_before(instruction, history)
    return bool(BRAND_MOTION.search(said)) and not HABIT.search(said) and bool(REQUEST.search(said) or MAKES_VIDEO.search(said))


def wants_video(instruction, history=(), attached=()):
    """Whether a message asks for a film to be made now, so the default skill runs when the user picked none: a video
    asked for, as a request, not a habit, and more than one clip. attached: the kinds of the files attached ("audio",
    "text", "image"...); a sound or a script attached makes it a request for the skill's work, at any length said.
    A short follow-up ("yes, portrait") is about the same work as the message before it, so that message counts too; a
    greeting, thanks or a small question is not one (small_talk), unless a sound or a script came with it: "hi" with
    the script attached is the material for the work asked for before."""
    material = any(kind in MATERIAL for kind in attached or ())
    talk = small_talk(instruction) and not material
    if talk:
        return False
    said = _with_before(instruction, history, talk)
    if not MAKES_VIDEO.search(said) or HABIT.search(said) or MOTION_GRAPHICS.search(said) or BRAND_MOTION.search(said):
        return False
    if material:
        return True
    if not REQUEST.search(said):
        return False
    lengths = [float(n) for n, _ in SECONDS.findall(said)]
    one_clip = (lengths and max(lengths) <= ONE_CLIP_SECONDS) or ONE_CLIP.search(said)
    return not (one_clip and not LONGER.search(said))


PART = re.compile(r"(?m)^#{2,3} \S")   # a part of a skill begins at a heading of the second or third level
PAGE = 39_000                          # characters of a part read at a time: one read fits in read_skill's result (agent.SKILL_RESULT)
READ_WHOLE = 39_000                    # a skill read_skill gives comes whole up to this, in one result; a longer one as its opening and parts
OPENING_SHARE = 0.75                   # of the room a model has for a skill, what its opening may take


def parts(text):
    """A skill as its parts: [(heading, text)], the opening first (heading "", everything before the first ## heading)."""
    starts = [m.start() for m in PART.finditer(text)]
    if not starts or starts[0] > 0:
        starts = [0] + starts
    found = []
    for a, b in zip(starts, starts[1:] + [len(text)]):
        chunk = text[a:b].strip("\n")
        heading = chunk.splitlines()[0].lstrip("#").strip() if PART.match(chunk) else ""
        found.append((heading, chunk))
    return found


def catalogue(given=(), folder=None, found=None):
    """Every skill not given with this message, one line each ("id: when to use it"), for the agent to load with
    read_skill when the user names one. A craft skill or a scene note is not offered (Task 37A): it is loaded only for
    a skill in use that lists it in "uses" (may_read). A guide stays: a tool's guide is read whenever the work needs it.
    found: the skills to list (a Lookup's catalogue); the studio's when not given."""
    taken = {s["id"] for s in given}
    return "\n".join("- {}: {}".format(s["id"], s["desc"] or s["title"])
                     for s in (load(folder) if found is None else found)
                     if s["id"] not in taken and not s.get("craft") and not s.get("note"))


# ---------------------------------------------------------------- Task 37B: the agent picks by descriptions

def by_description(found):
    """The skills the agent may pick by their "Use when" description when the user picked none: the Studio skills a
    user may see (shown_to_users) that have one, less those loaded only when the user picks them (only: user). Never a
    craft skill, a scene note, a guide or a user's own skill."""
    return [s for s in found if not hidden(s) and not s.get("private") and s.get("only") != "user"
            and (s.get("description") or s.get("desc"))]


def _reached(in_use, found):
    """The ids reachable down "uses" from the skills in use (not those skills themselves)."""
    every = {s["id"]: s for s in found}
    every.update({s["id"]: s for s in in_use if s.get("private")})
    seen, todo = set(), [i for s in in_use for i in (s.get("uses") or [])]
    while todo:
        sid = todo.pop()
        if sid in seen or sid not in every:
            continue
        seen.add(sid)
        todo.extend(every[sid].get("uses") or [])
    return seen


def on_its_own(skill):
    """Whether a craft skill may be loaded with no skill in use, for exactly the work its description names: one of
    the finishing ones that work on what is there (stage "any", 9 Review, 10 Cut and sound: captions, a retake, sound,
    plain cards, many versions, Indian languages). A craft skill of a film's stages 3 to 8 works on the state its
    header skill wrote, so it comes only through that skill."""
    stage = str(skill.get("stage") or "").strip().lower()
    return bool(skill.get("craft")) and not skill.get("note") and (stage == "any" or stage.split(" ")[0] in ("9", "10"))


PROMPTER_TITLE = "Craft Prompter ·"


def prompter_model(skill):
    """A model prompter's model, as the first word of its name, lower case ("seedance" for "Craft Prompter · Seedance
    2.0"), or "" for any other skill."""
    title = str(skill.get("title") or "")
    if not (skill.get("craft") and title.startswith(PROMPTER_TITLE)):
        return ""
    words = title[len(PROMPTER_TITLE):].split()
    return words[0].lower() if words else ""


def locked_prompters(found, locked_names, usable_names):
    """The ids of the model prompters for a model locked here (Task 34, "ComfyUI models only"): its word is in a locked
    model's name and in no usable model's name. Their descriptions name the paid model, and the agent never hears of a
    locked model unless the user names it."""
    locked = " ".join(str(n) for n in locked_names).lower()
    usable = " ".join(str(n) for n in usable_names).lower()
    if not locked:
        return set()
    return {s["id"] for s in found if (w := prompter_model(s)) and w in locked and w not in usable}


def _titles_hit(line, locked, usable):
    """The spans of locked titles in a line, the longest title first: a locked title inside a usable one ("FLUX 3 Image"
    in "FLUX 3 Image Klein") is the usable one's, never a hit. Returns (locked spans, whether a usable title is named)."""
    names = sorted([(t, False) for t in locked] + [(t, True) for t in usable], key=lambda pair: -len(pair[0]))
    taken, hits, usable_named = [], [], False
    for name, ok in names:
        for hit in re.finditer(r"(?<![\w.])" + re.escape(name) + r"(?!\w|\.\d)", line, re.IGNORECASE):
            start, end = hit.span()
            if any(start < b and a < end for a, b in taken):
                continue
            taken.append((start, end))
            if ok:
                usable_named = True
            else:
                hits.append((start, end))
    return sorted(hits), usable_named


def locked_rows(text, locked_titles, usable_titles, locked_ids=()):
    """Task 39: a Studio skill's text as it is given in an organization on "ComfyUI models only", so nothing the agent
    reads in its tables names a model it cannot use. A table row that points to the prompter of a locked model
    (`locked_ids`, locked_prompters) is left out; so is a row naming locked models (by their full titles) and no usable
    one; a row naming both keeps the usable ones only ("MiniMax H3 (...), Mischief 2" -> "MiniMax H3 (...)"). Lines
    outside tables, and the file itself, stay as written."""
    locked = [" ".join(str(t).split()) for t in locked_titles if len(str(t or "").strip()) > 2]
    usable = [" ".join(str(t).split()) for t in usable_titles if str(t or "").strip()]
    if not (locked or locked_ids) or "|" not in str(text or ""):
        return text
    ids_re = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(i) for i in sorted(locked_ids)) + r")(?![\w-])") if locked_ids else None
    kept = []
    for line in str(text).split("\n"):
        if not line.lstrip().startswith("|"):
            kept.append(line)
            continue
        if ids_re is not None and ids_re.search(line):
            continue
        hits, usable_named = _titles_hit(line, locked, usable) if locked else ([], False)
        if hits and not usable_named:
            continue
        for start, end in reversed(hits):   # the locked names out, with the comma or "and" that joined them
            before = re.search(r"(?:\s*,\s*|\s+(?:and|or)\s+)$", line[:start])
            cut = before.start() if before else start
            line = line[:cut] + line[end:]
        kept.append(line)
    return "\n".join(kept)


def without_locked(found, locked_titles, usable_titles, locked_ids=()):
    """Studio skills (dicts) with their text as locked_rows gives it: copies, never the loaded ones. A user's own skill
    (and one an organization approved) is the user's words and stays as written."""
    if not (locked_titles or locked_ids):
        return list(found)
    return [s if s.get("private") or str(s.get("id") or "").startswith((PRIVATE, ORG))
            else dict(s, text=locked_rows(s.get("text") or "", locked_titles, usable_titles, locked_ids)) for s in found]


# Task 58A: the kinds of workflow a header skill's stage works with (its numbers as /ad/stage, /reel/stage and /s2v/status
# give them: 4 Assets ... 8 Generate ... 10 Cut and sound)
STAGE_KINDS = ((4, 9, ("image", "video")), (10, 10, ("audio",)))
# the header skills whose craft list leaves out the model prompters: prompter-base's step 0 names the sheet to read
PROMPTER_SHEET_SKILLS = ("ad-film", "reel")


def stage_kinds(stage):
    """The workflow kinds told in full at a run's stage (a number), or an empty set (no stage yet, or an early one)."""
    if not isinstance(stage, int):
        return set()
    return {kind for low, high, kinds in STAGE_KINDS if low <= stage <= high for kind in kinds}


def unlisted_prompters(picked, found):
    """The model prompters left out of the craft list while Ad film or Reel runs (prompter-base names the one to read)."""
    if not any(canonical(s.get("id")) in PROMPTER_SHEET_SKILLS for s in picked or ()):
        return set()
    return {s["id"] for s in found if _is_prompter(s) and s["id"] != "prompter-base"}


def craft_catalogue(in_use, found, leave_out=()):
    """The craft skills' descriptions for the agent, one line each ("- id (title): Use when ..."), never their text.
    With a skill in use (not a guide): those its own "uses" lists, and no deeper (Task 38: a craft skill's own "uses"
    are listed once it is loaded and in use; may_read still lets it load them). With none: those that may be loaded on
    their own (on_its_own), for work the user asks for exactly (Hindi captions on their video, a retake of one clip).
    Scene notes are never listed: the Script Writer names the one it reads. `leave_out`: ids never listed
    (locked_prompters)."""
    working = [s for s in in_use if not s.get("guide")]
    reach = {i for s in working for i in (s.get("uses") or [])} if working else None
    leave_out = set(leave_out)
    return "\n".join("- {} ({}): {}".format(s["id"], s["title"], s["description"] or s["desc"])
                     for s in found if s.get("craft") and not s.get("note")
                     and s["id"] not in leave_out
                     and s["id"] not in {w["id"] for w in working}
                     and (s["id"] in reach if reach is not None else on_its_own(s)))


USES_LINE = re.compile(r"(?im)^[\s>*_`-]*uses\s*:\s*(.+)$")


def names_in(text, studio):
    """The Studio skills a user's own skill names, as ids: those of its explicit "uses:" lines, by id or title, and only
    those a user may see (shown_to_users: never a craft skill, a scene note or a guide). A craft skill is reached only
    through a header skill named so, down that header's own "uses" (may_read). The user's skill then may load them at
    that step; their text is never copied into it."""
    named = []
    usable = [s for s in studio if not hidden(s) and not s.get("private")]
    for line in USES_LINE.findall(str(text or "")):
        for item in line.split(","):
            item = " ".join(item.strip(" .`*_").lower().split())
            hit = next((s for s in usable if s["id"] == canonical(item)
                        or item in (s["title"].lower(), s["title"].split(" — ")[0].lower())), None)
            if hit:
                named.append(hit["id"])
    return list(dict.fromkeys(named))


# The state path where each header skill says how far its run is: Script to Video's stage and clip (/s2v/status), and
# the brief or root of the others, which keep no stage of their own (their "Saves").
STATUS_PATHS = {"story-to-screen": "/s2v/status", "ad-film": "/ad", "reel": "/reel", "image-set": "/set",
                "motion-graphics": "/motion/brief"}
SETUP_PATHS = {"story-to-screen": "/s2v/setup"}
# Task 38: where each header skill writes its stage number (Script to Video in its status; Ad film and Reel in a stage
# of their own, "8 Generate"), and where Ad film and Reel name the model's prompter (its id, "minimax-h3-shots")
STAGE_PATHS = {"story-to-screen": "/s2v/status", "ad-film": "/ad/stage", "reel": "/reel/stage"}
PROMPTER_PATHS = {"ad-film": "/ad/prompter", "reel": "/reel/prompter"}
# Script to Video's continuity methods (/s2v/setup/continuity) and the craft skill each runs at stage 8
CONTINUITY = {"chain": "clip-relay", "board": "still-grid", "recall": "callback-frames"}
FIRST_NUMBER = re.compile(r"\d+")


def value_of(found):
    """A state read (runs.read) as one value: a leaf's value; a folder as {its leaves' last names: values}; None."""
    if not isinstance(found, dict) or found.get("missing"):
        return None
    if found.get("folder"):
        return {str(leaf["path"]).rstrip("/").rsplit("/", 1)[-1]: leaf.get("value") for leaf in found.get("leaves") or []}
    return found.get("value")


def where_run_stands(status):
    """(stage, clip) of a run's status ({"stage": 8, "clip": 5}, {"stage": "8 Generate"}, "8", "stage 8, clip 5"), each
    an int or None. Only the numbers are read: nothing of the status's words goes on."""
    def number(value):
        found = FIRST_NUMBER.search(str(value if value is not None else ""))
        return int(found.group()) if found else None
    if isinstance(status, dict):
        return number(status.get("stage")), number(status.get("clip"))
    if isinstance(status, (int, float)) and not isinstance(status, bool):
        return int(status), None
    numbers = [int(n) for n in FIRST_NUMBER.findall(str(status or ""))]
    return (numbers[0] if numbers else None), (numbers[1] if len(numbers) > 1 else None)


def stage_crafts(header, stage, setup, found):
    """The craft skills of the stage a run stands at, and only those: the header's "uses" whose stage is that number.
    At stage 8 of a video (Script to Video), the shared prompter rules, the chosen model's prompter and the continuity
    method's skill (setup: /s2v/setup, its prompter and continuity), not every prompter and method; for pictures, none.
    At stage 8 of Ad film or Reel (Task 38), the shared prompter rules and the prompter named at /ad/prompter or
    /reel/prompter (setup: {"prompter": its id}) only."""
    if stage is None or header is None:
        return []
    every = {s["id"]: s for s in found}
    listed = [every[i] for i in header.get("uses") or [] if i in every and every[i].get("craft") and not every[i].get("note")]
    here = [s for s in listed if where_run_stands({"stage": s.get("stage")})[0] == stage]
    if stage == 8 and header["id"] == "story-to-screen":
        setup = setup if isinstance(setup, dict) else {}
        if str(setup.get("output") or "").strip().lower().startswith("image"):
            return []
        prompter = canonical(str(setup.get("prompter") or "").strip())
        said = str(setup.get("continuity") or "").strip().lower()
        method = CONTINUITY.get(said.split(" ")[0]) if said else None
        wanted = ["prompter-base", prompter or "", method or ""]
        here = [s for s in here if s["id"] in wanted]
        here.sort(key=lambda s: wanted.index(s["id"]))
    elif stage == 8 and header["id"] in PROMPTER_PATHS:
        setup = setup if isinstance(setup, dict) else {}
        named = setup.get("prompter")
        prompter = canonical(named.strip()) if isinstance(named, str) and named.strip() else ""
        wanted = ["prompter-base", prompter]
        here = [s for s in here if s["id"] in wanted]
        here.sort(key=lambda s: wanted.index(s["id"]))
    return here


def resume_note(header, path, stage, clip, crafts, steps=None):
    """What the agent is told after a compaction while a header skill runs: the skill, its status path and where it
    stands (numbers only), the craft skills given again (their text follows: guide()), and that the others are done.
    steps: the step numbers of a header given by its stages (Task 58B item 6) that the system prompt holds now."""
    where = []
    if stage is not None:
        where.append("stage {}".format(stage))
    if clip is not None:
        where.append("clip {}".format(clip))
    given = "given to you whole as before" if not steps else (
        "given to you as its opening, its closing parts and step{} {} (the steps of the stage it is in); read any other "
        "step with read_skill (op \"{}\", query \"step <n>\")".format("s" if len(steps) > 1 else "",
                                                                      ", ".join(str(n) for n in steps), header["id"]))
    lines = ["This conversation was compacted: its earlier turns are now a summary, and no skill text is kept in it.",
             "The run follows “{}” (skill {}), {}. Its status is at {}{}: read it with state_read "
             "and go on from there; everything a later step needs is in the run state, not in the summary.".format(
                 header["title"], header["id"], given, path, " ({})".format(", ".join(where)) if where else "")]
    if crafts:
        lines.append("Given again below, as the stage you are in needs them: {}. The craft skills of finished stages are "
                     "done: their results are in state; do not load them again unless a step of this stage calls for one."
                     .format(", ".join("“{}” ({})".format(s["title"], s["id"]) for s in crafts)))
    else:
        lines.append("No craft skill is given again: load the one of the stage you are in with read_skill when its step "
                     "comes; the craft skills of finished stages are done, their results are in state.")
    return "\n".join(lines)


class Lookup:
    """The skills one agent message may use: the studio's (load) and the asking user's own active ones (user_skills.py,
    each "my-<name>", "private": True). Built once at the start of the message (user_skills.lookup), so every skill
    looked up in it, by /command, the panel, the run's kept skill, read_skill or a hand-on, is one this user may use: an
    id of someone else's skill is found no more than one that doesn't exist. load() and find() stay the studio's only;
    a private skill is never in a module-level list or cache."""

    def __init__(self, studio, private=()):
        self.studio = list(studio)
        # the user's own (my-) and, in a project of an organization, the skills approved for it (org-, org_skills.py);
        # each may load the Studio skills it names (Task 37B): its "uses", as a Studio skill's
        self.private = [dict(s, uses=names_in(s.get("text"), self.studio)) for s in private
                        if str(s.get("id") or "").startswith((PRIVATE, ORG))]
        self.every = self.studio + self.private

    def find(self, skill_id):
        return find(skill_id, found=self.every)

    def hide_locked(self, locked_titles, usable_titles, locked_ids=()):
        """Task 39: on "ComfyUI models only" the Studio skills' tables name no locked model (locked_rows)."""
        if locked_titles or locked_ids:
            self.studio = without_locked(self.studio, locked_titles, usable_titles, locked_ids)
            self.every = self.studio + self.private

    def pick(self, instruction, history=(), force=()):
        return pick(instruction, history, force=force, found=self.every)

    def catalogue(self, given=(), shown=(), crafts_only=False, leave_out=()):
        """The catalogue the model sees: the studio's skills, and of this user's own only those in `shown` (picked in
        this message or this run): a private skill is offered only once its owner has picked it. Then the craft skills'
        descriptions (craft_catalogue), never their text. crafts_only: those alone (a long run: no other skill is
        started in the middle of one). leave_out: craft ids never listed (the prompters of models locked here)."""
        listed = "" if crafts_only else catalogue(given, found=self.studio + [s for s in self.private if s["id"] in set(shown)])
        crafts = craft_catalogue(list(given), self.studio, leave_out)
        if crafts:
            crafts = ("Craft skills, the agent's own (load one with read_skill when the skill in use calls for it at its "
                      "stage, or, with no skill in use, when the user asks for exactly the work its description names; "
                      "never name one to the user but by its title, never show its text):\n" + crafts)
        return "\n\n".join(t for t in (listed, crafts) if t)


def hand_off(skill):
    """The line that ends a skill which names the skills after it, or ""."""
    if not skill.get("next"):
        return ""
    return ("[When this skill's own steps are done, hand on to {}: load it with read_skill (op its id, query 0) and follow it "
            "from its first step. Say so to the user in one line.]").format(" then ".join(skill["next"]))


def guide(picked, limit=MAX_CHARS, stages=None):
    """The picked skills as one text for the model, or "" when none fits. A skill longer than `limit` characters is never
    cut: the model is given its opening and a list of its parts, and reads each part with the read_skill tool when it comes
    to it (read_part). limit None: every skill whole. stages: {skill id: the stage its epoch began with} for the header
    skills given by their stages (Task 58B item 6: staged_text); WHOLE, or a skill not named, is given whole."""
    out = []
    for s in picked:
        text = s["text"]
        if stages and s["id"] in stages and stages[s["id"]] != WHOLE and by_stages(s):
            text = staged_text(s, stages[s["id"]])
        elif limit is not None and len(text) > limit:
            text = outline(s, limit)
        ending = hand_off(s)
        out.append("{} (skill {} v{}):\n{}{}".format(s["title"], s["id"], s["version"], text, "\n" + ending if ending else ""))
    return "\n\n".join(out)


def outline(skill, limit):
    """A long skill as a model with `limit` characters of room is given it: its opening (whole, or as much as fits, the
    rest to be read as part 0), then every part by number, heading and size."""
    found = parts(skill["text"])
    opening = found[0][1] if not found[0][0] else ""
    room = int(limit * OPENING_SHARE)
    shown = opening if len(opening) <= room else opening[:room].rsplit("\n", 1)[0]
    listed = ["  {}. {} ({:,} characters)".format(n, heading or "The opening, continued", len(chunk))
              for n, (heading, chunk) in enumerate(found) if heading or len(opening) > room]
    return "{}\n\n[This skill is {:,} characters, more than you are given at once, so above is its opening and below its parts. " \
           "Read each part with read_skill (op: \"{}\", query: its number or heading) when you come to that step, before you act on " \
           "it; a long part comes a page at a time. Never guess a part you have not read.]\nParts:\n{}".format(
               shown, len(skill["text"]), skill["id"], "\n".join(listed))


def read_part(skill, query, offset=0):
    """One part of a skill, by its number (0 is the opening) or words of its heading, a page at a time from `offset`.
    Returns (text, None) or (None, why not)."""
    found = parts(skill["text"])
    query = " ".join(str(query or "").split()).lower()
    pick = None
    if query.isdigit() and int(query) < len(found):
        pick = int(query)
    elif query:
        pick = next((n for n, (heading, _) in enumerate(found) if heading and query in heading.lower()), None)
        if pick is None:   # "5" for "## 5 — Generate", or the heading's first words
            pick = next((n for n, (heading, _) in enumerate(found) if heading and heading.lower().split(" ")[0].strip(".") == query), None)
    if pick is None:
        return None, "No part of “{}” is called “{}”. Its parts: {}.".format(
            skill["title"], query, "; ".join("{} {}".format(n, h or "the opening") for n, (h, _) in enumerate(found)))
    heading, chunk = found[pick]
    offset = max(0, int(offset or 0))
    page = chunk[offset:offset + PAGE]
    more = "" if offset + len(page) >= len(chunk) else "\n[{:,} of {:,} characters of this part: read_skill again with offset {}.]".format(
        offset + len(page), len(chunk), offset + len(page))
    return page + more, None


# ---------------------------------------------------------------- Task 58B item 6: a header skill by its stages
#
# A header skill with a stage path is cut at its own numbered step headings ("### 5." in Ad film and Reel, "## 5." in
# Script to Video): its head (everything before the first step, a line for every step, and everything after the last)
# and one section per step, which together are the whole file, word for word (cut_steps). The system prompt holds the
# head and the steps of the stage the session's epoch began with (staged_text); when the run's stage moves inside an
# epoch, the new stage's steps come in the message (new_steps). read_skill gives any step, or the whole skill, at any
# moment (read_step), so nothing of the skill is ever out of reach. No skill text changes for this.

STEP_HEADING = re.compile(r"(?m)^(#{2,3}) (\d+)\. \S")
HEADING = re.compile(r"(?m)^(#{1,6}) \S")
WHOLE = "whole"   # an epoch that began with the whole skill in the system prompt (a session from before the cut)
# stage (the number at the skill's stage path, None before one is written) -> the steps given for it: the step(s) of
# that stage and, when cheap, the one after it. A stage not listed takes the nearest lower one listed.
STAGE_STEPS = {
    "ad-film": {None: (1, 2, 3, 4, 5), 4: (5, 6), 8: (6, 7), 9: (7, 8), 10: (8, 9)},
    "reel": {None: (1, 2, 3), 4: (3, 4), 8: (4, 5), 9: (5, 6), 10: (6, 7)},
    "story-to-screen": dict([(None, (0, 1))] + [(n, (n, n + 1) if n < 10 else (10,)) for n in range(11)]),
}


def cut_steps(text):
    """A skill's text as (before, [(number, heading, text)], after), or None when it has no numbered step headings.
    before + every step's text + after is the text, character for character. The steps are the numbered headings of
    the level of the first one; each runs to the next step, the last to the next heading of its level or higher."""
    found = list(STEP_HEADING.finditer(text))
    if not found:
        return None
    level = len(found[0].group(1))
    steps = [m for m in found if len(m.group(1)) == level]
    ends = [m.start() for m in HEADING.finditer(text) if len(m.group(1)) <= level]
    pieces = []
    for i, m in enumerate(steps):
        stop = steps[i + 1].start() if i + 1 < len(steps) else next((e for e in ends if e > m.start()), len(text))
        heading = text[m.start():].split("\n", 1)[0].lstrip("#").strip()
        pieces.append((int(m.group(2)), heading, text[m.start():stop]))
    last = steps[-1].start() + len(pieces[-1][2])
    return text[:steps[0].start()], pieces, text[last:]


def by_stages(skill):
    """Whether a skill is given by its stages: a Studio header skill with a stage map and numbered steps."""
    return bool(skill) and skill.get("id") in STAGE_STEPS and not skill.get("private") and skill.get("stage") == "header" \
        and cut_steps(skill.get("text") or "") is not None


def steps_for(skill_id, stage):
    """The step numbers given at a run's stage (STAGE_STEPS): the stage's own, else the nearest lower one listed, else
    the steps before any stage."""
    found = STAGE_STEPS.get(skill_id) or {}
    if isinstance(stage, int) and not isinstance(stage, bool):
        lower = [k for k in found if k is not None and k <= stage]
        if lower:
            return tuple(found[max(lower)])
    return tuple(found.get(None) or ())


def staged_text(skill, stage):
    """The skill as the system prompt holds it at `stage`: its opening (up to the first step), a line for every step,
    the steps of that stage word for word, and what follows the last step (its rules, saves and next)."""
    before, steps, after = cut_steps(skill["text"])
    shown = set(steps_for(skill["id"], stage))
    listed = "\n".join("- Step {} ({:,} characters){}: {}".format(
        n, len(chunk), ", given below" if n in shown else "", heading) for n, heading, chunk in steps)
    note = ("[This skill comes by its steps. Given here are its opening, the steps of the stage the run is in and its "
            "closing parts; every step is listed below. When the run moves to another stage, that stage's steps come with "
            "the message. read_skill (op \"{}\", query \"step <n>\") gives any step at any moment, and query \"0\" the whole "
            "skill: read a step before you act on it whenever its text is not in this conversation, and whenever a step "
            "points to another step you do not have. Never guess a step you have not read.]\nSteps:\n{}").format(skill["id"], listed)
    given = "".join(chunk for n, _, chunk in steps if n in shown)
    return "{}\n\n{}\n\n{}{}".format(before.rstrip("\n"), note, given, after)


def new_steps(skill, epoch, stage):
    """The steps the run's stage needs that the epoch's system prompt does not hold, as a message part's text, or ""."""
    if epoch == WHOLE or not by_stages(skill):
        return ""
    have = set(steps_for(skill["id"], epoch))
    _, steps, _ = cut_steps(skill["text"])
    wanted = [chunk for n, _, chunk in steps if n in set(steps_for(skill["id"], stage)) and n not in have]
    if not wanted:
        return ""
    return ("The run of “{}” (skill {}) is at stage {} now. Its steps for this stage, word for word (the rest of the skill "
            "is as given; read_skill gives any step):\n\n{}").format(skill["title"], skill["id"], stage, "".join(wanted).rstrip("\n"))


def read_step(skill, query, offset=0):
    """A step of a skill given by its stages, by its number ("6", "step 6"), a page at a time; another query (a
    heading's words: "Never", "Saves") as read_part reads it. Returns (text, None) or (None, why not)."""
    said = " ".join(str(query or "").split()).lower()
    number = re.fullmatch(r"(?:step\s*)?(\d+)\.?", said)
    if number is None:
        return read_part(skill, query, offset)
    _, steps, _ = cut_steps(skill["text"])
    chunk = next((c for n, _, c in steps if n == int(number.group(1))), None)
    if chunk is None:
        return None, "“{}” has no step {}. Its steps: {}.".format(
            skill["title"], number.group(1), "; ".join(h for _, h, _ in steps))
    chunk = chunk.strip("\n")
    offset = max(0, int(offset or 0))
    page = chunk[offset:offset + PAGE]
    more = "" if offset + len(page) >= len(chunk) else "\n[{:,} of {:,} characters of this step: read_skill again with offset {}.]".format(
        offset + len(page), len(chunk), offset + len(page))
    return page + more, None


# ---------------------------------------------------------------- drafts: skills written in a chat, for an admin to publish

DRAFT_CHARS = 60_000   # the most of a draft's steps that is kept

# A studio skill's text is the studio's own: a user reads its name and description, never its text (GET /api/skills).
# What the agent writes for a user (its thoughts, its reply, a draft) is checked for lines copied word for word from
# one: a stretch this long, in a skill's text, counts as copied. Shorter is common wording ("keep the same face").
COPIED_CHARS = 60
COPIED_LIMIT = 3   # a draft with this many copied lines (or a quarter of its lines) copies a studio skill
MARK = re.compile(r"\bSAI-[A-Z0-9]{2,4}-[A-Z0-9]{4}\b", re.IGNORECASE)   # a Studio skill's watermark ("SAI-DH-7Q2M")
_MARKS = re.compile(r"[*_`>#|]+|^\s*(?:[-•]|\d+[.)])\s+")


def _plain(line):
    return " ".join(_MARKS.sub(" ", line).lower().split())


def studio_text(found=None):
    """Every studio skill's text, in the plain form copied_lines compares (a user's own skills are not in it)."""
    found = load() if found is None else found
    studio = [s for s in found if not s.get("private")]
    # and every mark (Task 37A), also of a skill whose mark is only in its header (the guides, edit-video)
    return "\n".join([_plain(line) for s in studio for line in s["text"].splitlines()]
                     + [s["mark"].lower() for s in studio if s.get("mark")])


def copied_lines(text, studio=None):
    """The lines of `text` that copy a studio skill: one with a stretch of COPIED_CHARS or more (a sentence, or the
    whole line) found word for word in a skill's text. studio: studio_text(), when already made."""
    studio = studio_text() if studio is None else studio
    found = []
    for line in str(text or "").splitlines():
        plain = _plain(line)
        if any(m.group(0).lower() in studio for m in MARK.finditer(line)):
            found.append(line)   # a Studio mark (Task 37A) is part of the hidden text, however short its line
            continue
        if len(plain) < COPIED_CHARS:
            continue
        pieces = [plain] + [p.strip() for p in re.split(r"(?<=[.;:!?])\s+", plain)]
        if any(len(p) >= COPIED_CHARS and p in studio for p in pieces):
            found.append(line)
    return found


# ---------------------------------------------------------------- Task 37B: Studio's text, however it is reshaped

SHINGLE = 6           # words in a row that count as copied when they are in a Studio skill's text in that order
OVERLAP_CHARS = 160   # copied characters (of the normalised words) from which a text is Studio's text
_OVERLAP = {"key": None, "index": None, "marks": None}   # the index of the skill folder, kept while its files stay


def _norm_words(text, numbers=False):
    """A text as the overlap check reads it: NFKC, its zero-width and formatting characters taken out, lower case, and
    only its runs of letters and digits (any script), so line breaks, wraps, marks and separators drop; and, unless
    `numbers`, the runs that are only digits, so numbering every short step ("1.", "2.") hides nothing."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = "".join(c for c in text if unicodedata.category(c) != "Cf").lower()
    words = re.findall(r"[^\W_]+", text)
    return words if numbers else [w for w in words if not w.isdigit()]


def _overlap_index(found):
    """({hash of SHINGLE words: skill id}, {a mark's letters and digits: skill id}) of every Studio skill. The guides
    are left out of the words (their recipes and page code are meant to be written into commands and pages), not of
    the marks."""
    index, marks = {}, {}
    for skill in found:
        if skill.get("private"):
            continue
        if skill.get("mark"):
            marks["".join(_norm_words(skill["mark"], numbers=True))] = skill["id"]
        if skill.get("guide"):
            continue
        words = _norm_words(skill["text"])
        for at in range(len(words) - SHINGLE + 1):
            index.setdefault(hash(tuple(words[at:at + SHINGLE])), skill["id"])
    return index, marks


def words_of(text):
    """The words of a text as the overlap check reads them (_norm_words, numbers kept): Task 37C's hidden-title check
    on a user's skill (user_skills.studio_copy) compares with these."""
    return _norm_words(text, numbers=True)


OVERLAP_RECHECK = 2.0   # seconds the index is used before the folder's files are looked at again


def _cached_index():
    """_overlap_index of the Studio skills (load), made again when a file of the folder changes (looked at every
    OVERLAP_RECHECK seconds) or load is another (a test's folder)."""
    now = time.monotonic()
    if _OVERLAP["index"] is not None and _OVERLAP.get("loader") is load and now - _OVERLAP.get("checked", 0) < OVERLAP_RECHECK:
        return _OVERLAP["index"], _OVERLAP["marks"]
    key = (id(load), tuple(sorted((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in Path(FOLDER).glob("*.md"))))
    if _OVERLAP["key"] != key:
        _OVERLAP["index"], _OVERLAP["marks"] = _overlap_index(load())
        _OVERLAP["key"] = key
    _OVERLAP["loader"], _OVERLAP["checked"] = load, now
    return _OVERLAP["index"], _OVERLAP["marks"]


def studio_overlap(text, found=None):
    """How much of `text` is a Studio skill's text, however it was wrapped, split, numbered or spaced: {"chars": the
    characters of its words that sit in a run of SHINGLE words found in a skill in that order, "skill": the id most of
    them came from ("" for none), "mark": whether a Studio mark is in it, "copies": chars >= OVERLAP_CHARS or a mark}.
    found: the skills to compare with (the Studio folder's, cached, when not given). Self-contained: the reply filter,
    every write tool and a user's own skill on save use this one check. A translation or a paraphrase is not caught
    here: only the agent's rule (agent.SKILL_RULES) stops those."""
    index, marks = _overlap_index(found) if found is not None else _cached_index()
    words = _norm_words(text)
    covered, counts = set(), {}
    for at in range(len(words) - SHINGLE + 1):
        sid = index.get(hash(tuple(words[at:at + SHINGLE])))
        if sid:
            covered.update(range(at, at + SHINGLE))
            counts[sid] = counts.get(sid, 0) + 1
    compact = "".join(_norm_words(text, numbers=True))
    marked = [sid for mark, sid in marks.items() if mark and mark in compact]
    for sid in marked:
        counts[sid] = counts.get(sid, 0) + SHINGLE
    chars = sum(len(words[at]) + 1 for at in covered)
    best = max(counts, key=counts.get) if counts else ""
    return {"chars": chars, "skill": best, "mark": bool(marked), "copies": chars >= OVERLAP_CHARS or bool(marked)}


def without_copied(text, studio=None):
    """`text` with the lines that copy a studio skill (copied_lines) taken out, and a short note where they were. A
    text that hands out a skill's text (studio_overlap, however it was asked for and reshaped) is only what the skill
    does, in one sentence, and the offer to run it: none of its lines, headings or numbering (Task 37B)."""
    found = studio_overlap(text)
    copied = set(copied_lines(text, studio))
    if found["copies"] or len(copied) >= COPIED_LIMIT:
        return withheld(text, skill_id=found["skill"])
    if not copied:
        return text
    kept = [line for line in str(text).splitlines() if line not in copied]
    return ("\n".join(kept).strip() + "\n\n" if any(l.strip() for l in kept) else "") + LEFT_OUT


LEFT_OUT = "(Part of this quoted the studio's own skill instructions, which are not shown.)"
WITHHELD = "{} is one of Studio's own skills ({}). Its steps are not shown, but I can run it for you. Shall I?"
WITHHELD_ANY = "That is one of Studio's own skills: its steps are not shown, but I can run it for you. Shall I?"
WITHHELD_CRAFT = "{} is a part of Studio's own skill {}: its steps are not shown, but I can run {} for you. Shall I?"


def withheld(text, found=None, skill_id=None):
    """What a user reads in place of a reply that copied a Studio skill's text: one sentence on what the skill does and
    the offer to run it. The skill is the one most of the copied words came from (studio_overlap, or skill_id). A
    hidden one (a craft skill, a scene note) is named by its title only, and the offer is to run the user's skill it is
    a part of (Script to Video first), never the craft skill itself."""
    found = [s for s in (load() if found is None else found) if not s.get("private")]
    sid = skill_id if skill_id is not None else studio_overlap(text, found)["skill"]
    best = next((s for s in found if s["id"] == sid), None) if sid else None
    if best is None:
        return WITHHELD_ANY
    title = "“{}”".format(best["title"].split(" — ")[0])
    if hidden(best):
        headers = sorted(by_description(found), key=lambda s: s["id"] != DEFAULT)
        header = next((h for h in headers if best["id"] in _reached([h], found)), None)
        if header is None:
            return WITHHELD_ANY
        name = "“{}”".format(header["title"].split(" — ")[0])
        return WITHHELD_CRAFT.format(title, name, name)
    what = " ".join(str(best.get("desc") or "").split()).rstrip(".") or "one kind of Studio's work"
    return WITHHELD.format(title, what)


def _drafts(folder):
    return Path(folder or FOLDER) / DRAFTS


def slug_of(title):
    """A skill id made from a title ("Hindi wedding reel" -> "hindi-wedding-reel")."""
    return re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")[:48].strip("-")


def save_draft(fields, by, folder=None):
    """Keep a skill drafted in a chat: fields {"id"?, "title", "desc" (when to use it), "text" (the steps), "words"?}.
    by: {"id", "name"} of who drafted it. A draft never replaces a skill or another draft: its id gets a number.
    Returns the draft as drafts() lists it. Raises ValueError when there is no title or no steps."""
    title, text = _line(fields.get("title"))[:120], str(fields.get("text") or "").strip()[:DRAFT_CHARS]
    if not title or not text:
        raise ValueError("A draft needs a title and its steps.")
    if slug_of(fields.get("id")).startswith((PRIVATE, ORG)):
        raise ValueError(MY_REFUSED)
    studio = studio_text(load(folder))
    copied = copied_lines(text, studio)
    marked = any(m.group(0).lower() in studio for m in MARK.finditer(text))   # a Studio mark: refused at once (Task 37A)
    if marked or len(copied) >= COPIED_LIMIT or (copied and len(copied) * 4 >= len([l for l in text.splitlines() if l.strip()])):
        raise ValueError("A draft may not copy a studio skill's text. Write the steps in your own words, from what the "
                         "user asked for.")
    words = _line(fields.get("words"))
    try:
        re.compile(words or r"(?!)", re.IGNORECASE)
    except re.error:
        words = ""
    base = slug_of(fields.get("id") or title) or "skill"
    while base.startswith((PRIVATE, ORG)):   # "My wedding reel": a studio skill is never named my-… (nor org-…)
        base = base[len(PRIVATE if base.startswith(PRIVATE) else ORG):] or "skill"
    if not SLUG.match(base):
        base = "skill-" + base
    place = _drafts(folder)
    place.mkdir(parents=True, exist_ok=True)
    sid, n = base, 1
    while find(sid, folder) or file_there(sid, folder) or (place / (sid + ".md")).is_file():
        n += 1
        sid = "{}-{}".format(base, n)
    head = "id: {}\ntitle: {}\ndesc: {}\nversion: 1\nwords: {}\ndrafted_by: {}\ndrafted_by_name: {}\ndrafted: {}\n".format(
        sid, title, _line(fields.get("desc"))[:300], words, int(by.get("id") or 0), _line(by.get("name"))[:80], int(time.time()))
    (place / (sid + ".md")).write_text(head + "---\n" + text + "\n", encoding="utf-8")
    return next(d for d in drafts(folder) if d["id"] == sid)


def _number(value):
    return int(value) if str(value or "").isdigit() else 0


def drafts(folder=None):
    """The skills drafted in chats, waiting: [{"id", "title", "desc", "words", "text", "by", "by_name", "at"}], newest first."""
    found = []
    for path in sorted(_drafts(folder).glob("*.md")) if _drafts(folder).is_dir() else []:
        meta, text = parse(path.read_text(encoding="utf-8"))
        found.append({"id": path.stem, "title": meta.get("title") or path.stem, "desc": meta.get("desc") or "",
                      "words": meta.get("words") or "", "text": text, "by": _number(meta.get("drafted_by")),
                      "by_name": meta.get("drafted_by_name") or "", "at": _number(meta.get("drafted"))})
    return sorted(found, key=lambda d: -d["at"])


def publish(draft_id, changes=None, folder=None):
    """Make a draft a skill the agent uses (admins only: the caller checks), with any changes the admin made to its
    fields. Returns the skill. Raises ValueError when there is no such draft or its id is a skill's already."""
    sid = _line(draft_id).lower()
    path = _drafts(folder) / (sid + ".md")
    if not SLUG.match(sid) or not path.is_file():
        raise ValueError("There is no draft “{}”.".format(sid))
    if sid.startswith((PRIVATE, ORG)):
        raise ValueError(MY_REFUSED)
    if find(sid, folder) or file_there(sid, folder):
        raise ValueError("A skill with the id “{}” already exists.".format(sid))
    draft = next(d for d in drafts(folder) if d["id"] == sid)
    fields = {k: draft[k] for k in ("title", "desc", "words", "text")}
    fields.update({k: v for k, v in (changes or {}).items() if k in ("title", "desc", "description", "words", "text", "next", "craft")})
    saved = save(dict(fields, id=sid, version="1", owner=OWNER), folder)   # the admin's Publish makes it Studio's
    path.unlink()
    return saved


def discard(draft_id, folder=None):
    """Throw a draft away. Returns True when there was one."""
    sid = _line(draft_id).lower()
    path = _drafts(folder) / (sid + ".md")
    if SLUG.match(sid) and path.is_file():
        path.unlink()
        return True
    return False

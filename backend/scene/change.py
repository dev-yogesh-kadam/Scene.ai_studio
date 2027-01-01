"""Task 52A: change one thing on a finished shot ("keep her face, change the jacket to red").

The agent's tool change_shot (tool) reads the shot and tells the agent which of five ways can make the change, smallest
first, each priced where it can be:

1. an edit, nothing generated (speed, cut, order, words on screen, a graphic's colour, music and voice level);
2. new sound only (another voice or music, the same timing);
3. a new still, then the clip from it (clothes, background, light, a product) -- for a picture: the picture edited;
4. the clip edited by words, when a video editor is usable here and the clip is within its length;
5. made again with the parts to keep, when nothing smaller works (another motion).

pick() is the rule; between 3 and 4 the cheaper one, unless the movement must stay (4 keeps it, 3 may not). What the
agent then plans is an ordinary plan: nothing is made before Approve. The agent marks the step that makes the new take
("change_of" in it); finish() gives that step the change ("change_of", the take it changes; "check", what must stay,
which its review reads; the old take first among the references it is compared with) and the card three short lines
(Stays, Changes, How) and the later shots that start from this one. The take's number is given when it is queued,
under a lock (jobs._number_take: a take of the old one's shot, stacked with it on the canvas; at most 9). The old take is never touched, and a cut that uses it is not changed.

A paid editor is offered only where the organization may use it: an organization on ComfyUI models only is offered no
video editor at all (api.studio.org_models), and the plan step refuses a locked model in any case.
"""

import json

from fastapi import HTTPException

from . import memory, sharing
from . import units as credit_units
from .db import as_everyone, offload

WAYS = {1: "an edit, nothing generated", 2: "new sound only", 3: "a new still, then the clip",
        4: "the clip edited by words", 5: "made again, keeping what stays"}
PICTURE_EDIT = "the picture edited by words"   # way 3 for a picture: there is no clip to make from it
MAY_DIFFER = {3: "The movement may differ a little.", 5: "What is not named to stay may differ."}
EDIT_ONLY = ("timing", "order", "words", "graphic", "level")
SOUND = ("voice", "music")
TOUCHES = EDIT_ONLY + SOUND + ("look", "motion")
EDITOR_LONGEST = 30       # seconds of source a video editor takes when its model says nothing (openrouter.LONGEST_SOURCE)
LATER_MOST = 12           # later shots named on the card, at most


def pick(touches, kind, picture_editor=False, video_editor=None, seconds=0, prices=None, keep_motion=False, sound=()):
    """(way, why) for a change of this kind to a result of this kind ("image" or "video"). picture_editor: a picture
    model here edits by words; video_editor: {"longest": seconds} of a usable clip editor, or None; prices: {3: units,
    4: units} where known; sound: the kinds of sound a model here makes ("voice", "music"). why says why a way was
    passed over, or "" when the first way that fits was taken."""
    prices = prices or {}
    if touches in EDIT_ONLY:
        return 1, ""
    if touches in SOUND:
        if touches in sound:
            return 2, ""
        return 5, "no {} model can be used here, so the shot is made again with the new {}".format(touches, touches)
    if touches == "look":
        if kind != "video":
            return (3, "") if picture_editor else (5, "no picture model here edits by words")
        can3 = bool(picture_editor)
        can4 = bool(video_editor) and 0 < (seconds or 0) <= (video_editor or {}).get("longest", EDITOR_LONGEST)
        if can3 and can4:
            p3, p4 = prices.get(3), prices.get(4)
            if keep_motion:
                return 4, "the movement must stay, and a new still may change it"
            if p3 is not None and p4 is not None and p4 < p3:
                return 4, "cheaper than a new still and clip ({} against {})".format(_cr(p4), _cr(p3))
            if p3 is not None and p4 is not None:
                return 3, "cheaper than editing the clip by words ({} against {})".format(_cr(p3), _cr(p4))
            return 3, ""
        if can4:
            return 4, "no picture model here edits by words"
        if can3:
            return 3, ("the clip is longer than the video editor takes" if video_editor
                       else "no video editor can be used here")
        return 5, "no picture model here edits by words, and no video editor can be used here"
    return 5, ""


def _cr(units):
    return credit_units.credits_text(units)


def _settings(row):
    try:
        found = row.get("settings") or "{}"
        found = json.loads(found) if isinstance(found, str) else found
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _context(row):
    try:
        found = row.get("context") or "{}"
        found = json.loads(found) if isinstance(found, str) else found
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def shot_of(row):
    """The agent's shot id of a result, or one made from its item id for a result made without one."""
    shot = memory.clean_shot(_settings(row).get("shot"))
    return shot["id"] if shot else "c{}".format(row["id"])


def later(db, user_id, project, item_id):
    """The shots of this module that start from this one (their "continues", or a clip's "parent" when it is not a take
    of the same shot), as [{"id", "name"}], those this person may open, oldest first."""
    with as_everyone():
        rows = db.all("SELECT id, name, settings FROM generations WHERE project_id = ? AND id > ? AND "
                      "(settings->>'continues' = ? OR settings->>'parent' = ?) ORDER BY id",
                      (project, item_id, str(item_id), str(item_id)))
    found = []
    for row in rows:
        settings = _settings(row)
        if settings.get("change_of") == item_id:
            continue   # another take of this shot, not a later shot
        if sharing.module_item(db, user_id, row["id"], module=project, need="viewer") is None:
            continue
        found.append({"id": row["id"], "name": row["name"]})
    return found[:LATER_MOST]


async def _usable(state, user, project):
    """The workflows this person may use in this project's organization: [listing entries]."""
    from . import model_rules
    from .api.studio import org_models
    every = await state.catalog.listing()
    on = await offload(state.credits.enabled_of, [w["id"] for w in every], user)
    org = await offload(model_rules.org_of_project, state.db, project) if project else None
    kept = set((await offload(org_models, state, org, list(on)))[0])
    return [w for w in every if w["id"] in kept and not w.get("error")]


def _picture_slots(schema):
    """The slots a picture to edit can go in: pictures, not a first frame, nor only a style to take the look of
    (Krea 2 Turbo's "REFERENCE 1 (style)" makes a new picture in that look; it does not edit it)."""
    special = set((schema.get("slots") or {}).values())
    return [r["id"] for r in schema["refs"] if r["kind"] == "image" and r["id"] not in special
            and "style" not in str(r.get("label") or "").lower()]


async def _quote(state, user, wf, schema, prompt, seconds=None, history=None):
    """The credits of one job of this workflow with this prompt (and a source this long), or None. A paid picture
    model is not priced here: it charges for each picture given, and the picture to edit is not given yet."""
    from .api.studio import price
    if (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("picture"):
        return None
    from .comfy import workflows
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    if "prompt" not in roles:
        return None
    settings = {"workflow": schema["id"], "values": {roles["prompt"]["id"]: prompt or "a change"}}
    if seconds:
        settings["source_seconds"] = seconds
    try:
        workflows.pin_options(schema, settings, fresh=True)
        return (await price(state, wf, settings, user["id"], history))["credits"]
    except (workflows.WorkflowError, HTTPException, ValueError, KeyError, TypeError):
        return None


async def editors(state, user, project, seconds):
    """What can edit here: {"picture": [{"id", "title", "credits"}], "video": [{"id", "title", "credits", "longest"}],
    "sound": {"voice": title, "music": title}}, cheapest first. Only models this person may use in this organization."""
    from .api.studio import _history
    from .comfy import workflows
    found = {"picture": [], "video": [], "sound": {}}
    history = await offload(_history, state)   # read once for every price below
    for listed in await _usable(state, user, project):
        kind = listed["id"].split("/", 1)[0]
        try:
            wf = await state.catalog.load(listed["id"])
            schema = workflows.describe(wf)
        except (workflows.WorkflowError, HTTPException):
            continue
        capability = str(schema.get("capability") or (wf.get("profile") or {}).get("capability") or "")
        if kind == "image" and _picture_slots(schema):
            found["picture"].append({"id": schema["id"], "title": schema["title"],
                                     "credits": await _quote(state, user, wf, schema, "the same picture with one change",
                                                             history=history)})
        elif kind == "video" and capability == "video_to_video":
            limits = ((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}
            longest = limits.get("max_source_seconds") or ((wf.get("profile") or {}).get("limits") or {}).get("max_source_seconds")
            found["video"].append({"id": schema["id"], "title": schema["title"], "longest": longest or EDITOR_LONGEST,
                                   "credits": await _quote(state, user, wf, schema, "one change", seconds, history)})
        elif kind == "audio" and capability in ("music", "tts", "voiceover", "speech", "text_to_speech"):
            found["sound"].setdefault("music" if capability == "music" else "voice", schema["title"])
    for key in ("picture", "video"):
        found[key].sort(key=lambda e: (e["credits"] is None, e["credits"] or 0))
    return found


def facts_of(row):
    """What a change keeps from a result: its model, length, shape, references, the shot it continues, its prompt."""
    settings, context = _settings(row), _context(row)
    refs = [r for r in settings.get("review_refs") or [] if isinstance(r, dict)]
    return {"workflow": row["workflow"], "kind": row["kind"], "name": row["name"],
            "seconds": context.get("duration") if isinstance(context.get("duration"), (int, float)) else None,
            "shape": [context["width"], context["height"]] if context.get("width") and context.get("height") else None,
            "refs": refs, "continues": settings.get("continues") if isinstance(settings.get("continues"), int) else None,
            "prompt": str(settings.get("prompt") or ""), "shot": shot_of(row)}


def _how_to(way, row, facts, chosen):
    """How to plan the way chosen, in one or two lines for the agent."""
    item = row["id"]
    keep = "same model ({}), shape, length{} and references{}".format(
        facts["workflow"], " ({:g} s)".format(facts["seconds"]) if facts["seconds"] else "",
        " ({})".format(", ".join("asset {}".format(r["asset"]) if r.get("asset") else "item {}".format(r.get("id"))
                                 for r in facts["refs"][:6])) if facts["refs"] else "")
    if way == 1:
        return ("Make it with the film ops (speed, trim, retime, level, grade) or your own ffmpeg on item {}, or a trim, "
                "split or join step: nothing is generated.".format(item))
    if way == 2:
        return ("Plan the new sound and a \"sound\" step that puts it on item {}, with the same timing: the picture "
                "stays.".format(item))
    if way == 3 and row["kind"] != "video":
        return ("One generate step on {} with item {} as its reference picture; the prompt says the picture stays as it "
                "is except the change.".format(chosen or "a picture model that edits", item))
    if way == 3:
        return ("First take its first frame: film op keyframes on item {} at 0 s (free). Then two steps: 1) generate on {} "
                "with that frame as its reference picture and a prompt that keeps the frame as it is except the change; "
                "2) generate on its {} starting on step 1 (\"after\": 1), its prompt with the change."
                .format(item, chosen or "a picture model that edits", keep))
    if way == 4:
        return ("One generate step on {} with item {} in its reference video slot; the prompt names the change and what "
                "stays.".format(chosen or "the video editor", item))
    return ("One generate step on its {}; its prompter writes the parts to keep into the prompt plainly, with the "
            "change.".format(keep))


async def tool(state, user, project, call, changing, retake_credits):
    """The change_shot tool: the ways that can make the change asked, smallest first, priced. Kept in `changing` (the
    turn's) for finish(). retake_credits(row): the credits of making it again (way 5), or None."""
    item = call.get("item")
    row = await offload(sharing.module_item, state.db, user["id"], item, ("image", "video"), project or 0) \
        if isinstance(item, int) and not isinstance(item, bool) else None
    if row is None:
        return "Item {} is not a picture or clip of this module you may change.".format(item)
    touches = str(call.get("touches") or "").strip().lower()
    if touches not in TOUCHES:
        touches = "look"
    facts = facts_of(row)
    found = await editors(state, user, project, facts["seconds"])
    picture = found["picture"][0] if found["picture"] else None
    usable = [e for e in found["video"] if 0 < (facts["seconds"] or 0) <= e["longest"]]
    video = usable[0] if usable else (found["video"][0] if found["video"] else None)
    again = await retake_credits(row)
    prices = {}
    if picture and picture["credits"] is not None:
        prices[3] = picture["credits"] + (again or 0) if row["kind"] == "video" else picture["credits"]
    if video and video["credits"] is not None:
        prices[4] = video["credits"]
    if again is not None:
        prices[5] = again
    way, why = pick(touches, row["kind"], bool(picture), video, facts["seconds"], prices,
                    call.get("keep_motion") is True, tuple(found["sound"]))
    stays = [" ".join(str(s).split())[:40] for s in call.get("stays") or [] if str(s).strip()][:6] \
        if isinstance(call.get("stays"), list) else []
    changes = " ".join(str(call.get("changes") or "").split())[:160]
    later_shots = await offload(later, state.db, user["id"], project, row["id"])
    changing[row["id"]] = {"item": row["id"], "kind": row["kind"], "name": row["name"], "way": way, "stays": stays,
                           "changes": changes, "prices": prices, "later": later_shots, "continues": facts["continues"]}
    chosen = picture["id"] if way == 3 and picture else video["id"] if way == 4 and video else None
    lines = ["Change of item {} (\"{}\", a {}{}{}).".format(
        row["id"], row["name"], "clip" if row["kind"] == "video" else "picture",
        ", {:g} s".format(facts["seconds"]) if facts["seconds"] else "", ", on " + row["workflow"])]
    lines.append("Use way {}: {}{}.".format(way, PICTURE_EDIT if way == 3 and row["kind"] != "video" else WAYS[way],
                                             " (" + why + ")" if why else ""))
    lines.append(_how_to(way, row, facts, chosen))
    each = []
    for n in (3, 4, 5):
        if n in prices:
            each.append("way {} about {}".format(n, _cr(prices[n])))
    if each:
        lines.append("Prices: " + "; ".join(each) + ".")
    if not found["video"]:
        lines.append("No video editor can be used here: never offer one.")
    if again is None and way in (3, 5) and row["kind"] == "video":
        lines.append("Its model cannot make it again here now: use a video model offered here, and say so.")
    if MAY_DIFFER.get(way):
        lines.append("Say on the card: " + MAY_DIFFER[way])
    if later_shots:
        lines.append("These later shots start from this one and may no longer match: {}. Say so; make them again only "
                     "if the user picks them.".format(", ".join("item {} ({})".format(s["id"], s["name"]) for s in later_shots)))
    lines.append("Put \"change_of\": {} on the step that makes the new take (for way 1, in the film or ffmpeg settings): "
                 "it becomes a take of the same shot and the old one stays. A step without it is not part of the "
                 "change.".format(row["id"]))
    return "\n".join(lines)


def _way_of(step, steps, kind, capability):
    """The way the marked step makes a change: 2 to 5 (a way-1 edit is no plan step)."""
    if step["kind"] == "audio":
        return 2
    if kind == "video" and capability(step) == "video_to_video":
        return 4
    before = (step.get("after") or {}).get("step")
    if kind == "video" and isinstance(before, int) and before < len(steps) and steps[before]["kind"] == "image":
        return 3
    if kind != "video" and step["kind"] == "image":
        return 3
    return 5


def card_time(steps):
    times = list(dict.fromkeys(s.get("time") for s in steps if s.get("time")))
    return " + ".join(times[:3])


async def finish(state, user, project, changing, steps):
    """The plan's change cards: for each shot change_shot looked at, the step the agent marked ("change_of" in its
    proposal) carries the change (change_of, its check, the old take first among its references, the shot before);
    its take number is given when it is queued (jobs._number_take). [] when no step is marked. Nothing is queued."""
    from .comfy import workflows
    capabilities = {}

    def capability(step):
        return capabilities.get((step.get("settings") or {}).get("workflow"), "")

    for step in steps:
        wid = (step.get("settings") or {}).get("workflow")
        if wid and wid not in capabilities:
            try:
                capabilities[wid] = str(workflows.describe(await state.catalog.load(wid)).get("capability") or "")
            except (workflows.WorkflowError, HTTPException):
                capabilities[wid] = ""
    cards = []
    for item, asked in list(changing.items()):
        marked = [n for n, s in enumerate(steps) if s.get("settings") and (s.get("proposal") or {}).get("change_of") == item]
        if not marked:
            continue
        row = await offload(sharing.module_item, state.db, user["id"], item, ("image", "video"), project or 0)
        if row is None:
            continue
        n = marked[-1]
        take = steps[n]
        way = _way_of(take, steps, row["kind"], capability)
        used = [take] + ([steps[take["after"]["step"]]] if way == 3 and row["kind"] == "video" else [])
        stays, changes = asked.get("stays") or [], asked.get("changes") or ""
        settings = take["settings"]
        settings["change_of"] = row["id"]
        focus = "Must stay as in the take it changes (item {}): {}.".format(row["id"], ", ".join(stays) if stays else "everything not named to change")
        if changes:
            focus += " Changed on purpose: {}.".format(changes)
        settings["check"] = focus[:400]
        settings["review_refs"] = [{"id": row["id"]}] + [r for r in settings.get("review_refs") or [] if r != {"id": row["id"]}]
        if isinstance(asked.get("continues"), int):
            settings["continues"] = asked["continues"]   # the shot before stays the shot before (plans.py keeps it)
        take["take_of"] = {"item": row["id"]}
        total = sum(s.get("credits") or 0 for s in used)
        how = "{} · {}".format(PICTURE_EDIT if way == 3 and row["kind"] != "video" else WAYS[way], "free" if not total else _cr(total))
        if card_time(used):
            how += " · " + card_time(used)
        prices, alt = asked.get("prices") or {}, ""
        other = {3: 4, 4: 3}.get(way)
        if other in prices and row["kind"] == "video":
            alt = "{} would be {}.".format(WAYS[other][0].upper() + WAYS[other][1:], _cr(prices[other]))
        cards.append({"item": row["id"], "name": row["name"], "way": way, "stays": ", ".join(stays), "changes": changes,
                      "how": how, "warn": MAY_DIFFER.get(way, ""), "alt": alt, "later": asked.get("later") or []})
    return cards

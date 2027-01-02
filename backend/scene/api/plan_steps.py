"""The steps of a plan as the studio checks and prices them: one step the model proposed (_plan_step), with the state
references put in (_referenced), the picture it starts on (_start_items) and the card the browser shows (_shown_step).
Moved from api/workspace.py for Task 51, unchanged; workspace imports these names back."""

import json
import math
import re

from fastapi import HTTPException

from .. import agent, camera, core, credits, kit, memory, phonetic, placement, project_assets, review, runs
from .. import model_down   # Task 54: a model that cannot run now
from .. import making as making_choice
from ..comfy import workflows
from ..db import offload
from .film_ops import MOTION_WORKFLOW
from .studio import fit_resolution
from . import step_card


def _referenced(proposed, shared):
    """(the step with its state references put in, where its result is kept or None), or (None, the reason it can't run).
    "$state:/path" may stand in a prompt (the words kept there), in start_from, source and audio (a library id), in a
    reference's item or asset, and in the words of a motion scene; "save_to" names the state path its result goes to."""
    text = json.dumps(proposed, ensure_ascii=False)
    if "$state:" not in text and not proposed.get("save_to"):
        return proposed, None
    if shared is None or not shared.keeps_state:
        return None, "it names the state, and this conversation keeps none"

    def library_id(value):
        found = shared.resolve(value)
        if isinstance(found, bool) or not isinstance(found, (int, dict)) or (isinstance(found, dict) and not found.get("asset")):
            raise runs.RunError("{} does not hold a library item".format(value))
        return found

    out = dict(proposed)
    try:
        for key in ("prompt", "name", "end_state"):
            if isinstance(out.get(key), str) and "$state:" in out[key]:
                out[key] = shared.fill_text(out[key])
        for key in ("start_from", "source", "audio"):
            if isinstance(out.get(key), str) and out[key].startswith("$state:"):
                found = library_id(out[key])
                if isinstance(found, dict):
                    raise runs.RunError("{} must be a library item, not a NeuralCore entry".format(key))
                out[key] = found
        if isinstance(out.get("uses"), list):
            uses = []
            for use in out["uses"]:
                if isinstance(use, dict):
                    use = dict(use)
                    for key in ("item", "asset"):
                        if isinstance(use.get(key), str) and use[key].startswith("$state:"):
                            found = library_id(use[key])
                            use["item"], use["asset"] = (0, found["asset"]) if isinstance(found, dict) else (found, 0)
                uses.append(use)
            out["uses"] = uses
        if isinstance(out.get("scenes"), list):
            out["scenes"] = [dict(s, **{k: shared.fill_text(s[k]) for k in ("heading", "text") if isinstance(s.get(k), str) and "$state:" in s[k]})
                             if isinstance(s, dict) else s for s in out["scenes"]]
        slot = core.slot_of(shared, out["save_to"]) if isinstance(out.get("save_to"), str) and out["save_to"].strip() else None
    except runs.RunError as error:
        return None, "{}".format(error)
    return out, slot


# A tool's refusal of a library file: not here (another module or project), only to look at, gone (31 Dec loop guard)


def _start_items(db, shared, project, schema, proposed, kinds):
    """The picture or video a step names to start on (its start_from, or a library item in its first-frame slot) that
    the step can't see yet, looked up among this module's items: {id: {"name", "kind"}}. Never another module's."""
    first = (schema.get("slots") or {}).get("first_frame")
    if not first or shared is None:
        return {}
    wanted = [proposed.get("start_from")] + [u.get("item") for u in proposed.get("uses") or [] if isinstance(u, dict)
                                              and str(u.get("slot") or "").split(":")[0] == first.split(":")[0]]
    found = {}
    for iid in wanted:
        if isinstance(iid, bool) or not isinstance(iid, int) or iid <= 0 or iid in kinds or iid in found:
            continue
        row = kit.item_in_module(db, shared.user_id, project or None, iid, ("image", "video"))
        if row:
            made = json.loads(row["context"] or "{}") if isinstance(row["context"], str) else (row["context"] or {})
            found[iid] = {"name": row["name"], "kind": row["kind"],
                          "shape": [made["width"], made["height"]] if made.get("width") and made.get("height") else None}
    return found


async def _plan_step(state, proposed, instruction, steps, made_by, schemas, names, kinds, videos, pinned, project, shapes, assets=None, menu=None,
                     shared=None, making=None):
    """Check one step the model proposed and add what can be carried out to `steps`. A step that can't run adds nothing,
    and the reason is returned (None when the step was added, or when leaving it out is not worth saying).
    shared: the conversation's core.Core, for the state references in the step and its save_to. making: Draft, Standard
    or Final (Task 51B, making.py), which fills in the resolution and quality the step leaves open; None: nothing."""
    if not isinstance(proposed, dict):
        return "it could not be read"
    if project and await offload(project_assets.is_assets, state.db, project):   # Assets makes assets only (server-side)
        refused = project_assets.tool_problem(proposed)
        if refused:
            return refused
    proposed, slot = await offload(_referenced, proposed, shared)
    if proposed is None:
        return slot
    said_as = []
    if proposed.get("tool", "generate") == "generate" and str(proposed.get("workflow") or "").startswith("video/") and proposed.get("prompt"):
        # Hindi or Hinglish words a video model says wrong are respelled in the spoken lines before the prompt goes
        respelled, said_as = phonetic.respell(proposed["prompt"], proposed.get("phonetic") or [])
        proposed = dict(proposed, prompt=respelled)
    if proposed.get("tool") in agent.MOTION_TOOLS:
        # Words and shapes drawn by HyperFrames: queued on Approve through the motion endpoint, which charges by the length.
        made = agent.motion_for(proposed, videos)
        if made:
            scenes = made["motion"].get("scenes")
            seconds = sum(s["seconds"] for s in scenes) if scenes else next(v["seconds"] for v in videos if v["id"] == made["motion"]["source"])
            steps.append({"name": made["name"], "workflow_title": "Motion graphics", "kind": "video", "prompt": made["words"],
                          "facts": made["facts"], "time": "under a minute", "why": agent.why(proposed),
                          "credits": await offload(state.credits.cost, MOTION_WORKFLOW if scenes else credits.OVERLAY, seconds),
                          "settings": None, "start": None, "motion": made["motion"]})
            return None
        return "it had no words to show, or no selected video to put them on"
    pieces = agent.parts_asked(instruction, proposed) if proposed.get("tool") == "trim" else 0
    if pieces:
        if any("edit" in step for step in steps):
            return   # the split is already planned; a second trim of the same video adds nothing
        proposed = dict(proposed, tool="split", parts=pieces)   # the user asked for pieces, not for one cut
    if proposed.get("tool") in agent.EDIT_TOOLS:
        # An edit of videos the user has: the browser runs it through the timeline export, which costs nothing.
        cuts = agent.edits_for(proposed, videos)
        for edit in cuts:
            steps.append({"name": edit["name"], "workflow_title": "Edit", "kind": "video", "prompt": "", "facts": edit["facts"],
                          "time": "a few seconds", "credits": 0, "settings": None, "start": None, "edit": {"clips": edit["clips"]}})
        return None if cuts else "select the video to cut on the canvas first"
    schema = schemas.get(proposed.get("workflow"))
    if schema and making and proposed.get("tool", "generate") == "generate":   # Task 51B: what the step leaves open
        proposed = making_choice.fill(schema, proposed, making)
    original = proposed   # kept on the step, so the shot can be made again as a still and then as a clip
    if schema and proposed.get("tool", "generate") == "generate":   # the camera the agent chose is said in the prompt
        proposed = dict(proposed, prompt=camera.apply(proposed.get("prompt"), camera.clean(proposed), schema["id"].split("/", 1)[0]))
    if not schema:
        return "there is no workflow “{}” it can use".format(proposed.get("workflow") or "")
    if not agent.offer(schema):
        return "{} needs reference files, and none were attached".format(schema["title"])
    # The picture a shot starts on may be any picture or video of this module, not only one attached to this message:
    # it was attached earlier in the chat, or made by an earlier turn ("Walk and talk" named item 983, attached two
    # messages before, and its start was dropped, its first-frame mode put back to reference mode).
    asked_start = agent.asks_to_start_on_picture(schema, proposed)
    found = await offload(_start_items, state.db, shared, project, schema, proposed, kinds)
    if found:
        kinds = {**kinds, **found}
        names = {**names, **{iid: item["name"] for iid, item in found.items()}}
    uses = agent.uses_for(schema, proposed, kinds, assets)
    left_out = [i for i in proposed.get("leave_out") or [] if isinstance(i, int)] if isinstance(proposed.get("leave_out"), list) else []
    # A model that takes no reference pictures keeps the always-on people and places the same from words: what they show.
    special = set((schema.get("slots") or {}).values())
    if pinned and proposed.get("prompt") and schema["id"].split("/", 1)[0] in ("image", "video") \
            and not any(r["kind"] in ("image", "video") for r in schema["refs"] if r["id"] not in special):
        words = kit.in_words(pinned, left_out)
        if words:
            proposed = dict(proposed, prompt=proposed["prompt"].rstrip() + "\n" + words)
    # A prompt longer than its model reads well, or than a job takes, goes back to the model to be shortened: never cut unseen.
    too_long = agent.too_long(schema, original.get("prompt"), proposed.get("prompt")) if proposed.get("tool", "generate") == "generate" else None
    if too_long:
        return too_long
    # A step can start on what an earlier step of this plan makes, if that is a picture or a video
    # and this workflow has a first frame to put it in.
    first_frame = (schema.get("slots") or {}).get("first_frame")
    place = _place(proposed)
    last = len(steps) - 1
    while last > 0 and (steps[last].get("variation") or {}).get("n", 1) > 1:
        last -= 1
    before = steps[last] if steps else None
    follows = last if place and before and before.get("settings") and before["kind"] == "video" and before.get("place") == place else None
    # The shot just before was in the same place: this one goes on from its last frame, unless it is told what to start on.
    if follows is not None and schema["id"].startswith("video/") and first_frame and not proposed.get("after") \
            and not proposed.get("start_from") and not any(use["slot"] == first_frame for use in uses):
        proposed = dict(proposed, after=next((n for n, at in made_by.items() if at == follows), 0))
    earlier = made_by.get(proposed.get("after"))
    chained = earlier is not None and earlier < len(steps) and bool(first_frame) and steps[earlier]["kind"] != "audio"
    # A song's length is not left to the model, which likes to ask for the longest one (and it is paid by the second):
    # the length the user named, or else the video shots planned before it, rounded up to a length the workflow offers.
    if (agent.length_control(schema) and not any(c["role"] == "duration" for c in schema["controls"])) \
            or schema.get("capability") == "music":
        wanted = agent.seconds_asked(instruction) or sum(
            (s["settings"] or {}).get("values", {}).get(next((c["id"] for c in schemas[s["settings"]["workflow"]]["controls"] if c["role"] == "duration"), ""), 0)
            * (s["settings"] or {}).get("clips", 1) for s in steps if s.get("settings") and s["kind"] == "video")
        proposed = dict(proposed, duration=math.ceil(wanted)) if wanted else proposed
    # A resolution asked for that an admin switched off is not offered: the step is made at the next one, and says so.
    asked_at, stepped_from = proposed.get("resolution"), ""
    if isinstance(asked_at, int) and not isinstance(asked_at, bool) and schema["resolutions"] and asked_at not in schema["resolutions"]:
        try:
            used_at, stepped_from = await offload(state.credits.fit_resolution, schema["id"], asked_at, sorted(set(schema["resolutions"]) | {asked_at}))
        except ValueError:
            used_at = None
        if stepped_from and used_at in schema["resolutions"]:
            proposed = dict(proposed, resolution=used_at)
    startable = set(names) | {iid for iid, item in kinds.items() if item.get("kind") in ("image", "video")}
    built = agent.settings_for(schema, proposed, startable, project or None,
                               {use["slot"] for use in uses}, {use["id"] for use in uses if use["id"]}, chained)
    if not built:
        return "it had no prompt, or {} needs files it was not given".format(schema["title"])
    settings, start = built
    mode_asked = any(isinstance(c, dict) and c.get("value") == "first_frame" for c in proposed.get("choices") or [])
    given_a_purpose = proposed.get("start_from") in {use["id"] for use in uses if use["id"]}   # a reference instead (settings_for)
    if asked_start and not (start or chained) and (mode_asked or not given_a_purpose):
        # Never made in another mode than the one planned: a first-frame shot without its picture is not a shot of it.
        wanted = proposed.get("start_from") or next((u.get("item") for u in proposed.get("uses") or [] if isinstance(u, dict)
                                                     and u.get("item")), None)
        return ("it was planned to start on a picture (first-frame mode), but {}: attach the picture it starts on and ask "
                "again".format("item {} is not a picture of this module it can use".format(wanted) if wanted
                               else "no picture was given"))
    keep = memory.clean_keep(proposed.get("keep"), schema["id"].split("/", 1)[0])
    if keep:   # kept in shared memory once it is made
        settings["keep"] = keep
    if slot:   # its result is kept at this path of the state once it is made (core.keep_take)
        settings["save_to_state"] = slot
    if making in making_choice.MAKES:   # Task 51B: the automatic check reads it once the job is made (aftercare.after)
        settings["making"] = making
    if isinstance(proposed.get("check"), str) and proposed["check"].strip():   # what its review checks closely
        settings["check"] = " ".join(proposed["check"].split())[:400]
    voice = (schema.get("slots") or {}).get("voice_track")
    if proposed.get("clean_voice") is True and voice and any(use["slot"] == voice for use in uses):
        settings["clean_voice"] = True   # its voice track has music or noise under it: the voice is taken out first (jobs.py)
    planned_fields(settings, proposed, uses)
    # A shot takes the shape of the picture it starts on: a portrait picture in a landscape video comes out squashed.
    agent.shape_like(schema, settings, steps[earlier].get("shape") if chained
                     else shapes.get(start) or (found.get(start) or {}).get("shape"))
    try:
        stepped = await offload(fit_resolution, state, schema, settings) or stepped_from   # a resolution switched off: the next one allowed
    except HTTPException as error:
        return str(error.detail)
    # The project's always-on entries go into every slot meant for them that the step left empty, but those it leaves out.
    uses = uses + [dict(fill, cast=True) for fill in kit.fills(
        schema, pinned, {use["slot"] for use in uses}, {use["asset"] for use in uses if use.get("asset")}, left_out,
        {use["id"] for use in uses if use["id"]} | ({start} if start else set()))]
    # Task 63: the @names swapped now, so the card shows the words the job sends (create_job finds none left)
    uses, named_prompt = await named(state, schema, settings, uses, {first_frame} if (start or chained) and first_frame else set(),
                                     getattr(shared, "user_id", None), project)
    steps.append(await _shown_step(state, schema, settings, menu or [], uses,
                                   {"id": start, "name": names.get(start) or kinds[start]["name"], "slot": first_frame} if start else None,
                                   {"step": earlier, "slot": first_frame} if chained else None, agent.why(proposed),
                                   getattr(shared, "user_id", None)))
    steps[-1]["camera"] = camera.clean(proposed)
    steps[-1]["proposal"] = original
    steps[-1]["place"] = place
    if named_prompt:   # the prompt with its @names, which a change on the card places again (step_card.rebuilt)
        steps[-1]["named_prompt"] = named_prompt
    if said_as:   # shown on the card: the words the video model is given to say, respelled
        steps[-1]["phonetic"] = said_as
    if stepped:
        steps[-1]["resolution_note"] = stepped
        steps[-1]["why"] = " ".join(filter(None, [steps[-1].get("why"), stepped]))
    for key in ("shot_number", "board"):
        if key in settings:
            steps[-1][key] = settings[key]
    if follows is not None and not chained:   # not started on it, but still checked against it
        steps[-1]["follows"] = follows
    # the card's model menu, those that can't make this step greyed with why (priced when opened): a help, never a reason to drop it
    try:
        await step_card.greyed_menu(state, project, pinned, steps[-1])
    except Exception as error:
        print("The models of a step's menu could not be priced: {}".format(error))
    try:   # Task 54: a model that cannot run now is said on the card, with the nearest usable one (never switched to)
        await model_down.mark_step(state, project, pinned, steps[-1], getattr(shared, "user_id", None))
    except Exception as error:
        print("Whether a step's model can run now could not be read: {}".format(error))
    return None


TAG_NAME = re.compile(r"^(image|video|audio)\d+$", re.IGNORECASE)   # @Image1, @Video2: a reference tag, never an @name


async def named(state, schema, settings, uses, framed, user_id, project):
    """Task 63: @names of the module's NeuralCore in a step's prompt ("@Violet walks into @Bonfire Clearing"), swapped
    where the card's prompt is made, as create_job swapped them once the card was approved: each entry goes into a free
    reference slot that fits it (a use of the step, marked "named", so the job is given it), and its name becomes the
    words the model ties to that slot (kit.mentions). The card then shows the words the job sends, and create_job finds
    nothing left to swap. framed: the first-frame slot when the step starts on a picture. Returns (the uses, the prompt
    as it was, with its @names), or (uses, "") when nothing was swapped: a step of no project, or none named."""
    prompt_id = next((c["id"] for c in schema["controls"] if c["role"] == "prompt"), None)
    text = settings.get("values", {}).get(prompt_id) if prompt_id else None
    if not (isinstance(text, str) and "@" in text and project and user_id):
        return uses, ""
    try:
        usable = workflows.refs_in_use(schema, settings)
    except workflows.WorkflowError:
        return uses, ""   # left to create_job, as before
    # an entry named like a reference tag ("Image1") never takes the @Image1 of a prompt already swapped
    entries = [e for e in await offload(kit.entries, state.db, user_id, project) if not TAG_NAME.match(str(e.get("name") or ""))]
    said, placed = kit.mentions(schema, text, entries, {u["slot"] for u in uses} | set(framed), usable)
    if said == text:
        return uses, ""
    settings["values"][prompt_id] = said
    by_id, slots = {e["id"]: e for e in entries}, {r["id"]: r for r in schema["refs"]}
    return uses + [{"id": 0, "asset": asset, "name": by_id[asset]["name"], "slot": slot, "label": slots[slot]["label"].split(" (")[0],
                    "kind": slots[slot]["kind"], "role": by_id[asset]["tag"], "item_kind": by_id[asset]["kind"], "named": True}
                   for slot, asset in placed.items()], text


def planned_fields(settings, proposed, uses):
    """The fields of a planned step that go with its job: its shot number in the story and the canvas board its result
    goes on (for the canvas: settings "shot_number", an int, and "board", a string), and the references its review
    compares it with ("review_refs", for the check made once it is done, aftercare.py)."""
    numbers = [n for n in (placement.clean_shot_number(v) for v in proposed.get("shot_numbers") or []) if n] \
        if isinstance(proposed.get("shot_numbers"), list) else []
    number = placement.clean_shot_number(proposed.get("shot_number")) or (numbers[0] if len(set(numbers)) == 1 else None)
    if number:
        settings["shot_number"] = number
    if numbers:   # a sound or music that belongs to these shots (8.2)
        settings["shot_numbers"] = sorted(set(numbers))[:50]
    board = placement.clean_board(proposed.get("board"))
    if board:
        settings["board"] = board
    refs = [{"asset": u["asset"]} if u.get("asset") else {"id": u["id"]} for u in uses if (u.get("asset") or u.get("id")) and u["kind"] in ("image", "video")]
    if refs:
        settings["review_refs"] = refs[:review.MAX_REFERENCES * 2]


def _place(step):
    """Where a shot happens, as compared between shots: its "place" in lower case, spaces made single."""
    return " ".join(str(step.get("place") or "").lower().split())[:80]


def _orientation(schema, settings, ctx):
    """landscape, portrait or square: what a job's shape is called on its approval card, or None when it has none."""
    if schema.get("size"):
        return ctx["orientation"]
    shape = agent.shape_of(schema, settings, ctx)
    if not shape:
        return None
    ratio = shape[0] / shape[1]
    return "landscape" if ratio > 1.15 else "portrait" if ratio < 0.87 else "square"


async def _shown_step(state, schema, settings, menu, uses, start, after, why="", user_id=None):
    """One planned generation as the browser shows it: checked and priced, with what its approval card can change
    (step_card.py): the other models of its kind, its model's ratios, sound, resolutions (those an admin left on) and
    lengths, and the value of each now."""
    wf = await state.catalog.load(schema["id"])
    workflows.pin_options(schema, settings, fresh=True)   # a step proposed now: today's defaults, written in (Task 9)
    quote = await step_card.card_price(state, wf, schema, settings, start, after, uses, user_id)   # as approval charges it
    ctx = workflows.context(schema, settings)
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    kind = schema["id"].split("/", 1)[0]
    aspect = any(c["input"] == "aspect_ratio" and c.get("choices") for c in schema["controls"])         or any(o["id"] == "aspect_ratio" for o in schema["options"])   # a provider's model: its Shape option
    resolutions = await step_card.resolutions(state, schema)         if schema.get("size") or "resolution" in roles or schema.get("resolution_option") else []
    mode, option = step_card.sound_mode(wf, schema)
    sound = step_card.sound_now(mode, option, settings)
    prompt = settings["values"][roles["prompt"]["id"]] if "prompt" in roles else ""
    current = {"orientation": _orientation(schema, settings, ctx), "resolution": _resolution_of(ctx.get("resolution")) or None,
               "duration": int(ctx["duration"]) if ctx.get("duration") else None,
               "ratio": step_card.ratio_now(schema, settings, ctx), "sound": sound}
    fixed = (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("resolutions")
    if not resolutions and isinstance(fixed, list) and len(fixed) == 1:   # one size only (MiniMax H3 2K): said, not offered
        current["resolution_text"] = str(fixed[0])
    return {"name": settings["name"], "workflow_title": schema["title"], "model_name": workflows.schema_model_name(schema, ctx),
            "kind": kind,
            "prompt": prompt, "facts": workflows.summary(schema, ctx), "time": quote["text"],
            "credits": quote["credits"], "settings": settings, "start": start, "uses": uses, "after": after,
            "shape": agent.shape_of(schema, settings, ctx), "why": why, "keep": settings.get("keep"),
            # What the card offers: the other workflows of the same kind, and this one's shapes, sizes and lengths.
            "menu": {"workflows": [w for w in menu if w["kind"] == kind],
                     "shapes": bool(schema.get("size") or aspect or agent.orientation_option(schema)),
                     "ratios": step_card.ratios(schema), "resolutions": resolutions,
                     "durations": step_card.lengths(schema) if "duration" in roles else [],
                     "sound": step_card.sound_menu(mode, option, schema, uses)},
            "current": current,
            # words to be spoken in a shot that makes no sound: still in the prompt, never heard (said on the card)
            "silent_words": sound in ("off", "never") and agent.spoken_seconds(prompt) > 0}


def _resolution_of(value):
    """A resolution as a number (720), from 720, "720" or a provider's "720p"; 0 when it says none."""
    found = re.match(r"^\s*(\d{3,4})", str(value or ""))
    return int(found.group(1)) if found else 0

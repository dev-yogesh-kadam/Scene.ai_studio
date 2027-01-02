"""A step of a plan as its approval card changes it (POST /api/agent/step, workspace.agent_step): the model, the exact
ratio, the sound, the resolution, the length and the prompt, each built again with the same checks as a planned step.

Nothing is lost in silence. A change that would drop a reference picture the user gave is refused with the names of
the pictures; a length, ratio, sound or resolution the new model can't make becomes the nearest one it can, and the card
says so ("adjusted"). Everything the server set on the planned step (its shot, camera, proposal...) stays with it.

What the card offers (_shown_step's "menu") comes from here too: every ratio a model really has (4:3 and 3:4 too), how
it makes sound (a switch, always, never; MiniMax H3's own voice track), every length it takes, the resolutions an admin
left on, and each other model of the same kind priced for this step, or greyed with the reason it can't make it."""

import asyncio
import json
import math
import re

from fastapi import HTTPException

from .. import agent, kit, memory
from ..comfy import workflows
from ..db import offload
from .studio import _history, fit_resolution, price

# Fields of a planned step the server set (workspace._plan_step, the plan route) that a change on the card keeps.
CARD_KEPT = ("shot_id", "proposal", "camera", "place", "phonetic", "follows", "leave_out", "stage", "shot_number", "board",
             "variation", "resolution_note")
NOTE_KEYS = ("ratio", "sound", "resolution", "duration")   # what the card's notes ("adjusted_by") are about
# Settings of a planned step kept when it is changed (with workspace.PLANNED_KEYS): its shot and take, its run.
SETTINGS_KEPT = ("shot", "run_of", "change_of", "check", "continues")   # Task 52A: a change's take keeps its take, focus, shot before
SOUND_WORDS = {"on": "With sound", "off": "Silent", "own_voice": "Keep my voice track"}
ORIENTATION_RATIOS = {"landscape": "16:9", "portrait": "9:16", "square": "1:1"}
RATIO = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)")
MOST_LENGTHS = 120   # a menu of lengths is never longer than this (a model of 2-45 s has 44)
PRICED_AT_ONCE = 6   # the other models of a menu are priced a few at a time


# ---------------------------------------------------------------- ratios

def ratio_label(text):
    """"16:9" from "16:9", "16:9 (Widescreen)" or 16:9's orientation name; None when it is not a ratio."""
    if str(text or "") in ORIENTATION_RATIOS:
        return ORIENTATION_RATIOS[text]
    found = RATIO.match(str(text or ""))
    if not found or not float(found.group(2)):
        return None
    return "{:g}:{:g}".format(float(found.group(1)), float(found.group(2)))


def label_shape(label):
    found = RATIO.match(str(label or ""))
    return (float(found.group(1)), float(found.group(2))) if found else None


def orientation_of(label):
    """landscape, portrait or square: what an older page or a ComfyUI size calls a ratio."""
    shape = label_shape(label)
    if not shape:
        return None
    ratio = shape[0] / shape[1]
    return "landscape" if ratio > 1.15 else "portrait" if ratio < 0.87 else "square"


def ratios(schema):
    """The shapes a model makes, as ratios ("16:9", "4:3"), in its own order: what the card's ratio menu offers."""
    if schema.get("size"):
        return ["16:9", "9:16", "1:1"]
    option = agent.orientation_option(schema)
    if option:   # MiniMax H3's Shape: landscape, portrait
        return [ORIENTATION_RATIOS[c["id"]] for c in option["choices"]]
    for control in schema["controls"]:
        if control["input"] == "aspect_ratio" and control.get("choices"):
            found = [ratio_label(c) for c in control["choices"] if agent._ratio(c)]
            if found:
                return list(dict.fromkeys(found))
    option = next((o for o in schema["options"] if o["id"] == "aspect_ratio"), None)   # a provider model's Shape
    if option:
        return list(dict.fromkeys(r for r in (ratio_label(c.get("label")) for c in option["choices"]) if r))
    return []


def nearest_ratio(labels, shape):
    if not labels or not shape or not shape[0] or not shape[1]:
        return None
    wanted = shape[0] / shape[1]
    return min(labels, key=lambda r: abs(math.log((label_shape(r)[0] / label_shape(r)[1]) / wanted)))


def ratio_now(schema, settings, ctx):
    """The ratio a job is made at, as one of its model's ratios, or None when it has none."""
    return nearest_ratio(ratios(schema), agent.shape_of(schema, settings, ctx))


# ---------------------------------------------------------------- sound

def sound_mode(wf, schema):
    """How a video model makes sound: ("switch", its Sound option), ("always", None), ("never", None), or (None, None)
    when it does not say (a ComfyUI graph with no Sound option). From the model's own `sound` setting: an OpenRouter
    model with a switch has a Sound option (on, off), one that always makes sound has none and limits.sound "yes", one
    that never does limits.sound "none"; MiniMax H3's Sound option is on, off and own_voice."""
    if schema["id"].split("/", 1)[0] != "video":
        return None, None
    option = next((o for o in schema["options"] if o["id"] == "sound" and {"on", "off"} <= {c["id"] for c in o["choices"]}), None)
    if option:
        return "switch", option
    said = (((wf.get("profile") or {}).get("provider") or {}).get("limits") or {}).get("sound")
    if said == "none":
        return "never", None
    if said in ("yes", "choice", "always"):
        return "always", None
    return None, None


def voice_given(schema, uses):
    """Whether the step fills the model's voice track (MiniMax H3's own_voice needs one)."""
    voice = (schema.get("slots") or {}).get("voice_track")
    return bool(voice) and any(isinstance(u, dict) and u.get("slot") == voice for u in uses or [])


def sound_now(mode, option, settings):
    if mode == "switch":
        return str((settings.get("options") or {}).get("sound", option["default"]))
    return mode   # "always", "never" or None


def sound_menu(mode, option, schema, uses):
    """What the card's sound pill offers: a menu of the switch's choices (own_voice only with a voice track), or the
    one thing a model without a switch does, as plain words."""
    if mode == "switch":
        voice = voice_given(schema, uses)
        return {"mode": "switch", "choices": [{"id": c["id"], "label": SOUND_WORDS.get(c["id"], c["label"])}
                                              for c in option["choices"] if c["id"] != "own_voice" or voice]}
    if mode == "always":
        return {"mode": "always", "label": "Always with sound"}
    if mode == "never":
        return {"mode": "never", "label": "No sound"}
    return None


# ---------------------------------------------------------------- lengths and resolutions

def lengths(schema):
    """Every length (whole seconds) a model takes: its allowed list (Veo: 4, 6, 8), or each second from its shortest
    to its longest (the agent's usual 4-15 s when it does not say)."""
    span = schema.get("seconds") or {}
    if isinstance(span.get("allowed"), list) and span["allowed"]:
        return sorted({int(d) for d in span["allowed"]})
    low, high = span.get("min", agent.SHOT_SECONDS[0]), span.get("max", agent.SHOT_SECONDS[1])
    return list(range(max(1, math.ceil(low)), int(high) + 1))[:MOST_LENGTHS]


async def resolutions(state, schema):
    """The model's resolutions an admin left on (the card never offers one that is switched off)."""
    if not schema["resolutions"]:
        return []
    return await offload(state.credits.allowed_resolutions, schema["id"], schema["resolutions"])


# ---------------------------------------------------------------- the step built again

def _names(uses):
    return ", ".join("“{}”".format(u.get("name") or "a file") for u in uses)


def lost_words(title, given, kept, lost):
    """Why a model change is refused: the references it would drop, by name ("MiniMax H3 can take 1 of these 2
    pictures, so “Room” would be left out.")."""
    kinds = {u.get("kind") or "image" for u in given}
    noun = "picture" if kinds == {"image"} else "video" if kinds == {"video"} else "sound" if kinds == {"audio"} else "reference"
    if not kept and len(given) == 1:
        said = "{} can't take the {} {}.".format(title, noun, _names(lost))
    elif not kept:
        said = "{} can't take these {} {}s: {}.".format(title, len(given), noun, _names(lost))
    else:
        said = "{} can take {} of these {} {}s, so {} would be left out.".format(title, len(kept), len(given), noun, _names(lost))
    return said + " Choose another model, or say what to change."


def _carry_options(schema, settings, old_options, skip):
    """A new model keeps each option the old one had that it has too, with a value it offers (not those the card sets)."""
    known = {o["id"]: {c["id"] for c in o["choices"]} for o in schema["options"]}
    for key, value in (old_options or {}).items():
        if key not in skip and value in known.get(key, ()):
            settings["options"][key] = value


async def rebuilt(state, project, pinned, step, change):
    """The step of an approval card built again with `change` ({"workflow", "ratio", "orientation", "sound",
    "resolution", "duration", "prompt", "chained"}). Returns (wf, schema, settings, uses, start, after, adjusted), the
    notes in `adjusted` ({setting: words}) saying what could not be as asked: those of the step before that still apply
    (the same model, a setting this change leaves alone) and the new ones. HTTPException 400 with the reason when it
    can't be made."""
    from . import workspace
    old = step["settings"]
    try:
        old_wf = await state.catalog.load(str(old["workflow"]))
        old_schema = workflows.describe(old_wf)
        wf = old_wf if not change.get("workflow") or change["workflow"] == old["workflow"] else await state.catalog.load(str(change["workflow"]))
        schema = workflows.describe(wf)
    except workflows.WorkflowError as e:
        raise HTTPException(400, str(e))
    if schema["id"].split("/", 1)[0] != old_schema["id"].split("/", 1)[0]:
        raise HTTPException(400, "A step can only change to a model that makes the same kind of thing.")
    try:
        ctx = workflows.context(old_schema, old)
    except workflows.WorkflowError as e:
        raise HTTPException(400, str(e))
    title, same, adjusted = schema["title"], schema["id"] == old_schema["id"], {}
    roles = {c["role"]: c for c in old_schema["controls"] if c["role"]}
    # Task 63: a step whose @names were swapped on its card starts again from its prompt with them (plan_steps.named)
    named = step.get("named_prompt") if isinstance(step.get("named_prompt"), str) and not isinstance(change.get("prompt"), str) else ""
    if isinstance(change.get("prompt"), str):
        prompt = change["prompt"]
    elif named:
        prompt = named
    else:   # a workflow with no prompt (a transcription, a voice separation) has none to keep
        prompt = (old.get("values") or {}).get(roles["prompt"]["id"], "") if "prompt" in roles else ""
    start, after = step.get("start"), step.get("after")
    start = start if isinstance(start, dict) else None
    after = after if isinstance(after, dict) else None

    # The shape: the exact ratio asked for (or the orientation an older page sends), else the one it has.
    asked_ratio = ratio_label(change.get("ratio")) or ratio_label(change.get("orientation"))
    if asked_ratio and (start or after) and not change.get("chained"):
        raise HTTPException(400, "This shot starts on a picture, so it keeps that picture's shape." if start else
                            "This shot starts where step {} ends, so it keeps that shape.".format(int(after.get("step") or 0) + 1))
    had_ratio = ratio_now(old_schema, old, ctx)
    ratio = asked_ratio or had_ratio
    # The resolution: the nearest this model makes (an admin's switch is fit_resolution's, below, said too).
    asked_resolution = workspace._resolution_of(change.get("resolution") or ctx.get("resolution"))
    resolution = asked_resolution
    if asked_resolution and schema["resolutions"] and asked_resolution not in schema["resolutions"]:
        resolution = min(schema["resolutions"], key=lambda r: (abs(r - asked_resolution), -r))
        adjusted["resolution"] = "{} has no {}p, so it is made at {}p.".format(title, asked_resolution, resolution)
    asked_seconds = change.get("duration") if isinstance(change.get("duration"), (int, float)) and not isinstance(change.get("duration"), bool) \
        else None
    proposed = {"prompt": str(prompt).strip(), "name": old.get("name"), "clips": old.get("clips", 1),
                "duration": float(asked_seconds or ctx.get("duration") or 0),   # a clip timed to its frames keeps its decimals
                "resolution": resolution,
                "orientation": orientation_of(ratio) or workspace._orientation(old_schema, old, ctx)}
    if not proposed["prompt"]:
        raise HTTPException(400, "The prompt is empty.")
    first_frame = (schema.get("slots") or {}).get("first_frame")
    if (start or after) and not first_frame:
        raise HTTPException(400, "{} can't start on a picture, and this shot starts on one.".format(title))
    # The references the user gave stay in their slots, in their order (the prompt's @Image2 is still the second);
    # those of the cast are filled again below. A model without a slot for one is refused, never dropped in silence.
    slots = {r["id"] for r in schema["refs"]}
    given = [u for u in step.get("uses") or [] if isinstance(u, dict) and not u.get("cast") and not (named and u.get("named"))]
    uses = [u for u in given if u.get("slot") in slots]
    # an entry the studio placed for an @name (plan_steps.named) is not one the user gave: with no slot for it here, it
    # goes (after an edit of the prompt there is no named_prompt to place it again from)
    lost = [u for u in given if u not in uses and not u.get("named")]
    if lost:
        raise HTTPException(400, lost_words(title, given, uses, lost))
    if start:
        proposed["start_from"] = start.get("id")
    built = agent.settings_for(schema, proposed, {start.get("id")} if start else set(), project or None,
                               {u["slot"] for u in uses}, {u["id"] for u in uses if u.get("id")}, bool(after))
    if not built:
        raise HTTPException(400, "{} needs reference files this step doesn't have.".format(title))
    settings, started = built
    keep = memory.clean_keep(old.get("keep"), schema["id"].split("/", 1)[0])
    if keep:   # a step changed on its card is still kept in shared memory
        settings["keep"] = keep
    if isinstance(old.get("save_to_state"), dict):   # and where its result goes in the state (checked when it is made)
        settings["save_to_state"] = old["save_to_state"]
    if isinstance(old.get("check"), str):
        settings["check"] = old["check"][:400]
    if isinstance(old.get("turn"), dict):   # and the turn it was planned in (Langfuse)
        settings["turn"] = old["turn"]
    for key in workspace.PLANNED_KEYS + SETTINGS_KEPT:   # its shot and take, number, board, the references its review uses
        if key in old:
            settings[key] = old[key]

    # The model's own choices: the same model keeps them all; a new one those it has too (never the ones the card sets).
    card_set = {"aspect_ratio", "sound"} | ({schema["resolution_option"]["id"]} if schema.get("resolution_option") else set()) \
        | ({agent.orientation_option(schema)["id"]} if agent.orientation_option(schema) else set())
    if same:
        known = {o["id"]: [c["id"] for c in o["choices"]] for o in schema["options"]}
        asked_now = {schema["resolution_option"]["id"]} if change.get("resolution") and schema.get("resolution_option") else set()
        settings["options"].update({k: v for k, v in (old.get("options") or {}).items() if v in known.get(k, []) and k not in asked_now})
        kept = {c["id"] for c in schema["controls"] if not c["role"]}
        settings["values"].update({k: v for k, v in (old.get("values") or {}).items() if k in kept})
    else:
        _carry_options(schema, settings, old.get("options"), card_set)
    # A mode that animates a first picture needs one (settings_for's rule, again after the options were carried).
    for option in schema["options"]:
        if settings["options"].get(option["id"]) == "first_frame" and not (started or after):
            settings["options"][option["id"]] = option["default"]

    # The sound: the switch as asked, or as it was; a model with no switch does what it always does, and says so.
    mode, option = sound_mode(wf, schema)
    old_mode, old_option = sound_mode(old_wf, old_schema)
    had = sound_now(old_mode, old_option, old)
    asked_sound = change.get("sound") if isinstance(change.get("sound"), str) else None
    if asked_sound and mode != "switch":
        raise HTTPException(400, "{} {}: there is no switch.".format(title, "always makes sound" if mode == "always" else
                                                                     "makes no sound" if mode == "never" else "has no sound setting"))
    if mode == "switch":
        offered = [c["id"] for c in option["choices"]]
        want = asked_sound or had
        if asked_sound and asked_sound not in offered:
            raise HTTPException(400, "{} has no sound setting “{}”.".format(title, asked_sound))
        if want == "own_voice" and not voice_given(schema, uses):
            if asked_sound:
                raise HTTPException(400, "Keep my voice track needs a voice track on this step.")
            want = "on"
        target = want if want in offered else "off" if want in ("never", "off") else "on" if want in ("always", "on", "own_voice") \
            else settings["options"].get("sound", option["default"])
        if had and target != had and not asked_sound and had not in ("always", "never"):
            adjusted["sound"] = "{} can't {}, so it is {}.".format(title, "keep the voice track" if had == "own_voice" else
                                                                  SOUND_WORDS.get(had, had).lower(), SOUND_WORDS.get(target, target).lower())
        settings["options"]["sound"] = target
    elif mode == "always" and had in ("off", "never") and not same:
        adjusted["sound"] = "{} always makes sound.".format(title)
    elif mode == "never" and had in ("on", "always", "own_voice") and not same:
        adjusted["sound"] = "{} makes no sound.".format(title)

    # The shape: a shot that starts on a picture keeps the picture's; else the ratio asked for, or the nearest it has.
    if not asked_ratio and step.get("shape") and (start or after):
        agent.shape_like(schema, settings, step["shape"])
    elif ratio and not schema.get("size"):
        offered = ratios(schema)
        used = ratio if ratio in offered else nearest_ratio(offered, label_shape(ratio))
        if used:
            if used != ratio:
                adjusted["ratio"] = "{} has no {}, so it is {}.".format(title, ratio, used)
            agent.shape_like(schema, settings, label_shape(used))
    elif ratio and schema.get("size") and ratio not in ratios(schema):
        adjusted["ratio"] = "{} has no {}, so it is {}.".format(title, ratio, ORIENTATION_RATIOS[settings["orientation"]])

    # The length: one the model takes (Veo makes 4, 6 or 8 s only), and said when it is not the one asked for.
    new_roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    if "duration" in new_roles:
        cid = new_roles["duration"]["id"]
        got = settings["values"][cid]
        allowed = lengths(schema) if isinstance((schema.get("seconds") or {}).get("allowed"), list) else None
        if allowed and got not in allowed:
            got = settings["values"][cid] = min(allowed, key=lambda d: (abs(d - got), -d))
        wanted = asked_seconds if asked_seconds else (ctx.get("duration") if not same else None)
        if wanted and abs(float(got) - float(wanted)) > 0.01:
            longer = agent.spoken_seconds(proposed["prompt"]) > float(wanted) and float(got) > float(wanted)
            adjusted["duration"] = "{:g} s {}, so it is {:g} s.".format(
                float(wanted), "is too short for the words said" if longer else "isn't possible on " + title, float(got))

    stepped = await offload(fit_resolution, state, schema, settings)   # a resolution switched off: the next one allowed
    if stepped:
        adjusted["resolution"] = stepped
    # the notes of the step before that still hold: the same model, and a setting this change did not touch
    touched = {k for k in NOTE_KEYS if change.get(k) is not None} | ({"ratio"} if change.get("orientation") else set())
    before = step.get("adjusted_by") if isinstance(step.get("adjusted_by"), dict) and same else {}
    adjusted = dict({k: str(v)[:300] for k, v in before.items() if k in NOTE_KEYS and k not in touched and isinstance(v, str)},
                    **adjusted)
    uses = uses + [dict(fill, cast=True) for fill in kit.fills(
        schema, pinned, {u["slot"] for u in uses}, {u["asset"] for u in uses if u.get("asset")}, step.get("leave_out") or (),
        {u["id"] for u in uses if u.get("id")} | ({started} if started else set()))]
    return (wf, schema, settings, uses, dict(start, slot=first_frame) if start else None,
            dict(after, slot=first_frame) if after else None, adjusted)


def priced_as_planned(settings, start, uses):
    """The settings a step is priced at, as plans.price prices it at approval (and _queue fills it): the video or
    picture it is made from as its parent (a lip sync or an upscale is as long as that video), never the length the
    step says."""
    settings = json.loads(json.dumps(settings))
    parent = start["id"] if isinstance(start, dict) and start.get("id") else (uses or [{}])[0].get("id") if uses else None
    if isinstance(parent, int) and not isinstance(parent, bool):
        settings["parent"] = parent
        settings.pop("source_seconds", None)
    return settings


async def card_price(state, wf, schema, settings, start, after, uses, user_id, history=None):
    """What a step costs, exactly as approving it charges it (plans.price): its parent, every slot it fills, the user."""
    from .. import plans
    priced = priced_as_planned(settings, start, uses)
    filled = plans.filled_slots({"uses": uses, "start": start, "after": after})
    await offload(fit_resolution, state, schema, priced, filled)
    return await price(state, wf, priced, user_id, history=history)


async def menu_of(state, project, pinned, step, user_id=None, prices=False):
    """Each other model of the step's menu, for this step as it is now (its length, ratio, sound, resolution and
    references): {"why"} it can't make it (greyed on the card), and with `prices` {"credits"} it would cost, priced as
    approving it would be. Without `prices` only what is cheap to find (no price): the card asks for the prices when
    its model menu is opened (POST /api/agent/step/menu)."""
    menu = step.get("menu") or {}
    current = (step.get("settings") or {}).get("workflow")
    if not step.get("settings") or not menu.get("workflows"):
        return {}
    gate = asyncio.Semaphore(PRICED_AT_ONCE)
    history = await offload(_history, state) if prices else None   # the past jobs every estimate reads: read once

    async def one(entry):
        if entry.get("locked"):   # Task 34: a paid model this organization can't use now: shown locked, never built or priced
            return {"locked": entry["locked"]}
        if entry["id"] == current:
            return {"credits": step.get("credits")} if prices else {}
        async with gate:
            try:
                wf, schema, settings, uses, start, after, _ = await rebuilt(state, project, pinned, step, {"workflow": entry["id"]})
                if not prices:
                    return {}
                return {"credits": (await card_price(state, wf, schema, settings, start, after, uses, user_id, history))["credits"]}
            except HTTPException as e:
                return {"why": str(e.detail)[:200]}
            except Exception as e:   # a model that can't be built or priced can't make this step: said, never hidden
                return {"why": str(e)[:200] or "It can't make this step."}
    found = await asyncio.gather(*(one(w) for w in menu["workflows"]))
    return {w["id"]: f for w, f in zip(menu["workflows"], found)}


async def greyed_menu(state, project, pinned, step):
    """The step's menu with the models that can't make it greyed (their "why"): no prices, those come when it opens."""
    found = await menu_of(state, project, pinned, step)
    menu = step.get("menu") or {}
    menu["workflows"] = [dict({k: w[k] for k in ("id", "title", "kind") if k in w}, **found.get(w["id"], {}))
                         for w in menu.get("workflows") or []]

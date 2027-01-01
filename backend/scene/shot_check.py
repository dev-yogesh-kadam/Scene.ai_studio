"""The review of a shot the agent made, against what it was made with (Task 50: checks that compare).

One way to find what a shot is compared with, for all three that review it: the background check once it is made
(aftercare.py), the panel's route (/api/agent/review, agent_review) and the agent's own "review" tool (review_tool):

- references(): the shot's own references (its step's "review_refs": NeuralCore entries and library items), then the
  module's always-on entries, each named with its kind ("a product or prop: Steel bottle", review.reference_label).
  Only files of this module this person may open (kit.entry_in_module, kit.item_in_module): in a shared project an
  entry or an item can be another member's, and its file is in that member's folder, never the reader's.
- previous(): the shot it continues ("continues": the step it was chained after, plans.py), else, for a shot made
  before Task 50, a clip it was made from ("parent"), never the failed take a retake was made from.
- comparable(): whether the background checks it at all: it used a NeuralCore character, outfit, product/prop or
  location (an always-on one counts as used), or it continues another shot. Everything else is not checked.

What the user does with a clear problem (Part 4) is kept with the verdict ("answer"): keep it, make it again, or use the
result as the new reference picture of the entry it was compared with (use_as_reference: the old picture is kept as an
entry of its own, never lost). The routes are api/workspace.py's.
"""

import hashlib
import json
import time

from fastapi import HTTPException

from . import aftercare, agent, kit, review
from . import payer as payer_lock
from . import steps as agent_steps
from .db import as_everyone, offload
from .references import safe_name

no = agent_steps.Failed   # a tool's answer that says it did not work (as in api/workspace.py's _planning)

COMPARED = ("character", "outfit", "prop", "background")   # the NeuralCore types a shot can be compared with
SWITCH = "shot_reference_check"   # the console's Guardrails: "Check shots against their references" (on, off)
ANSWERS = ("keep", "retake", "reference")
EARLIER = " (earlier)"   # the name of an entry's old picture, kept when a result becomes its new one


def _uses(settings):
    uses = settings.get("review_refs") if isinstance(settings, dict) else None
    return [u for u in uses if isinstance(u, dict)][:review.MAX_REFERENCES * 2] if isinstance(uses, list) else []


def references(state, user_id, module, item, uses=None):
    """What a result is compared with: [{"label", "path", "name", "type", "asset" or "item"}], at most
    review.MAX_REFERENCES, its own references first, then the module's always-on entries. uses: [{"asset"} or {"id"}],
    the item's own "review_refs" when not given. Only what this person may open in this module."""
    db, found, seen = state.db, [], set()
    settings = _settings(item)
    for use in _uses(settings) if uses is None else uses:
        if isinstance(use.get("asset"), int) and not isinstance(use["asset"], bool) and use["asset"]:
            row = kit.entry_in_module(db, user_id, module, use["asset"])
            if row and row["kind"] in ("image", "video") and ("a", row["id"]) not in seen:
                seen.add(("a", row["id"]))
                found.append({"asset": row["id"], "name": row["name"], "type": row["tag"],
                              "path": state.assets_dir / str(row["user_id"]) / row["filename"]})
        else:
            row = kit.item_in_module(db, user_id, module, use.get("id"))
            if row and row["kind"] in ("image", "video") and row["id"] != item["id"] and ("i", row["id"]) not in seen:
                seen.add(("i", row["id"]))
                found.append({"item": row["id"], "name": row["name"], "type": "item",
                              "path": state.outputs.folder(row["user_id"]) / row["filename"]})
    if module:
        keeper = kit.keeper_of(db, user_id, module)   # whose folder the module's NeuralCore files are in
        for e in kit.always(db, user_id, module):
            if e["kind"] in ("image", "video") and e["made_from"] != item["id"] and ("a", e["id"]) not in seen:
                seen.add(("a", e["id"]))
                found.append({"asset": e["id"], "name": e["name"], "type": e["tag"], "path": state.assets_dir / str(keeper) / e["filename"]})
    found = [f for f in found if f["path"].is_file()]
    found.sort(key=lambda f: f["type"] not in COMPARED)   # what a shot is compared with first, before the cut (stable)
    found = found[:review.MAX_REFERENCES]
    for f in found:
        f["label"] = review.reference_label(f["type"], f["name"])
    return found


def previous(state, user_id, module, item, given=None):
    """The shot a result continues, as a row of generations this person may open in this module, or None. given: an
    item id named by the caller (the panel's "previous"); else the item's "continues", else (a shot made before Task
    50) a clip it was made from, unless it is a retake (its "parent" is then the failed take, not the shot before)."""
    settings = _settings(item)
    wanted = given
    if wanted is None:
        wanted = settings.get("continues")
        shot = settings.get("shot") if isinstance(settings.get("shot"), dict) else {}
        if not isinstance(wanted, int) and int(shot.get("take") or 1) < 2 and not settings.get("auto_retake"):
            wanted = settings.get("parent")
    row = kit.item_in_module(state.db, user_id, module, wanted) if wanted != item["id"] else None
    if row is None or row["kind"] not in ("image", "video"):
        return None
    if given is None and not isinstance(settings.get("continues"), int) and row["kind"] != "video":
        return None   # an older shot's "parent": only a clip it went on from
    return row


def previous_file(state, row):
    """(path, kind) of the shot before, for review.review_item, or None when its file is gone."""
    if row is None:
        return None
    path = state.outputs.folder(row["user_id"]) / row["filename"]
    return (path, row["kind"]) if path.is_file() else None


def comparable(state, user_id, module, item):
    """Whether the background checks this result (Part 3): a picture or clip the agent planned that used a NeuralCore
    character, outfit, product/prop or location (the module's always-on entries count as used), or that continues
    another shot."""
    settings = _settings(item)
    if item.get("kind") not in ("image", "video") or not aftercare.agent_made(settings):
        return False
    if isinstance(settings.get("continues"), int) and previous(state, user_id, module, item) is not None:
        return True
    if isinstance(settings.get("change_of"), int) and kit.item_in_module(state.db, user_id, module, settings["change_of"]):
        return True   # Task 52A: a change's take is compared with the take it changes (its first reference)
    return any(f["type"] in COMPARED for f in references(state, user_id, module, item))


def basis(prompt, found, before):
    """What a verdict was made against, as a short digest: a verdict on the same prompt, references and shot before is
    given again (review_tool); a changed one is checked again."""
    parts = [prompt or ""] + ["{}:{}".format(f.get("asset") or f.get("item"), f["path"].name) for f in found] + [str(before["id"]) if before else ""]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def compared(found, before):
    """What a verdict keeps of what it was compared with, for the note under the shot (the reference beside the frame)."""
    shown = [{k: f[k] for k in ("asset", "item", "name", "type") if k in f} for f in found]
    return {"compared": shown, "previous": before["id"] if before else None}


def _prompt_of(item):
    """The prompt a result was made from (its settings' "prompt")."""
    return str(_settings(item).get("prompt") or "")


def _settings(item):
    try:
        found = json.loads(item.get("settings") or "{}") if isinstance(item.get("settings"), str) else item.get("settings") or {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


async def review_now(state, user_id, module, item, prompt="", model=None, uses=None, given=None):
    """Review a result against its references and the shot before. Returns the verdict, kept with the item with what
    it was compared with and its basis. The background calls it inside its own aftercare.once; everyone else: check."""
    found = await offload(references, state, user_id, module, item, uses)
    before = await offload(previous, state, user_id, module, item, given)
    prompt = prompt or _prompt_of(item)
    extra = dict(compared(found, before), basis=basis(prompt, found, before))
    return await review.review_item(state, user_id, item, prompt, [(f["label"], f["path"]) for f in found],
                                    previous_file(state, before), model=model, extra=extra)


async def check(state, user_id, module, item, prompt="", model=None, uses=None, given=None):
    """review_now, once for an item at a time: a check already running for it (the background's) is waited for."""
    return await aftercare.once(item["id"], review_now(state, user_id, module, item, prompt, model, uses, given))


async def agent_review(state, user, body):
    """Have the agent look at a picture or clip it made and check it against its prompt, its reference pictures and
    the shot before. Body: {"item", "prompt"?, "uses"?: [{"id"} or {"asset"}], "previous"?: item id, "retake"?: bool}.
    Returns {"verdict", "retake"}: a failed result comes with a retake, priced but not queued, unless "retake" is false.
    Nothing is charged: a retake is queued only when the user approves it. A verdict kept already (the background's,
    or an earlier one) is given again: the panel's "Make again" asks for its priced retake only."""
    from .api.workspace import _made_here, _retake, _retake_refused
    item = await offload(_made_here, state, user, body.get("item"))
    module = item["project_id"] or 0   # what it is checked against is of its own module, never another's
    await payer_lock.use(state, user, module)   # the review is a call to Claude: for the module's payer
    uses = [u for u in body["uses"][:review.MAX_REFERENCES * 2] if isinstance(u, dict)] if isinstance(body.get("uses"), list) else None
    given = body.get("previous") if isinstance(body.get("previous"), int) and not isinstance(body.get("previous"), bool) else None
    before = await offload(previous, state, user["id"], module, item, given)
    kept = review.load(item)
    if kept and (kept.get("by") == "auto" or kept.get("basis")):   # checked once it was made, or by the agent: not again
        verdict = kept
    else:
        try:
            verdict = await check(state, user["id"], module, item, str(body.get("prompt") or "")[:4000], uses=uses, given=given)
        except (review.ReviewError, agent.AgentError) as error:
            raise HTTPException(400, str(error))
    if verdict.get("retake_job"):   # made again by itself before Task 50 (an old verdict): shown as it was
        return {"verdict": verdict, "retake": None, "retaken": {"job": verdict["retake_job"], "credits": verdict.get("retake_credits") or 0}}
    retake = await _retake(state, user, item, verdict, before) if body.get("retake", True) and not verdict["passed"] else None
    refused = await _retake_refused(state, item) if retake is None and not verdict["passed"] else None
    return {"verdict": verdict, "retake": retake, **({"retake_refused": refused} if refused else {})}


async def review_tool(state, user, project, call, model, noted_ok):
    """The agent's "review" tool: the checks of a result, against its references and the shot before. A verdict kept
    already on the same prompt, references and shot before (or the background's, being made now) is given again, free;
    "fresh" asks for a new one."""
    row = await offload(kit.item_in_module, state.db, user["id"], project, call.get("item"))
    if row is None:
        return no(await offload(kit.refusal, state.db, user["id"], call.get("item"), "No such item."))
    kept = review.load(row)
    verdict = None
    if kept and call.get("fresh") is not True and row["id"] not in aftercare.running:
        found = await offload(references, state, user["id"], project, row)
        before = await offload(previous, state, user["id"], project, row)
        same = kept.get("basis") == basis(_prompt_of(row), found, before)
        if same or (kept.get("by") == "auto" and not kept.get("basis")):   # an older background verdict: made with them too
            verdict = kept
    if verdict is None:
        try:
            verdict = await check(state, user["id"], project, row, model=model)
        except (review.ReviewError, agent.AgentError) as error:
            return no("It could not be reviewed: {}".format(error))
    noted_ok("look", "Checked “{}”".format(row["name"]))
    return review.summary(verdict)


# ---------------------------------------------------------------- what the user does with a clear problem (Part 4)

def answer(db, user_id, item, word):
    """Keep the user's answer to a clear problem with the verdict ({"word", "at", "by"}): "keep" (the note goes away for
    good), "retake" (made again, priced, on their click), "reference" (use_as_reference). Returns the verdict, or None
    when the item has no failed verdict to answer."""
    kept = review.load(item)
    if word not in ANSWERS or not kept or kept.get("passed") is not False or kept.get("answer"):
        return None   # nothing to answer, or answered already (a note is answered once)
    kept["answer"] = {"word": word, "at": time.time(), "by": int(user_id)}
    with as_everyone():   # the row of who made it (a member of the same module, as the caller checked)
        db.run("UPDATE generations SET review = ? WHERE id = ? AND user_id = ?", (json.dumps(kept), item["id"], item["user_id"]))
    return kept


def use_as_reference(state, user_id, module, item, asset_id):
    """Make a picture result the new picture of the NeuralCore entry it was compared with (after the user said yes).
    The old picture is kept as an entry of its own ("<name> (earlier)", not always on), never lost. Returns the entry's
    id. ValueError in words for people when it can't be done."""
    db = state.db
    kept = review.load(item)
    if kept and kept.get("answer"):
        raise ValueError("That note was answered already.")
    shown = {c.get("asset") for c in (kept or {}).get("compared") or [] if isinstance(c, dict)}
    if item["kind"] != "image":
        raise ValueError("Only a picture can become a reference picture.")
    if not isinstance(asset_id, int) or isinstance(asset_id, bool) or asset_id not in shown:
        raise ValueError("That entry is not what this result was compared with.")
    entry = kit.entry_in_module(db, user_id, module, asset_id)
    if entry is None:
        raise ValueError("That NeuralCore entry is gone.")
    source = state.outputs.folder(item["user_id"]) / item["filename"]
    if not source.is_file():
        raise ValueError("The file of {} is missing from storage.".format(item["name"]))
    keeper = entry["user_id"]   # the module's NeuralCore is kept under its owner (kit.keeper_of)
    folder = state.assets_dir / str(keeper)
    data = source.read_bytes()
    stored = "made_{}_{}".format(item["id"], safe_name(source.name))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / stored).write_bytes(data)
    with as_everyone():
        position = (db.one("SELECT COALESCE(MAX(position), 0) + 1 AS n FROM assets WHERE user_id = ? AND project_id = ?", (keeper, module)) or {}).get("n") or 0
        earlier = db.run("INSERT INTO assets (user_id, name, tag, kind, filename, size, created, origin, project_id, about, use_note, "
                         "made_from, always, position, named, facts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 1, ?)",
                         (keeper, kit.clean_name(entry["name"][:kit.NAME_CHARS - len(EARLIER)] + EARLIER), entry["tag"], entry["kind"],
                          entry["filename"], entry["size"], entry["created"], "earlier", module, entry["about"] or "",
                          entry["use_note"] or "", entry["made_from"], position, entry.get("facts")))
        # what it shows, its facts (a project asset copy's fingerprint among them) and its use stay: the same thing,
        # a truer picture of it; a module's copy then sees a changed file and asks before an Update
        db.run("UPDATE assets SET kind = 'image', filename = ?, size = ?, made_from = ?, created = ? WHERE id = ?",
               (stored, len(data), item["id"], time.time(), entry["id"]))
    from . import project_assets
    project_assets.bump(db, entry["id"])   # a project's asset with a new picture: its modules are offered Update
    return {"entry": entry["id"], "earlier": earlier}

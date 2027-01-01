"""What happens once a shot the agent planned is made: it is checked straight away, with the agent panel open or not.

A job the agent planned carries a "shot" in its settings (workspace.py gives every planned generation one). When it is
done (jobs.JobManager.finished, see install) its result is checked in the background WAIT seconds later, while the
rest of its batch is still being made (the panel asks about what the checks found once every shot is checked, so a
batch is still dealt with together; it no longer waits for the last shot before the first is looked at):

- a picture or a clip is reviewed by the agent's model (review.review_item) only when it can be compared (Task 50,
  shot_check.comparable): it used a NeuralCore character, outfit, product/prop or location (an always-on entry counts),
  or it continues another shot. It is compared with those references and the last frame of that shot. The console's
  Guardrails switch "Check shots against their references" (shot_check.SWITCH, on by default) turns it off. Nothing
  waits on it: a check that fails or takes longer than CHECK_SECONDS changes nothing and says nothing;
- a sound (music, a voice track) is measured (review.review_sound): its length against what was asked, its loudness,
  its silences.

The verdict is kept with the item (generations.review), where the agent panel, NeuralCore and the agent's next plan
read it. An agent panel that asks for the same check meanwhile waits for this one (once): it is made once. Reviews are not charged (as on the panel); measuring costs nothing.

The automatic check never makes anything again (Task 50): a failed shot gets a note under it in the chat, and is made
again only when the user presses "Make again" (its priced retake). "Retry a failed shot once by itself" (retry_on, a
switch hidden since November) is no longer read here, whatever is saved; retake_now is what such a retake was. A
failed take 2 is marked "twice", so the agent tells the user what the model cannot do and offers another way.
"""

import asyncio
import json

from . import review
from .db import as_everyone, offload

WAIT = 3               # seconds after a job is done before the background looks at its result (its item is filed)
CHECK_SECONDS = 240    # the longest a background check of a picture or a clip may take; past it, it is dropped
# The kinds the background check looks at. Pictures only, by the user's choice (30 December, option a): a clip's check
# (2 of 4 right clips called a clear problem in the check set) stays off until Tasks 51/52; the agent's own "review"
# tool still checks a clip when asked.
CHECKED = ("image",)
AT_ONCE = 2            # background checks of pictures and clips at the same time, so they never crowd the agent's turns
_turns = {}            # the semaphore for AT_ONCE, one for each event loop (tests run several)
RETRY_KEY = "agent_retry_once.{}"   # a user's "Retry a failed shot once by itself", in the settings table
REVIEWED = ("image", "video", "audio")
running = {}           # item id -> the task reviewing it now, so the panel and the background never review it twice at once


def retry_on(db, user_id):
    """Whether this user lets a failed shot be made again once without asking. Off unless they turned it on."""
    return db.setting(RETRY_KEY.format(int(user_id)), "0") == "1"


def set_retry(db, user_id, on):
    db.set_setting(RETRY_KEY.format(int(user_id)), "1" if on else "0")


def agent_made(settings):
    """Whether a job's settings are those of a step the agent planned."""
    return isinstance(settings, dict) and isinstance(settings.get("shot"), dict) and bool(settings["shot"].get("id"))


def install(state):
    """Check every finished job the agent planned, from now on (main.py calls this once the job manager is made)."""
    def finished(job, status):
        if status != "done" or not agent_made(job.get("settings")):
            return
        task = asyncio.get_running_loop().create_task(_quietly(after(state, dict(job))))
        state.jobs.working_after = getattr(state.jobs, "working_after", set())
        state.jobs.working_after.add(task)   # kept until done: a task nobody holds may be collected half-way
        task.add_done_callback(state.jobs.working_after.discard)
    state.jobs.finished.append(finished)


async def _quietly(work):
    try:
        await work
    except asyncio.CancelledError:
        raise
    except Exception as error:   # a check that fails leaves the result as it is: the user still has it
        print("A finished shot could not be checked: {}".format(error))


async def once(item_id, work):
    """Run `work` (a coroutine giving a verdict) for an item, or wait for the one already running for it."""
    task = running.get(item_id)
    if task is None:
        task = running[item_id] = asyncio.ensure_future(work)
        task.add_done_callback(lambda _: running.pop(item_id, None))
    else:
        work.close()
    return await asyncio.shield(task)


async def after(state, job, wait=None):
    """Check the result of one finished job the agent planned, unless it is checked already or can't be compared.
    Never makes it again. Returns the verdict, or None when there was nothing to check."""
    await asyncio.sleep(WAIT if wait is None else wait)
    user_id = job["user_id"]
    # Claude's review runs for the job's saved payer, whose job was charged (payer.py: no balance asked again); a job
    # with none (made before organizations) has none, and its review is refused on a paid API key.
    from . import claude
    from .credits import Payer
    claude.PAYER.set(Payer(job["org_id"], user_id, job.get("project_id"), prepaid=True) if job.get("org_id") else None)
    with as_everyone():   # outside any request: every statement names the user itself
        rows = await state.db.aall("SELECT * FROM generations WHERE job_id = ? AND user_id = ? ORDER BY id", (job["id"], user_id))
        item = next((r for r in rows if r["kind"] in REVIEWED), None)
        if item is None or review.load(item):
            return None
        settings = job["settings"] if isinstance(job.get("settings"), dict) else json.loads(item["settings"] or "{}")
        if item["kind"] == "audio":
            asked = job.get("seconds_requested")
            return await once(item["id"], _sound(state, user_id, item, asked if isinstance(asked, (int, float)) and asked > 0 else None))
        from . import guardrails, shot_check
        module = item["project_id"] or 0
        if await offload(guardrails.choice, state.db, shot_check.SWITCH) == "off":
            return None
        # Task 51B: Draft checks nothing, Final every picture and clip, Standard a picture that can be compared
        made_as = settings.get("making") if isinstance(settings, dict) else None
        changed = isinstance(settings, dict) and isinstance(settings.get("change_of"), int)   # Task 52A: a change's take, clip too
        if made_as == "draft" or (item["kind"] not in CHECKED and made_as != "final" and not changed):
            return None
        if made_as != "final" and not await offload(shot_check.comparable, state, user_id, module, item):
            return None   # nothing to compare it with: not checked (the user's choice, 29 December)
        verdict = await once(item["id"], _picture(state, user_id, module, item))
        if verdict and not verdict["passed"] and take_of(settings) >= 2:   # a second failure: the agent offers another way
            verdict = await offload(keep, state, user_id, item, dict(verdict, twice=True))
        return verdict


async def _sound(state, user_id, item, asked):
    verdict = await review.review_sound(state, user_id, item, asked)
    return keep(state, user_id, item, dict(verdict, by="auto"))


async def _picture(state, user_id, module, item):
    """The background's check of a picture or a clip (shot_check.check), AT_ONCE at a time, within CHECK_SECONDS."""
    from . import shot_check
    loop = asyncio.get_running_loop()
    turns = _turns.get(loop)
    if turns is None:
        _turns.clear()   # a loop gone (a test's): its semaphore with it
        turns = _turns[loop] = asyncio.Semaphore(AT_ONCE)

    async def in_turn():   # the wait for a free turn counts in the time limit: a check never waits for long
        async with turns:
            return await shot_check.review_now(state, user_id, module, item)
    verdict = await asyncio.wait_for(in_turn(), CHECK_SECONDS)
    verdict = await offload(keep, state, user_id, item, dict(verdict, by="auto"))
    notify = getattr(state, "notify", None)
    if notify is not None:   # the open agent panel reads the verdict now (a clear problem shows a note under the shot)
        notify(user_id, library_changed=True)
    return verdict


def keep(state, user_id, item, verdict):
    state.db.run("UPDATE generations SET review = ? WHERE id = ? AND user_id = ?", (json.dumps(verdict), item["id"], user_id))
    return verdict


def take_of(settings):
    shot = settings.get("shot") if isinstance(settings.get("shot"), dict) else {}
    return shot.get("take") if isinstance(shot.get("take"), int) else 1


async def retake_now(state, user_id, item, verdict):
    """Queue the retake of a failed item at once, charged like any render. The automatic check no longer calls it
    (Task 50: nothing is made again without the user's click). Returns {"retake_job", "retake_credits"}, or
    {"retake_not_made": why}."""
    from fastapi import HTTPException
    from .api.studio import price
    from .api.workspace import _retake
    from .comfy import workflows
    from . import sharing
    if item["project_id"]:   # the same rule as every route that makes something: an organization's project, a creator or more
        if not await offload(sharing.in_org_project, state.db, item["project_id"]):
            return {"retake_not_made": sharing.OLDER}
        if not await offload(sharing.may_make, state.db, user_id, item["project_id"]):
            return {"retake_not_made": "you can no longer make things in this project"}
    planned = await _retake(state, {"id": user_id}, item, verdict, None)
    if planned is None:
        from .api.workspace import _retake_refused
        return {"retake_not_made": await _retake_refused(state, item) or "the review gave no new prompt, or the workflow is gone"}
    settings = dict(planned["settings"], prompt=planned["prompt"], auto_retake=True)
    from . import approval   # Task 57B: an automatic fix never makes an approved shot again (no one said yes to it)
    hit = await offload(approval.remake_hit, state.db, item["project_id"], settings, settings.get("workflow"))
    if hit is not None:
        return {"retake_not_made": approval.refused_words(hit)}
    try:
        wf = await state.catalog.load(settings["workflow"])
        schema = workflows.describe(wf)
        quote = await price(state, wf, settings, user_id)
        # paid by the project's organization, for this person, with their limits: as any render (credits.charge)
        payer = await offload(state.credits.payer_for, {"id": user_id}, item["project_id"])
        ctx = workflows.context(schema, settings)
        workflows.job_facts(schema, settings, ctx)   # what the info panel shows: the options that apply to this take
        job_id = await offload(state.jobs.add, user_id, settings["name"], wf["id"], settings, workflows.summary(schema, ctx),
                                quote["minutes"] * 60 if quote["minutes"] else None, quote["credits"], item["project_id"], quote["seconds"],
                                payer=payer, note="Retake")
    except (HTTPException, workflows.WorkflowError, ValueError, KeyError) as error:
        return {"retake_not_made": str(getattr(error, "detail", None) or error)}
    state.notify(user_id, job=job_id)   # Task 47: that one job (jobs.add told the whole list already)
    return {"retake_job": job_id, "retake_credits": quote["credits"]}

"""The agent's plans, run by the server (plans.py, docs/r1-plan-runner-design.md): stored when the agent makes one,
approved (its price reserved at once), stopped, resumed, and the take a shot's finished cut uses."""

import json

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from .. import agent_stop, preferences, user_skills
from .deps import costly, current_user, limited
from ..db import offload

router = APIRouter(prefix="/api")
UNAPPROVED = "This uses a skill that isn't approved yet: the plan waits for your Approve."


def _runner(request: Request):
    return request.app.state.plans


@router.post("/agent/plans", dependencies=[costly("plan")])
async def create_plan(body: dict, request: Request, user: dict = Depends(current_user)):
    """{steps, name?, tab?, project_id?}: the steps as the agent's plan gives them. Priced; nothing is charged."""
    return await _runner(request).create(user, body)


@router.get("/agent/plans")
async def list_plans(request: Request, tab: str = "", project: int | None = None, user: dict = Depends(current_user)):
    return {"plans": await offload(_runner(request).listing, user, tab, project)}


@router.get("/agent/plans/{plan_id}")
async def get_plan(plan_id: int, request: Request, user: dict = Depends(current_user)):
    runner = _runner(request)
    return runner.shown(await offload(runner.get, user, plan_id))


@router.post("/agent/plans/{plan_id}/approve", dependencies=[costly("plan")])
async def approve_plan(plan_id: int, request: Request, body: dict | None = Body(None), user: dict = Depends(current_user)):
    """Reserve the plan's price and run it. Approving twice charges once. {"auto": true}: the page approves it by itself,
    without the user's Approve, which their permission (GET /api/agent/preferences) must allow for every step's kind.
    Never while a skill the user uploaded, which no admin has read, has been in the plan's conversation (user_skills.py):
    the server reads that from its own mark of the conversation, kept where the agent can't change it, whatever the
    permission says, for every plan of that conversation until a new chat. {"shown": n}: the price the card showed;
    the plan is priced again here and refused (409) if that is more, never charged above what was seen."""
    if body and body.get("auto") is True:
        row = await offload(_runner(request).get, user, plan_id)
        conversation = user_skills.run_of("", row["tab"], row["project_id"])
        if await offload(user_skills.used, request.app.state.db, user["id"], conversation, row["project_id"]):
            raise HTTPException(403, UNAPPROVED)
        kinds = {str(step.get("kind") or "") for step in json.loads(row["steps"]) if isinstance(step, dict)}
        if not preferences.runs_without_approve(await offload(preferences.agent, request.app.state.db, user["id"]), kinds):
            raise HTTPException(403, "This plan waits for your Approve: your permission asks before it runs.")
    # {"shown": the total the card showed}: never charged more than that (409 "The price increased…", priced again)
    shown = body.get("shown") if body else None
    maximum = shown if isinstance(shown, (int, float)) and not isinstance(shown, bool) and shown >= 0 else None
    return await _runner(request).approve(user, plan_id, maximum=maximum)


@router.post("/agent/plans/{plan_id}/stop")
async def stop_plan(plan_id: int, request: Request, user: dict = Depends(current_user)):
    return await offload(_runner(request).stop, user, plan_id)


@router.get("/agent/plans/{plan_id}/redo")
async def redo_plan(plan_id: int, request: Request, user: dict = Depends(current_user)):
    """What resuming a stopped or failed plan would make again, why each was not made, what is changed so it can be,
    and the price: shown for approval before /resume. Nothing is charged or queued."""
    return await _runner(request).redo(user, plan_id)


@router.post("/agent/plans/{plan_id}/resume", dependencies=[costly("plan")])
async def resume_plan(plan_id: int, request: Request, user: dict = Depends(current_user)):
    """A stopped or failed plan goes on: what is left is priced, reserved and run."""
    return await _runner(request).approve(user, plan_id, again=True)


@router.post("/agent/plans/{plan_id}/choose")
async def choose_take(plan_id: int, body: dict, request: Request, user: dict = Depends(current_user)):
    """{step, item}: the take of a shot step the finished cut uses."""
    step, item = body.get("step"), body.get("item")
    if item is not None and not isinstance(item, int):
        raise HTTPException(400, "A take is a library item's id.")
    return await offload(_runner(request).choose, user, plan_id, step, item)


@router.post("/agent/stop", dependencies=[limited("agent-stop", 60, 60)])
async def stop_all(body: dict, request: Request, user: dict = Depends(current_user)):
    """The agent's Stop (Task 42): {"plans": [ids], "jobs": [ids]}, the person's own only (404 for any other). The plans
    stop queueing, then their waiting and running jobs and the jobs named (retakes) are cancelled; a paid clip already
    sent is made, charged and filed, never let go here. Answers one entry per shot: name, job, outcome, credits
    (agent_stop.py). Twice, or from two tabs: the same answer, credits returned once."""
    return await offload(agent_stop.stop, request.app.state, user, body.get("plans", []), body.get("jobs", []), body.get("since"))


@router.post("/agent/stop/report", dependencies=[limited("agent-stop-report", 120, 60)])
async def stop_report(body: dict, request: Request, user: dict = Depends(current_user)):
    """The same answer as the Stop, read again (nothing is stopped): {"plans", "jobs", "at": the Stop's time}. The
    chat's summary is corrected with it when the last jobs end."""
    return await offload(agent_stop.report, request.app.state, user, body.get("plans", []), body.get("jobs", []), body.get("at"))

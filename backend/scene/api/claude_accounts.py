"""Admin controls for the single Studio Claude login."""

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, claude, claude_accounts, claude_connection, claude_takeover, health
from ..db import offload
from . import providers as providers_api
from .deps import admin_user

router = APIRouter(prefix="/api/admin/claude-connection/accounts", tags=["admin"])


async def _shown(state, account, fresh=False):
    """One account as the console lists it: never its key or folder."""
    found = {"id": account["id"], "kind": account["kind"], "label": account["label"], "active": account["active"],
             "status": account["status"], "last_error": account["last_error"], "fixed": account["fixed"],
             "limit": account["limit"], "priority": account["priority"],
             "email": account["email"], "last4": account["last4"], "plan": str(account["info"].get("plan") or ""),
             "chats": await offload(claude_accounts.chats_using, state.db, account["id"]) if account["id"] > 0 else 0,
             "running": claude.running_on(account), "cooldown_until": account.get("rest_until") or account["cooldown_until"],
             "resting": claude_takeover.resting(account), "rest_reason": account.get("rest_reason") or "",
             "signing_in": bool(claude_connection.login_waiting(account)) if account["kind"] == claude.SUBSCRIPTION else False}
    if account["kind"] == claude.SUBSCRIPTION:
        said = await claude_connection.status(fresh, state.db, account)
        found.update(signed_in=said["signed_in"], detail=said["detail"], session=said["session"], week=said["week"])
        found.update(email=said["account"] or "", plan=said["plan"] or "")
        if fresh and said["signed_in"] is not None:
            await offload(claude_accounts.mark_status, state.db, account["id"], "ok" if said["signed_in"] else "invalid",
                          "" if said["signed_in"] else said["detail"])
    return found


async def _listing(state, fresh=False):
    accounts = await offload(claude_accounts.every, state.db, state.settings)
    return {"accounts": [await _shown(state, a, fresh) for a in accounts],
            "parallel": claude.PARALLEL, "running": claude.RUNNING["answering"]}


async def _changed(state):
    health.forget(state, "model")
    await providers_api._changed(state, "claude_local")


def _account(state, account_id):
    found = claude_accounts.by_id(state.db, state.settings, account_id)
    if found is None:
        raise HTTPException(404, "There is no such Claude account.")
    return found


@router.get("")
async def list_accounts(request: Request, fresh: bool = False, user: dict = Depends(admin_user)):
    return await _listing(request.app.state, fresh)


@router.post("/{account_id}/check")
async def check_account(account_id: int, request: Request, user: dict = Depends(admin_user)):
    """Ask again now: a subscription's sign-in (`claude auth status` in its folder), a key with Anthropic."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    shown = await _shown(state, account, fresh=True)
    if account["id"] > 0:   # checked by hand: it is tried again at once, resting or not (claude_takeover.rest)
        await offload(claude_takeover.wake, state.db, account["id"])
    health.forget(state, "model")
    return dict(await _listing(state), checked=shown)


@router.patch("/{account_id}")
async def change_account(account_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Switch the Studio connection on or off."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    if account["fixed"]:
        raise HTTPException(400, "This key is set by the environment variable SCENE_ANTHROPIC_API_KEY: change it there.")
    if "owner_id" in body:
        raise HTTPException(400, "Studio has no per-user Claude assignments.")
    try:
        changes = {k: v for k, v in body.items() if k in ("active", "max_concurrent")}
        said = await offload(claude_accounts.change_subscription, state.db, account_id, changes)
    except (ValueError, LookupError) as error:
        raise HTTPException(400, str(error))
    if said:
        await offload(audit.record, request, user, "Changed a Claude account", account["label"], "; ".join(said))
    await _changed(state)
    return await _listing(state)


@router.post("/{account_id}/signin")
async def start_signin_again(account_id: int, request: Request, user: dict = Depends(admin_user)):
    """Sign a subscription in again, in its own folder: {"link"}. Other accounts are not touched."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    if account["kind"] != claude.SUBSCRIPTION:
        raise HTTPException(400, "An API key has no sign-in.")
    try:
        found = await claude_connection.login_start(account)
    except claude.Failed as error:
        raise HTTPException(502, str(error))
    await offload(audit.record, request, user, "Started signing a Claude subscription in", account["label"], "")
    return found


@router.post("/{account_id}/signin/code")
async def finish_signin_again(account_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """Complete sign-in inside the Studio profile."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    try:
        said = await claude_connection.login_code((body or {}).get("code"), account)
    except ValueError as error:
        raise HTTPException(400, str(error))
    except claude.Failed as error:
        raise HTTPException(409, str(error))
    await offload(claude_takeover.wake, state.db, account_id)
    await offload(audit.record, request, user, "Signed a Claude subscription in", account["label"], said["account"])
    await _changed(state)
    return await _listing(state)


@router.post("/{account_id}/signout")
async def sign_out(account_id: int, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    account = await offload(_account, state, account_id)
    if account["kind"] != claude.SUBSCRIPTION:
        raise HTTPException(400, "An API key has no sign-in: switch it off or remove it.")
    try:
        await claude_connection.logout(account)
    except claude.Failed as error:
        raise HTTPException(502, str(error))
    await offload(claude_accounts.mark_status, state.db, account_id, "invalid", "Signed out from the console.")
    await offload(audit.record, request, user, "Signed a Claude subscription out", account["label"], "")
    await _changed(state)
    return await _listing(state)

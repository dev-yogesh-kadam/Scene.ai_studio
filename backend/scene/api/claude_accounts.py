"""The console's list of the agent's Claude accounts (Servers & APIs → Providers; claude_accounts.py): Claude
subscriptions signed in on this PC and Anthropic API keys. Admins only (the "claude-connection" area, staff.ADMIN_ONLY).
Every change is written to the audit log; a key, a token or a sign-in code never is, nor goes back to a page."""

import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, claude, claude_accounts, claude_connection, claude_takeover, health
from ..db import as_everyone, offload
from ..providers import registry
from . import providers as providers_api
from .deps import admin_user

router = APIRouter(prefix="/api/admin/claude-connection/accounts", tags=["admin"])
OWNERS_MOST = 500   # Studio users offered as owners


async def _shown(state, account, fresh=False):
    """One account as the console lists it: never its key or folder."""
    found = {"id": account["id"], "kind": account["kind"], "label": account["label"], "active": account["active"],
             "status": account["status"], "last_error": account["last_error"], "fixed": account["fixed"],
             "shared": account["info"].get("shared") is True, "owner_id": account["owner_id"], "limit": account["limit"], "priority": account["priority"],
             "email": account["email"], "last4": account["last4"], "plan": str(account["info"].get("plan") or ""),
             "chats": await offload(claude_accounts.chats_using, state.db, account["id"]) if account["id"] > 0 else 0,
             "running": claude.running_on(account), "cooldown_until": account.get("rest_until") or account["cooldown_until"],
             "resting": claude_takeover.resting(account), "rest_reason": account.get("rest_reason") or "",
             "signing_in": bool(claude_connection.login_waiting(account)) if account["kind"] == claude.SUBSCRIPTION else False}
    if account["kind"] == claude.SUBSCRIPTION:
        said = await claude_connection.status(fresh, state.db, account)
        found.update(signed_in=said["signed_in"], detail=said["detail"], session=said["session"], week=said["week"])
        if said["account"]:
            if said["account"] != account["email"]:   # the first account had none: kept, so it is never added twice
                await offload(claude_accounts.signed_in_as, state.db, account["id"], said["account"], said["plan"])
            found["email"], found["plan"] = said["account"], said["plan"] or found["plan"]
        if fresh and said["signed_in"] is not None:
            await offload(claude_accounts.mark_status, state.db, account["id"], "ok" if said["signed_in"] else "invalid",
                          "" if said["signed_in"] else said["detail"])
    elif fresh:
        said = await claude_connection.status(True, state.db, account)
        found.update(detail=said["detail"])
        if said["key_works"] is not None and account["id"] > 0:
            await offload(registry.mark, state.db, account["id"], status="ok" if said["key_works"] else "invalid",
                          error="" if said["key_works"] else said["detail"])
    return found


def _owners(db):
    with as_everyone():
        return db.all("SELECT id, name, email, role FROM users WHERE disabled = 0 ORDER BY (role = 'admin') DESC, name LIMIT ?",
                      (OWNERS_MOST,))


async def _listing(state, fresh=False):
    accounts = await offload(claude_accounts.every, state.db, state.settings)
    shown = await asyncio.gather(*(_shown(state, a, fresh) for a in accounts))
    budgets = await offload(claude_takeover.budgets, state.db)
    for found in shown:   # an API key's monthly budget for the agent (takeover), this month's spend: estimates
        if found["kind"] == claude.KEY:
            found["budget"] = budgets.get(found["id"])
    return {"supports_sharing": True, "accounts": list(shown), "owners": await offload(_owners, state.db), "parallel": claude.PARALLEL,
            "running": claude.RUNNING["answering"], "subscriptions_off": claude_accounts.subscriptions_off(state.settings),
            "takeover": await offload(claude_takeover.settings_of, state.db)}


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


@router.put("/takeover")
async def change_takeover(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Takeover (claude_takeover.py): {"mode": "auto" | "ask", "return_home": bool}."""
    state = request.app.state
    try:
        said = await offload(claude_takeover.save_settings, state.db, {k: v for k, v in (body or {}).items() if k in ("mode", "return_home")})
    except ValueError as error:
        raise HTTPException(400, str(error))
    if said:
        await offload(audit.record, request, user, "Changed the Claude takeover", "", "; ".join(said))
    return await _listing(state)


@router.put("/{account_id}/budget")
async def change_budget(account_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """An API key's monthly budget for the agent, in US dollars: {"monthly_usd": 50}, or null to remove it (the key then
    never takes over a chat). Takeover is off for a key until it has one."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    if account["kind"] != claude.KEY:
        raise HTTPException(400, "A subscription has no budget: only an API key is billed per use.")
    if account["fixed"] or account["id"] <= 0:
        raise HTTPException(400, "This key is set by the environment variable SCENE_ANTHROPIC_API_KEY: add it in the console to give it a budget.")
    try:
        amount = await offload(claude_takeover.set_budget, state.db, account_id, (body or {}).get("monthly_usd"))
    except ValueError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Changed a Claude key's monthly budget", account["label"],
                  "${:,.2f} a month".format(amount) if amount else "removed (it no longer takes over)")
    health.forget(state, "model")
    return await _listing(state)


# ---------------------------------------------------------------- adding a subscription: the sign-in link, then the code

@router.post("/signin")
async def start_new_signin(request: Request, user: dict = Depends(admin_user)):
    """A new Claude subscription: `claude auth login` in a folder of its own, made private. Answers {"pending", "link"}."""
    state = request.app.state
    pending, folder = claude_accounts.pending_folder(state.settings)
    await asyncio.to_thread(claude_accounts.make_private, folder)
    try:
        found = await claude_connection.login_start(str(folder))
    except claude.Failed as error:
        raise HTTPException(502, str(error))
    await offload(audit.record, request, user, "Started adding a Claude subscription", "", "")
    return {"pending": pending, "link": found["link"]}


@router.post("/signin/code")
async def finish_new_signin(body: dict, request: Request, user: dict = Depends(admin_user)):
    """The code claude.com showed, for a new subscription: {"pending", "code", "label", "owner_id"}. The same Claude
    account twice is refused."""
    state = request.app.state
    try:
        pending, folder = claude_accounts.pending_folder(state.settings, (body or {}).get("pending"))
        said = await claude_connection.login_code((body or {}).get("code"), str(folder))
        account_id = await offload(claude_accounts.add_subscription, state.db, state.settings, pending, said["account"],
                                   said["plan"], body.get("label"), body.get("owner_id"))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except claude.Failed as error:
        raise HTTPException(409, str(error))
    await offload(audit.record, request, user, "Added a Claude subscription", said["account"], "id {}, plan {}".format(account_id, said["plan"] or "?"))
    await _changed(state)
    return dict(await _listing(state), added=account_id)


@router.delete("/signin")
async def cancel_new_signin(request: Request, pending: str = "", user: dict = Depends(admin_user)):
    state = request.app.state
    try:
        _, folder = claude_accounts.pending_folder(state.settings, pending)
    except ValueError as error:
        raise HTTPException(400, str(error))
    await claude_connection.login_cancel(str(folder))
    await asyncio.to_thread(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
    return {}


# ---------------------------------------------------------------- one account

@router.post("/keys")
async def add_api_key(body: dict, request: Request, user: dict = Depends(admin_user)):
    """An Anthropic API key, checked with Anthropic first (as the Providers list adds one): {"secret", "label"}."""
    state = request.app.state
    anthropic = next((r for r in await offload(registry.providers, state.db) if r["kind"] == "anthropic"), None)
    if anthropic is None:
        raise HTTPException(400, "There is no Anthropic provider.")
    answered = await providers_api.add_key(dict(body or {}, provider_id=anthropic["id"]), request, user)
    return dict(await _listing(state), check=answered.get("check"), saved=answered.get("saved"))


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
    """Rename, switch on or off, its calls at once; a subscription's owner: {"label", "active", "max_concurrent", "owner_id"}."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    if account["fixed"]:
        raise HTTPException(400, "This key is set by the environment variable SCENE_ANTHROPIC_API_KEY: change it there.")
    body = {k: v for k, v in (body or {}).items() if k in ("label", "active", "max_concurrent", "owner_id")}
    try:
        if account["kind"] == claude.SUBSCRIPTION:
            said = await offload(claude_accounts.change_subscription, state.db, account_id, body)
        else:
            if "owner_id" in body:
                raise HTTPException(400, "An API key has no owner: anyone's chats may use it.")
            before = await offload(registry.key, state.db, account_id)
            after = await offload(registry.change_key, state.db, account_id, body)
            said = ["{}: {}".format(k, after[k]) for k in body if after[k] != before[k]]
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
    """The code for a subscription signing in again. It must be the same Claude account (its email), unless it had none."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    try:
        said = await claude_connection.login_code((body or {}).get("code"), account)
    except ValueError as error:
        raise HTTPException(400, str(error))
    except claude.Failed as error:
        raise HTTPException(409, str(error))
    taken = await offload(claude_accounts.email_taken, state.db, said["account"])
    if taken and taken != account["label"]:
        await claude_connection.logout(account)
        raise HTTPException(409, "{} is added already, as {}: this account was signed out again.".format(said["account"], taken))
    await offload(claude_accounts.signed_in_as, state.db, account_id, said["account"], said["plan"])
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


@router.delete("/{account_id}")
async def remove_account(account_id: int, request: Request, confirm: bool = False, user: dict = Depends(admin_user)):
    """Remove an account. One that chats use is removed only with `confirm`, after the console has said how many:
    without it, 409 {"detail", "chats"}. Those chats move to their person's default with their next message."""
    state = request.app.state
    account = await offload(_account, state, account_id)
    if account["fixed"]:
        raise HTTPException(400, "This key is set by the environment variable SCENE_ANTHROPIC_API_KEY: remove it there.")
    chats = await offload(claude_accounts.chats_using, state.db, account_id)
    if chats and not confirm:
        raise HTTPException(409, "{} chat{} use{} {}. Remove it anyway? They go on with their person's default account, in a "
                                 "new session.".format(chats, "" if chats == 1 else "s", "s" if chats == 1 else "", account["label"]))
    try:
        if account["kind"] == claude.SUBSCRIPTION:
            await claude_connection.login_cancel(account)
            await offload(claude_accounts.remove_subscription, state.db, state.settings, account_id)
        else:
            await offload(registry.remove_key, state.db, account_id)
    except LookupError as error:
        raise HTTPException(404, str(error))
    await offload(audit.record, request, user, "Removed a Claude account", account["label"],
                  "{}{}".format(account["kind"], ", used by {} chats".format(chats) if chats else ""))
    await _changed(state)
    return await _listing(state)

"""The console's Servers & APIs → Providers (providers/registry.py, providers/router.py): every provider with its keys,
adding a key (checked with the provider before it is saved), changing, testing and removing keys and providers, what
makes what, and which provider the agent uses. Admins only (staff.ADMIN_ONLY). A key is never sent back:
only its label and last 4 characters."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import audit, claude_connection, health, units
from ..db import as_everyone, offload
from ..providers import registry
from ..providers.base import BUILT_IN, CLAUDE_KINDS, KEYLESS, KINDS, ONE_ONLY, SELF_HOSTED, KeyProblem, ProviderProblem, RequestProblem
from .deps import admin_user, current_user

router = APIRouter(prefix="/api/admin/providers", tags=["admin"])


def _openrouter_models(state):
    """Every model of OpenRouter's allow-list for its card: offered or not and why, and who it is offered to."""
    from ..providers import openrouter
    from ..providers import workflows as provider_workflows
    with as_everyone():
        rows = state.db.all("SELECT DISTINCT m.model_id FROM provider_models m JOIN providers p ON p.id = m.provider_id "
                            "WHERE p.kind = 'openrouter'")
    listed, pictures = openrouter._listed["models"], openrouter._listed_images["models"]
    found = openrouter.catalog(set(listed) if listed is not None else None, {r["model_id"] for r in rows},
                               set(pictures) if pictures is not None else None)
    for model in found:
        wid = _workflow_of(model["id"])
        row = state.credits.pricing(wid) or {}
        model["workflow"] = wid
        model["audience"] = "off" if row and not row.get("enabled", 1) else "admins" if row.get("admins_only") else "everyone"
    return found


def _workflow_of(model_id):
    """The workflow id of one of OpenRouter's models (a video's or a picture's)."""
    from ..providers import openrouter, openrouter_images
    from ..providers import workflows as provider_workflows
    if model_id in openrouter_images.IMAGES:
        return provider_workflows.workflow_id("image", model_id)
    return provider_workflows.workflow_id(openrouter.MODELS[model_id].get("capability", "text_to_video"), model_id)


def _ids_of(what):
    """The OpenRouter models of a kind ("video", "image" or "both"): (every one, the ones that may be offered)."""
    from ..providers import openrouter, openrouter_images
    every, offered = [], []
    if what in ("video", "both"):
        every += list(openrouter.MODELS)
        offered += openrouter.offered_ids()
    if what in ("image", "both"):
        every += list(openrouter_images.IMAGES)
        offered += openrouter_images.offered_ids()
    return every, offered


def image_problems(state, model_ids=None):
    """The OpenRouter picture models that may not be opened to everyone, in words: no price table of their own, or a
    size, quality or picture given priced below what it costs us (at OpenRouter's lines read last, else ours)."""
    from ..providers import openrouter_images as images
    credits, found = state.credits, []
    per_usd = credits.inr_per_usd * 1000 / credits.inr_per_1000 if credits.inr_per_1000 else 0
    least = credits.least_markup   # Task 9: below cost × least_markup blocks opening to everyone
    for model_id in model_ids if model_ids is not None else images.offered_ids():
        entry = images.IMAGES[model_id]
        table = credits.image_table(_workflow_of(model_id))
        if table is None:
            found.append("{}: no price of its own".format(entry["name"]))
            continue
        for k, usd in entry["usd"].items():
            resolution, _, quality = k.partition("|")
            chosen = {"resolution": resolution, "quality": quality, "references": entry["refs"][1],
                      "prompt_bytes": 4000 if entry.get("per_byte") else 0}
            price = credits.table_price(table, chosen)
            cost = images.usd_cost(model_id, resolution, quality, entry["refs"][1], chosen["prompt_bytes"]) * per_usd
            if price is None or price < cost * least:
                found.append("{}: {} at {} is below its cost of {} × {:g}".format(
                    entry["name"], "no price" if price is None else units.credits_text(price, 2),
                    " ".join(x for x in (resolution, quality) if x) or "its size", units.credits_text(cost, 2), least))
                break
    return found


def openrouter_problems(state):
    """The OpenRouter models that may not be opened to everyone, in words: a price missing, or below what it costs us
    times least_markup (Task 9) at one of its resolutions, at its shortest length with the most pictures it takes (each
    picture given and the least a job counted)."""
    from ..providers import openrouter
    from ..providers import workflows as provider_workflows
    credits, found = state.credits, []
    listed = openrouter._listed["models"] or {}
    least = credits.least_markup
    for model_id in openrouter.offered_ids():
        entry = openrouter.MODELS[model_id]
        wid = provider_workflows.workflow_id(entry.get("capability", "text_to_video"), model_id)
        row = credits.pricing(wid) or {}
        if row.get("credits_per_second") is None:
            found.append("{}: no price of its own".format(entry["name"]))
            continue
        problem = video_problem(credits, model_id, wid, (listed.get(entry["id"]) or {}).get("pricing_skus") or {}, least)
        if problem:
            found.append(problem)
    return found


def video_problem(credits, model_id, workflow_id, skus, least):
    """Why a paid video model is priced below its cost × `least`, in words, or None: at each resolution, a second and
    its shortest clip with the most pictures it takes."""
    from ..providers import openrouter
    entry = openrouter.MODELS[model_id]
    per_usd = credits.credits_per_usd
    shortest = min(entry.get("lengths") or (1,))
    pictures = len(entry.get("frames") or ()) if entry.get("usd_per_image") else 0
    for resolution in entry["usd"]:
        now = openrouter.listed_price(entry, resolution, skus)
        prices = {resolution: max(now, entry["usd"][resolution])} if now is not None else None
        cost = openrouter.credits_per_second_cost(model_id, resolution, credits.inr_per_usd, credits.inr_per_1000, prices)
        tier = openrouter.tier(resolution)
        chosen = {"resolution": resolution if tier else None}
        price = _second_price(credits, workflow_id, tier)
        if price < cost * least:
            return "{}: {} credits a second at {} is below its cost of {} × {:g}".format(
                entry["name"], units.shown(price, 2), resolution or "any size", units.shown(cost, 2), least)
        clip = openrouter.usd_cost(model_id, resolution, shortest, prices, pictures) * per_usd
        priced = credits.cost(workflow_id, shortest, dict(chosen, pictures=pictures))
        if priced < clip * least:
            return "{}: a {:g} s clip at {}{} is {} credits, below its cost of {} × {:g}".format(
                entry["name"], shortest, resolution or "any size",
                " with {} pictures".format(pictures) if pictures else "", units.shown(priced, 2), units.shown(clip, 2), least)
    return None


def _second_price(credits, workflow_id, tier):
    """A video model's price of a second at a resolution tier (its own price times its factor), unrounded."""
    row = credits.pricing(workflow_id) or {}
    factors = credits.factors(workflow_id)["resolution"]
    return float(row.get("credits_per_second") or 0) * (factors.get(tier, 1.0) if tier else 1.0)


async def _listing(state):
    found = await offload(registry.listing, state.db, state.settings)
    for provider in found:
        if provider["kind"] == "openrouter":
            provider["catalog"] = await offload(_openrouter_models, state)
    return {"kinds": KINDS, "self_hosted": list(SELF_HOSTED), "keyless": list(KEYLESS), "built_in": list(BUILT_IN),
            "one_only": list(ONE_ONLY), "providers": found,
            "agent_provider": await offload(registry.agent_provider_id, state.db),
            "testing": claude_connection.TESTING if claude_connection.testing() else ""}


async def _changed(state, kind=None):
    """After a change: the router looks again, the offered models are read again, the queue looks again (a job may wait
    for a key), and the Claude connection (claude.CONNECTION, in every process) is read again."""
    state.router.forget()
    if state.catalog.providers is not None:
        await state.catalog.providers.refresh(force=True)
    state.jobs._wake()
    if kind is None or kind in CLAUDE_KINDS:
        await offload(claude_connection.apply, state.db, state.settings)
        if getattr(state.db, "shared", None) is not None:
            await offload(state.db.shared.changed, "settings")   # the app's other processes read it again
        health.forget(state, "model")


@router.get("")
async def list_providers(request: Request, user: dict = Depends(admin_user)):
    return await _listing(request.app.state)


async def _check(state, row, secret):
    """Ask a provider about a key before it is saved: whoami and models. {"ok", "models", "credits", "alerts", "error",
    "status", "info", "found"} (found: the models, to save with the key)."""
    from ..providers import openrouter
    openrouter.FRESH_PRICES.set(True)   # a key being added: OpenRouter's picture prices read now
    adapter = await offload(state.router.adapter, row)
    try:
        said = await adapter.whoami(secret)
        found = await adapter.models(secret)
    except KeyProblem as problem:
        return {"ok": False, "status": problem.status or "unknown", "error": str(problem), "models": 0}
    except (ProviderProblem, RequestProblem) as problem:
        return {"ok": False, "status": "unknown", "error": str(problem), "models": 0}
    credits = said.get("credits") if isinstance(said.get("credits"), dict) else {}
    return {"ok": True, "status": "ok", "error": "", "models": len(found), "credits": credits.get("available"),
            "usd": said.get("usd") if isinstance(said.get("usd"), dict) else None,
            "eleven": said.get("eleven") if isinstance(said.get("eleven"), dict) else None,
            "alerts": [str(a) for a in said.get("alerts") or []][:6], "info": said, "found": found}


def _public(check):
    return {k: v for k, v in check.items() if k not in ("info", "found")}


@router.post("/keys")
async def add_key(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Add a key: to an existing provider (`provider_id`), or to a new one (`kind`, its `base_url` once for a
    self-hosted one, `name`). The key is checked with the provider first (whoami and models); one that fails is not
    saved unless `save_anyway`. Answers {"check", "saved", "provider_id", "key_id"} and the whole listing."""
    state = request.app.state
    secret = str(body.get("secret") or "").strip()
    provider_id = body.get("provider_id")
    if provider_id:
        row = await offload(registry.provider, state.db, provider_id)
        if row is None:
            raise HTTPException(404, "There is no such provider.")
    else:
        kind = str(body.get("kind") or "")
        if kind not in KINDS:
            raise HTTPException(400, "Pick a provider type.")
        if kind in ONE_ONLY:   # never a second one: the key goes to the provider its migration made
            there = next((r for r in await offload(registry.providers, state.db) if r["kind"] == kind), None)
            if there is not None:
                body = dict(body, provider_id=there["id"])
        base_url = registry.clean_url(body.get("base_url")) if kind in SELF_HOSTED else ""
        if kind in SELF_HOSTED and not base_url:
            raise HTTPException(400, "A new {} provider needs its address, once.".format(KINDS[kind]))
        row = {"id": None, "kind": kind, "name": str(body.get("name") or KINDS[kind]), "base_url": base_url, "legacy": "", "active": 1}
        if body.get("provider_id"):
            provider_id = body["provider_id"]
            row = await offload(registry.provider, state.db, provider_id)
    if row["kind"] in KEYLESS:
        raise HTTPException(400, "{} has no key: it uses the account Claude Code is signed in with on this PC.".format(KINDS[row["kind"]]))
    if row["kind"] in BUILT_IN:
        raise HTTPException(400, "{} needs no key.".format(KINDS[row["kind"]]))
    if not secret:
        raise HTTPException(400, "Paste the key.")
    check = await _check(state, row, secret)
    if not check["ok"] and not body.get("save_anyway"):
        return dict(await _listing(state), check=_public(check), saved=False)
    try:
        if not provider_id:
            provider_id = await offload(registry.add_provider, state.db, row["kind"], row["name"], row["base_url"])
        key_id = await offload(registry.add_key, state.db, provider_id, secret, body.get("label"), body.get("max_concurrent"),
                               body.get("daily_cap"), 0, check["status"], check.get("info"), check["error"])
    except (ValueError, LookupError) as error:
        raise HTTPException(400, str(error))
    if check["ok"]:
        await offload(registry.save_models, state.db, provider_id, key_id, check["found"])
    added = await offload(registry.key, state.db, key_id)
    owner = await offload(registry.provider, state.db, provider_id)
    await offload(audit.record, request, user, "Added a provider key", owner["name"], "{} (…{}){}".format(
        added["label"], added["last4"] or "", "" if check["ok"] else ", saved though it failed: " + check["error"][:120]))
    await _changed(state, owner["kind"])
    return dict(await _listing(state), check=_public(check), saved=True, provider_id=provider_id, key_id=key_id)


MANY_AT_ONCE = 4   # keys of one paste checked with the provider at the same time


@router.post("/keys/many")
async def add_keys(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Several keys of one provider pasted at once (`text`, one a line: "label<TAB>key", or the key
    alone), to an existing provider (`provider_id`) or a new one (`kind`, `name`,
    `base_url`). Each is checked with the provider and saved when it works (or with `save_anyway`); a key with no label
    takes the label the provider gives it. A key the provider has already is left out. Answers {"results": [{"line",
    "label", "saved", "check"}], "saved", "provider_id"} and the whole listing."""
    state = request.app.state
    try:
        pasted = registry.parse_keys(body.get("text"))
    except ValueError as error:
        raise HTTPException(400, str(error))
    provider_id = body.get("provider_id")
    if provider_id:
        row = await offload(registry.provider, state.db, provider_id)
        if row is None:
            raise HTTPException(404, "There is no such provider.")
    else:
        kind = str(body.get("kind") or "")
        if kind not in KINDS:
            raise HTTPException(400, "Pick a provider type.")
        base_url = registry.clean_url(body.get("base_url")) if kind in SELF_HOSTED else ""
        if kind in SELF_HOSTED and not base_url:
            raise HTTPException(400, "A new {} provider needs its address, once.".format(KINDS[kind]))
        row = {"id": None, "kind": kind, "name": str(body.get("name") or KINDS[kind]), "base_url": base_url, "legacy": "", "active": 1}
        there = next((r for r in await offload(registry.providers, state.db) if r["kind"] == kind), None) if kind in ONE_ONLY else None
        if there is not None:   # never a second one: the keys go to the provider its migration made
            row, provider_id = there, there["id"]
    if row["kind"] in BUILT_IN:
        raise HTTPException(400, "{} needs no key.".format(KINDS[row["kind"]]))
    if row["kind"] in KEYLESS:
        raise HTTPException(400, "{} has no key: it uses the account Claude Code is signed in with on this PC.".format(KINDS[row["kind"]]))
    try:   # checked before any key is: one wrong number stops the paste, not half of it
        most = registry._int(body.get("max_concurrent"), None, 1, registry.MOST_CONCURRENT)
        cap = registry._int(body.get("daily_cap"), None, 0)
    except ValueError as error:
        raise HTTPException(400, str(error))
    gate = asyncio.Semaphore(MANY_AT_ONCE)

    async def checked(entry):
        if row["id"] is not None:
            there = await offload(registry.has_secret, state.db, row["id"], entry["secret"])
            if there:
                return entry, None, there
        async with gate:
            return entry, await _check(state, row, entry["secret"]), ""

    results, saved = [], 0
    for entry, check, there in await asyncio.gather(*(checked(e) for e in pasted)):
        if there:
            results.append({"line": entry["line"], "label": there, "saved": False,
                            "check": {"ok": True, "status": "ok", "error": "", "models": 0}, "words": "Already here as " + there})
            continue
        said_label = str(((check.get("info") or {}).get("key") or {}).get("label") or "")
        label = entry["label"] or said_label
        if not check["ok"] and not body.get("save_anyway"):
            results.append({"line": entry["line"], "label": label, "saved": False, "check": _public(check)})
            continue
        if row["id"] is None:   # the first key that is saved makes the new provider
            row["id"] = provider_id = await offload(registry.add_provider, state.db, row["kind"], row["name"], row["base_url"])
        key_id = await offload(registry.add_key, state.db, row["id"], entry["secret"], label, most, cap, 0,
                               check["status"], check.get("info"), check["error"])
        if check["ok"]:
            await offload(registry.save_models, state.db, row["id"], key_id, check["found"])
        added = await offload(registry.key, state.db, key_id)
        saved += 1
        results.append({"line": entry["line"], "label": added["label"], "saved": True, "check": _public(check), "key_id": key_id})
    if saved:
        owner = await offload(registry.provider, state.db, row["id"])
        await offload(audit.record, request, user, "Added provider keys", owner["name"], "{} of {} pasted: {}".format(
            saved, len(pasted), ", ".join(r["label"] for r in results if r["saved"])[:300]))
        await _changed(state, owner["kind"])
    return dict(await _listing(state), results=results, saved=saved, provider_id=row["id"])


# ---------------------------------------------------------------- what makes what

@router.get("/capabilities")
async def capabilities(request: Request, user: dict = Depends(admin_user)):
    """What makes what: per capability, the providers' models with the keys that have them (registry.coverage)."""
    return {"capabilities": await offload(registry.coverage, request.app.state.db)}


# ---------------------------------------------------------------- the voices of the voiceover model (any signed-in user)

voices_router = APIRouter(prefix="/api/voices", tags=["studio"])


@voices_router.get("")
async def voices(request: Request, q: str = "", language: str = "", user: dict = Depends(current_user)):
    """The provider's voices for its voiceover model, for picking a voice id: {"voices": [...], "words"}."""
    found, words = await request.app.state.router.voices(q, language)
    return {"voices": found[:500], "words": words}


@router.put("/keys/{key_id}")
async def change_key(key_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """A key's label, on/off, max at once, daily cap, order, or a new key in its place."""
    state = request.app.state
    if key_id < 0:
        raise HTTPException(400, "This key is set by an environment variable: change it there.")
    try:
        row = await offload(registry.change_key, state.db, key_id, body)
    except LookupError as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
    owner = await offload(registry.provider, state.db, row["provider_id"])
    await offload(audit.record, request, user, "Changed a provider key", owner["name"], "{} (…{}){}{}".format(
        row["label"], row["last4"], "" if row["active"] else ", off", ", a new key pasted" if str(body.get("secret") or "").strip() else ""))
    await _changed(state, owner["kind"])
    if str(body.get("secret") or "").strip() and row["active"]:
        # a new key in the old one's place (its label, settings, prices and past jobs kept): checked at once
        check = await state.router.check_key(owner, await offload(registry.key, state.db, key_id))
        return dict(await _listing(state), check=check)
    return await _listing(state)


@router.post("/keys/{key_id}/test")
async def test_key(key_id: int, request: Request, user: dict = Depends(admin_user)):
    """Ask the provider about this key now: whoami and its models (saved when it works). OpenRouter reads its picture
    models' prices again now, not from the day's copy."""
    from ..providers import openrouter
    openrouter.FRESH_PRICES.set(True)
    state = request.app.state
    if key_id < 0:   # a key an environment variable sets: tested, nothing stored
        rows = await offload(registry.providers, state.db)
        row = next((r for r in rows if registry.FIXED_IDS.get(r["kind"]) == key_id), None)
        fixed = next(iter(registry.fixed_keys(state.settings, row)), None) if row else None
        if fixed is None:
            raise HTTPException(404, "There is no such key.")
        check = await _check(state, row, registry.secret_of(fixed))
        return dict(await _listing(state), check=_public(check))
    key_row = await offload(registry.key, state.db, key_id)
    if key_row is None:
        raise HTTPException(404, "There is no such key.")
    owner = await offload(registry.provider, state.db, key_row["provider_id"])
    check = await state.router.check_key(owner, key_row)
    await _changed(state, owner["kind"])
    return dict(await _listing(state), check=check)


@router.delete("/keys/{key_id}")
async def remove_key(key_id: int, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    if key_id < 0:
        raise HTTPException(400, "This key is set by an environment variable: remove it there.")
    if state.router.busy(key_id):
        raise HTTPException(400, "A job is running with this key. Switch it off, and remove it once the job is done.")
    try:
        row = await offload(registry.remove_key, state.db, key_id)
    except LookupError as error:
        raise HTTPException(404, str(error))
    owner = await offload(registry.provider, state.db, row["provider_id"])
    await offload(audit.record, request, user, "Removed a provider key", owner["name"], "{} (…{})".format(row["label"], row["last4"]))
    await _changed(state, owner["kind"])
    return await _listing(state)


@router.put("/agent")
async def set_agent(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Only Studio's isolated Claude connection can serve Claude chats."""
    state = request.app.state
    fixed = set(getattr(state.settings, "from_environment", None) or ())
    if "claude_connection" in fixed:
        raise HTTPException(400, "The connection is set by the environment variable SCENE_CLAUDE_CONNECTION: change it there.")
    local = next((p for p in await offload(registry.providers, state.db) if p["kind"] == "claude_local"), None)
    if not local or str(body.get("provider_id")) != str(local["id"]):
        raise HTTPException(400, "Studio uses one Claude subscription.")
    try:
        row = await offload(registry.set_agent_provider, state.db, body.get("provider_id"))
    except ValueError as error:
        raise HTTPException(400, str(error))
    # The old card's setting kept beside it, for the code of before (claude_connection reads the registry first).
    await offload(state.db.set_setting, "claude_connection", registry.MODE_OF[row["kind"]])
    await offload(audit.record, request, user, "Picked the agent's provider", row["name"], KINDS[row["kind"]])
    await _changed(state, row["kind"])
    return await _listing(state)


@router.put("/openrouter/audience")
async def openrouter_audience(body: dict, request: Request, user: dict = Depends(admin_user)):
    """Offer OpenRouter's models to everyone ({"audience": "everyone"}) or to admins only ({"audience": "admins"}), all
    of a kind at once: {"what": "video" (the default), "image" or "both"}. Opening them needs {"confirm": true}, and is
    refused, changing nothing, while any of those models' price is missing or below cost (each named). A model kept off
    in the adapter stays off; one an admin switched off stays off."""
    state = request.app.state
    audience = str(body.get("audience") or "")
    what = str(body.get("what") or "video")
    if audience not in ("everyone", "admins"):
        raise HTTPException(400, "Choose everyone or admins.")
    if what not in ("video", "image", "both"):
        raise HTTPException(400, "Choose video, image or both.")
    every, offered = _ids_of(what)
    ids = [_workflow_of(m) for m in every]
    if audience == "everyone":
        from ..providers import openrouter_images
        opened = [_workflow_of(m) for m in offered]
        problems = (await offload(openrouter_problems, state) if what in ("video", "both") else []) + \
            (await offload(image_problems, state) if what in ("image", "both") else [])
        if problems:
            raise HTTPException(400, "Not opened: set a price at or above cost first. " + "; ".join(problems) + ".")
        if body.get("confirm") is not True:
            pictures = sum(1 for m in offered if m in openrouter_images.IMAGES)
            raise HTTPException(409, OPEN_ALL.format(n=len(opened), what=OPEN_WHAT[what].format(
                video=len(opened) - pictures, image=pictures)), headers={"X-Scene-Confirm": "openrouter-everyone"})
        await offload(state.db.run, "UPDATE workflow_pricing SET admins_only = 0 WHERE workflow = ANY(?)", (opened,))
    else:
        await offload(state.db.run, "UPDATE workflow_pricing SET admins_only = 1 WHERE workflow = ANY(?)", (ids,))
    await offload(state.credits.pricing_changed)
    await offload(audit.record, request, user, "Changed who is offered OpenRouter's models",
                  "Everyone" if audience == "everyone" else "Admins only", {"video": "Video", "image": "Pictures",
                                                                           "both": "Video and pictures"}[what])
    await _changed(state, "openrouter")
    return await _listing(state)


OPEN_ALL = ("Offer all {n} OpenRouter {what} to everyone? Each one anyone makes on them is paid from the studio's "
            "OpenRouter balance, in US dollars.")
OPEN_WHAT = {"video": "video models", "image": "picture models", "both": "models ({video} video, {image} picture)"}


@router.put("/{provider_id}")
async def change_provider(provider_id: int, body: dict, request: Request, user: dict = Depends(admin_user)):
    """A provider's name, address, on/off, order."""
    state = request.app.state
    try:
        row = await offload(registry.change_provider, state.db, provider_id, body)
    except LookupError as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Changed a provider", row["name"], "{}{}".format(
        row["base_url"] or KINDS[row["kind"]], "" if row["active"] else ", off"))
    await _changed(state, row["kind"])
    return await _listing(state)


@router.delete("/{provider_id}")
async def remove_provider(provider_id: int, request: Request, user: dict = Depends(admin_user)):
    state = request.app.state
    row = await offload(registry.provider, state.db, provider_id)
    if row is None:
        raise HTTPException(404, "There is no such provider.")
    held = [k for k in await offload(registry.keys, state.db, provider_id) if state.router.busy(k["id"])]
    if held:
        raise HTTPException(400, "A job is running there. Switch it off, and remove it once the job is done.")
    try:
        await offload(registry.remove_provider, state.db, provider_id)
    except ValueError as error:
        raise HTTPException(400, str(error))
    await offload(audit.record, request, user, "Removed a provider", row["name"], row["base_url"] or KINDS[row["kind"]])
    await _changed(state, row["kind"])
    return await _listing(state)


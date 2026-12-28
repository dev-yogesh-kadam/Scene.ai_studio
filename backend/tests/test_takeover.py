"""Automatic takeover, Claude to Claude (claude_takeover.py, migration 0030): a chat whose account runs out goes on, on
an Anthropic API key with a monthly budget, never on another subscription or another family of models; work the cut-off
turn did is never done again; a resting account is not tried first, also after a restart; and with nothing to take over
the chat says which account is out and when it is back. The agent's model is a script here (ask_with_tools), and the
calls of the real program path run the fake `claude` (fixtures/fake_claude.py): nothing reaches Anthropic."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from orgs_help import quick_id

from scene import agent, claude, claude_accounts, claude_takeover, health
from scene.api import agent_threads, workspace
from scene.providers import registry
from test_accounts import accounts_in, here, key_account, subscription  # noqa: F401 (here: a fixture)
from test_api import console, register
from test_claude_connection import MESSAGES, SCHEMA, runs, service
from test_schema import scratch  # noqa: F401 (a fixture)


# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

RESETS = 4102444800   # 1 January 2100: a reset time still to come


def studio(client, budget=50.0, keys=1):
    """The admin, owning the first subscription ("Main account"), and API keys ("Team key", "Spare key"), the first
    `budget` dollars a month (None: none). Returns (main id, [key ids], the admin)."""
    main, anthropic = accounts_in(client)
    admin = register(client)   # the first account: an admin
    db = client.app.state.db
    db.run("UPDATE provider_keys SET owner_id = ? WHERE id = ?", (admin["id"], main["id"]))
    ids = [registry.add_key(db, anthropic["id"], "sk-ant-team-key-000{}".format(n + 1), ("Team key", "Spare key")[n], status="ok",
                            priority=n + 1) for n in range(keys)]
    if budget and ids:
        claude_takeover.set_budget(db, ids[0], budget)
    return main["id"], ids, admin


def out(reason, called=(), resets=RESETS):
    """What a call that ran out raises, as agent.py passes it on: the claude error as its cause."""
    cause = (claude.Busy if reason in ("limit", "overloaded") else claude.Failed)("{} ran out ({})".format(
        (claude.ACCOUNT.get() or {}).get("label"), reason))
    cause.reason, cause.account, cause.resets_at, cause.called = reason, claude.ACCOUNT.get(), resets, list(called)
    raise (agent.AgentBusy if isinstance(cause, claude.Busy) else agent.AgentError)(str(cause)) from cause


class Model:
    """The agent's model, scripted: each call takes the next of `script` ("answer", "limit", "tool+limit", "billing",
    "signed_out", "overloaded", "budget"; "answer" once it runs out). It writes down the account each call ran on, the
    session it went on in and the message it was sent. "tool+limit" starts a render (find_assets stands in for the tool
    that queued it) and only then runs out; a message that is the original one again would start it again."""

    def __init__(self, client, monkeypatch, *script):
        self.client, self.script, self.calls, self.renders = client, list(script), [], 0
        monkeypatch.setattr(client.app.state.agent, "ask_with_tools", self.tools)
        monkeypatch.setattr(workspace, "OVERLOADED_WAITS", (0, 0))

    async def tools(self, system, message, workflow_ids, tools, finishing=None, model=None, rounds=0, thread=None, web=False, reply_chars=0):
        account = claude.ACCOUNT.get() or {}
        self.calls.append({"account": account.get("id"), "label": account.get("label"), "message": message,
                           "session": (thread or {}).get("id")})
        step = self.script.pop(0) if self.script else "answer"
        if step == "tool+limit" or (step == "answer" and "make the trailer" in message and "Don't do any of it again" not in message):
            await tools["find_assets"]({"query": "trailer"})
            self.renders += 1
        if step == "tool+limit":
            out("limit", called=["find_assets"])
        if step != "answer":
            out(step)
        if thread is not None:
            thread["id"] = thread.get("id") or "s-{}".format(len(self.calls))
        return {"thought": "", "reply": "Done.", "steps": [], "tokens": {"prompt": 10, "answer": 5},
                "model": await self.client.app.state.agent.pick_model(model)}


def plan(client, text, run="tab1", history=(), **more):
    """One message, as the Agent tab sends it (NDJSON): (the plan or None, the error event or None)."""
    answer = client.post("/api/agent/plan", json=dict({"instruction": text, "run": run, "history": list(history)}, **more),
                         headers={"Accept": "application/x-ndjson"})
    assert answer.status_code == 200, answer.text
    events = [json.loads(line) for line in answer.text.splitlines() if line.strip()]
    return next((e for e in events if e["type"] == "plan"), None), next((e for e in events if e["type"] == "error"), None)


def lines_of(planned):
    return [str(a.get("text")) for a in planned["activity"]]


def story(client, run="tab1"):
    db = client.app.state.db
    with db.transaction():
        row = db.one("SELECT id FROM claude_sessions WHERE run = ?", (run,))
        return [dict(r) for r in db.all("SELECT kind, text FROM claude_events WHERE session_id = ? ORDER BY id", (row["id"],))]


def resting_until(client, account_id):
    return claude_takeover.rests(client.app.state.db).get(account_id, (None, ""))[0]


# ---------------------------------------------------------------- B1, B2: when, where to, how the chat goes on

def test_a_limit_before_any_tool_goes_on_on_the_api_key_in_the_same_session(client, monkeypatch):
    main, [key], _ = studio(client)
    model = Model(client, monkeypatch, "answer", "limit")
    first, _ = plan(client, "hi")
    assert model.calls[0]["account"] == main and first["account"]["id"] == main
    planned, error = plan(client, "a second thing", history=[{"instruction": "hi", "reply": "Done."}])
    assert error is None and planned["reply"] == "Done."
    assert [c["account"] for c in model.calls] == [main, main, key]
    assert "Main account reached its limit. Continuing on the API key (Team key)." in lines_of(planned)
    # the key runs in Claude Code's own folder, as the first account does: the same session goes on (proved: its id)
    assert model.calls[1]["session"] == model.calls[2]["session"] == "s-1"
    # it is asked to answer, told why: never the message bare as if nothing happened
    assert model.calls[2]["message"].startswith(claude_takeover.MOVED) and "a second thing" in model.calls[2]["message"]
    assert planned["account"]["id"] == key
    assert resting_until(client, main) == RESETS   # until the reset time Claude reported
    told = [e["text"] for e in story(client) if e["kind"] == "note"]
    assert any(t.startswith("Takeover: Main account → API key Team key (limit, resets") and "the same session" in t for t in told)
    assert "sk-ant" not in json.dumps(story(client)) and "sk-ant" not in json.dumps(planned)


def test_a_limit_after_a_tool_that_started_a_render_never_starts_it_again(client, monkeypatch):
    main, [key], _ = studio(client)
    model = Model(client, monkeypatch, "tool+limit")
    planned, error = plan(client, "make the trailer")
    assert error is None and model.renders == 1   # the render the first account started, and no second one
    again = model.calls[1]["message"]
    assert model.calls[1]["account"] == key and "Don't do any of it again" in again
    assert "Looked in NeuralCore for “trailer”" in again   # told what was done, in the tool's own words
    with client.app.state.db.transaction():
        charges = client.app.state.db.all("SELECT * FROM credit_events WHERE reason = 'agent'")
    assert len(charges) <= 1   # studio credits: once per message, whatever account answered


def test_another_folder_starts_a_new_session_carrying_the_whole_conversation(client, monkeypatch, tmp_path):
    """A second subscription of the owner has a Claude Code folder of its own: the key can't resume its session, so the
    conversation starts a new one, whole."""
    main, [key], admin = studio(client)
    db = client.app.state.db
    local = next(r for r in registry.providers(db) if r["kind"] == "claude_local")
    own = tmp_path / "second"
    own.mkdir()
    second = db.run("INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, status, last_error, info, created, "
                    "config_dir, owner_id) VALUES (?, 'Second account', '', '', 1, 0, 'ok', '', '{}', ?, ?, ?)",
                    (local["id"], time.time(), str(own), admin["id"]))
    model = Model(client, monkeypatch, "answer", "limit")
    plan(client, "hi", account=second)
    plan(client, "go on", history=[{"instruction": "hi", "reply": "Done."}])
    assert [c["account"] for c in model.calls] == [second, second, key]
    assert model.calls[1]["session"] == "s-1" and model.calls[2]["session"] is None   # a new session…
    assert "Workflows" in model.calls[2]["message"] or len(model.calls[2]["message"]) > len(model.calls[1]["message"])   # …given it all


def test_two_chats_reaching_the_limit_together_both_go_on_and_the_budget_holds(client, monkeypatch):
    main, [key], _ = studio(client, budget=50)
    Model(client, monkeypatch, "limit", "limit")
    with ThreadPoolExecutor(2) as pool:
        done = list(pool.map(lambda run: plan(client, "hi", run=run), ["tab1", "tab2"]))
    assert all(error is None and planned["account"]["id"] == key for planned, error in done)
    spent = claude_takeover.budgets(client.app.state.db)[key]
    assert spent["reserved_usd"] == 0   # every reservation settled

    # the budget itself: calls at once can't pass it together
    claude_takeover.set_budget(client.app.state.db, key, 3)   # room for one turn's reservation (RESERVE["turn"] = 2)
    spending = claude_takeover.Spending(client.app.state.db)
    account = claude_accounts.by_id(client.app.state.db, client.app.state.settings, key)

    async def both():
        return await asyncio.gather(*(spending.reserve(account, "sonnet", "turn") for _ in range(2)), return_exceptions=True)
    held, refused = sorted(asyncio.run(both()), key=lambda x: isinstance(x, Exception))
    assert held == (key, 2.0) and isinstance(refused, claude.Failed) and refused.reason == "budget"


def test_no_key_says_which_account_is_out_and_when_it_is_back_and_keeps_what_was_done(client, monkeypatch):
    main, _, _ = studio(client, keys=0)
    model = Model(client, monkeypatch, "answer", "tool+limit", "answer")
    plan(client, "hi")
    planned, error = plan(client, "make the trailer", history=[{"instruction": "hi", "reply": "Done."}])
    assert planned is None and error["out"]["account"]["label"] == "Main account" and error["out"]["offer"] is None
    assert error["out"]["resets_at"] == RESETS
    assert error["message"].startswith("Main account reached its limit. It is back at") and "no API key" in error["message"]
    assert model.renders == 1
    # the next message (the account is back) is told what the cut-off one did, so nothing is done twice
    client.app.state.db.run("DELETE FROM claude_account_rests")
    plan(client, "make the trailer", history=[{"instruction": "hi", "reply": "Done."}])
    assert claude_takeover.INTERRUPTED.split("{")[0] in model.calls[-1]["message"] and model.renders == 1


def test_a_key_without_a_budget_never_takes_over_and_one_spent_neither(client, monkeypatch):
    main, [key], _ = studio(client, budget=None)
    Model(client, monkeypatch, "limit")
    _, error = plan(client, "hi")
    assert error and "No API key has a monthly budget with room left" in error["message"]
    claude_takeover.set_budget(client.app.state.db, key, 5)
    claude_takeover.settle(client.app.state.db, key, 0, 4.5)   # $4.50 of $5 spent: no room for a turn
    client.app.state.db.run("DELETE FROM claude_account_rests")
    Model(client, monkeypatch, "limit")
    _, error = plan(client, "hi", run="tab2")
    assert error and "monthly budget" in error["message"]
    # at 80% the admins are told; at 100% the key is no longer used for the agent
    found = health.budget_problems(client.app.state.db, client.app.state.settings)
    assert found[0]["level"] == "warning" and "90%" in found[0]["text"] and "Team key" in found[0]["text"]
    claude_takeover.settle(client.app.state.db, key, 0, 1)
    assert health.budget_problems(client.app.state.db, client.app.state.settings)[0]["level"] == "serious"


def test_a_refused_key_is_marked_and_the_next_key_takes_over(client, monkeypatch):
    main, [team, spare], _ = studio(client, keys=2)
    claude_takeover.set_budget(client.app.state.db, spare, 20)
    model = Model(client, monkeypatch, "signed_out")
    planned, error = plan(client, "hi", account=team)
    assert error is None and [c["account"] for c in model.calls] == [team, spare]
    assert registry.key(client.app.state.db, team)["status"] == "invalid"   # an admin checks it again
    assert "Team key is signed out. Continuing on the API key (Spare key)." in lines_of(planned)


def test_keys_of_one_organization_rest_together(client, monkeypatch):
    main, [team, spare], _ = studio(client, keys=2)
    db = client.app.state.db
    claude_takeover.set_budget(db, spare, 20)
    for key_id in (team, spare):
        db.run("UPDATE provider_keys SET info = ? WHERE id = ?", (json.dumps({"organization": "org-1"}), key_id))
    model = Model(client, monkeypatch, "limit")
    _, error = plan(client, "hi", account=team)
    assert error and "API keys are resting too" in error["message"] and len(model.calls) == 1
    assert resting_until(client, team) == resting_until(client, spare) == RESETS


def test_anthropic_overloaded_is_waited_out_on_the_same_account(client, monkeypatch):
    main, [key], _ = studio(client)
    model = Model(client, monkeypatch, "overloaded")
    planned, error = plan(client, "hi")
    assert error is None and [c["account"] for c in model.calls] == [main, main]
    assert not claude_takeover.rests(client.app.state.db) and "Continuing on the API key" not in " ".join(lines_of(planned))


@pytest.mark.parametrize("step", ["error", "refused by policy", "a long answer"])
def test_an_ordinary_error_is_never_taken_over(client, monkeypatch, step):
    main, [key], _ = studio(client)
    model = Model(client, monkeypatch)

    async def fails(*args, **kwargs):
        model.calls.append(dict(claude.ACCOUNT.get() or {}))
        cause = {"error": claude.failure("Something broke"), "refused by policy": claude.refused("--tools is required"),
                 "a long answer": claude.Failed("Claude took longer than 600 s to answer.")}[step]
        raise agent.AgentError(str(cause)) from cause
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", fails)
    _, error = plan(client, "hi")
    assert error and "out" not in error
    assert len(model.calls) == 1 and not claude_takeover.rests(client.app.state.db)


def test_stop_is_never_taken_over():
    """Stop cancels the message's task: a cancel is no agent error, so the takeover loop (which catches only those)
    never sees it, and the session stays for the next message (claude.converse)."""
    assert not issubclass(asyncio.CancelledError, agent.AgentError) and not issubclass(asyncio.CancelledError, Exception)


def test_the_model_the_key_lacks_stops_and_says_so(client, monkeypatch):
    main, [key], _ = studio(client)
    db = client.app.state.db
    anthropic = next(r for r in registry.providers(db) if r["kind"] == "anthropic")
    registry.save_models(db, anthropic["id"], key, [{"id": "claude-haiku-5-5", "name": "Haiku", "capability": "agent_llm"}])
    Model(client, monkeypatch, "limit")
    _, error = plan(client, "hi")
    assert error and "No API key has sonnet. Choose another model." in error["message"]


# ---------------------------------------------------------------- resting, returning, restarting

def test_a_resting_account_is_not_tried_first_and_the_chat_returns_once_it_is_back(client, monkeypatch):
    main, [key], _ = studio(client)
    model = Model(client, monkeypatch, "answer", "limit")
    plan(client, "hi")
    plan(client, "two", history=[{"instruction": "hi", "reply": "Done."}])
    # still resting: the next message goes straight to the key, with no try on the account
    planned, _ = plan(client, "three", history=[{"instruction": "two", "reply": "Done."}])
    assert [c["account"] for c in model.calls] == [main, main, key, key]
    # the reset time passed: back on its own account, on its next message
    client.app.state.db.run("UPDATE claude_account_rests SET until = ?", (time.time() - 1,))
    planned, _ = plan(client, "four", history=[{"instruction": "three", "reply": "Done."}])
    assert model.calls[-1]["account"] == main and planned["account"]["id"] == main
    assert any("Main account is back" in line for line in lines_of(planned))
    # and a new chat takes it again
    plan(client, "new", run="tab2")
    assert model.calls[-1]["account"] == main


def test_return_can_be_switched_off(client, monkeypatch):
    main, [key], _ = studio(client)
    admin = console(client)
    assert admin.put("/api/admin/claude-connection/accounts/takeover", json={"return_home": False}).json()["takeover"] == \
        {"mode": "auto", "return_home": False}
    model = Model(client, monkeypatch, "limit")
    plan(client, "hi")
    client.app.state.db.run("DELETE FROM claude_account_rests")
    plan(client, "two", history=[{"instruction": "hi", "reply": "Done."}])
    assert model.calls[-1]["account"] == key


def test_a_restart_during_a_rest_still_rests(client, monkeypatch):
    from fastapi.testclient import TestClient
    from scene.main import create_app
    main, [key], _ = studio(client)
    Model(client, monkeypatch, "limit")
    plan(client, "hi")
    with TestClient(create_app(client.app.state.settings)) as again:
        again.cookies.update(client.cookies)
        assert claude_takeover.resting(claude_accounts.by_id(again.app.state.db, again.app.state.settings, main))
        again.app.state.agent = client.app.state.agent   # the test's models (the fixture's); the rest is the database's
        model = Model(again, monkeypatch)
        planned, error = plan(again, "hi", run="tab2", project_id=quick_id(again))
        assert error is None, error
        assert [c["account"] for c in model.calls] == [key]   # the account was not tried first
        assert "Main account is resting after reaching its limit. Continuing on the API key (Team key)." in lines_of(planned)


# ---------------------------------------------------------------- never another subscription, never another family

def test_a_second_idle_subscription_is_never_taken_over_to(client, monkeypatch, tmp_path):
    main, _, admin = studio(client, keys=0)
    db = client.app.state.db
    local = next(r for r in registry.providers(db) if r["kind"] == "claude_local")
    second = db.run("INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, status, last_error, info, created, "
                    "config_dir, owner_id) VALUES (?, 'Second account', '', '', 1, 0, 'ok', '', '{}', ?, ?, ?)",
                    (local["id"], time.time(), str(tmp_path), admin["id"]))
    model = Model(client, monkeypatch, "limit")
    _, error = plan(client, "hi")
    assert error and [c["account"] for c in model.calls] == [main] and second not in [c["account"] for c in model.calls]
    assert claude_takeover.successor(db, client.app.state.settings, claude_accounts.by_id(db, client.app.state.settings, main),
                                     "limit", "sonnet") == (None, "none")
    # the person may still pick it by hand
    plan(client, "hi", run="tab2", account=second)
    assert model.calls[-1]["account"] == second


def test_a_gpt_provider_is_never_taken_over_to(client, monkeypatch):
    main, _, _ = studio(client, keys=0)
    real = registry.providers

    def with_gpt(db, *args, **kwargs):   # an OpenAI provider with a key, as Part C will add one
        return real(db, *args, **kwargs) + [{"id": 999, "kind": "openai", "name": "OpenAI", "active": 1, "base_url": ""}]
    monkeypatch.setattr(registry, "providers", with_gpt)
    model = Model(client, monkeypatch, "limit")
    _, error = plan(client, "hi")
    assert error and "There is no API key to continue on." in error["message"] and len(model.calls) == 1
    assert all(a["kind"] in (claude.SUBSCRIPTION, claude.KEY) for a in claude_accounts.every(client.app.state.db, client.app.state.settings))


# ---------------------------------------------------------------- Ask me first

def test_ask_me_first_stops_offers_the_key_and_goes_on_when_chosen(client, monkeypatch):
    main, [key], _ = studio(client)
    console(client).put("/api/admin/claude-connection/accounts/takeover", json={"mode": "ask"})
    model = Model(client, monkeypatch, "answer", "limit")
    plan(client, "hi")
    _, error = plan(client, "two", history=[{"instruction": "hi", "reply": "Done."}])
    assert error["out"]["offer"] == {"id": key, "kind": "api_key", "label": "Team key"}
    assert "Continue on the API key (Team key)? It is billed per use." in error["message"]
    planned, error = plan(client, "two", history=[{"instruction": "hi", "reply": "Done."}], account=key, takeover=True)
    assert error is None and model.calls[-1]["account"] == key
    assert "Main account is resting after reaching its limit. Continuing on the API key (Team key)." in lines_of(planned)
    client.app.state.db.run("DELETE FROM claude_account_rests")   # back: it returns there
    plan(client, "three", history=[{"instruction": "two", "reply": "Done."}])
    assert model.calls[-1]["account"] == main


# ---------------------------------------------------------------- the console

def test_the_console_sets_a_budget_and_lists_spend_and_rest_without_secrets(client):
    main, [key], _ = studio(client, budget=None)
    admin = console(client)
    listed = admin.put("/api/admin/claude-connection/accounts/{}/budget".format(key), json={"monthly_usd": 40}).json()
    shown = next(a for a in listed["accounts"] if a["id"] == key)
    assert shown["budget"] == {"monthly_usd": 40.0, "spent_usd": 0.0, "reserved_usd": 0.0, "share": 0.0}
    assert admin.put("/api/admin/claude-connection/accounts/{}/budget".format(main), json={"monthly_usd": 40}).status_code == 400
    claude_takeover.rest(client.app.state.db, client.app.state.settings,
                         claude_accounts.by_id(client.app.state.db, client.app.state.settings, main), "limit", RESETS)
    first = next(a for a in admin.get("/api/admin/claude-connection/accounts").json()["accounts"] if a["id"] == main)
    assert first["resting"] and first["cooldown_until"] == RESETS and first["rest_reason"] == "limit"
    logged = json.dumps(client.app.state.db.all("SELECT * FROM audit_log"), default=str)
    assert "Changed a Claude key's monthly budget" in logged and "sk-ant" not in logged


# ---------------------------------------------------------------- money, and the real program's words

def test_spend_is_counted_from_the_tokens_claude_reported(client, here, tmp_path):
    main, [key], _ = studio(client, budget=10)
    claude.SPEND = claude_takeover.Spending(client.app.state.db)
    account = claude_accounts.by_id(client.app.state.db, client.app.state.settings, key)
    from scene import payer as payer_lock
    token = claude.PAYER.set(payer_lock.STUDIO)   # Task 5: a call on a paid key needs a payer (test_org_credits tests the lock)
    try:
        asyncio.run(claude.ask(service(tmp_path), "claude-sonnet-5-5", MESSAGES, SCHEMA, account=account))
    finally:
        claude.PAYER.reset(token)
    spent = claude_takeover.budgets(client.app.state.db)[key]
    assert spent["reserved_usd"] == 0 and spent["spent_usd"] == pytest.approx(claude_takeover.usd("claude-sonnet-5-5", {"prompt": 10, "answer": 5}), abs=1e-4)
    assert runs(here)[0]["api_key"] == "sk-ant-team-key-0001"


@pytest.mark.parametrize("what, kind, reason", [("limit", claude.Busy, "limit"), ("billing", claude.Failed, "billing"),
                                                ("overloaded", claude.Busy, "overloaded")])
def test_what_claude_code_says_when_an_account_runs_out_is_read_as_its_reason(here, tmp_path, what, kind, reason):
    a = subscription(tmp_path / "acct-a", 11, "Main account")
    (tmp_path / "acct-a" / "fake-out.txt").write_text(what, encoding="utf-8")
    with pytest.raises(kind) as raised:
        asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=a))
    assert raised.value.reason == reason and raised.value.account["id"] == 11
    assert raised.value.resets_at == (RESETS if what == "limit" else None)


def test_the_migration_goes_up_and_down(scratch):  # noqa: F811
    from scene import schema
    schema.upgrade(scratch, "0030")
    with psycopg.connect(scratch, autocommit=True) as conn:
        tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
        assert {"claude_key_budgets", "claude_account_rests"} <= tables
    schema.downgrade(scratch, "0029")
    with psycopg.connect(scratch, autocommit=True) as conn:
        tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
        assert not {"claude_key_budgets", "claude_account_rests"} & tables
    schema.upgrade(scratch)


def test_words(client):
    account = {"id": 4, "label": "Main account"}
    assert claude_takeover.line(account, "limit", {"label": "API key"}) == "Main account reached its limit. Continuing on the API key."
    assert agent_threads.MAX_MOVES == 2 and agent_threads.OVERLOADED_WAITS == (5, 15)
    assert claude_takeover.continuing([], "hi").endswith("Answer the message:\nhi")

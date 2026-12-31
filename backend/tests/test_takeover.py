"""Studio stops on limits and preserves the interrupted conversation."""

import asyncio
import json
import time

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


def resting_until(client, account_id):
    return claude_takeover.rests(client.app.state.db).get(account_id, (None, ""))[0]


@pytest.mark.parametrize("reason", ["limit", "billing", "signed_out", "budget"])
def test_limit_never_uses_a_saved_key_even_if_funded(client, monkeypatch, reason):
    main, [key], _ = studio(client)
    model = Model(client, monkeypatch, reason)
    planned, error = plan(client, "hi")
    assert planned is None and error["out"]["offer"] is None
    assert [c["account"] for c in model.calls] == [main]
    if reason == "limit":
        _, stopped = plan(client, "hi", run="tab2")
        assert stopped["out"]["resets_at"] == RESETS and len(model.calls) == 1



def test_no_key_says_which_account_is_out_and_when_it_is_back_and_keeps_what_was_done(client, monkeypatch):
    main, _, _ = studio(client, keys=0)
    model = Model(client, monkeypatch, "answer", "tool+limit", "answer")
    plan(client, "hi")
    planned, error = plan(client, "make the trailer", history=[{"instruction": "hi", "reply": "Done."}])
    assert planned is None and error["out"]["account"]["label"] == "Studio Claude" and error["out"]["offer"] is None
    assert error["out"]["resets_at"] == RESETS
    assert error["message"].startswith("Studio Claude reached its limit. It is back at") and "API key" not in error["message"]
    assert model.renders == 1
    # the next message (the account is back) is told what the cut-off one did, so nothing is done twice
    client.app.state.db.run("DELETE FROM claude_account_rests")
    plan(client, "make the trailer", history=[{"instruction": "hi", "reply": "Done."}])
    assert claude_takeover.INTERRUPTED.split("{")[0] in model.calls[-1]["message"] and model.renders == 1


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


def test_spend_is_counted_from_the_tokens_claude_reported(client, here, tmp_path):
    main, [key], _ = studio(client, budget=10)
    claude.SPEND = claude_takeover.Spending(client.app.state.db)
    account = key_account(key, "Team key", "sk-ant-team-key-0001")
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
    assert claude_takeover.out_words(account, "limit", None) == "Main account reached its limit."
    assert agent_threads.OVERLOADED_WAITS == (5, 15)
    assert claude_takeover.continuing([], "hi").endswith("Answer the message:\nhi")

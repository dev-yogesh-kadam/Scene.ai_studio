"""Several Claude accounts (claude_accounts.py, migration 0028): each call runs on its own account, a chat stays on its
account, a subscription serves only its owner, and signing in or limits of one account never touch another's. Claude
Code is the fake `claude` (fixtures/fake_claude.py), each account a folder of its own: nothing reaches Anthropic or this
machine's own Claude Code."""

from orgs_help import quick_id
import asyncio
import json
import sys

import psycopg
import pytest

from scene import claude, claude_accounts, claude_connection, runs as runs_module
from scene.api import agent_threads
from scene.providers import registry
from test_api import console, register
from test_claude_connection import FAKE_CLAUDE, MESSAGES, SCHEMA, runs, service
from test_schema import scratch  # noqa: F401 (a fixture)


# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

LIMITS_A = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.81, "resetsAt": 4102444800, "status": "allowed"}}}
LIMITS_B = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.12, "resetsAt": 4102444800, "status": "allowed"}}}


@pytest.fixture
def here(monkeypatch, tmp_path):
    """The fake `claude` in place of this PC's, with a key in the studio's own environment (never to reach a
    subscription's calls) and no CLAUDE_CONFIG_DIR of the studio's own. Returns the file its runs are written in."""
    log = tmp_path / "runs.jsonl"
    monkeypatch.setattr(claude, "find", lambda: str(FAKE_CLAUDE))
    monkeypatch.setattr(claude, "RUN_WITH", (sys.executable,))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-in-the-studios-own-environment")
    for name in ("FAKE_CLAUDE_SAY", "FAKE_CLAUDE_AUTH", "FAKE_CLAUDE_LIMITS", "FAKE_CLAUDE_AUTH_FILE", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    return log


def subscription(folder, account_id, label, owner=None, **more):
    folder.mkdir(parents=True, exist_ok=True)
    return dict({"id": account_id, "kind": claude.SUBSCRIPTION, "label": label, "api_key": "", "config_dir": str(folder),
                 "limit": None, "owner_id": owner, "refused": ""}, **more)


def key_account(account_id, label, secret):
    return {"id": account_id, "kind": claude.KEY, "label": label, "api_key": secret, "config_dir": "", "limit": None,
            "owner_id": None, "refused": ""}


# ---------------------------------------------------------------- two accounts side by side

def test_two_accounts_answering_at_the_same_time_never_mix_folder_key_limits_or_errors(here, tmp_path):
    a = subscription(tmp_path / "acct-a", 11, "Main account")
    b = subscription(tmp_path / "acct-b", 12, "Second account")
    k = key_account(13, "Team key", "sk-ant-team-key-0013")
    (tmp_path / "acct-a" / "fake-limits.json").write_text(json.dumps(LIMITS_A), encoding="utf-8")
    (tmp_path / "acct-b" / "fake-limits.json").write_text(json.dumps(LIMITS_B), encoding="utf-8")

    async def all_at_once():
        return await asyncio.gather(*(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=x) for x in (a, b, k, a, b)))
    asyncio.run(all_at_once())
    seen = runs(here)
    assert len(seen) == 5
    by_folder = {}
    for run in seen:
        by_folder.setdefault(run["config_dir"], []).append(run)
    assert sorted(len(v) for v in by_folder.values()) == [1, 2, 2]
    assert all(r["api_key"] is None for r in by_folder[str(tmp_path / "acct-a")] + by_folder[str(tmp_path / "acct-b")])
    [keyed] = by_folder[None]   # the key runs in Claude Code's own folder, with its own key and none other
    assert keyed["api_key"] == "sk-ant-team-key-0013"
    assert claude.limits_of(a)["five_hour"]["utilization"] == 0.81
    assert claude.limits_of(b)["five_hour"]["utilization"] == 0.12
    assert claude.limits_of(k) == {}

    # one account signed out: its own words, the other answers as before
    (tmp_path / "acct-b" / "fake-say.txt").write_text("signed_out", encoding="utf-8")

    async def one_fails():
        return await asyncio.gather(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=a),
                                    claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=b), return_exceptions=True)
    answered, failed = asyncio.run(one_fails())
    assert json.loads(answered[0]) == {"reply": "hello"}
    assert isinstance(failed, claude.Failed) and "Second account is not signed in" in str(failed)
    assert "Main account" not in str(failed)


def test_a_key_account_runs_where_the_studio_started_claude_code_and_a_subscription_in_its_own_folder(here, tmp_path, monkeypatch):
    """A call's env may never name the folder (claude_policy refuses CLAUDE_CONFIG_DIR); the account alone does."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "studios-own"))
    a = subscription(tmp_path / "acct-a", 11, "Second account")
    asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=a))
    asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=key_account(13, "Key", "sk-ant-k-0013")))
    first, second = runs(here)
    assert first["config_dir"] == str(tmp_path / "acct-a") and second["config_dir"] == str(tmp_path / "studios-own")
    from scene import claude_policy
    with pytest.raises(claude_policy.Refused, match="CLAUDE_CONFIG_DIR"):
        claude_policy.environment({"CLAUDE_CONFIG_DIR": str(tmp_path)})


def test_an_accounts_lower_limit_holds_its_calls_while_others_go_on(here, tmp_path):
    a = subscription(tmp_path / "acct-a", 11, "Main account", limit=1)
    b = subscription(tmp_path / "acct-b", 12, "Second account")
    most = {"a": 0, "b": 0, "now_a": 0, "now_b": 0}
    real = claude._run

    async def watched(args, line, room, timeout, files=None, program=None, account=None):
        name = "a" if account["id"] == 11 else "b"
        most["now_" + name] += 1
        most[name] = max(most[name], most["now_" + name])
        try:
            await asyncio.sleep(0.05)
            return await real(args, line, room, timeout, files, program, account)
        finally:
            most["now_" + name] -= 1
    claude._run = watched

    async def go():
        await asyncio.gather(*(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=x) for x in (a, a, b, b)))
    try:
        asyncio.run(go())
    finally:
        claude._run = real
    assert most["a"] == 1 and most["b"] == 2


# ---------------------------------------------------------------- the owner rule, on the server

def test_shared_subscription_requires_signed_in_user(tmp_path):
    account = subscription(tmp_path / "shared", 11, "Shared", info={"shared": True})
    for role in ("member", "admin"):
        assert claude.may_run(account, {"id": 8, "role": role})
    assert not claude.may_run(account, None)
    assert not claude.may_run(account, {})
    account["owner_id"] = 7
    assert not claude.may_run(account, {"id": 8, "role": "member"})


def test_a_subscription_is_refused_to_anyone_but_its_owner_at_the_last_check(here, tmp_path):
    a = subscription(tmp_path / "acct-a", 11, "Main account", owner=7)
    claude.CALLER.set({"id": 8, "role": "member"})
    with pytest.raises(claude.Failed, match="serves only the Studio user who owns it"):
        asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=a))
    claude.CALLER.set({"id": 7, "role": "member"})
    asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=a))
    nobodys = subscription(tmp_path / "acct-b", 12, "Second account")   # no owner yet: admins only
    claude.CALLER.set({"id": 8, "role": "member"})
    with pytest.raises(claude.Failed):
        asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=nobodys))
    claude.CALLER.set({"id": 9, "role": "admin"})
    asyncio.run(claude.ask(service(tmp_path), "sonnet", MESSAGES, SCHEMA, account=nobodys))
    claude.CALLER.set(None)
    assert len(runs(here)) == 2


def accounts_in(client):
    """The test studio's subscription (the first account, migration 0028) and the Anthropic provider's id."""
    db = client.app.state.db
    providers = registry.providers(db)
    local = next(r for r in providers if r["kind"] == "claude_local")
    anthropic = next(r for r in providers if r["kind"] == "anthropic")
    [main] = registry.keys(db, local["id"])
    return main, anthropic


def model_seen(monkeypatch, client):
    """The agent's model answers "Hi."; the account each call ran on (claude.ACCOUNT) is written down."""
    seen = []

    async def fake_ask(system, message, workflow_ids, history=(), model=None, thread=None):
        seen.append(dict(claude.ACCOUNT.get() or {}))   # answered by the model picked: its thread is kept
        return {"thought": "", "reply": "Hi.", "steps": [], "model": await client.app.state.agent.pick_model(model)}
    monkeypatch.setattr(client.app.state.agent, "ask", fake_ask)
    return seen


def test_a_member_never_gets_a_subscription_not_even_by_sending_its_id(client, monkeypatch):
    main, anthropic = accounts_in(client)
    db = client.app.state.db
    owner = register(client)   # the first account: an admin
    db.run("UPDATE provider_keys SET owner_id = ? WHERE id = ?", (owner["id"], main["id"]))
    client.cookies.clear()
    register(client, email="member@example.com", name="Mo")
    seen = model_seen(monkeypatch, client)
    # nothing set up for a member: told so, in the stream, and nothing reaches the model as the subscription
    shown = client.get("/api/agent/account", params={"run": "tab1", "project_id": quick_id(client)}).json()
    assert shown == {"account": None, "accounts": [], "default": None}
    picked = client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "account": main["id"]})
    assert picked.status_code == 403 and "serves only" in picked.json()["detail"]
    assert client.put("/api/agent/account/default", json={"account": main["id"]}).status_code == 403
    assert claude.may_run(claude_accounts.by_id(db, client.app.state.settings, main["id"]), {"id": 999, "role": "member"}) is False
    # with an API key, the member's chat runs on it, never the owner's subscription
    key_id = registry.add_key(db, anthropic["id"], "sk-ant-team-key-0001", "Team key", status="ok")
    assert client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1"}).json()["reply"] == "Hi."
    assert seen[-1]["id"] == key_id and seen[-1]["kind"] == claude.KEY
    assert client.get("/api/agent/account", params={"run": "tab1", "project_id": quick_id(client)}).json()["accounts"] == []   # no choice: no names


def test_nothing_set_up_says_so(client):
    with pytest.raises(claude.Failed, match="isn't set up for your account yet. Ask an admin."):
        asyncio.run(claude.guarded(claude_accounts.for_work(client.app.state.db, client.app.state.settings, {"id": 2, "role": "member"})))


# ---------------------------------------------------------------- a chat keeps its account

def test_a_chat_stays_on_its_account_across_a_restart_and_moves_only_when_picked(client, monkeypatch):
    from scene.main import create_app
    from fastapi.testclient import TestClient
    main, anthropic = accounts_in(client)
    db = client.app.state.db
    owner = register(client)   # the first account: an admin
    db.run("UPDATE provider_keys SET owner_id = ? WHERE id = ?", (owner["id"], main["id"]))
    key_id = registry.add_key(db, anthropic["id"], "sk-ant-team-key-0001", "Team key", status="ok", priority=5)
    seen = model_seen(monkeypatch, client)
    # the owner's new chat takes their own subscription
    assert client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1"}).json()["account"]["id"] == main["id"]
    shown = client.get("/api/agent/account", params={"run": "tab1", "project_id": quick_id(client)}).json()
    assert shown["account"]["label"] == "Main account" and {a["id"] for a in shown["accounts"]} == {main["id"], key_id}
    # their default changes: the chat stays where it is, a new chat takes the new default
    assert client.put("/api/agent/account/default", json={"account": key_id}).json() == {"default": key_id}
    client.post("/api/agent/plan", json={"instruction": "again", "run": "tab1"})
    assert seen[-1]["id"] == main["id"]
    client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab2"})
    assert seen[-1]["id"] == key_id
    # a restart: the chat still runs on its account (kept in its thread, in the database)
    with TestClient(create_app(client.app.state.settings)) as again:
        again.cookies.update(client.cookies)
        assert again.get("/api/agent/account", params={"run": "tab1", "project_id": quick_id(client)}).json()["account"]["id"] == main["id"]
    # picked by hand: the same folder (the key and the first account share Claude Code's own) goes on in its session
    planned = client.post("/api/agent/plan", json={"instruction": "on the key", "run": "tab1", "account": key_id}).json()
    assert seen[-1]["id"] == key_id and planned["account"]["id"] == key_id
    assert any("now runs on Team key" in str(a.get("text")) for a in planned["activity"])
    with db.transaction():
        row = db.one("SELECT account_id FROM claude_sessions WHERE run = 'tab1'")
    assert row["account_id"] == key_id


def test_another_folder_starts_a_new_session_carrying_the_whole_conversation():
    thread = {"id": "s-old", "account": 1, "folder": ""}
    agent_threads._on_account(thread, {"id": 2, "kind": claude.KEY, "config_dir": ""})
    assert thread["id"] == "s-old" and thread["account"] == 2   # Claude Code's own folder: the session resumes
    agent_threads._on_account(thread, {"id": 3, "kind": claude.SUBSCRIPTION, "config_dir": "C:/x/3"})
    assert thread["id"] is None and thread["new_folder"] and thread["folder"] == "C:/x/3"


def test_the_first_accounts_old_sessions_still_resume(client):
    """A thread kept before there were accounts (no "account" in it) goes on with the first account, in its session."""
    main, _ = accounts_in(client)
    admin = register(client)   # the first account: an admin
    db = client.app.state.db
    user = {"id": admin["id"], "role": "admin"}
    runs_module.keep_thread(db, admin["id"], "tab1", 0, {"id": "s-from-before", "sent": 3, "last": agent_threads._said("x")})
    state = client.app.state
    account, changed, _ = agent_threads.chat_account(state, user, 0, {"run": "tab1"})
    assert account["id"] == main["id"] and changed == ""
    claude.ACCOUNT.set(account)
    try:
        thread = agent_threads._thread(state, user, 0, {"run": "tab1", "history": [{"reply": "x"}]}, "claude/sonnet", "SYSTEM")
    finally:
        claude.ACCOUNT.set(None)
    assert thread["id"] == "s-from-before" and thread["account"] == main["id"] and not thread.get("new_folder")


# ---------------------------------------------------------------- signing in

def test_signing_in_one_account_never_disturbs_another(here, tmp_path):
    a, b = tmp_path / "acct-a", tmp_path / "acct-b"
    a.mkdir()
    b.mkdir()

    async def go():
        link_a = await claude_connection.login_start(str(a))
        link_b = await claude_connection.login_start(str(b))
        assert link_a["link"] and link_b["link"]
        said = await claude_connection.login_code("good-code#s1", str(b))
        return said
    said = asyncio.run(go())
    assert said["signed_in"] is True
    assert claude_connection.login_waiting(str(a)) is not None and claude_connection.login_waiting(str(b)) is None
    assert (b / "fake-auth.txt").read_text() == "signed_in" and not (a / "fake-auth.txt").exists()
    asyncio.run(claude_connection.login_cancel(str(a)))
    asyncio.run(claude_connection.logout(str(b)))
    assert (b / "fake-auth.txt").read_text() == "signed_out"
    assert asyncio.run(claude_connection.signin(True, str(a)))["signed_in"] is True   # untouched: it never signed out


def test_the_console_adds_a_subscription_once_and_lists_it_without_a_key(client, here, tmp_path):
    register(client)   # the first account: the admin
    admin = console(client)
    main, _ = accounts_in(client)
    started = admin.post("/api/admin/claude-connection/accounts/signin").json()
    assert started["link"].startswith("https://") and started["pending"].startswith("new-")
    folder = claude_accounts.root(client.app.state.settings) / started["pending"]
    (folder / "fake-email.txt").write_text("second@example.com", encoding="utf-8")
    added = admin.post("/api/admin/claude-connection/accounts/signin/code",
                       json={"pending": started["pending"], "code": "good-code#s1", "label": "Second"}).json()
    new = next(a for a in added["accounts"] if a["id"] == added["added"])
    assert new["email"] == "second@example.com" and new["kind"] == "subscription" and new["signed_in"] is True
    assert "config_dir" not in new and "api_key" not in new
    row = registry.key(client.app.state.db, added["added"])
    assert row["config_dir"].endswith(str(added["added"])) and row["owner_id"] is None
    # the same Claude account twice: refused, its folder removed
    again = admin.post("/api/admin/claude-connection/accounts/signin").json()
    again_folder = claude_accounts.root(client.app.state.settings) / again["pending"]
    (again_folder / "fake-email.txt").write_text("second@example.com", encoding="utf-8")
    refused = admin.post("/api/admin/claude-connection/accounts/signin/code",
                         json={"pending": again["pending"], "code": "good-code#s1"})
    assert refused.status_code == 400 and "added already" in refused.json()["detail"] and not again_folder.exists()
    url = "/api/admin/claude-connection/accounts/{}".format(main["id"])
    result = admin.patch(url, json={"owner_id": "everyone"})
    assert result.status_code == 200
    shared = next(a for a in result.json()["accounts"] if a["id"] == main["id"])
    assert shared["shared"] and shared["owner_id"] is None
    result = admin.patch(url, json={"owner_id": None})
    assert not next(a for a in result.json()["accounts"] if a["id"] == main["id"])["shared"]
    # owner, rename, switch off: each in the audit log
    owner = client.app.state.db.one("SELECT id FROM users ORDER BY id LIMIT 1")["id"]
    admin.patch("/api/admin/claude-connection/accounts/{}".format(main["id"]), json={"owner_id": owner, "label": "Yogesh's Max"})
    listed = admin.get("/api/admin/claude-connection/accounts").json()
    first = next(a for a in listed["accounts"] if a["id"] == main["id"])
    assert first["owner_id"] == owner and first["label"] == "Yogesh's Max"
    logged = [r["action"] for r in client.app.state.db.all("SELECT action FROM audit_log")]
    assert "Added a Claude subscription" in logged and "Changed a Claude account" in logged
    assert "good-code" not in json.dumps(client.app.state.db.all("SELECT * FROM audit_log"), default=str)


def test_removing_an_account_in_use_asks_first_and_says_how_many_chats(client):
    register(client)   # the first account: the admin
    admin = console(client)
    main, _ = accounts_in(client)
    db = client.app.state.db
    user = db.one("SELECT id FROM users ORDER BY id LIMIT 1")["id"]
    db.run("INSERT INTO claude_sessions (ref, user_id, run, started, active, account_id) VALUES ('SESx', ?, 'tab1', 1, 1, ?)",
           (user, main["id"]))
    asked = admin.delete("/api/admin/claude-connection/accounts/{}".format(main["id"]))
    assert asked.status_code == 409 and asked.json()["detail"].startswith("1 chat uses Main account")
    assert admin.delete("/api/admin/claude-connection/accounts/{}?confirm=true".format(main["id"])).status_code == 200
    assert registry.key(db, main["id"]) is None


# ---------------------------------------------------------------- the migration

def test_the_migration_makes_the_signed_in_account_the_first_and_goes_back(scratch):  # noqa: F811
    from scene import schema
    schema.upgrade(scratch, "0027")
    limits = {"five_hour": {"utilization": 0.4, "resets_at": 4102444800, "seen": 1}}
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO settings (key, value) VALUES ('claude_plan_limits', %s)", (json.dumps(limits),))
    schema.upgrade(scratch, "0028")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        [(label, folder, info, owner)] = conn.execute(
            "SELECT k.label, k.config_dir, k.info, k.owner_id FROM provider_keys k JOIN providers p ON p.id = k.provider_id "
            "WHERE p.kind = 'claude_local'").fetchall()
        assert (label, folder, owner) == ("Main account", "", None) and info["limits"] == limits
        assert conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'claude_sessions' "
                            "AND column_name = 'account_id'").fetchone()[0] == 1
    schema.downgrade(scratch, "0027")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT count(*) FROM provider_keys k JOIN providers p ON p.id = k.provider_id "
                            "WHERE p.kind = 'claude_local'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'provider_keys' "
                            "AND column_name IN ('owner_id', 'config_dir', 'email')").fetchone()[0] == 0
        assert json.loads(conn.execute("SELECT value FROM settings WHERE key = 'claude_plan_limits'").fetchone()[0]) == limits
    schema.upgrade(scratch)


@pytest.mark.skipif(sys.platform != "win32", reason="the folder rights are Windows' (icacls)")
def test_a_subscriptions_folder_is_readable_only_by_the_studios_user(tmp_path):
    import subprocess
    folder = claude_accounts.make_private(tmp_path / "claude-accounts" / "5")
    rights = subprocess.run(["icacls", str(folder)], capture_output=True, text=True).stdout
    granted = [line for line in rights.splitlines()[:-2] if ":" in line.replace(str(folder), "")]
    assert len(granted) == 1 and "(F)" in granted[0]   # one entry: the studio's own user, full; nothing inherited
    (folder / "check.txt").write_text("the studio can still write here", encoding="utf-8")

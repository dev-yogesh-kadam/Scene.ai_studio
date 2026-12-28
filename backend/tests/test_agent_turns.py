"""The agent's turns (turns.py, migration 0037): a message sent with a turn id runs on the server, so a refresh, a closed
page or a dropped connection neither loses it nor stops it. Only Stop, deleting the tab, nobody watching for
UNWATCHED_LIMIT, or the studio stopping (interrupted) ends it early; it is charged once, and never run twice."""

from orgs_help import org_balance  # Task 5: credits are an organization's
import pytest
import asyncio
import json
import time

from fastapi.testclient import TestClient

from conftest import with_claude
from orgs_help import quick_id
from scene import schema, turns
from scene.api import deps, workspace
from scene.main import create_app
from test_agent_conversation import model
from test_api import register
from test_schema import scratch  # noqa: F401 (a fixture)


# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

USED = {"prompt": 100_000, "cached": 90_000, "written": 9_000, "answer": 2_000}   # $0.134 at Opus 5.5's prices
COST = 168   # Task 9: at the landed ₹100 a dollar and the agent's markup 1.25 (was 118 at ₹88, no markup)
ANSWER = {"thought": "A dog shot.", "reply": "Here it is.", "steps": [], "model": "claude/opus", "tokens": USED}
TURN = "turn-aaaaaaaa1"


def event(client):
    async def make():
        return asyncio.Event()
    return client.portal.call(make)


def held(monkeypatch, client, answer=ANSWER):
    """The agent's model answers `answer` once released (release()); `asked` holds each message it was asked."""
    asked = model(monkeypatch, client, answer)
    gate = event(client)

    async def ask(system, message, workflow_ids, history=(), model=None):
        asked.append(message)
        await gate.wait()
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def pick(wanted=None):
        return wanted or "claude/opus"
    monkeypatch.setattr(client.app.state.agent, "ask", ask)
    monkeypatch.setattr(client.app.state.agent, "pick_model", pick)
    return asked, lambda: client.portal.call(gate.set)


class Page:
    """A page's request that may go away in the middle, as a refresh does: the app is called straight (ASGI) in the
    test client's loop, and leave() says the browser disconnected. `lines` are the JSON lines it read so far."""

    def __init__(self, client, method, path, body=None):
        self.client, self.lines, self.status, self.buffer = client, [], None, b""
        self.gone = event(client)
        path, _, query = path.partition("?")
        cookie = "; ".join("{}={}".format(k, v) for k, v in client.cookies.items())
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
                 "headers": [(b"host", b"testserver"), (b"accept", b"application/x-ndjson"),
                             (b"content-type", b"application/json"), (b"cookie", cookie.encode())],
                 "client": ("testclient", 50000), "server": ("testserver", 80)}
        sent = [False]

        async def receive():
            if not sent[0]:
                sent[0] = True
                return {"type": "http.request", "body": json.dumps(body or {}).encode(), "more_body": False}
            await self.gone.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                self.status = message["status"]
            elif message["type"] == "http.response.body":
                self.buffer += message.get("body", b"")
                *done, self.buffer = self.buffer.split(b"\n")
                self.lines += [json.loads(line) for line in done if line.strip()]
        self.future = client.portal.start_task_soon(client.app, scope, receive, send)

    def shown(self):
        return [line for line in self.lines if line.get("type") != "ping"]

    def wait(self, check, seconds=10):
        until = time.monotonic() + seconds
        while not check(self):
            assert time.monotonic() < until, "waited too long; read so far: {}".format(self.lines)
            time.sleep(0.02)

    def leave(self):
        self.client.portal.call(self.gone.set)
        self.future.result(timeout=10)

    def finish(self):
        self.future.result(timeout=10)
        return self.shown()


def send(client, turn=TURN, run="tab1", text="hi", **extra):
    # since 0039 the agent works only in a project of an organization: the person's Quick creations, as the page sends
    extra.setdefault("project_id", quick_id(client))
    return Page(client, "POST", "/api/agent/plan",
                dict({"instruction": text, "run": run, "turn": turn, "shown": text, "parts": [{"text": text}]}, **extra))


def until(check, seconds=10):
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.02)


def row(client, turn=TURN):
    from scene.db import as_everyone
    with as_everyone():
        return client.app.state.db.one("SELECT * FROM agent_turns WHERE id = ?", (turn,))


def credits(client):
    return org_balance(client)


def open_turn(client, run="tab1"):
    return client.get("/api/agent/turns", params={"run": run, "project_id": quick_id(client)}).json()["turn"]


def test_a_reload_in_the_middle_shows_the_message_the_work_so_far_and_then_the_answer_once(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client)
    before = credits(client)
    first = send(client)
    until(lambda: asked)
    first.wait(lambda p: p.shown())   # the work so far: at least where it is
    first.leave()   # the refresh: the page goes away, the turn does not
    assert row(client)["state"] == "running"
    found = open_turn(client)
    assert found["id"] == TURN and found["state"] == "running" and found["instruction"] == "hi"
    assert found["parts"] == [{"text": "hi"}] and found["auto"] is False and found["started"] > 0
    again = Page(client, "GET", "/api/agent/turns/{}/watch".format(TURN))
    again.wait(lambda p: len(p.shown()) >= len(first.shown()))
    assert again.shown()[:len(first.shown())] == first.shown()   # everything the first page had seen
    release()
    lines = again.finish()
    assert [line["type"] for line in lines].count("plan") == 1 and lines[-1]["type"] == "plan"
    assert lines[-1]["reply"] == "Here it is." and lines[-1]["llm"]["credits"] == COST
    assert len(asked) == 1   # the model was asked once
    assert credits(client) == before - COST   # and charged once
    done = client.get("/api/agent/turns/" + TURN).json()["turn"]
    assert done["state"] == "done" and done["answer"]["reply"] == "Here it is." and done["finished"]
    # watched again once it ended: the answer from its row, once; still nothing more charged or asked
    late = [json.loads(line) for line in client.get("/api/agent/turns/{}/watch".format(TURN)).text.splitlines() if line]
    assert [line["type"] for line in late] == ["plan"] and late[0]["reply"] == "Here it is."
    assert len(asked) == 1 and credits(client) == before - COST
    # kept by the page: first only the first time; then the tab has no open turn
    assert client.post("/api/agent/turns/{}/kept".format(TURN)).json() == {"first": True}
    assert client.post("/api/agent/turns/{}/kept".format(TURN)).json() == {"first": False}
    assert open_turn(client) is None


def test_a_turn_finished_with_no_page_open_is_there_in_a_new_window(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client)
    page = send(client)
    until(lambda: asked)
    page.leave()   # the page is closed
    release()
    until(lambda: row(client)["state"] == "done")
    assert not client.app.state.turns.live
    # a new window of the same user: the tab's open turn is the finished one, with its answer
    window = TestClient(client.app)
    window.cookies.update(client.cookies)
    found = window.get("/api/agent/turns", params={"run": "tab1", "project_id": quick_id(client)}).json()["turn"]
    assert found["state"] == "done" and found["answer"]["reply"] == "Here it is." and found["instruction"] == "hi"
    assert len(asked) == 1 and credits(client) == 500 - COST


def test_an_automatic_continue_the_run_goes_on_after_a_reload(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client, dict(ANSWER, reply="Carried on."))
    page = send(client, text="Continue the run: you saved your work.", shown="Continue the run",
                parts=[{"text": "Continue the run"}], auto=True)
    until(lambda: asked)
    page.leave()
    found = open_turn(client)
    assert found["state"] == "running" and found["auto"] is True and found["instruction"] == "Continue the run"
    release()
    until(lambda: row(client)["state"] == "done")
    assert open_turn(client)["answer"]["reply"] == "Carried on." and len(asked) == 1


def test_stop_after_a_reload_stops_it_and_nothing_comes_back(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client)
    page = send(client)
    until(lambda: asked)
    page.leave()
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).json() == {"state": "stopped"}
    assert row(client)["state"] == "stopped" and not client.app.state.turns.live
    release()   # the model's answer, had it come, goes nowhere
    lines = [json.loads(line) for line in client.get("/api/agent/turns/{}/watch".format(TURN)).text.splitlines() if line]
    assert lines == [{"type": "stopped"}]
    assert credits(client) == 500 and len(asked) == 1
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).json() == {"state": "stopped"}   # twice: the same
    # the page keeps the stop (nothing to add): the next reload finds nothing
    assert open_turn(client)["state"] == "stopped"
    assert client.post("/api/agent/turns/{}/kept".format(TURN)).json() == {"first": True}
    assert open_turn(client) is None


def test_stop_of_a_finished_turn_says_it_is_done(client, monkeypatch):
    register(client)
    model(monkeypatch, client, ANSWER)
    send(client).finish()
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).json() == {"state": "done"}
    assert row(client)["state"] == "done"


def test_the_same_turn_id_twice_is_one_turn_and_another_message_waits(client, monkeypatch):
    register(client)
    monkeypatch.setitem(deps.LIMITS, "agent", (2, 300))
    asked, release = held(monkeypatch, client)
    first = send(client)
    until(lambda: asked)
    second = send(client)   # sent again (a retry): it watches the same turn
    third = send(client)
    # another message to the same tab while it runs: refused, with the running turn's id, and not counted
    other = client.post("/api/agent/plan", json={"instruction": "and a cat", "run": "tab1", "turn": "turn-bbbbbbbb2"},
                        headers={"Accept": "application/x-ndjson"})
    assert other.status_code == 409 and other.json()["turn"] == TURN and "still answering" in other.json()["detail"]
    assert row(client, "turn-bbbbbbbb2") is None
    release()
    for page in (first, second, third):
        lines = page.finish()
        assert [line["type"] for line in lines].count("plan") == 1 and lines[-1]["reply"] == "Here it is."
    assert len(asked) == 1 and credits(client) == 500 - COST
    # once it ended, the same id again: its answer, nothing run, nothing charged, and still not counted
    for _ in range(3):
        again = client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": TURN},
                            headers={"Accept": "application/x-ndjson"})
        assert [json.loads(line)["type"] for line in again.text.splitlines() if line] == ["plan"]
    for _ in range(3):
        client.get("/api/agent/turns/{}/watch".format(TURN))
        client.get("/api/agent/turns", params={"run": "tab1"})
    assert len(asked) == 1 and credits(client) == 500 - COST
    # the one message counted so far leaves room for one more; then the limit is reached
    model(monkeypatch, client, ANSWER)
    assert client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": "turn-cccccccc3"},
                       headers={"Accept": "application/x-ndjson"}).status_code == 200
    assert client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": "turn-dddddddd4"},
                       headers={"Accept": "application/x-ndjson"}).status_code == 429


def test_another_users_turn_is_not_found_on_any_route(client, monkeypatch):
    register(client, email="ada@example.com")
    model(monkeypatch, client, ANSWER)
    send(client).finish()
    client.cookies.clear()
    register(client, email="bob@example.com")
    assert client.get("/api/agent/turns/" + TURN).status_code == 404
    assert client.get("/api/agent/turns/{}/watch".format(TURN)).status_code == 404
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).status_code == 404
    assert client.post("/api/agent/turns/{}/kept".format(TURN)).status_code == 404
    assert client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": TURN},
                       headers={"Accept": "application/x-ndjson"}).status_code == 404
    assert open_turn(client) is None
    assert row(client)["kept"] is None and row(client)["state"] == "done"   # untouched


def test_a_failed_turn_is_kept_with_its_error(client, monkeypatch):
    from scene import agent
    register(client)
    model(monkeypatch, client, agent.AgentError("Claude can't be reached."))
    lines = send(client).finish()
    assert lines[-1] == {"type": "error", "message": "Claude can't be reached."}
    found = open_turn(client)
    assert found["state"] == "error" and found["error"] == "Claude can't be reached." and found["out"] is None
    late = [json.loads(line) for line in client.get("/api/agent/turns/{}/watch".format(TURN)).text.splitlines() if line]
    assert late == [{"type": "error", "message": "Claude can't be reached."}]


def test_a_plain_answer_and_a_message_without_a_turn_are_as_before(client, monkeypatch):
    register(client)
    model(monkeypatch, client, ANSWER)
    plain = client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": TURN}).json()
    assert plain["reply"] == "Here it is." and "type" not in plain
    response = client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1"}, headers={"Accept": "application/x-ndjson"})
    assert json.loads(response.text.splitlines()[-1])["type"] == "plan"
    assert client.app.state.db.one("SELECT COUNT(*) AS n FROM agent_turns")["n"] == 0
    bad = client.post("/api/agent/plan", json={"instruction": "hi", "turn": "no"}, headers={"Accept": "application/x-ndjson"})
    assert bad.status_code == 400


def test_a_restart_in_the_middle_leaves_the_turn_interrupted_and_never_runs_it_again(client, monkeypatch):
    settings = client.app.state.settings
    register(client)
    with TestClient(create_app(settings)) as first:
        with_claude(first.app.state.agent)
        first.cookies.update(client.cookies)
        asked, release = held(monkeypatch, first)
        page = send(first)
        until(lambda: asked)
        page.leave()
        assert row(client)["state"] == "running"
    # the studio stopped: its running turn is interrupted, not left running
    assert row(client)["state"] == "interrupted" and row(client)["finished"]
    with TestClient(create_app(settings)) as again:
        again.cookies.update(client.cookies)
        found = again.get("/api/agent/turns", params={"run": "tab1", "project_id": quick_id(again)}).json()["turn"]
        assert found["state"] == "interrupted" and found["instruction"] == "hi"
        assert not again.app.state.turns.live
    assert len(asked) == 1 and credits(client) == 500


def test_a_turn_nobody_watches_is_stopped_after_the_limit(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client)
    page = send(client)
    until(lambda: asked)
    monkeypatch.setattr(turns, "UNWATCHED_LIMIT", 0)
    sweep = client.app.state.turns.sweep
    client.portal.call(sweep)
    assert row(client)["state"] == "running"   # watched: it goes on
    page.leave()
    time.sleep(0.01)
    client.portal.call(sweep)
    until(lambda: row(client)["state"] == "stopped")
    release()
    assert credits(client) == 500


def test_deleting_the_tab_stops_its_turn_and_removes_its_rows(client, monkeypatch):
    register(client)
    model(monkeypatch, client, ANSWER)
    send(client, turn="turn-other0001", run="tab2").finish()   # another tab's turn stays
    asked, release = held(monkeypatch, client)
    page = send(client)
    until(lambda: asked)
    page.leave()
    assert client.delete("/api/boards/agent-tab1", params={"project": quick_id(client)}).json() == {"ok": True}
    assert row(client) is None and not client.app.state.turns.live
    assert row(client, "turn-other0001")["state"] == "done"
    release()
    assert credits(client) == 500 - COST   # the other tab's turn only


def test_kept_and_old_rows_are_cleaned_up(client):
    me = register(client)
    db = client.app.state.db
    # (id, state, kept that many seconds ago or None, started that many days ago)
    for turn_id, state, kept, days in (("turn-kept00001", "done", turns.KEPT_FOR + 60, 0), ("turn-old000001", "error", None, 8),
                                       ("turn-fresh0001", "done", None, 0), ("turn-oldrun001", "stopped", None, 8),
                                       ("turn-justkept1", "done", 5, 0)):
        db.run("INSERT INTO agent_turns (id, user_id, tab, state, started, kept) VALUES (?, ?, 'tab1', ?, "
               "now() - make_interval(days => ?), now() - make_interval(secs => ?))",
               (turn_id, me["id"], state, days, kept if kept is not None else 0))
        if kept is None:
            db.run("UPDATE agent_turns SET kept = NULL WHERE id = ?", (turn_id,))
    client.portal.call(client.app.state.turns.sweep)
    # kept a moment ago stays for KEPT_FOR: the same id sent again still finds its turn
    assert sorted(r["id"] for r in db.all("SELECT id FROM agent_turns")) == ["turn-fresh0001", "turn-justkept1"]


def test_the_same_id_soon_after_it_was_kept_still_joins_its_turn(client, monkeypatch):
    register(client)
    asked = model(monkeypatch, client, ANSWER)
    send(client).finish()
    assert client.post("/api/agent/turns/{}/kept".format(TURN)).json() == {"first": True}
    client.portal.call(client.app.state.turns.sweep)
    again = client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": TURN},
                        headers={"Accept": "application/x-ndjson"})
    assert [json.loads(line)["type"] for line in again.text.splitlines() if line] == ["plan"]
    assert len(asked) == 1 and credits(client) == 500 - COST


def test_a_turn_whose_end_could_not_be_written_does_not_block_its_tab(client, monkeypatch):
    register(client)
    asked = model(monkeypatch, client, ANSWER)
    tries = []

    async def broken(self, turn, state, line):
        tries.append(state)
        raise RuntimeError("the database went away")
    monkeypatch.setattr(turns.Turns, "_finish", broken)
    lines = send(client).finish()
    assert lines[-1]["type"] == "plan" and tries == ["done", "done"]   # tried twice; the page still got its answer
    assert row(client)["state"] == "running" and not client.app.state.turns.live
    monkeypatch.undo()
    model(monkeypatch, client, ANSWER)
    client.portal.call(client.app.state.turns.sweep)
    assert row(client)["state"] == "running"   # just started: left a moment, in case its task is on its way
    client.app.state.db.run("UPDATE agent_turns SET started = now() - make_interval(secs => ?) WHERE id = ?",
                            (turns.ORPHAN_AFTER + 5, TURN))
    client.portal.call(client.app.state.turns.sweep)
    assert row(client)["state"] == "interrupted"
    # the tab takes a new message again
    assert client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": "turn-next00001"},
                       headers={"Accept": "application/x-ndjson"}).status_code == 200
    assert len(asked) == 1


def test_a_page_asking_another_process_counts_as_watching(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client)
    page = send(client)
    until(lambda: asked)
    page.leave()
    monkeypatch.setattr(turns, "UNWATCHED_LIMIT", 60)
    turn = client.app.state.turns.live[TURN]
    turn.left = time.monotonic() - 120   # nobody here for two minutes
    client.app.state.db.run("UPDATE agent_turns SET watched = now() WHERE id = ?", (TURN,))   # but asked about elsewhere
    client.portal.call(client.app.state.turns.sweep)
    assert row(client)["state"] == "running"
    client.app.state.db.run("UPDATE agent_turns SET watched = now() - make_interval(secs => 120) WHERE id = ?", (TURN,))
    client.portal.call(client.app.state.turns.sweep)
    until(lambda: row(client)["state"] == "stopped")
    release()


def test_a_project_viewer_does_not_see_or_touch_someone_elses_turn(client, monkeypatch):
    from test_sharing import BOB, as_, setup
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "viewer"}]})
    model(monkeypatch, client, ANSWER)
    send(client, project_id=film).finish()
    assert client.get("/api/agent/turns", params={"run": "tab1", "project_id": film}).json()["turn"]["id"] == TURN
    as_(client, BOB)
    assert client.get("/api/agent/turns", params={"run": "tab1", "project_id": film}).json() == {"turn": None}
    assert client.get("/api/agent/turns/" + TURN).status_code == 404
    assert client.get("/api/agent/turns/{}/watch".format(TURN)).status_code == 404
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).status_code == 404
    assert client.post("/api/agent/turns/{}/kept".format(TURN)).status_code == 404
    assert row(client)["state"] == "done" and row(client)["kept"] is None


def test_a_turn_another_process_holds_is_answered_from_its_row(client, monkeypatch):
    me = register(client)
    db = client.app.state.db
    db.run("INSERT INTO agent_turns (id, user_id, project_id, tab, instruction, state, holder, beat, started) "
           "VALUES (?, ?, ?, 'tab1', 'hi', 'running', 'other-process', now(), now())", (TURN, me["id"], quick_id(client)))
    sweep = client.app.state.turns.sweep
    client.portal.call(sweep)
    assert row(client)["state"] == "running"   # its holder beats on it: left alone
    lines = [json.loads(line) for line in client.get("/api/agent/turns/{}/watch".format(TURN)).text.splitlines() if line]
    assert lines == [{"type": "held_elsewhere", "state": "running", "again": turns.ASK_AGAIN}]
    assert open_turn(client)["state"] == "running"
    # a message sent again with its id watches it (from its row), and nothing is run here
    asked = model(monkeypatch, client, ANSWER)
    again = client.post("/api/agent/plan", json={"instruction": "hi", "run": "tab1", "turn": TURN},
                        headers={"Accept": "application/x-ndjson"})
    assert json.loads(again.text.splitlines()[0])["type"] == "held_elsewhere" and not asked
    # its holder stopped without a word: once its beat is old, it is interrupted
    db.run("UPDATE agent_turns SET beat = now() - make_interval(secs => ?) WHERE id = ?", (turns.BEAT_STALE + 5, TURN))
    client.portal.call(sweep)
    assert row(client)["state"] == "interrupted"
    # Stop of a turn another process holds: its row says stopped (its holder stops it at its next beat)
    db.run("INSERT INTO agent_turns (id, user_id, project_id, tab, state, holder, beat, started) "
           "VALUES ('turn-elsewhere2', ?, ?, 'tab3', 'running', 'other-process', now(), now())", (me["id"], quick_id(client)))
    assert client.post("/api/agent/turns/turn-elsewhere2/stop").json() == {"state": "stopped"}
    assert row(client, "turn-elsewhere2")["state"] == "stopped"


def test_a_turn_stopped_from_another_process_stops_here_at_the_next_beat(client, monkeypatch):
    register(client)
    asked, release = held(monkeypatch, client)
    page = send(client)
    until(lambda: asked)
    page.leave()
    client.app.state.db.run("UPDATE agent_turns SET state = 'stopped' WHERE id = ?", (TURN,))   # another process's Stop
    client.portal.call(client.app.state.turns.check_held)   # the look every STOP_CHECK seconds, not the 10 s beat
    until(lambda: not client.app.state.turns.live)
    release()
    assert row(client)["state"] == "stopped" and credits(client) == 500


def test_the_turns_of_0037_come_and_go_with_it(scratch):  # noqa: F811
    import psycopg

    def tables():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    schema.upgrade(scratch, "0037")
    assert "agent_turns" in tables()
    schema.downgrade(scratch, "0036")
    assert "agent_turns" not in tables()
    schema.upgrade(scratch, "0037")
    assert "agent_turns" in tables()

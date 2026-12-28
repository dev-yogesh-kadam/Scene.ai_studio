"""Every agent step, while it happens, for everyone (Task 7, steps.py): each tool call is one row that starts running
and ends done, failed or stopped; the limits show; work inside a tool is a step of its own; the same rows reach an admin,
a user and a colleague in a shared project (internals.Reader), with nothing in a user's copy that is not theirs to see;
a colleague follows a running turn read only, and is cut off when their access goes."""

import asyncio
import json
import time

import pytest

from scene import claude, guardrails, internals, skills, steps, turns
from test_agent_turns import TURN, Page, held, row, send, until
from test_api import ADMIN, register
from test_sharing import BOB, CAT, as_

# Made-up secrets of every kind a step must never carry to a user.

# Agent tests written before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

SECRETS = {"key": "sk-ant-api03-MADEUPSECRET1234567890", "email": "boss@corp.example", "path": r"C:\Users\ada\AppData\Local\Temp\scene\x.txt",
           "unix": "/home/scene/storage/tmp/x.txt", "server": "http://127.0.0.1:8188/prompt", "tokens": "70,357 tokens"}
RAW = "boom: {key} for {email} at {path} and {unix} via {server}".format(**SECRETS)


def run(coro):
    return asyncio.run(coro)


def tool_names(client, monkeypatch):
    """The tools of a real agent turn (the tools dict of api/workspace._planning), by name."""
    from test_agent_shots import hosted
    found = []
    wrap = steps.Steps.wrap

    def seen(self, tools, most, seconds=guardrails.tool_seconds):
        found.append(sorted(tools))
        return wrap(self, tools, most, seconds)
    monkeypatch.setattr(steps.Steps, "wrap", seen)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "Done.", "steps": []})
    assert client.post("/api/agent/plan", json={"instruction": "hello"}).status_code == 200
    return found[0]


def by_id(events):
    """The rows as a page shows them: each id once, as it was last sent (a gone row taken away)."""
    shown = {}
    for e in events:
        if e.get("type") == "activity" and e.get("id"):
            if e.get("gone"):
                shown.pop(e["id"], None)
            else:
                shown[e["id"]] = e
    return shown


async def call_wrapped(name, tool, call=None, most=200, seconds=lambda name: 5):
    log = []
    tracker = steps.Steps(log)
    wrapped = tracker.wrap({name: tool}, most, seconds)[name]
    try:
        result = await wrapped(call or {})
    except Exception as error:   # a tool that raised: its row is still finished
        result = error
    return tracker, log, result


# ---------------------------------------------------------------- 1: every tool call is a step

def test_every_tool_of_the_agent_has_running_and_finished_words(client, monkeypatch):
    register(client)
    names = tool_names(client, monkeypatch)
    assert len(names) >= 29 and "page_build" in names and "page_read" in names
    missing = [n for n in names if n not in steps.WORDS]
    assert not missing, "a tool with no words for its step: {}".format(missing)
    for name in names:
        icon, running, finished = steps.words_of(name, {"query": "fox", "path": "demo/index.html", "op": "see"})
        assert icon and running and finished and running != finished, name
        assert steps.words_of(name, {})[1], name   # no fields: still words


@pytest.mark.parametrize("name", sorted(steps.WORDS))
def test_each_tool_is_one_row_that_runs_then_finishes(name):
    async def tool(call):
        await asyncio.sleep(0.01)
        steps.note(tracker, "book", "Did the {} thing".format(name))
        return "ok"
    tracker = None

    async def go():
        nonlocal tracker
        log = []
        tracker = steps.Steps(log)
        wrapped = tracker.wrap({name: tool}, 200, lambda n: 5)[name]
        task = asyncio.ensure_future(wrapped({"query": "fox"}))
        await asyncio.sleep(0)
        first = tracker.take()
        assert await task == "ok"
        return log, first, tracker.take()
    log, first, after = run(go())
    assert [e["state"] for e in first] == ["running"] and first[0]["tool"] == name
    assert first[0]["text"] == steps.words_of(name, {"query": "fox"})[1]
    assert [(e["id"], e["state"], e["text"]) for e in after] == [(first[0]["id"], "done", "Did the {} thing".format(name))]
    assert len([r for r in log if r["type"] == "activity"]) == 1   # one row in the log, updated in place
    assert tracker.said == ["Did the {} thing".format(name)]


@pytest.mark.parametrize("name", sorted(steps.WORDS))
def test_each_tool_failing_timing_out_or_refused_shows_it(name):
    async def fails(call):
        return steps.Failed("Not done: " + RAW, "render")

    async def slow(call):
        await asyncio.sleep(5)
        return "late"
    started = []

    async def counted(call):
        started.append(call)
        return "ok"

    _, log, result = run(call_wrapped(name, fails))
    assert result == "Not done: " + RAW and getattr(result, "failed", False)   # the model reads the same words
    [made] = log
    assert made["state"] == "failed" and made["why"] == "render" and RAW[:60] in made["text"]   # an admin reads why
    assert made["safe"].endswith(": " + steps.REASONS["render"]) and "boom" not in made["safe"]

    tracker, log, result = run(call_wrapped(name, slow, seconds=lambda n: 0.05))
    assert result == guardrails.timed_out(name)   # the words the time limit always said
    assert log[0]["state"] == "failed" and log[0]["why"] == "time" and log[0]["safe"].endswith(steps.REASONS["time"])
    assert tracker.said == []   # a failed step is never "already done"

    async def twice():
        log = []
        tracker = steps.Steps(log)
        wrapped = tracker.wrap({name: counted}, 1, lambda n: 5)[name]
        return log, await wrapped({}), await wrapped({})
    log, first, second = run(twice())
    assert first == "ok" and second == guardrails.tool_call_problem(2, 1) and len(started) == 1   # refused before it starts
    assert [r["state"] for r in log] == ["done", "failed"] and log[1]["why"] == "limit"


def test_a_tool_that_raises_ends_failed_and_one_that_is_stopped_ends_stopped():
    async def raises(call):
        raise RuntimeError(RAW)
    _, log, result = run(call_wrapped("look", raises))
    assert isinstance(result, RuntimeError) and log[0]["state"] == "failed" and "boom" not in log[0]["safe"]

    async def go():
        log = []
        tracker = steps.Steps(log)

        async def forever(call):
            await asyncio.sleep(60)
        task = asyncio.ensure_future(tracker.wrap({"page_build": forever}, 200, lambda n: 900)["page_build"]({"path": "demo"}))
        await asyncio.sleep(0.01)
        assert log[0]["state"] == "running"
        task.cancel()   # Stop
        with pytest.raises(asyncio.CancelledError):
            await task
        return log, tracker
    log, tracker = run(go())
    assert log[0]["state"] == "stopped" and tracker.said == []


def test_two_tools_at_the_same_time_keep_their_own_rows():
    async def go():
        log = []
        tracker = steps.Steps(log)

        def tool(words, wait):
            async def run_it(call):
                await asyncio.sleep(wait)
                steps.note(tracker, "book", words)
                await asyncio.sleep(wait)
                steps.note(tracker, "look", words + " (more)")
                return words
            return run_it
        wrapped = tracker.wrap({"find_assets": tool("A", 0.02), "look": tool("B", 0.01)}, 200, lambda n: 5)
        await asyncio.gather(wrapped["find_assets"]({}), wrapped["look"]({}))
        return log
    log = run(go())
    own = {r["tool"]: r["text"] for r in log if r["state"] == "done" and not r["text"].endswith("(more)")}
    assert own == {"find_assets": "A", "look": "B"}
    more = {r["tool"]: r["text"] for r in log if r["text"].endswith("(more)")}
    assert more == {"find_assets": "A (more)", "look": "B (more)"}   # the second note of a tool is a row of its own


def test_work_inside_a_tool_is_a_step_of_its_own_and_ends_with_it():
    async def go():
        log = []
        tracker = steps.Steps(log)

        async def render(call):
            here = steps.current(tracker)
            here.running("Rendering the motion film: waiting in the queue, number 2")
            review = here.child("review", "bulb", "A motion director is reviewing the film's first render")
            review.finish("done", text="A motion director (opus) reviewed the film's first render")
            steps.note(tracker, "wrench", "Rendered the motion film")
            here.child("review", "bulb", "Left running")
            return "made"
        await tracker.wrap({"render_html": render}, 200, lambda n: 5)["render_html"]({})
        return log, tracker
    log, tracker = run(go())
    assert [(r["tool"], r["state"], r["text"]) for r in log] == [
        ("render_html", "done", "Rendered the motion film"),
        ("review", "done", "A motion director (opus) reviewed the film's first render"),
        ("review", "done", "Left running")]
    assert "Rendered the motion film" in tracker.said and not any(r["state"] == "running" for r in log)


def test_thinking_is_a_row_with_its_clock_kept_only_when_it_was_long(monkeypatch):
    async def go(kept):
        monkeypatch.setattr(steps, "THOUGHT_KEPT", kept)
        log = []
        tracker = steps.Steps(log)
        tracker.thinking_on()
        first = tracker.take()
        await asyncio.sleep(0.01)
        tracker.thinking_off()
        return log, first, tracker.take()
    log, first, after = run(go(0))
    assert first[0]["tool"] == "thinking" and first[0]["state"] == "running" and first[0]["text"] == "Thinking"
    assert log[0]["state"] == "done" and log[0]["text"].startswith("Thought for ")
    log, first, after = run(go(10))
    assert log == [] and after == [{"type": "activity", "id": first[0]["id"], "gone": True}]


def test_web_searches_and_a_compaction_show_as_they_happen():
    log = []
    tracker = steps.Steps(log)
    tracker.thinking_on()
    tracker.heard("tool_call", "WebSearch", {"input": {"query": "fox habitats"}, "id": "w1"})
    assert log[-1]["state"] == "running" and log[-1]["text"] == "Searching the web for “fox habitats”"
    tracker.heard("tool_result", "", {"id": "w1", "error": False})
    assert log[-1 if log[-1]["tool"] == "search" else -2]["text"] == "Searched the web for “fox habitats”"
    tracker.heard("compact", "Compacted the context (auto)", {"trigger": "auto"})
    assert any(r["text"] == steps.TIDIED for r in log)
    tracker.thinking_off()
    assert tracker.searched == 1 and not any(r["state"] == "running" for r in log)


def test_a_row_is_at_most_200_characters_and_a_turn_at_most_500_rows(monkeypatch):
    monkeypatch.setattr(steps, "MAX_ROWS", 5)
    log = []
    tracker = steps.Steps(log)
    for n in range(8):
        tracker.row("note", "book", "row {} ".format(n) + "x" * 300)
    assert len(log) == 5 and log[0]["id"] == "left" and log[0]["text"] == "4 earlier steps are not shown"
    assert all(len(r["text"]) <= steps.MAX_TEXT for r in log) and log[-1]["text"].startswith("row 7")


def test_stop_an_error_and_a_restart_leave_no_running_row():
    events = [{"type": "activity", "id": "s1", "state": "running", "text": "Writing"},
              {"type": "activity", "id": "s2", "state": "running", "text": "Thinking"},
              {"type": "activity", "id": "s2", "gone": True},
              {"type": "activity", "id": "s3", "state": "running", "text": "Rendering"},
              {"type": "activity", "id": "s3", "state": "done", "text": "Rendered"},
              {"type": "activity", "id": "s4", "tool": "thinking", "state": "running", "text": "Thinking"}]
    assert [(e["id"], e.get("state"), e.get("gone")) for e in turns.unfinished(events)] == [
        ("s1", "stopped", None), ("s4", None, True)]   # a short Thinking spell is taken away, not left "stopped"
    log = []
    tracker = steps.Steps(log)
    tracker.row("page_build", "code", "Writing", state="running")
    tracker.thinking_on()
    tracker.stop_all()
    assert not any(r["state"] == "running" for r in log)


def test_only_finished_work_is_told_to_the_next_account():
    async def go():
        log = []
        tracker = steps.Steps(log)

        async def done(call):
            steps.note(tracker, "book", "Looked in NeuralCore for “trailer”: 1 found")
            return "x"

        async def failed(call):
            return steps.Failed("Not read: nope", "read")

        async def slow(call):
            await asyncio.sleep(5)
        tools = tracker.wrap({"find_assets": done, "web_fetch": failed, "page_build": slow}, 200, lambda n: 5)
        steps.note(tracker, "switch", "Main account reached its limit.", safe=steps.SWITCHED, kind="account")   # outside a tool
        await tools["find_assets"]({})
        await tools["web_fetch"]({})
        cut = asyncio.ensure_future(tools["page_build"]({}))
        await asyncio.sleep(0.01)
        cut.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cut
        return tracker.said
    assert run(go()) == ["Looked in NeuralCore for “trailer”: 1 found"]


# ---------------------------------------------------------------- 2: the same steps for everyone

def secret_log():
    """A turn's rows with made-up secrets of every kind, as the studio writes them."""
    log = []
    tracker = steps.Steps(log)
    steps.note(tracker, "switch", "{} reached its limit. Continuing on the API key (Team key).".format(SECRETS["email"]),
               safe=steps.SWITCHED, kind="account")
    steps.note(tracker, "book", "Went on with this conversation's Claude session: sent only what is new", safe=steps.PICKED_UP, kind="session")
    steps.note(tracker, "book", "Compacted this conversation's context: it was 91% full, now 12%", safe=steps.TIDIED, kind="session")
    row = tracker.row("web_fetch", "search", "Reading a page on the web", state="running", safe=steps.SAFE)
    steps.Step(tracker, row).finish("failed", why="read", raw=RAW)
    tracker.row("note", "book", "Kept “Maya” in {} for {}".format(SECRETS["unix"], SECRETS["email"]))
    tracker.row("skill", "skill", "Read the skill “Story to Screen”", safe=steps.SAFE)
    tracker.row("info", "info", "Read {} and wrote 6,887".format(SECRETS["tokens"]))
    log.append({"type": "thought", "text": "The plan: " + RAW, "seconds": 72})
    return log


def test_an_admin_and_a_user_get_the_same_rows_and_the_user_none_of_the_secrets():
    log = secret_log()
    admin = internals.Reader({"role": "admin", "id": 1}).log(log)
    user = internals.Reader({"role": "user", "id": 1}).log(log)
    rows = lambda shown: [(r.get("id"), r.get("state")) for r in shown if r["type"] == "activity" and r.get("icon") != "info"]
    assert rows(admin) == rows(user) and len(rows(user)) == 6
    said = json.dumps(user, ensure_ascii=False)
    for secret in SECRETS.values():
        assert secret not in said and secret.replace("\\", "\\\\") not in said, secret
    assert "boom" not in said and "Team key" not in said and "91%" not in said
    texts = [r["text"] for r in user if r["type"] == "activity"]
    assert texts[:3] == [steps.SWITCHED, steps.PICKED_UP, steps.TIDIED]
    assert texts[3] == "Reading a page on the web: " + steps.REASONS["read"]
    assert "Read the skill “Story to Screen”" in texts   # a studio skill's name is shown to everyone
    assert [r for r in user if r["type"] == "thought"][0] == {"type": "thought", "text": "", "seconds": 72}
    whole = json.dumps(admin, ensure_ascii=False)
    assert SECRETS["email"] in whole and "boom" in whole and SECRETS["tokens"] in whole   # an admin reads it as it is


def test_no_line_of_a_studio_skills_text_is_in_any_step():
    lines = [line.strip() for s in skills.load() for line in s["text"].splitlines()
             if len(line.strip()) >= 80 and "“" not in line and "”" not in line][:40]
    assert lines
    log = []
    tracker = steps.Steps(log)
    for line in lines:
        tracker.row("find_assets", "book", "Looked in NeuralCore for “{}”".format(line[:150]))
    for reader in ({"role": "user"}, {"role": "admin"}):
        shown = json.dumps(internals.Reader(reader).log(log), ensure_ascii=False)
        assert not any(line[:150] in shown for line in lines), reader


def test_a_private_skill_is_named_to_its_owner_only():
    log = []
    tracker = steps.Steps(log)
    tracker.row("skill", "skill", "Read the skill “Cafe reel” (my-cafe-reel)", safe=steps.SAFE)
    mine = internals.Reader({"role": "user", "id": 7}, 7, ("Cafe reel", "my-cafe-reel")).log(log)
    theirs = internals.Reader({"role": "user", "id": 8}, 7, ("Cafe reel", "my-cafe-reel")).log(log)
    admin = internals.Reader({"role": "admin", "id": 9}, 7, ("Cafe reel", "my-cafe-reel")).log(log)
    assert mine[0]["text"] == "Read the skill “Cafe reel” (my-cafe-reel)"
    assert theirs[0]["text"] == admin[0]["text"] == "Read the skill a private skill (a private skill)"


def test_old_rows_keep_their_words_with_the_account_lines_in_plain_words():
    old = [{"type": "activity", "icon": "skill", "text": "Read the skill “Script to Video”"},
           {"type": "activity", "icon": "book", "text": "This chat now runs on boss@corp.example. It starts a new Claude session"},
           {"type": "activity", "icon": "switch", "text": "Main account reached its limit. Continuing on the API key (Team key)."},
           {"type": "activity", "icon": "book", "text": "Main account is back, so this chat runs on it again."},
           {"type": "activity", "icon": "skill", "text": "Read “0” of “HyperFrames — motion pages”"},
           {"type": "activity", "icon": "skill", "text": "Read the skill “Script to Video”"}]
    shown = [r["text"] for r in internals.plain_log(old)]
    assert shown == ["Read the skill “Script to Video”", steps.SWITCHED, steps.SWITCHED, steps.SWITCHED, "Read “HyperFrames”",
                     "Read the skill “Script to Video”"]   # none left out, none merged
    assert all("id" not in r and "state" not in r for r in internals.plain_log(old))   # they look as they did


# ---------------------------------------------------------------- the turn itself

def slow_page_build(client, monkeypatch):
    """A module, the model asking page_build once, and a page writer that waits to be released."""
    from test_agent_shots import hosted
    from test_agent_turns import event
    module = client.post("/api/projects", json={"name": "Brand"}).json()["id"]
    gate = event(client)

    async def build(guides, message, model=None, pictures=()):
        await gate.wait()
        return {"files": [{"path": "spec.md", "text": "Navy."}], "remove": [], "notes": "", "model": "claude/opus-5-5",
                "tokens": {"prompt": 10, "cached": 0, "written": 0, "answer": 5}}

    async def builder(model=None):
        return "claude/opus-5-5"
    monkeypatch.setattr(client.app.state.agent, "build_pages", build)
    monkeypatch.setattr(client.app.state.agent, "builder", builder)
    ready = {"ready": True, "missing": [], "unsupported": [], "adaptation": "", "message": ""}
    monkeypatch.setattr(client.app.state.agent, "preflight", lambda *a, **k: asyncio.sleep(0, ready))
    hosted(monkeypatch, client, {"tool": "page_build", "path": "alibaug", "text": "One scene of 2 s."},
           {"tool": "finish", "reply": "Built.", "steps": []})
    return module, lambda: client.portal.call(gate.set)


def page_build_running(page):
    return any(e.get("tool") == "page_build" and e.get("state") == "running" for e in page.lines)


def test_a_slow_page_build_shows_running_before_it_ends_and_a_refresh_shows_each_row_once(client, monkeypatch):
    register(client)
    module, release = slow_page_build(client, monkeypatch)
    page = send(client, project_id=module, text="write the alibaug pages")
    page.wait(page_build_running)   # on the page while the writer still works
    running = next(e for e in page.lines if e.get("tool") == "page_build")
    # its first place shows it as it is now (turns.Turn.add): the wrapper's words, or already the writer's
    assert running["state"] == "running" and running["text"] in ("Writing the pages of alibaug", "Opus 5.5 is writing the pages of alibaug")
    page.wait(lambda p: any(e.get("text") == "Opus 5.5 is writing the pages of alibaug" for e in p.lines))   # who writes them
    again = Page(client, "GET", "/api/agent/turns/{}/watch".format(TURN))   # a refresh in the middle
    again.wait(page_build_running)
    release()
    first, second = page.finish(), again.finish()
    assert by_id(first) == by_id(second)   # the same rows, each once, in the same order, with the same states and words
    assert list(by_id(first)) == list(by_id(second))
    plan = first[-1]
    ids = [r["id"] for r in plan["activity"] if r.get("id")]
    assert len(ids) == len(set(ids))   # each step once in what the studio keeps
    kept = client.app.state.turns.live.get(TURN)
    assert kept is None or all(sum(1 for e in kept.events if isinstance(e, dict) and e.get("id") == i) <= 2 for i in ids)
    done = [r for r in plan["activity"] if r.get("tool") == "page_build"]
    assert len(done) == 1 and done[0]["state"] == "done" and done[0]["text"] == "Opus 5.5 wrote 1 file of alibaug"
    assert done[0]["id"] == running["id"]
    assert not any(r.get("state") == "running" for r in plan["activity"])


def test_stop_in_the_middle_leaves_no_running_row(client, monkeypatch):
    register(client)
    module, release = slow_page_build(client, monkeypatch)
    page = send(client, project_id=module, text="write the alibaug pages")
    page.wait(page_build_running)
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).json()["state"] == "stopped"
    lines = page.finish()
    assert lines[-1]["type"] == "stopped"
    assert not [e for e in by_id(lines).values() if e.get("state") == "running"]
    release()


def test_a_restart_in_the_middle_leaves_no_running_row(client, monkeypatch):
    register(client)
    module, release = slow_page_build(client, monkeypatch)
    page = send(client, project_id=module, text="write the alibaug pages")
    page.wait(page_build_running)
    client.portal.call(client.app.state.turns.close)
    lines = page.finish()
    assert lines[-1]["type"] == "interrupted" and not [e for e in by_id(lines).values() if e.get("state") == "running"]
    release()


def test_an_error_in_the_middle_leaves_no_running_row(client, monkeypatch):
    from test_agent_shots import hosted
    register(client)
    module = client.post("/api/projects", json={"name": "Brand"}).json()["id"]

    async def build(guides, message, model=None, pictures=()):
        await asyncio.sleep(0.05)
        raise OSError("disk gone at " + SECRETS["path"])
    monkeypatch.setattr(client.app.state.agent, "build_pages", build)
    hosted(monkeypatch, client, {"tool": "page_build", "path": "alibaug", "text": "One scene."})
    lines = send(client, project_id=module).finish()
    assert lines[-1]["type"] == "error"
    assert not [e for e in by_id(lines).values() if e.get("state") == "running"]
    assert any(e.get("tool") == "page_build" and e.get("state") == "failed" for e in by_id(lines).values())


# ---------------------------------------------------------------- 3: other people in a shared project

def shared_film(client, role="viewer"):
    """Ada (an admin: the first account) owns "Film"; Bob (a user) is in it as `role`, Cat is in nothing. Ada is
    signed in. Returns (ada's id, the film's id)."""
    ada = register(client)
    register(client, **BOB)
    register(client, **CAT)
    as_(client, ADMIN)
    # Bob is a Member of Ada's organization (since 0039 someone outside it is a guest there: a viewer at most)
    from orgs_help import my_org, put_in_org
    put_in_org(client, my_org(client)["ref"], BOB)
    film = client.post("/api/projects", json={"name": "Film", "org": my_org(client)["ref"]}).json()["id"]
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": role}]})
    return ada["id"], film


def secret_turn(client, monkeypatch):
    """Ada's model, held until released, that does work whose rows carry made-up secrets (a page read that fails with
    them in its error, an account line with an email) before it answers."""
    from scene import claude_takeover, web
    captured = []
    wrap = steps.Steps.wrap

    def keep(self, tools, most, seconds=guardrails.tool_seconds):
        made = wrap(self, tools, most, seconds)
        captured.append((self, made))
        return made
    monkeypatch.setattr(steps.Steps, "wrap", keep)

    async def page(url):
        raise web.WebError(RAW)
    monkeypatch.setattr(web, "page", page)
    asked, release = held(monkeypatch, client)
    gate_ask = client.app.state.agent.ask

    async def ask(system, message, workflow_ids, history=(), model=None):
        tracker, tools = captured[-1]
        steps.note(tracker, "switch", claude_takeover.line({"label": SECRETS["email"]}, "limit", {"label": "Team key"}),
                   safe=steps.SWITCHED, kind="account")
        await tools["web_fetch"]({"text": "https://example.com/fox"})
        return await gate_ask(system, message, workflow_ids, history, model)
    monkeypatch.setattr(client.app.state.agent, "ask", ask)
    return asked, release


def follow_as(client, who, owner, film, tab="tab1"):
    """A colleague's page following `owner`'s running turn (signed in as `who` only to open it)."""
    as_(client, who)
    page = Page(client, "GET", "/api/agent/others/{}/{}/watch?project={}".format(owner, tab, film))
    page.wait(lambda p: p.lines)   # signed in until the stream has begun (signing out ends that session)
    as_(client, ADMIN)
    return page


def test_a_viewer_follows_a_running_turn_read_only_with_the_same_rows_and_none_of_the_secrets(client, monkeypatch):
    ada, film = shared_film(client)
    asked, release = secret_turn(client, monkeypatch)
    own = send(client, project_id=film, text="make the fox film")
    until(lambda: asked)
    bob = follow_as(client, BOB, ada, film)
    bob.wait(lambda p: any(e.get("tool") == "web_fetch" and e.get("state") == "failed" for e in p.lines))
    assert bob.lines[0]["type"] == "turn" and bob.lines[0]["instruction"] == "make the fox film"
    turn = client.app.state.turns.live[TURN]
    assert turn.watchers == 1   # Ada's page only: following is not watching
    assert row(client)["watched"] is None
    as_(client, CAT)   # not in the project
    assert client.get("/api/agent/others/{}/tab1/watch?project={}".format(ada, film)).status_code == 404
    as_(client, BOB)
    assert client.post("/api/agent/turns/{}/stop".format(TURN)).status_code == 404   # never stopped by them
    as_(client, ADMIN)
    release()
    mine, theirs = own.finish(), bob.finish()
    shown = lambda lines: [(i, e["state"]) for i, e in by_id(lines).items() if e.get("icon") != "info"]
    assert shown(mine) == shown(theirs) and len(shown(mine)) >= 2
    said = json.dumps(theirs, ensure_ascii=False)
    for secret in (SECRETS["key"], SECRETS["email"], SECRETS["path"], SECRETS["path"].replace("\\", "\\\\"), SECRETS["unix"],
                   SECRETS["server"], "Team key", "boom", '"account": {'):
        assert secret not in said, secret
    assert "tokens" not in theirs[-1]   # the token counts are an admin's
    assert SECRETS["email"] in json.dumps(mine, ensure_ascii=False)   # Ada, an admin, reads her own as it is
    assert theirs[-1]["type"] == "plan" and theirs[-1]["thought"] == ""
    assert set(theirs[-1]) <= internals.PLAN_KEYS   # no credits, balance, session context or account for a colleague
    assert row(client)["state"] == "done" and row(client)["kept"] is None   # nothing kept or changed by following


def test_a_tab_whose_first_message_runs_is_listed_and_nothing_runs_says_none(client, monkeypatch):
    ada, film = shared_film(client)
    asked, release = held(monkeypatch, client)
    own = send(client, project_id=film, run="first1")
    until(lambda: asked)
    as_(client, BOB)
    people = client.get("/api/agent/others?project={}".format(film)).json()["people"]
    assert [(p["name"], p["email"], [(t["id"], t["turns"], t["running"]) for t in p["tabs"]]) for p in people] == \
        [("Ada", "", [("first1", 0, True)])]   # a name, never an email, for a user
    nothing = client.get("/api/agent/others/{}/other1/watch?project={}".format(ada, film))
    assert nothing.status_code == 200 and [json.loads(line) for line in nothing.text.splitlines()] == [{"type": "none"}]
    as_(client, ADMIN)
    release()
    own.finish()


def test_a_member_removed_while_following_is_cut_off(client, monkeypatch):
    ada, film = shared_film(client)
    monkeypatch.setattr(turns, "ACCESS_CHECK", 0.1)
    monkeypatch.setattr("scene.api.workspace.KEEP_ALIVE", 0.1)
    asked, release = held(monkeypatch, client)
    own = send(client, project_id=film)
    until(lambda: asked)
    bob = follow_as(client, BOB, ada, film)
    bob.wait(lambda p: p.lines and p.lines[0]["type"] == "turn")
    bob_id = next(m["user_id"] for m in client.get("/api/projects/{}/members".format(film)).json()["members"] if m["email"] == BOB["email"])
    assert client.delete("/api/projects/{}/members/{}".format(film, bob_id)).status_code == 200
    started = time.monotonic()
    lines = bob.finish()
    assert lines[-1] == {"type": "closed"} and time.monotonic() - started < 60
    release()
    own.finish()


def test_removed_from_the_organization_while_following_ends_at_once(client, monkeypatch):
    """Task 4: taken out of the organization, a colleague's turn they follow ends at once (Turns.close_followers), not
    at the next look (ACCESS_CHECK) nor a ping."""
    from orgs_help import my_org, user_id
    ada, film = shared_film(client)
    monkeypatch.setattr("scene.api.workspace.KEEP_ALIVE", 30)
    asked, release = held(monkeypatch, client)
    own = send(client, project_id=film)
    until(lambda: asked)
    bob = follow_as(client, BOB, ada, film)
    bob.wait(lambda p: p.lines and p.lines[0]["type"] == "turn")
    started = time.monotonic()
    assert client.delete("/api/orgs/{}/members/{}".format(my_org(client)["ref"], user_id(client, BOB["email"]))).status_code == 200
    lines = bob.finish()
    assert lines[-1] == {"type": "closed"} and time.monotonic() - started < 3
    release()
    own.finish()


def test_an_admins_chat_read_or_forked_by_a_user_is_filtered(client, monkeypatch):
    ada, film = shared_film(client, "creator")
    log = secret_log()
    run_ = {"instruction": "make it", "reply": "Done.", "thought": RAW, "activity": log, "steps": [], "state": "answered",
            "account": {"id": 3, "kind": "subscription", "label": SECRETS["email"]}, "at": 1,
            "llm": {"credits": 12}, "context": {"tokens": 70357, "percent": 7}, "explain": True}
    failed = {"instruction": "again", "reply": RAW, "error": True, "out": {"account": {"label": SECRETS["email"]}},
              "activity": [], "steps": [], "state": "answered", "at": 2}
    assert client.put("/api/boards/agent-t1", json={"project": film, "data": {"runs": [run_, failed]}}).status_code == 200
    as_(client, BOB)
    read = client.get("/api/agent/others/{}/t1?project={}".format(ada, film)).json()["data"]
    assert client.post("/api/agent/fork", json={"project": film, "from": "t1", "to": "bobfork1", "owner": ada}).status_code == 200
    forked = client.get("/api/boards/agent-bobfork1?project={}".format(film)).json()["data"]
    for shown in (read, forked):
        said = json.dumps(shown, ensure_ascii=False)
        for secret in (SECRETS["key"], SECRETS["email"], SECRETS["unix"], SECRETS["server"], SECRETS["tokens"], "boom", "Team key"):
            assert secret not in said, secret
        rows = [r for r in shown["runs"][0]["activity"] if r["type"] == "activity"]
        assert len(rows) == 6 and rows[0]["text"] == steps.SWITCHED
        assert shown["runs"][0]["thought"] == ""
        assert not {"llm", "context", "account", "explain", "out"} & (set(shown["runs"][0]) | set(shown["runs"][1]))
        assert shown["runs"][1]["reply"] == internals.STOPPED   # a failed turn's own error text is not theirs to read


def test_a_public_video_link_never_shows_steps(client, monkeypatch):
    from test_video_links import item
    ada = register(client)
    film = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    made = item(client, ada["id"], film, "Fox run")
    client.put("/api/boards/agent-t1", json={"project": film, "data": {"runs": [
        {"instruction": "make it", "reply": "Done.", "activity": secret_log(), "steps": [], "state": "answered", "at": 1}]}})
    link = client.post("/api/library/{}/share".format(made), json={"days": 7}).json()["path"]
    client.post("/api/auth/logout")
    page = client.get(link)
    assert page.status_code == 200
    for words in ("Reading a page on the web", "Picked up the conversation", "Read the skill", "Thought for", SECRETS["email"]):
        assert words not in page.text


def test_claude_codes_own_events_reach_the_steps_of_the_message_being_answered(monkeypatch):
    seen = []

    class Entry:
        seen, called, compacted, record, error_kind = [], [], [], None, None
    monkeypatch.setattr(claude, "_session_named", lambda message: None)
    monkeypatch.setattr(claude, "_events_of", lambda message: [("tool_call", "WebSearch", {"input": {"query": "fox"}, "id": "w1"}),
                                                                ("compact", "Compacted the context (auto)", {"trigger": "auto"})])
    token = claude.STEPS.set(lambda kind, name, data: seen.append((kind, name)))
    try:
        claude._told(Entry(), object())
    finally:
        claude.STEPS.reset(token)
    assert seen == [("tool_call", "WebSearch"), ("compact", "Compacted the context (auto)")]
    assert Entry.called == ["WebSearch"]   # still counted against the call limit


# ---------------------------------------------------------------- the review's points (Task 7, second pass)

def test_a_row_with_no_safe_words_reaches_a_user_as_the_fixed_words():
    log = []
    tracker = steps.Steps(log)
    steps.note(tracker, "book", "boom at {} with {}".format(SECRETS["path"], SECRETS["key"]))   # outside a tool

    async def tool(call):
        steps.note(tracker, "book", "Traceback: " + RAW)   # a tool's own words, not marked safe
        return "ok"
    asyncio.run(tracker.wrap({"find_assets": tool}, 200, lambda n: 5)["find_assets"]({"query": "fox"}))
    shown = [r["text"] for r in internals.Reader({"role": "user"}).log(log)]
    assert shown == [steps.WORKED_ON_IT, "Looked in NeuralCore for “fox”"]


def test_an_insider_reads_the_workings_without_secrets_and_only_an_admin_reads_an_errors_own_text():
    log = secret_log()
    insider = json.dumps(internals.Reader({"role": "insider", "id": 1}).log(log), ensure_ascii=False)
    for secret in (SECRETS["key"], SECRETS["email"], SECRETS["unix"], SECRETS["server"]):
        assert secret not in insider, secret
    assert SECRETS["tokens"] in insider and "91% full" in insider   # the workings themselves are theirs
    error = turns.error_line(RuntimeError(RAW))
    assert error["message"] == turns.STOPPED_WORDS
    assert internals.Reader({"role": "admin", "id": 1}).view(error)["message"] == RAW
    for role in ("user", "insider"):
        assert internals.Reader({"role": role, "id": 1}).view(error) == {"type": "error", "message": turns.STOPPED_WORDS}
    assert internals.Reader({"role": "user", "id": 2}, 1).view(error) == {"type": "error", "message": internals.STOPPED}
    from fastapi import HTTPException
    assert turns.error_line(HTTPException(400, "There is no model the agent can use yet."))["message"] == \
        "There is no model the agent can use yet."   # the studio's own words pass


def test_only_admins_and_insiders_get_the_account_tokens_and_the_sessions_size():
    plan = {"type": "plan", "reply": "Done.", "thought": "t", "activity": [], "tokens": {"prompt": 9},
            "account": {"id": 1, "kind": "subscription", "label": SECRETS["email"]}, "balance": 40, "llm": {"credits": 2},
            "context": {"tokens": 70357, "window": 1000000, "percent": 7, "offer": False}, "drafts": [], "explain": False}
    owner = internals.Reader({"role": "user", "id": 1}).view(plan)
    assert "tokens" not in owner and "account" not in owner and owner["context"] == {"percent": 7, "offer": False}
    assert owner["balance"] == 40   # their own credits stay theirs
    other = internals.Reader({"role": "user", "id": 2}, 1).view(plan)
    assert set(other) <= internals.PLAN_KEYS and "balance" not in other and "llm" not in other
    admin = internals.Reader({"role": "admin", "id": 1}).view(plan)
    assert admin["account"]["label"] == SECRETS["email"] and admin["tokens"] == {"prompt": 9}


def test_unknown_events_are_dropped_and_a_private_skill_is_masked_in_the_message_too():
    reader = internals.Reader({"role": "user", "id": 2}, 1, ("Cafe reel", "my-cafe-reel"))
    assert reader.view({"type": "debug", "raw": RAW}) is None
    turn = reader.view({"type": "turn", "instruction": "/my-cafe-reel make the “Cafe reel” film", "parts": [{"text": "/my-cafe-reel go"}]})
    assert "cafe-reel" not in json.dumps(turn) and "Cafe reel" not in json.dumps(turn)
    # only quoted titles and /my- commands: a title that is also plain words stays as they are
    assert internals._private("Cut out the cafe reel", ("Cafe reel",)) == "Cut out the cafe reel"
    work = reader.run({"instruction": "x", "work": [{"icon": "warn", "text": "Main account reached its limit. Continuing on the API key."}]})
    assert work["work"][0]["text"] == steps.SWITCHED   # the old rules run on the page's own rows too


def test_any_server_address_is_taken_out_and_a_public_link_may_stay():
    said = internals.clean("fetched http://zoro:8188/prompt and wss://10.0.0.5/x and https://www.youtube.com/watch?v=1 at localhost:3000")
    assert "zoro" not in said and "10.0.0.5" not in said and "localhost" not in said and "youtube.com/watch" in said


def test_turn_events_keep_each_step_at_most_twice(monkeypatch):
    turn = turns.Turn("t-aaaaaaaaa", 1, 0, "tab1")
    monkeypatch.setattr(turns, "MAX_STATUS", 3)
    for n in range(50):
        turn.add({"type": "status", "text": "Working"})
        turn.add({"type": "activity", "id": "s1", "state": "running", "text": "Writing {}".format(n)})
    kept = [e for e in turn.events if e is not None]
    assert len([e for e in kept if e.get("id") == "s1"]) == 2 and len([e for e in kept if e["type"] == "status"]) == 3
    assert turn.events[1]["text"] == "Writing 49"   # a page that comes back draws it at its first place, as it is now


def test_a_failed_tool_is_failed_for_real_tools(client, monkeypatch):
    from test_agent_shots import hosted
    register(client)
    # since 0039 the agent always works in a project, where /brief and a recall answer: calls that fail there instead
    hosted(monkeypatch, client, {"tool": "state_read", "path": "@another/brief"}, {"tool": "memory", "op": "nope", "value": "x"},
           {"tool": "workflow_info", "op": "video/nope"}, {"tool": "page_read", "path": "@hyperframes/nope.md"},
           {"tool": "look", "item": 999999}, {"tool": "finish", "reply": "Done.", "steps": []})
    plan = client.post("/api/agent/plan", json={"instruction": "check things"}).json()
    states = {r["tool"]: r["state"] for r in plan["activity"] if r.get("tool") in ("state_read", "memory", "workflow_info", "page_read", "look")}
    assert states == {"state_read": "failed", "memory": "failed", "workflow_info": "failed", "page_read": "failed", "look": "failed"}


def test_two_tools_at_the_same_time_in_a_real_turn_keep_their_own_rows(client, monkeypatch):
    from test_agent_conversation import model
    register(client)
    captured = []
    wrap = steps.Steps.wrap

    def keep(self, tools, most, seconds=guardrails.tool_seconds):
        made = wrap(self, tools, most, seconds)
        captured.append(made)
        return made
    monkeypatch.setattr(steps.Steps, "wrap", keep)
    model(monkeypatch, client, {"thought": "", "reply": "Done.", "steps": []})
    plain_ask = client.app.state.agent.ask

    async def ask(system, message, workflow_ids, history=(), model=None):
        tools = captured[-1]
        await asyncio.gather(tools["find_assets"]({"query": "fox"}), tools["preset_search"]({"query": "dusk"}))
        return await plain_ask(system, message, workflow_ids, history, model)
    monkeypatch.setattr(client.app.state.agent, "ask", ask)
    plan = client.post("/api/agent/plan", json={"instruction": "hello"}).json()
    rows = {r["tool"]: r["text"] for r in plan["activity"] if r.get("tool") in ("find_assets", "preset_search")}
    assert rows == {"find_assets": "Looked in NeuralCore for “fox”: nothing", "preset_search": "Looked up presets for “dusk”"}


def test_secrets_in_a_tools_input_never_reach_a_users_stream(client, monkeypatch):
    from test_agent_shots import hosted
    register(client)
    register(client, **BOB)
    as_(client, BOB)
    hosted(monkeypatch, client, {"tool": "find_assets", "query": "{} {}".format(SECRETS["email"], SECRETS["path"])},
           {"tool": "state_read", "path": SECRETS["path"]}, {"tool": "page_read", "path": SECRETS["unix"]},
           {"tool": "web_fetch", "text": SECRETS["server"]}, {"tool": "finish", "reply": "Done.", "steps": []})
    answer = client.post("/api/agent/plan", json={"instruction": "look"}, headers={"Accept": "application/x-ndjson"})
    said = answer.text
    rows = [json.loads(line) for line in said.splitlines() if line.strip()]
    assert answer.status_code == 200 and rows and rows[-1]["type"] == "plan", said[:300]   # a real stream: not vacuous
    for secret in (SECRETS["email"], SECRETS["path"], json.dumps(SECRETS["path"])[1:-1], SECRETS["unix"], SECRETS["server"]):
        assert secret not in said, secret


def test_a_users_own_failed_turn_says_the_studios_words_and_keeps_no_raw_error(client, monkeypatch):
    register(client)
    register(client, **BOB)
    as_(client, BOB)
    asked, release = held(monkeypatch, client, RuntimeError(RAW))
    page = send(client)
    until(lambda: asked)
    release()
    lines = page.finish()
    assert lines[-1] == {"type": "error", "message": turns.STOPPED_WORDS}
    assert row(client)["error"] == turns.STOPPED_WORDS and "boom" not in json.dumps(client.get("/api/agent/turns/" + TURN).json())


def test_after_a_takeover_the_next_account_is_told_only_finished_work(client, monkeypatch):
    from test_takeover import out, plan as takeover_plan, studio
    studio(client)
    stuck = []

    async def never(guides, message, model=None, pictures=()):
        await asyncio.sleep(60)

    async def writer(model=None):
        return "claude/opus-5-5"
    monkeypatch.setattr(client.app.state.agent, "build_pages", never)
    monkeypatch.setattr(client.app.state.agent, "builder", writer)
    monkeypatch.setattr("scene.api.workspace.OVERLOADED_WAITS", (0, 0))
    told = []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, thread=None, model=None, **kwargs):
        told.append(message)
        if len(told) == 1:
            await tools["find_assets"]({"query": "trailer"})                    # finished
            await tools["page_read"]({"path": "@hyperframes/nope.md"})          # failed
            stuck.append(asyncio.ensure_future(tools["page_build"]({"path": "demo", "text": "One scene."})))   # running
            await asyncio.sleep(0.05)
            out("limit", called=["find_assets", "page_read", "page_build"])
        for task in stuck:
            task.cancel()
        return {"thought": "", "reply": "Done.", "steps": [], "tokens": {"prompt": 10, "answer": 5},
                "model": await client.app.state.agent.pick_model(model)}
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", ask_with_tools)
    planned, error = takeover_plan(client, "make the trailer")
    assert error is None and len(told) == 2
    again = told[1]
    assert "Looked in NeuralCore for “trailer”" in again
    assert "nope.md" not in again and "pages of demo" not in again   # neither the failed nor the running step


def test_the_studios_own_error_words_reach_a_user_and_a_foreign_errors_do_not():
    from scene import agent
    own = turns.error_line(agent.AgentError("Claude can't be reached."))
    assert internals.Reader({"role": "user", "id": 1}).view(own) == {"type": "error", "message": "Claude can't be reached."}
    leaky = turns.error_line(agent.AgentError("Claude can't be reached at {} for {}.".format(SECRETS["server"], SECRETS["email"])))
    shown = internals.Reader({"role": "user", "id": 1}).view(leaky)["message"]
    assert SECRETS["server"] not in shown and SECRETS["email"] not in shown and shown.startswith("Claude can't be reached")
    for foreign in (OSError(RAW), KeyError(RAW), RuntimeError(RAW)):
        line = turns.error_line(foreign)
        assert internals.Reader({"role": "user", "id": 1}).view(line) == {"type": "error", "message": turns.STOPPED_WORDS}
        assert internals.Reader({"role": "admin", "id": 1}).view(line)["message"] == line["raw"]

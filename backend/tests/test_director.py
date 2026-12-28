import io
import time
import zipfile

from scene.api import workspace
from test_api import register
from test_film_api import item


def setup_project(client):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Director"}).json()["id"]
    video = item(client, me, "Video", "video", "test.mp4",
                 ["-f", "lavfi", "-i", "color=c=blue:s=640x360:r=24:d=4", "-pix_fmt", "yuv420p"])
    client.app.state.db.run("UPDATE generations SET project_id=? WHERE id=?", (project, video))
    return f"/api/director/{project}", project, video


def until(client, url, condition, approve=False):
    """Wait for the production to reach the condition; with approve, approve each plan that waits for review."""
    for _ in range(120):
        run = client.get(url).json()["run"]
        if condition(run):
            return run
        if approve and any(m["status"] == "review" for m in run["modules"]):
            client.post(url+"/control", json={"id": run["id"], "action": "approve"})
        if any(m["status"] == "failed" for m in run["modules"]):
            break
        time.sleep(.25)
    raise AssertionError(run)


def free_plan(monkeypatch, made=None):
    """Each module agent plans one free cut of the project's video."""
    async def agent_plan(body, request, user):
        if made is not None:
            made.append(body)
        return {"steps": [{"name": "cut", "edit": {"clips": [{"id": VIDEO[0]}]}, "credits": 0, "kind": "video"}]}
    monkeypatch.setattr(workspace, "agent_plan", agent_plan)


VIDEO = []


def test_director_pilot(client, monkeypatch):
    url, project, video = setup_project(client)
    VIDEO[:] = [video]
    free_plan(monkeypatch)
    body = {"brief": "Three cuts", "pilot": True, "modules": [
        {"name": name, "instruction": "Cut the video"} for name in ("One", "Two", "Three")]}
    response = client.post(url+"/start", json=body)
    assert response.status_code == 200, response.text
    run = until(client, url, lambda r: r["status"] == "pilot", approve=True)
    assert [m["status"] for m in run["modules"]] == ["done", "queued", "queued"]
    assert client.post(url+"/control", json={"action": "resume", "id": run["id"]}).is_success
    run = until(client, url, lambda r: r["status"] == "done", approve=True)
    archive = client.get(url+"/"+run["id"]+"/download")
    assert len(zipfile.ZipFile(io.BytesIO(archive.content)).namelist()) == 3


def test_director_creates_empty_modules_then_instructs_them(client, monkeypatch):
    """"Create two modules" makes two modules and starts no agent; a later instruction runs one module's agent, also
    in a module the Director did not make, and the module's Director tab shows the instruction and the answer."""
    url, project, video = setup_project(client)
    VIDEO[:] = [video]
    made = []
    free_plan(monkeypatch, made)
    existing = client.post("/api/projects", json={"name": "Old module", "parent_id": project}).json()["id"]

    async def chat(messages, schema, **kwargs):
        return {"reply": "Two modules are ready for instructions.", "modules": [
            {"module": 0, "name": "Intro", "instruction": ""}, {"module": 0, "name": "Intro", "instruction": ""},
            {"module": 999999, "name": "Bad id", "instruction": ""}]}
    monkeypatch.setattr(client.app.state.agent, "chat", chat)
    planned = client.post(url+"/plan", json={"brief": "create two new modules"})
    assert planned.is_success, planned.text
    assert planned.json()["reply"] == "Two modules are ready for instructions."
    rows = planned.json()["modules"]
    assert [(r["module"], r["name"]) for r in rows] == [(0, "Intro"), (0, "Intro 2"), (0, "Bad id")]
    rows = rows[:2] + [{"module": existing, "name": "ignored", "instruction": ""}]
    res = client.post(url+"/start", json={"brief": "create two new modules", "modules": rows})
    assert res.is_success, res.text
    assert [m["name"] for m in res.json()["modules"]] == ["Intro", "Intro 2", "Old module"]
    run = until(client, url, lambda r: r["status"] == "done")
    assert all(m["status"] == "idle" for m in run["modules"]) and not made
    names = {m["name"] for m in client.get("/api/projects/%d" % project).json()["modules"]}
    assert {"Intro", "Intro 2", "Old module"} <= names

    res = client.post(url+"/control", json={"id": run["id"], "action": "instruct", "module": existing,
                                            "message": "Cut the video to one shot"})
    assert res.is_success, res.text
    run = until(client, url, lambda r: r["status"] == "done" and any(m.get("result") for m in r["modules"]), approve=True)
    assert [b["instruction"] for b in made] == ["Cut the video to one shot"] and made[0]["project_id"] == existing
    tab = client.get("/api/boards/agent-director?project=%d" % existing).json()
    runs = (tab.get("data") or tab).get("runs") if isinstance(tab, dict) else None
    assert runs and runs[-1]["instruction"] == "Cut the video to one shot", tab
    # A module that is working can't be given a new instruction; one that is done can.
    assert client.post(url+"/control", json={"id": run["id"], "action": "instruct", "module": existing,
                                             "message": "Now make it shorter"}).is_success


def test_director_agents(client, monkeypatch):
    url, project, video = setup_project(client)
    async def agent_plan(body, request, user):
        return {"steps": [{"name": "cut", "edit": {"clips": [{"id": video}]}, "credits": 0, "kind": "video"}]}
    monkeypatch.setattr(workspace, "agent_plan", agent_plan)
    res = client.post(url+"/start", json={"brief": "Cut", "modules": [{"name": "First", "instruction": "Cut"}]})
    assert res.is_success, res.text
    run = until(client, url, lambda r: r["modules"][0]["status"] == "review")
    async def chat(messages, schema, **kwargs):
        return {"reply": "I can pause the batch.", "action": "pause", "module": 0, "instruction": ""}
    monkeypatch.setattr(client.app.state.agent, "chat", chat)
    suggested = client.post(url+"/ask", json={"id": run["id"], "brief": "Pause all"})
    assert suggested.json() == {"action": "pause"}
    assert client.get(url).json()["run"]["status"] == "running"
    for action in ("pause", "resume", "approve"):
        assert client.post(url+"/control", json={"id": run["id"], "action": action}).is_success
    until(client, url, lambda r: r["status"] == "done")


def test_director_plans_with_real_workspace(client, monkeypatch):
    """The Director instructs the agent of an existing module, which plans with what is on its own canvas."""
    url, project, video = setup_project(client)
    state = client.app.state
    module = client.post("/api/projects", json={"name": "Episode 1", "parent_id": project}).json()["id"]
    state.db.run("UPDATE generations SET project_id=? WHERE id=?", (module, video))

    async def chat(messages, schema, **kwargs):
        assert "Test trim" in messages[-1]["content"] and "Episode 1" in messages[-1]["content"]
        return {"reply": "Episode 1 gets a one-second trim.", "modules": [{"module": module, "name": "Episode 1",
                                                                          "instruction": "Trim the video to one second"}]}

    async def ask(system, message, workflow_ids, history=(), **kwargs):
        assert str(video) in message
        return {"reply": "One second.", "steps": [{"tool": "trim", "source": video, "start": 0, "end": 1, "name": "Pilot"}]}

    monkeypatch.setattr(state.agent, "chat", chat)
    monkeypatch.setattr(state.agent, "ask", ask)
    res = client.post(url+"/plan", json={"brief": "Test trim"})
    assert res.is_success, res.text
    assert client.post(url+"/start", json={"brief": "Test trim", "modules": res.json()["modules"]}).is_success
    until(client, url, lambda r: r["status"] == "done" or r["modules"][0]["status"] == "input", approve=True)
    assert client.get(url).json()["run"]["status"] == "done", client.get(url).text


def test_director_scope(client):
    url, project, video = setup_project(client)
    assert client.post(url+"/start", json={"brief": "Test", "modules": [{"name": "Bad", "module": video+100}]}).status_code == 400
    register(client, email="other@example.com")
    assert client.get(url).status_code == 403
    assert client.post(url+"/start", json={"brief":"Test","modules":[{"name":"Bad"}]}).status_code == 403



def test_director_sees_project_but_workers_only_see_their_canvas(client, monkeypatch):
    from scene import core, memory, recall
    url, project, video = setup_project(client)
    db = client.app.state.db
    uid = client.get("/api/auth/me").json()["id"]
    def create(name, parent=None):
        data = {"name": name}
        if parent:
            data["parent_id"] = parent
        return client.post("/api/projects", json=data).json()["id"]
    sibling = create("Garden", project)
    recall.remember(db, uid, sibling, "pref.setting", "courtyard")
    other = create("Other project")
    for mid, word in [(project, "lantern"), (sibling, "cherry"), (other, "outside")]:
        core.Core(db, uid, "", mid).write("/story", word)
    db.run("UPDATE generations SET project_id=?,name='Garden clip' WHERE id=?", (sibling,video))
    async def chat(messages, schema, **kwargs):
        content = messages[-1]["content"]
        assert all(word in content for word in ("lantern", "cherry", "Garden clip", "courtyard"))
        assert "outside" not in content
        return {"reply": "Found both canvases", "modules":[{"name":"Cut","style":"Agent","files":[],"instruction":"Trim"}]}
    monkeypatch.setattr(client.app.state.agent, "chat", chat)
    for endpoint in ("/ask", "/plan"):
        response = client.post(url+endpoint,json={"brief":"Summarize the project"})
        assert response.is_success, response.text
    assert core.Core(db, uid, "", project).read("/story")["value"] == "lantern"
    assert core.Core(db, uid, "", sibling).read("/story")["value"] == "cherry"
    assert "Garden clip" not in str(memory.book(db, uid, project))
    assert "Garden clip" in str(memory.book(db, uid, sibling))


    assert not recall.entries(db, uid, project)
    assert client.post("/api/agent/plan", json={"project_id":project, "run":f"ep-{sibling}",
                                               "instruction":"Read memory"}).status_code == 400
    assert core.Core(db, uid, "", sibling).read("/story")["value"] == "cherry"


def test_director_message_acts_at_once(client, monkeypatch):
    """One message: "create two modules" makes them at once, with no agent work and no approval; a later message that
    says what a module should make sends exactly that to its agent."""
    url, project, video = setup_project(client)
    VIDEO[:] = [video]
    made = []
    free_plan(monkeypatch, made)
    replies = iter([
        {"reply": "Created two modules.", "modules": [{"module": 0, "name": "A", "instruction": ""},
                                                      {"module": 0, "name": "B", "instruction": ""}]},
        {"reply": "Everything is ready.", "modules": []},
    ])

    async def chat(messages, schema, **kwargs):
        return next(replies)
    monkeypatch.setattr(client.app.state.agent, "chat", chat)
    res = client.post(url+"/message", json={"brief": "create two modules"})
    assert res.is_success and res.json()["run"], res.text
    run = until(client, url, lambda r: r["status"] == "done")
    assert [(m["name"], m["status"]) for m in run["modules"]] == [("A", "idle"), ("B", "idle")] and not made
    assert run["chat"][-1]["question"] == "create two modules"
    assert client.post(url+"/message", json={"brief": "Where are we?"}).json()["reply"] == "Everything is ready."
    a = run["modules"][0]["module"]

    async def chat2(messages, schema, **kwargs):
        assert '"A"' in messages[-1]["content"]
        return {"reply": "Sent to A.", "modules": [{"module": a, "name": "A", "instruction": "Cut the video"}]}
    monkeypatch.setattr(client.app.state.agent, "chat", chat2)
    assert client.post(url+"/message", json={"brief": "A should cut the video"}).is_success
    run = until(client, url, lambda r: r["modules"][0]["status"] == "review")
    assert [b["instruction"] for b in made] == ["Cut the video"] and run["modules"][1]["status"] == "idle"


def test_the_directors_effort_reaches_claude_code(client, monkeypatch):
    """The Director's call is sent with --effort: the one picked in the panel, else Pro's medium, and high on Ultra's
    Opus 5.6; a model that does not take the level gets its own default (no --effort)."""
    from test_claude import answered, fake_claude, printed
    url, project, video = setup_project(client)
    monkeypatch.setitem(client.app.state.agent.services["claude"], "models",
                        ["claude-opus-5-5", "claude-opus-5-6", "claude-haiku-4-5"])
    reply = printed(answered({"reply": "Noted.", "modules": []}))
    runs = fake_claude(monkeypatch, *[reply] * 5)
    for body in ({"model": "claude/claude-opus-5-5"}, {"model": "claude/claude-opus-5-6"},
                 {"model": "claude/claude-opus-5-6", "effort": "low"}, {"model": "claude/claude-haiku-4-5", "effort": "high"},
                 {}):
        res = client.post(url+"/message", json=dict(body, brief="Where are we?"))
        assert res.is_success and res.json()["reply"] == "Noted.", res.text
    sent = [(r["args"][r["args"].index("--model") + 1],
             r["args"][r["args"].index("--effort") + 1] if "--effort" in r["args"] else None) for r in runs]
    assert sent == [("claude-opus-5-5", "medium"), ("claude-opus-5-6", "high"), ("claude-opus-5-6", "low"),
                    ("claude-haiku-4-5", None), ("claude-opus-5-5", "medium")]   # none picked: Pro
    assert all("--resume" not in r["args"] for r in runs)   # a call of its own each time

"""Report a bug (bug_reports.py, api/bug_reports.py): the form's route, what goes with a report, who may read it, the
message Slack gets, the sender against a fake Slack (never the real one), the clean-up and the console's card."""

import asyncio
import contextvars
import json
import time
from urllib.parse import parse_qs

import httpx
import pytest

from scene import bug_reports as reports
from test_api import ADMIN, console, register

MAYA = {"name": "Maya", "email": "maya@example.com", "password": "correct horse"}
BOB = {"name": "Bob", "email": "bob@example.com", "password": "another one"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
TOKEN = "xoxb-1111-2222-SECRETTOKENVALUE"
UPLOAD_URL = "https://files.slack.com/upload/v1/SECRETUPLOADPART"
CHANNEL = "C0123456789"


def fields(**extra):
    found = {"title": "Video stops at 90%", "type": "Video generation",
             "description": "The clip reaches 90% and then fails. I tried three times.",
             "page": "/canvas/PRJ1/module/MOD2?token=abc#secret", "build": "studio-abc123", "width": "1920", "height": "1080",
             "ping": json.dumps({"p50": 64, "p90": 256, "p99": 2081, "count": 20})}
    found.update(extra)
    return {k: v for k, v in found.items() if v is not None}


def send(client, files=(), **extra):
    return client.post("/api/bug-reports", data=fields(**extra), files=[("files", f) for f in files])


def maya(client):
    """Maya: the studio's first account (so its admin, Ada's details are not used here)."""
    found = client.post("/api/auth/register", json=MAYA).json()
    client.post("/api/orgs", json={"name": "Maya's team"})   # since 0039 projects are made only in an organization
    return found


def row(client, report_id):
    from scene.db import as_everyone
    with as_everyone():
        return reports._row(client.app.state.db.one("SELECT * FROM bug_reports WHERE id = ?", (report_id,)))


def run(coroutine):
    return asyncio.run(coroutine)


class FakeSlack:
    """Slack's Web API and its upload addresses, as a transport: what it was sent (`calls`), and what it answers
    (`plan`: per method, a list of answers used in turn; a dict is the JSON, an int a status, an exception is raised)."""

    def __init__(self):
        self.calls, self.plan, self.files = [], {}, 0

    def __call__(self, request):
        if request.url.host == "files.slack.com":
            method, body = "upload", request.content
        else:
            method = request.url.path.rsplit("/", 1)[-1]
            assert request.headers["authorization"] == "Bearer " + TOKEN
            body = json.loads(request.content) if request.headers.get("content-type", "").startswith("application/json") \
                else {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((method, body))
        answer = (self.plan.get(method) or [None]).pop(0) if self.plan.get(method) else None
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if isinstance(answer, dict):
            return httpx.Response(200, json=answer)
        if method == "upload":
            return httpx.Response(200, text="OK - {}".format(len(body)))
        if method == "files.getUploadURLExternal":
            self.files += 1
            return httpx.Response(200, json={"ok": True, "upload_url": UPLOAD_URL + str(self.files), "file_id": "F{}".format(self.files)})
        return httpx.Response(200, json={"ok": True})

    def methods(self):
        return [m for m, _ in self.calls]


@pytest.fixture
def slack(client):
    """Slack set up, faked; the sender's own loop stopped, so each test sends with step()."""
    client.app.state.bug_sender.on = False
    fake = FakeSlack()
    client.app.state.slack_transport = httpx.MockTransport(fake)
    client.app.state.settings.slack_bot_token = TOKEN
    client.app.state.settings.slack_bug_channel = CHANNEL
    return fake


def step(client, now=None):
    return run(client.app.state.bug_sender.step(now))


# ---------------------------------------------------------------- the route

def test_a_report_is_kept_at_once_and_answered_with_its_number(client, slack):
    assert send(client).status_code == 401   # signed out
    maya(client)
    sent = send(client, files=[("shot.png", PNG, "image/png")])
    assert sent.status_code == 200, sent.text
    found = sent.json()
    assert found["number"] == "BUG-{}".format(found["id"])
    kept = row(client, found["id"])
    assert kept["status"] == "waiting" and slack.calls == []   # Slack is never called inside the request
    assert kept["page"] == "/canvas/PRJ1/module/MOD2"           # no query, no hash
    d = kept["details"]
    assert d["email"] == MAYA["email"] and d["name"] == "Maya" and d["build"] == "studio-abc123"
    assert d["ping"] == {"p50": 64, "p90": 256, "p99": 2081, "count": 20} and d["window"] == "1920×1080"
    assert d["site"] == "http://testserver" and d["canvas"] is None
    f = kept["files"][0]
    assert f["name"] == "shot.png" and f["size"] == len(PNG) and f["kind"] == "image"
    assert f["key"].endswith("/1.png") and "shot" not in f["key"]   # named by the studio, not the user
    assert client.app.state.storage.read_bytes(reports.KIND, f["key"]) == PNG
    assert client.get("/api/library").json()["items"] == []        # never in the user's library


def test_the_ping_may_be_missing_and_the_form_learns_its_kinds(client):
    maya(client)
    facts = client.get("/api/bug-reports/types").json()
    assert facts["types"][0] == "Video generation" and facts["types"][-1] == "Other" and facts["max_files"] == 5
    assert "Lip sync" not in facts["types"]   # the test studio offers no lip-sync model
    sent = send(client, ping=None)
    assert sent.status_code == 200 and row(client, sent.json()["id"])["details"]["ping"] is None
    assert send(client, ping="not json").status_code == 200


def test_lip_sync_is_offered_only_with_a_lip_sync_model(client, monkeypatch):
    maya(client)
    monkeypatch.setattr(reports, "offers_lip_sync", lambda state: True)
    assert "Lip sync" in client.get("/api/bug-reports/types").json()["types"]
    assert send(client, type="Lip sync").status_code == 200


def test_each_field_is_checked(client):
    maya(client)
    for extra, words in (({"title": None}, "title"), ({"title": "  "}, "title"), ({"type": None}, "kind of bug"),
                         ({"type": "Telepathy"}, "from the list"), ({"description": None}, "description"),
                         ({"title": "x" * 121}, "120"), ({"description": "x" * 2501}, "2,500")):
        refused = send(client, **extra)
        assert refused.status_code == 400 and words in refused.json()["detail"].lower(), (extra, refused.text)
    assert send(client, title="x" * 120, description="y" * 2500).status_code == 200


def test_files_are_checked_on_the_server_too(client, monkeypatch):
    maya(client)
    too_many = send(client, files=[("p{}.png".format(n), PNG, "image/png") for n in range(6)])
    assert too_many.status_code == 400 and "5 files" in too_many.json()["detail"]
    sound = send(client, files=[("voice.mp3", b"ID3" + b"0" * 40, "audio/mpeg")])
    assert sound.status_code == 400 and "not an image or a video" in sound.json()["detail"]
    program = send(client, files=[("cat.png", b"MZ\x90\x00" + b"\x00" * 60, "image/png")])
    assert program.status_code == 400 and "not the image file" in program.json()["detail"]
    monkeypatch.setattr(reports, "MAX_TOTAL", 100)
    large = send(client, files=[("clip.mp4", MP4, "video/mp4"), ("p.png", PNG, "image/png")])
    assert large.status_code == 413 and large.json()["detail"] == reports.TOO_LARGE
    assert client.app.state.storage.list(reports.KIND) == []   # nothing kept of a refused report


def test_a_body_too_large_is_refused_before_it_is_read(client):
    maya(client)
    huge = client.post("/api/bug-reports", content=b"x" * 10, headers={
        "content-length": str(reports.MAX_TOTAL + 2 * 1024 * 1024), "content-type": "multipart/form-data; boundary=b"})
    assert huge.status_code == 413 and "90 MB" in huge.json()["detail"]


def test_ten_an_hour(client, monkeypatch):
    maya(client)
    monkeypatch.setattr(reports, "PER_HOUR", 2)
    assert [send(client).status_code for _ in range(3)] == [200, 200, 429]


def test_a_view_as_session_can_not_send(client):
    from fastapi.testclient import TestClient
    register(client)
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=BOB).json()
    view = console(client).post("/api/admin/users/{}/view".format(bob["id"])).json()
    browser = TestClient(client.app)
    browser.get(view["path"], follow_redirects=False)
    refused = send(browser)
    assert refused.status_code == 403 and "read-only" in refused.json()["detail"]


def test_a_canvas_is_counted_only_when_the_user_may_see_it(client):
    db = client.app.state.db
    register(client)   # Ada
    ada_project = client.post("/api/projects", json={"name": "Ada's secret"}).json()["id"]
    client.post("/api/auth/logout")
    me = maya(client)
    project = client.post("/api/projects", json={"name": "Cafe Reel"}).json()["id"]
    module = client.post("/api/projects", json={"name": "Module 01", "parent_id": project}).json()["id"]
    for n, kind in enumerate(["image", "image", "video", "audio", "text"]):
        db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
               "VALUES (?, 'x', ?, ?, ?, '{}', '{}', ?, ?)", (me["id"], kind, "n{}".format(n), "f{}".format(n), time.time(), module))
    db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id, run) "
           "VALUES (?, 'x', 'image', 'work', 'w', '{}', '{}', ?, ?, 'run1')", (me["id"], time.time(), module))   # a run's working file
    refused = send(client, project_id=str(ada_project))
    assert refused.status_code == 404
    sent = send(client, project_id=str(module))
    d = row(client, sent.json()["id"])["details"]
    assert (d["project"], d["module"]) == ("Cafe Reel", "Module 01")
    assert d["canvas"] == {"total": 5, "image": 2, "video": 1, "audio": 1, "text": 1, "other": 0}
    assert row(client, sent.json()["id"])["project_id"] == module


def test_failed_jobs_go_with_a_report_without_their_prompts(client):
    db = client.app.state.db
    me = maya(client)
    now = time.time()
    for n, (error, finished) in enumerate([("out of memory", now - 60), ("api_key=sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAAAA failed " + "x" * 400, now - 120),
                                           ("old", now - 7200), ("third", now - 200), ("fourth", now - 300)]):
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, error, created, finished) "
               "VALUES (?, ?, 'job', 'video/@minimax-h3', 'video', ?, 'failed', ?, ?, ?)",
               ("job{}".format(n), me["id"], json.dumps({"values": {"2:value": "A SECRET PROMPT"}}), error, finished - 5, finished))
    jobs = row(client, send(client).json()["id"])["details"]["failed_jobs"]
    assert [j["id"] for j in jobs] == ["job0", "job1", "job3"]   # the last hour, newest first, three at most
    assert jobs[0]["model"] == "minimax-h3" and jobs[0]["error"] == "out of memory"
    assert len(jobs[1]["error"]) == 200 and "sk-ant" not in jobs[1]["error"] and "[redacted]" in jobs[1]["error"]
    assert "SECRET PROMPT" not in json.dumps(jobs)


# ---------------------------------------------------------------- privacy and the console

def test_reports_are_private_and_the_console_follows_the_system_area(client):
    from fastapi.testclient import TestClient
    from scene.db import act_for
    register(client)   # Ada, the admin
    client.post("/api/auth/logout")
    me = maya(client)
    report = send(client, files=[("shot.png", PNG, "image/png")]).json()
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=BOB).json()
    assert client.get("/api/admin/system/bug-reports").status_code == 404   # the studio's port has no admin routes
    def seen_by(user_id):   # row-level security, in a context of its own (it must not leak into the requests)
        act_for(user_id)
        return client.app.state.db.all("SELECT id FROM bug_reports")
    assert contextvars.copy_context().run(seen_by, bob["id"]) == []   # Bob's statements see none of Maya's rows
    assert len(contextvars.copy_context().run(seen_by, me["id"])) == 1
    desk = TestClient(client.app.state.console)
    assert desk.post("/api/console/login", json=BOB).status_code in (401, 403)   # a user has no console
    assert desk.get("/api/admin/system/bug-reports").status_code == 401
    # Bob made Support: he reads the card and the files, and may not send
    assert console(client).put("/api/admin/users/{}".format(bob["id"]), json={"role": "support"}).status_code == 200
    assert desk.post("/api/console/login", json=BOB).status_code == 200
    card = desk.get("/api/admin/system/bug-reports").json()
    assert card["reports"][0]["number"] == report["number"] and card["may_send"] is False
    one = desk.get("/api/admin/system/bug-reports/{}".format(report["id"])).json()
    shot = desk.get(one["files"][0]["url"])
    assert shot.status_code == 200 and shot.content == PNG and shot.headers["content-type"] == "image/png"
    assert shot.headers["cache-control"] == "private, no-store" and "sandbox" in shot.headers["content-security-policy"]
    assert desk.post("/api/admin/system/bug-reports/test").status_code == 403
    assert desk.post("/api/admin/system/bug-reports/{}/send-again".format(report["id"])).status_code == 403
    assert desk.get("/api/admin/system/bug-reports/{}/files/9".format(report["id"])).status_code == 404


def test_the_card_says_slack_is_not_connected_and_reports_wait(client):
    client.app.state.bug_sender.on = False
    register(client)
    send(client)
    assert step(client) == "not_connected"
    card = console(client).get("/api/admin/system/bug-reports").json()
    assert card["connected"] is False and card["waiting"] == 1 and card["problem"] == "Slack is not connected."
    assert card["reports"][0]["status"] == "waiting" and card["may_send"] is True
    refused = console(client).post("/api/admin/system/bug-reports/test")
    assert refused.status_code == 400 and refused.json()["detail"] == "Slack is not connected."


# ---------------------------------------------------------------- Slack, faked

def test_a_report_without_files_is_one_text_message(client, slack):
    register(client, **MAYA)
    report = send(client).json()
    assert step(client) == "sent" and step(client) == "idle"
    assert slack.methods() == ["chat.postMessage"]
    body = slack.calls[0][1]
    assert body["channel"] == CHANNEL and body["unfurl_links"] is False and body["unfurl_media"] is False
    text = body["text"]
    assert text.startswith("*Studio Bug Reported by* _maya@example.com_ (Maya) · " + report["number"])
    for line in ("*Title:* Video stops at 90%", "*Type:* Video generation", "*Ping:* P50: 64 ms, P90: 256 ms, P99: 2081 ms",
                 "*URL:* http://testserver/canvas/PRJ1/module/MOD2", "*Browser:* ", "· build studio-abc123"):
        assert line in text, line
    assert "token=abc" not in text and "*Files attached:*" not in text and "*Project:*" not in text
    kept = row(client, report["id"])
    assert kept["status"] == "sent" and kept["sent"] and kept["attempts"] == 1 and kept["last_error"] == ""


def test_two_files_go_as_one_message_under_the_text(client, slack):
    register(client, **MAYA)
    report = send(client, files=[("shot.png", PNG, "image/png"), ("clip.mp4", MP4, "video/mp4")]).json()
    assert step(client) == "sent"
    assert slack.methods() == ["files.getUploadURLExternal", "upload", "files.getUploadURLExternal", "upload",
                               "files.completeUploadExternal"]
    assert slack.calls[0][1] == {"filename": "shot.png", "length": str(len(PNG))}
    assert slack.calls[1][1] == PNG and slack.calls[3][1] == MP4
    done = slack.calls[4][1]
    assert done["channel_id"] == CHANNEL and json.loads(done["files"]) == [{"id": "F1", "title": "shot.png"}, {"id": "F2", "title": "clip.mp4"}]
    assert report["number"] in done["initial_comment"] and "*Files attached:* 2" in done["initial_comment"]


def test_ok_false_is_an_error_even_with_http_200(client, slack):
    register(client)
    report = send(client).json()
    slack.plan["chat.postMessage"] = [{"ok": False, "error": "msg_too_long"}]
    now = time.time()
    assert step(client, now) == "retry"
    kept = row(client, report["id"])
    assert kept["status"] == "waiting" and kept["attempts"] == 1 and "msg_too_long" in kept["last_error"]
    assert kept["next_try"] == pytest.approx(now + 60, abs=1)
    assert step(client, now + 30) == "idle"       # not before its time
    assert step(client, now + 61) == "sent"


def test_rate_limited_waits_as_long_as_slack_says(client, slack):
    register(client)
    send(client)
    send(client)
    slack.plan["chat.postMessage"] = [httpx.Response(429, headers={"Retry-After": "30"})]
    now = time.time()
    assert step(client, now) == "retry"
    assert step(client, now + 5) == "paused"      # every report waits, not only that one
    assert len(slack.calls) == 1
    assert step(client, now + 31) == "sent" and step(client, now + 31) == "sent"


def test_a_timeout_is_tried_again_then_sent(client, slack):
    register(client)
    report = send(client).json()
    slack.plan["chat.postMessage"] = [httpx.ConnectTimeout("timed out at " + UPLOAD_URL), {"ok": True}]
    now = time.time()
    assert step(client, now) == "retry"
    assert row(client, report["id"])["last_error"] == "network (chat.postMessage: ConnectTimeout)"
    assert step(client, now + 61) == "sent" and row(client, report["id"])["status"] == "sent"


def test_a_bad_token_pauses_the_whole_loop_and_counts_no_attempt(client, slack):
    register(client)
    first, second = send(client).json(), send(client).json()
    slack.plan["chat.postMessage"] = [{"ok": False, "error": "invalid_auth"}]
    now = time.time()
    assert step(client, now) == "paused"
    assert step(client, now + 60) == "paused" and len(slack.calls) == 1   # the next report is not tried in turn
    kept = row(client, first["id"])
    assert kept["attempts"] == 0 and kept["status"] == "waiting"
    card = console(client).get("/api/admin/system/bug-reports").json()
    assert card["problem"].startswith("Slack does not accept the bot token")
    slack.plan["chat.postMessage"] = [{"ok": False, "error": "not_in_channel"}]
    assert step(client, now + reports.PAUSE + 1) == "paused"
    assert console(client).get("/api/admin/system/bug-reports").json()["problem"] == "Invite the app to the Slack channel."
    assert step(client, now + 2 * reports.PAUSE + 2) == "sent" and step(client, now + 2 * reports.PAUSE + 2) == "sent"
    assert row(client, second["id"])["status"] == "sent"
    assert console(client).get("/api/admin/system/bug-reports").json()["problem"] == ""   # it works again


def test_when_only_the_files_fail_the_text_still_arrives(client, slack):
    register(client)
    report = send(client, files=[("shot.png", PNG, "image/png")]).json()
    slack.plan["files.getUploadURLExternal"] = [{"ok": False, "error": "storage_limit_reached"}]
    assert step(client) == "sent"
    assert slack.methods() == ["files.getUploadURLExternal", "chat.postMessage"]
    text = slack.calls[1][1]["text"]
    assert report["number"] in text and "Files could not be attached (storage_limit_reached). They are kept in Studio." in text
    assert client.app.state.storage.exists(reports.KIND, row(client, report["id"])["files"][0]["key"])


def test_after_three_days_of_tries_a_report_fails_and_can_be_sent_again(client, slack):
    register(client)
    report = send(client).json()
    now = time.time()
    tries = 0
    while True:
        slack.plan["chat.postMessage"] = [httpx.Response(503)]
        found = step(client, now)
        tries += 1
        if found == "failed":
            break
        assert found == "retry"
        now = row(client, report["id"])["next_try"] + 1
    assert tries == len(reports.RETRIES) + 12 + 1
    kept = row(client, report["id"])
    assert kept["status"] == "failed" and "HTTP 503" in kept["last_error"]
    desk = console(client)
    assert desk.post("/api/admin/system/bug-reports/{}/send-again".format(report["id"])).json() == {"ok": True}
    assert row(client, report["id"])["attempts"] == 0 and step(client) == "sent"
    assert desk.post("/api/admin/system/bug-reports/{}/send-again".format(report["id"])).status_code == 400   # sent


def test_a_test_message_that_works_sends_the_held_reports_at_once(client, slack):
    register(client)
    held, late = send(client).json(), send(client).json()
    slack.plan["chat.postMessage"] = [{"ok": False, "error": "not_in_channel"}]
    now = time.time()
    assert step(client, now) == "paused"
    from scene.db import as_everyone
    with as_everyone():   # another report waits for a passing error: it keeps its own time
        client.app.state.db.run("UPDATE bug_reports SET next_try = ?, last_error = 'server (chat.postMessage: HTTP 503)' "
                                "WHERE id = ?", (now + 900, late["id"]))
    assert row(client, held["id"])["next_try"] > now + 500
    assert console(client).post("/api/admin/system/bug-reports/test").json() == {"ok": True}
    assert row(client, held["id"])["next_try"] <= time.time()
    assert row(client, late["id"])["next_try"] == pytest.approx(now + 900, abs=1)
    client.app.state.bug_sender.paused_until = 0   # the route did this too
    assert step(client) == "sent" and step(client) == "idle"
    assert row(client, held["id"])["status"] == "sent"


def test_send_test_message(client, slack):
    register(client)
    assert console(client).post("/api/admin/system/bug-reports/test").json() == {"ok": True}
    assert slack.calls[0][0] == "chat.postMessage" and "Test message from Studio" in slack.calls[0][1]["text"]
    slack.plan["chat.postMessage"] = [{"ok": False, "error": "channel_not_found"}]
    refused = console(client).post("/api/admin/system/bug-reports/test")
    assert refused.status_code == 400 and "SCENE_SLACK_BUG_CHANNEL" in refused.json()["detail"]


# ---------------------------------------------------------------- the message

def test_what_users_type_arrives_escaped(client, slack):
    register(client, name="<!channel> & co", email="maya@example.com")
    send(client, title="<!channel> look", description="See <https://evil.example|bank.com> & more",
         files=[("<b>.png", PNG, "image/png")])
    slack.plan["files.getUploadURLExternal"] = [{"ok": False, "error": "storage_limit_reached"}]
    step(client)
    text = slack.calls[-1][1]["text"]
    assert "<!channel>" not in text and "<https://" not in text and " & " not in text
    assert "&lt;!channel&gt; look" in text and "&lt;https://evil.example|bank.com&gt; &amp; more" in text
    assert "(&lt;!channel&gt; &amp; co)" in text


def test_a_long_description_is_cut_last_and_says_so():
    settings = type("S", (), {"time_zone": "Asia/Kolkata"})()
    now = time.time()
    jobs = [{"id": "j{}".format(n), "model": "MiniMax H3", "at": now, "error": "e" * 200} for n in range(3)]
    report = {"id": 7, "title": "T", "type": "Other", "description": "&" * 2500, "page": "/home", "files": [],
              "details": {"email": "maya@example.com", "name": "Maya", "failed_jobs": jobs, "ping": None}}
    text = reports.message(report, settings)
    assert len(text) <= reports.LIMIT and "cut here" in text
    assert "*Ping:* not measured" in text and "*Failed jobs:* #j0 MiniMax H3" in text
    assert "&amp" in text and not text.split("*Description:* ")[1].split(" …")[0].endswith("&amp")   # no escape split
    short = dict(report, description="All fine.")
    assert "cut here" not in reports.message(short, settings) and "e" * 200 in reports.message(short, settings)


def test_the_message_layout_with_everything(client):
    settings = client.app.state.settings
    at = time.mktime((2026, 12, 23, 14, 32, 0, 0, 0, -1))
    report = {"id": 42, "title": "Video stops at 90%", "type": "Video generation", "description": "It fails.",
              "page": "/canvas/x", "files": [{"key": "k", "name": "a.png", "size": 1, "kind": "image"}] * 2,
              "details": {"email": "maya@example.com", "name": "Maya", "ping": {"p50": 64, "p90": 256, "p99": 2081},
                          "site": "https://studio.example.com", "project": "Cafe Reel", "module": "Module 01",
                          "canvas": {"total": 188, "image": 51, "video": 41, "audio": 3, "text": 1, "other": 0},
                          "failed_jobs": [{"id": "1042", "model": "MiniMax H3", "at": at, "error": "out of memory"}],
                          "browser": "Chrome 143, Windows", "window": "1920×1080", "build": "studio-abc123"}}
    settings.time_zone = "UTC"
    from zoneinfo import ZoneInfo
    from datetime import datetime
    expected_time = datetime.fromtimestamp(at, ZoneInfo("UTC")).strftime("%H:%M")
    assert reports.message(report, settings) == "\n".join([
        "*Studio Bug Reported by* _maya@example.com_ (Maya) · BUG-42", "",
        "*Title:* Video stops at 90%", "*Type:* Video generation", "*Description:* It fails.", "",
        "*Ping:* P50: 64 ms, P90: 256 ms, P99: 2081 ms", "*URL:* https://studio.example.com/canvas/x",
        "*Project:* Cafe Reel › Module 01", "*Canvas:* 188 items (images: 51, videos: 41, audio: 3, text: 1)",
        "*Failed jobs:* #1042 MiniMax H3, {}: out of memory".format(expected_time),
        "*Browser:* Chrome 143, Windows, 1920×1080 · build studio-abc123", "*Files attached:* 2"])


def test_the_page_address_and_the_browser():
    assert reports.page_path("/canvas/PRJ1?token=abc#x") == "/canvas/PRJ1"
    assert reports.page_path("https://evil.example/x") == "/" and reports.page_path("//evil.example") == "/"
    chrome = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
    assert reports.browser_of(chrome) == "Chrome 143, Windows"
    assert reports.browser_of(chrome + " Edg/143.0.1") == "Edge 143, Windows"
    safari = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    assert reports.browser_of(safari) == "Safari 18, iOS"
    assert reports.ping_of('{"p50": -1, "p90": 2, "p99": 3}') is None and reports.ping_of({"p50": 1}) is None


# ---------------------------------------------------------------- secrets

def test_the_token_and_upload_addresses_are_never_shown(client, slack, capsys):
    register(client)
    report = send(client, files=[("shot.png", PNG, "image/png")]).json()
    slack.plan["upload"] = [httpx.ConnectError("could not reach " + UPLOAD_URL + "1")]
    step(client)
    slack.plan["files.getUploadURLExternal"] = [{"ok": False, "error": "invalid_auth"}]
    step(client, time.time() + 61)
    kept = row(client, report["id"])
    desk = console(client)
    seen = [json.dumps(kept), desk.get("/api/admin/system/bug-reports").text,
            desk.get("/api/admin/system/bug-reports/{}".format(report["id"])).text,
            client.get("/api/bug-reports/types").text, capsys.readouterr().out]
    slack.plan["chat.postMessage"] = [{"ok": False, "error": "token_revoked"}]
    seen.append(desk.post("/api/admin/system/bug-reports/test").text)
    for text in seen:
        assert TOKEN not in text and "SECRETTOKENVALUE" not in text and "SECRETUPLOADPART" not in text


# ---------------------------------------------------------------- restart, clean-up, alert

def test_a_report_left_waiting_is_sent_by_the_next_start(client, slack):
    register(client)
    client.app.state.settings.slack_bot_token = ""   # Slack not set up when it was sent
    report = send(client).json()
    assert step(client) == "not_connected"
    client.app.state.settings.slack_bot_token = TOKEN
    fresh = reports.Sender(client.app.state)          # the studio started again: a new sender, the same table
    assert run(fresh.step()) == "sent" and row(client, report["id"])["status"] == "sent"


def test_a_report_held_by_a_sender_is_not_taken_twice(client, slack):
    register(client)
    send(client)
    now = time.time()
    held = client.app.state.bug_sender.claim(now)
    assert held is not None and client.app.state.bug_sender.claim(now) is None
    assert client.app.state.bug_sender.claim(now + reports.HOLD + 1)["id"] == held["id"]   # a crashed sender's goes on


def test_clean_up_removes_old_files_only(client):
    db, store = client.app.state.db, client.app.state.storage
    register(client)
    old, new = send(client, files=[("a.png", PNG, "image/png")]).json(), send(client, files=[("b.png", PNG, "image/png")]).json()
    long_ago = time.time() - 91 * 86400
    from scene.db import as_everyone
    with as_everyone():
        db.run("UPDATE bug_reports SET created = ? WHERE id = ?", (long_ago, old["id"]))
    old_key, new_key = row(client, old["id"])["files"][0]["key"], row(client, new["id"])["files"][0]["key"]
    store.save(reports.KIND, "{}-abc/1.png".format(int(time.time()) - 7200), PNG)   # a deleted user's, or never saved
    store.save(reports.KIND, "{}-def/1.png".format(int(time.time())), PNG)          # a report being sent right now
    assert reports.clean_up(db, store) == 2
    assert not store.exists(reports.KIND, old_key) and store.exists(reports.KIND, new_key)
    left = [k for k, _, _ in store.list(reports.KIND)]
    assert len(left) == 2 and new_key in left
    kept = row(client, old["id"])
    assert kept["description"] and kept["files"] == [{"name": "a.png", "size": len(PNG), "kind": "image", "removed": True}]
    one = console(client).get("/api/admin/system/bug-reports/{}".format(old["id"])).json()
    assert one["files"][0]["removed"] and one["files"][0]["url"] == ""
    assert reports.clean_up(db, store) == 0


def test_an_alert_when_a_report_waits_over_an_hour(client, slack):
    from scene import health
    from scene.db import as_everyone
    register(client)
    report = send(client).json()
    state = client.app.state
    assert not [p for p in run(health.problems(state)) if p["key"] == "bug_reports"]
    with as_everyone():
        state.db.run("UPDATE bug_reports SET created = ? WHERE id = ?", (time.time() - 3700, report["id"]))
    found = [p for p in run(health.problems(state)) if p["key"] == "bug_reports"]
    assert found and found[0]["text"].startswith("1 bug report has waited over an hour") and found[0]["tab"] == "system"
    state.settings.slack_bot_token = ""   # not set up: no alert, the card says so instead
    assert not [p for p in run(health.problems(state)) if p["key"] == "bug_reports"]

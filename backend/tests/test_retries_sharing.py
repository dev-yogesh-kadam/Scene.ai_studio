"""Job retries, library sharing and live updates."""

from orgs_help import org_balance  # Task 5: credits are an organization's
import json
import time
import uuid


ADA = {"email": "ada@example.com", "password": "correct horse"}


def signed_in(client, who=ADA):
    client.cookies.clear()
    found = client.post("/api/auth/register", json=who).json()
    client.post("/api/orgs", json={"name": "Team"})   # since 0039 projects and paid work are made only in an organization
    return found


def item(client, user_id, name, kind="video", rating=0, job_id=None, created=None, run=""):
    return client.app.state.db.run(
        "INSERT INTO generations (user_id, job_id, workflow, kind, name, filename, summary, settings, context, seconds, size, "
        "created, rating, run) VALUES (?, ?, 'video/x', ?, ?, 'missing.mp4', '', ?, ?, 5, 100, ?, ?, ?)",
        (user_id, job_id, kind, name, json.dumps({"prompt": "a fox in snow " + name, "workflow_title": "LTX"}),
         json.dumps({"width": 1280, "height": 720, "orientation": "landscape"}), created or time.time(), rating, run))


def job(client, user_id, name="Fox", status="failed", cost=10):
    """A job that already ended (put straight in the table, so the queue never picks it up)."""
    job_id = uuid.uuid4().hex[:12]
    from orgs_help import quick_id
    project = quick_id(client) or None   # since 0039 a job in no project is not run again: it was made in Quick creations
    client.app.state.db.run(
        "INSERT INTO jobs (id, user_id, name, workflow, kind, settings, summary, status, error, est_seconds, cost, created, finished, "
        "project_id) VALUES (?, ?, ?, 'video/video_ltx2_5_t2v', 'video', ?, '', ?, 'boom', 60, ?, ?, ?, ?)",
        (job_id, user_id, name, json.dumps({"prompt": "a fox"}), status, cost, time.time(), time.time(), project))
    return job_id


def test_a_failed_job_runs_again_for_its_price(client):
    ada = signed_in(client)
    client.app.state.jobs.pause(True)   # the new job stays queued while it is looked at
    failed_id = job(client, ada["id"], "Fox", status="failed", cost=10)
    before = org_balance(client)   # Task 5: the organization's
    again = client.post("/api/jobs/{}/retry".format(failed_id)).json()
    assert again["credits"] == 10 and again["id"] != failed_id
    assert org_balance(client) == before - 10
    queued = client.app.state.db.one("SELECT name, status FROM jobs WHERE id = ?", (again["id"],))
    assert queued == {"name": "Fox", "status": "queued"}


def test_only_ones_own_failed_jobs_run_again(client):
    ada = signed_in(client)
    done_id = job(client, ada["id"], status="done")
    assert client.post("/api/jobs/{}/retry".format(done_id)).status_code == 400
    failed_id = job(client, ada["id"], status="failed")
    signed_in(client, {"email": "bob@example.com", "password": "correct horse"})
    assert client.post("/api/jobs/{}/retry".format(failed_id)).status_code == 404
    assert client.post("/api/jobs/nope/retry").status_code == 404


def test_a_retry_with_too_few_credits_is_refused(client):
    ada = signed_in(client)
    failed_id = job(client, ada["id"], status="failed", cost=10_000)
    answer = client.post("/api/jobs/{}/retry".format(failed_id))
    assert answer.status_code in (402, 429)


def test_a_share_link_opens_the_item_without_signing_in_until_it_is_stopped(client, tmp_path):
    ada = signed_in(client)
    made = item(client, ada["id"], "Fox")
    folder = client.app.state.outputs.folder(ada["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "missing.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    link = client.post("/api/library/{}/share".format(made)).json()
    assert link["path"].startswith("/s/") and link["expires"] > time.time()

    client.cookies.clear()   # someone else, not signed in
    page = client.get(link["path"])
    assert page.status_code == 200 and "<video" in page.text and "Fox" in page.text
    assert client.get(link["path"] + "/file").status_code == 200
    assert client.get("/s/not-a-real-token").status_code == 404

    client.post("/api/auth/login", json=ADA)
    assert client.delete("/api/library/{}/share".format(made)).json() == {"ok": True}
    client.cookies.clear()
    assert client.get(link["path"]).status_code == 404


def test_only_the_owner_shares_and_links_can_be_turned_off(client):
    ada = signed_in(client)
    made = item(client, ada["id"], "Fox")
    signed_in(client, {"email": "bob@example.com", "password": "correct horse"})
    assert client.post("/api/library/{}/share".format(made)).status_code == 404
    client.app.state.settings.share_days = 0
    client.post("/api/auth/login", json=ADA)
    assert client.post("/api/library/{}/share".format(made)).status_code == 403


def test_the_live_events_open_with_the_session_cookie(client):
    signed_in(client)
    with client.websocket_connect("/api/events") as ws:
        first = json.loads(ws.receive_text())
        # Task 5: the balance is the organization's (orgs_credits), with the person's own standing; their own is 0
        assert "jobs" in first and first["credits"] == 0 and [o["balance"] for o in first["orgs_credits"].values()] == [500]

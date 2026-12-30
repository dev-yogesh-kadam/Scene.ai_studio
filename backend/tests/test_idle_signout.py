"""Task 36 (33-auto-logout.md): a Studio sign-in ends after `idle_minutes` (2 hours) with no person at the keyboard.
Only the page's activity ping (POST /api/auth/active) and signing in write `sessions.active`; background requests
don't. The console's sign-in (12 hours), an admin's "view as" (1 hour) and public video links are not changed."""

import json
import time

import psycopg
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from scene import schema
from scene.api import deps
from scene.db import as_everyone
from scene.security import token_hash
from test_api import ADMIN, console, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_video_links import film_with_videos, make_public

BOB = {"email": "bob@example.com", "password": "another one"}
HOUR = 3600


def session_of(client, cookie="scene_session"):
    with as_everyone():
        return client.app.state.db.one("SELECT * FROM sessions WHERE token_hash = ?", (token_hash(client.cookies.get(cookie)),))


def set_session(client, cookie="scene_session", **values):
    sets = ", ".join("{} = ?".format(k) for k in values)
    with as_everyone():
        client.app.state.db.run("UPDATE sessions SET {} WHERE token_hash = ?".format(sets),
                                (*values.values(), token_hash(client.cookies.get(cookie))))


def test_signing_in_starts_the_two_hours_and_says_so(client):
    signed = register(client)
    assert signed["idle_minutes"] == 120 and signed["idle_left"] == 7200
    me = client.get("/api/auth/me").json()
    assert me["idle_minutes"] == 120 and 7190 <= me["idle_left"] <= 7200
    row = session_of(client)
    assert abs(row["active"] - time.time()) < 5 and row["expires"] - row["created"] == 30 * 86400


def test_a_session_idle_two_hours_and_a_minute_is_refused_and_deleted(client):
    register(client)
    set_session(client, active=time.time() - 2 * HOUR - 60)
    refused = client.get("/api/auth/me")
    assert refused.status_code == 401 and refused.json()["detail"] == "You were signed out after 2 hours away."
    assert session_of(client) is None
    assert client.get("/api/projects").json()["detail"] == "Please sign in."   # gone: an activity ping can't bring it back
    assert client.post("/api/auth/active").status_code == 401
    assert client.post("/api/auth/login", json=ADMIN).status_code == 200      # signing in again works at once
    assert client.get("/api/auth/me").status_code == 200


def test_background_requests_alone_never_keep_it_alive(client):
    register(client)
    before = time.time() - 2 * HOUR + 30   # 30 seconds left
    set_session(client, active=before, seen=time.time() - 3 * HOUR)
    for path in ("/api/auth/me", "/api/projects", "/api/jobs", "/api/orgs"):
        client.get(path)
    row = session_of(client)
    assert abs(row["active"] - before) < 0.01 and row["seen"] > time.time() - 60   # seen moved, active didn't
    set_session(client, active=before - 31)
    assert client.get("/api/auth/me").status_code == 401


def test_the_live_connection_doesnt_keep_it_alive_and_is_closed_once_idle(client):
    register(client)
    with client.websocket_connect("/api/events") as ws:
        ws.receive_text()                                   # where the jobs stand
        for _ in range(3):                                  # the page's "still there?" pings: not activity
            ws.send_text(json.dumps({"ping": 1}))
            ws.receive_text()
        set_session(client, active=time.time() - 2 * HOUR - 1)
        ws.send_text(json.dumps({"ping": 1}))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == 4401 and session_of(client) is None
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect("/api/events") as ws:
            ws.receive_text()
    assert refused.value.code == 4401


def test_an_activity_ping_keeps_it(client):
    register(client)
    set_session(client, active=time.time() - 2 * HOUR + 60)
    answer = client.post("/api/auth/active")
    assert answer.status_code == 200 and answer.json()["idle_left"] == 7200
    assert abs(session_of(client)["active"] - time.time()) < 5
    assert client.get("/api/auth/me").status_code == 200
    # an hour and a half later, still in: two hours from the ping, not from signing in
    set_session(client, active=time.time() - 1.5 * HOUR, created=time.time() - 5 * HOUR)
    assert client.get("/api/auth/me").status_code == 200


def test_the_thirty_days_still_end_a_session_kept_active(client):
    register(client)
    set_session(client, active=time.time(), expires=time.time() - 1)
    assert client.get("/api/auth/me").json()["detail"] == "Please sign in."
    assert client.post("/api/auth/active").status_code == 401


def test_the_minutes_come_from_config_and_0_turns_it_off(client):
    register(client)
    client.app.state.settings.idle_minutes = 90
    set_session(client, active=time.time() - 91 * 60)
    assert client.get("/api/auth/me").json()["detail"] == "You were signed out after 90 minutes away."
    client.post("/api/auth/login", json=ADMIN)
    client.app.state.settings.idle_minutes = 0
    set_session(client, active=time.time() - 10 * HOUR)
    me = client.get("/api/auth/me").json()
    assert me["idle_minutes"] == 0 and me["idle_left"] == 0


def test_the_console_and_view_as_sessions_are_unchanged(client):
    me = register(client)
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=BOB).json()
    desk = console(client)
    # the console's own sign-in: 12 hours, however long since anyone was at the keyboard
    set_session(desk, "scene_console", active=time.time() - 5 * HOUR, seen=time.time() - 5 * HOUR)
    assert desk.get("/api/admin/overview").status_code == 200
    row = session_of(desk, "scene_console")
    assert row["expires"] - row["created"] == 12 * HOUR
    # an admin viewing the studio as Bob: an hour, never the idle rule, no timer in the page
    browser = TestClient(client.app)
    view = desk.post("/api/admin/users/{}/view".format(bob["id"])).json()
    browser.get(view["path"], follow_redirects=False)
    set_session(browser, active=time.time() - 3 * HOUR)
    seen = browser.get("/api/auth/me").json()
    assert seen["viewing"] == {"by": "Ada"} and seen["idle_minutes"] == 0 and "idle_left" in seen
    view_row = session_of(browser)
    assert view_row["expires"] - view_row["created"] == HOUR
    assert browser.post("/api/auth/active").status_code == 403     # read only, as before
    set_session(browser, expires=time.time() - 1)
    assert browser.get("/api/auth/me").status_code == 401           # its hour still ends it
    assert me["id"] != bob["id"]


def test_a_public_video_link_opens_whatever_the_makers_session_is(client):
    _, _, one, _ = film_with_videos(client)
    link = make_public(client, one)
    set_session(client, active=time.time() - 3 * HOUR)
    assert client.get("/api/auth/me").status_code == 401             # the maker's sign-in ended
    stranger = TestClient(client.app)
    assert stranger.get(link["path"]).status_code == 200 and stranger.get(link["path"] + "/file").status_code == 200


def test_0053_gives_sessions_in_use_two_hours_from_now_and_goes_back(scratch):  # noqa: F811
    def columns():
        with psycopg.connect(scratch) as conn:
            return [r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns "
                                               "WHERE table_name = 'sessions' AND column_name = 'active'")]

    schema.upgrade(scratch, "0052")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, role, created) VALUES ('a@b.c', 'A', 'x', 'user', now())")
        uid = conn.execute("SELECT id FROM users").fetchone()[0]
        for token, seen, created in (("used", "now() - interval '10 minutes'", "now() - interval '3 days'"),
                                     ("away", "now() - interval '5 hours'", "now() - interval '3 days'"),
                                     ("never", "NULL", "now() - interval '1 hour'")):
            conn.execute("INSERT INTO sessions (token_hash, user_id, created, expires, seen) VALUES "
                         "(%s, %s, {}, now() + interval '20 days', {})".format(created, seen), (token, uid))
    schema.upgrade(scratch, "0053")
    assert columns() == ["active"]
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        rows = dict(conn.execute("SELECT token_hash, extract(epoch FROM now() - active) FROM sessions").fetchall())
    # used 10 minutes ago: the full 2 hours from the go-live; the others as last used (signed out at their next request)
    assert rows["used"] < 60 and 5 * HOUR - 60 < rows["away"] < 5 * HOUR + 60 and HOUR - 60 < rows["never"] < HOUR + 60
    with psycopg.connect(scratch) as conn:
        since = float(conn.execute("SELECT value FROM settings WHERE key = 'idle_signout_from'").fetchone()[0])
    assert abs(since - time.time()) < 120
    schema.downgrade(scratch, "0052")
    assert columns() == []
    with psycopg.connect(scratch) as conn:
        assert conn.execute("SELECT count(*) FROM settings WHERE key = 'idle_signout_from'").fetchone()[0] == 0
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 3
    schema.upgrade(scratch, "0053")
    assert columns() == ["active"]


def set_grace(client, since):
    client.app.state.db.set_setting(deps.GRACE_KEY, str(since))


def test_in_the_go_live_window_a_change_from_an_old_tab_counts_as_use_and_only_then(client):
    register(client)
    old = time.time() - 2 * HOUR + 120
    set_session(client, active=old)
    # no go-live window: a change (an old page's save) is not activity
    assert client.post("/api/projects", json={"name": "One"}).status_code == 200
    assert abs(session_of(client)["active"] - old) < 0.01
    # in the window (go-live an hour ago): a GET still isn't, a change is
    set_grace(client, time.time() - HOUR)
    client.get("/api/projects")
    assert abs(session_of(client)["active"] - old) < 0.01
    assert client.post("/api/projects", json={"name": "Two"}).status_code == 200
    assert abs(session_of(client)["active"] - time.time()) < 5
    # after the window (go-live 3 hours ago): only the ping again
    set_grace(client, time.time() - 3 * HOUR)
    set_session(client, active=old)
    client.post("/api/projects", json={"name": "Three"})
    assert abs(session_of(client)["active"] - old) < 0.01
    # and a session already past its two hours is refused, window or not
    set_grace(client, time.time() - HOUR)
    set_session(client, active=time.time() - 2 * HOUR - 5)
    assert client.post("/api/projects", json={"name": "Four"}).status_code == 401


def test_a_studio_caller_must_pass_the_minutes_from_config(client):
    register(client)
    with pytest.raises(TypeError):
        deps.user_for_token(client.app.state.db, client.cookies.get("scene_session"))
    assert deps.user_for_token(client.app.state.db, client.cookies.get("scene_session"), idle_minutes=120)["email"] == ADMIN["email"]


def test_the_live_connection_looks_at_its_session_on_a_timer_without_pings(client, monkeypatch):
    monkeypatch.setattr("scene.api.studio.SESSION_CHECK", 0.2)
    register(client)
    with client.websocket_connect("/api/events") as ws:
        ws.receive_text()
        set_session(client, active=time.time() - 2 * HOUR - 1)
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()                   # nothing said by the page: closed by the timer
    assert closed.value.code == 4401


def test_an_own_turn_being_watched_ends_once_the_session_is_idle_and_the_turn_runs_on(client, monkeypatch):
    from scene import turns
    from test_agent_turns import held, row, send, until
    monkeypatch.setattr(turns, "SESSION_CHECK", 0.1)
    monkeypatch.setattr("scene.api.workspace.KEEP_ALIVE", 0.1)
    register(client)
    asked, release = held(monkeypatch, client)
    own = send(client)
    until(lambda: asked)
    set_session(client, active=time.time() - 2 * HOUR - 1)
    lines = own.finish()
    assert lines[-1] == {"type": "closed"}
    release()
    until(lambda: (row(client) or {}).get("state") == "done")   # the turn finished anyway

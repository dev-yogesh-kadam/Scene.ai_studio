"""Task 44 (docs/tasks/2026-12-25/41-tests-and-checkpoint.md): a test studio that makes things, and the cases that were
missing (Part 4).

Part 1: the fake provider of fake_studio.py is for tests only: the product never imports it, and it refuses any
database scripts/testdb.py did not make; a real studio's database refuses its kind. Its controls work (time, failures,
lost answers, a provider that stops answering, prices).

Part 4, only what no test had before (44-notes.md lists the rest):
- the provider stops answering: the job ends with a clear reason, its credits come back once, other jobs go on;
- Studio restarts during a paid job: the same provider job is followed, one charge;
- an organization's balance changes (grants and removals) while jobs are queued: never below 0, never over the
  limit, events and balance agree;
- 30 jobs at once from 5 people: all made, none twice, none left waiting;
- an older database: at 0036 with made-up people and projects, up to the newest: projects open, balances the same;
  then down to 0046 and up again.
Each test that charges ends with Task 5's money check. Nothing paid is called: the fake answers in-process."""

import asyncio
import contextlib
import importlib.util
import json
import random
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import fake_studio
from conftest import POSTGRES, built
from orgs_help import org_balance, put_in_org, user_id
from scene import schema
from scene.db import as_everyone
from scene.providers.base import ProviderProblem
from test_api import ADMIN, JOB, register
from test_openrouter import crash, restarted
from test_org_credits import grant, money_check, org_row, payer, set_limits, team
from test_sharing import BOB, CAT

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}
EVE = {"name": "Eve", "email": "eve@example.com", "password": "correct horse 5"}
SETTINGS = {"values": {"2:value": "She waves."}, "options": {"resolution": "720p"}}   # Seedance 5 s 720p: 100


def db_of(client):
    return client.app.state.db


def job_row(client, job_id):
    with as_everyone():
        return db_of(client).one("SELECT * FROM jobs WHERE id = ?", (job_id,))


def note(row):
    value = row["provider"]
    return (json.loads(value) if value else {}) if isinstance(value, str) else (value or {})


def until(check, seconds=20):
    stop = time.monotonic() + seconds
    while time.monotonic() < stop:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("never happened")


def ended(client, job_id, seconds=30):
    return until(lambda: (lambda r: r if r["status"] not in ("queued", "running") else None)(job_row(client, job_id)), seconds)


def events_of(client, job_id):
    with as_everyone():
        return db_of(client).all("SELECT reason, amount FROM credit_events WHERE job_id = ? ORDER BY id", (job_id,))


@contextlib.contextmanager
def scratch_database(mark=False):
    """A database beside the test database, named as scripts/testdb.py names its own, dropped after. `mark`: with
    testdb's mark (as `testdb.py create` makes it)."""
    name = fake_studio.PREFIX + secrets.token_hex(5)
    parts = urlsplit(POSTGRES)
    url = urlunsplit((parts.scheme, parts.netloc, "/" + name, parts.query, ""))
    with psycopg.connect(POSTGRES, autocommit=True) as conn:
        conn.execute('CREATE DATABASE "{}"'.format(name))
        if mark:
            conn.execute("COMMENT ON DATABASE \"{}\" IS '{}'".format(name, fake_studio.TESTDB_MARK))
    try:
        yield url
    finally:
        # A connection this account may not end (an autovacuum worker on the new database) refuses FORCE for a
        # moment: asked again for up to ~10 s, then the refusal is raised as before.
        deadline = time.monotonic() + 10
        while True:
            try:
                with psycopg.connect(POSTGRES, autocommit=True) as conn:
                    conn.execute('DROP DATABASE IF EXISTS "{}" WITH (FORCE)'.format(name))
                break
            except (psycopg.errors.InsufficientPrivilege, psycopg.errors.ObjectInUse):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.5)


def controlled(client, **values):
    """The test studio's provider played by fake_studio's controlled fake (its control: `values`). Returns the fake;
    its Control is `fake.control`."""
    control = fake_studio.Control(values=values)
    fake = fake_studio.controlled_fake(control)
    fake.control = control
    state = client.app.state
    provider_id = next(iter(state.router.adapters))
    state.router.adapters[provider_id] = fake
    state.router.forget()
    return fake


def paid(client, model_id):
    """The test provider's model `model_id` made a paid provider's (limits.paid, as OpenRouter's models are)."""
    import fake_models
    from scene.providers import registry
    state = client.app.state
    db = state.db
    provider_id = next(p["id"] for p in registry.providers(db) if p["kind"] == fake_models.KIND)
    fake = state.router.adapters[provider_id]
    # a copy goes in the fake's list: its entries are studio_models.MODELS' own dicts, shared by every later test
    fake.offered = [dict(m, limits=dict(m.get("limits") or {}, paid=True)) if m["id"] == model_id else m
                    for m in fake.offered]
    registry.save_models(db, provider_id, registry.keys(db, provider_id)[0]["id"], fake.offered)
    with as_everyone():   # a paid model is priced only by its own row (an admin's, in the console's Pricing)
        db.run("INSERT INTO workflow_pricing (workflow, credits_per_second) VALUES (?, 20)", ("video/@" + model_id,))
    state.credits.pricing_changed()
    state.router.forget()
    if state.catalog.providers is not None:
        state.catalog.providers.read_at = 0.0


# ---------------------------------------------------------------- Part 1: tests only


def test_the_product_never_imports_the_fake():
    found = []
    pattern = re.compile(r"^\s*(?:from|import)\s+(?:fake_models|fake_studio|studio_models|tests|conftest)\b", re.M)
    for path in (BACKEND / "scene").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if pattern.search(text) or "fake_studio" in text or "fake_models" in text:
            found.append(str(path.relative_to(BACKEND)))
    assert found == []
    # the studio's own start never names it either
    assert "fake" not in (BACKEND / "scene" / "__main__.py").read_text(encoding="utf-8")


def test_the_fake_studio_refuses_every_database_testdb_did_not_make():
    with pytest.raises(fake_studio.Refused):
        fake_studio.check_database(POSTGRES)   # pytest's own test database
    for url in ("postgresql://scene:x@localhost:5432/scene", "postgresql://scene:x@localhost:5432/", ""):
        with pytest.raises(fake_studio.Refused):
            fake_studio.check_database(url)    # the live name is refused before anything connects
    with scratch_database() as url:            # named as testdb's, but not made by it
        with pytest.raises(fake_studio.Refused):
            fake_studio.check_database(url)
    with scratch_database(mark=True) as url:
        assert fake_studio.check_database(url).startswith(fake_studio.PREFIX)


def test_a_test_studios_database_has_no_real_model_provider_switched_on():
    """The migrations make ComfyUI (at Zoro's address), OpenRouter and ElevenLabs switched on: a throwaway database is
    switched off there (testdb.py create and fake_studio.py), so no test sends a job to a real provider."""
    spec = importlib.util.spec_from_file_location("testdb_script", ROOT / "scripts" / "testdb.py")
    testdb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(testdb)
    assert set(testdb.REAL_MODEL_KINDS) == set(fake_studio.REAL_MODEL_KINDS) >= {"comfyui", "openrouter", "elevenlabs"}
    for switch_off in (testdb.no_real_providers, fake_studio.no_real_providers):
        with scratch_database() as url:
            with contextlib.redirect_stdout(sys.stderr):
                schema.upgrade(url, app_role="")
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute("SELECT set_config('app.user_id', 'all', false)")
                assert conn.execute("SELECT COUNT(*) FROM providers WHERE active = 1 AND kind = 'comfyui'").fetchone()[0] == 1
                switch_off(conn)
                on = conn.execute("SELECT kind FROM providers WHERE active = 1 AND kind = ANY(%s)",
                                  (list(testdb.REAL_MODEL_KINDS),)).fetchall()
                assert on == []
                assert conn.execute("SELECT base_url FROM providers WHERE kind = 'comfyui'").fetchone()[0] == "http://127.0.0.1:9"


def test_testdb_marks_what_it_makes_with_the_words_the_fake_studio_looks_for():
    spec = importlib.util.spec_from_file_location("testdb_script", ROOT / "scripts" / "testdb.py")
    testdb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(testdb)
    assert testdb.TESTDB_MARK == fake_studio.TESTDB_MARK and testdb.PREFIX == fake_studio.PREFIX
    assert "COMMENT ON DATABASE" in (ROOT / "scripts" / "testdb.py").read_text(encoding="utf-8")


def test_a_real_studios_database_refuses_the_fake_providers_kind():
    import fake_models
    with scratch_database() as url:
        with contextlib.redirect_stdout(sys.stderr):
            schema.upgrade(url, app_role="")
        with psycopg.connect(url, autocommit=True) as conn:
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute("INSERT INTO providers (kind, name) VALUES (%s, 'Test provider')", (fake_models.KIND,))


def test_the_fakes_controls():
    async def run():
        fake = fake_studio.controlled_fake(fake_studio.Control(values={"seconds": 0.3, "prices": {"seedream_5": 7},
                                                                       "paid": ["seedream_5"]}))
        key = "fk_live_tests0001"
        seedream = next(m for m in fake.offered if m["id"] == "seedream_5")
        assert seedream["pricing"]["credits"] == {"2K": 7, "4K": 7} and seedream["limits"]["paid"] is True
        made = await fake.start(key, "seedream_5", {"prompt": "x"}, {}, "idem-1")
        assert (await fake.status(key, made["id"]))["status"] == "running"
        await asyncio.sleep(0.35)
        assert (await fake.status(key, made["id"]))["status"] == "succeeded"
        assert "started" not in await fake.status(key, made["id"])

        fake.control = fake_studio.Control(values={"fail_share": 1, "seconds": 0})
        failing = fake_studio.controlled_fake(fake.control)
        job = await failing.start(key, "seedream_5", {"prompt": "x"}, {}, "idem-2")
        answer = await failing.status(key, job["id"])
        assert answer["status"] == "failed" and "on purpose" in answer["error"]["message"]

        losing = fake_studio.controlled_fake(fake_studio.Control(values={"lose_share": 1, "seconds": 0}))
        with pytest.raises(ProviderProblem):
            await losing.start(key, "seedream_5", {"prompt": "x"}, {}, "idem-3")
        again = await losing.start(key, "seedream_5", {"prompt": "x"}, {}, "idem-3")   # the same key: the same job
        assert again["replayed"] is True and len(losing.jobs) == 1

        quiet = fake_studio.controlled_fake(fake_studio.Control(values={"seconds": 60, "silent_wait": 0.01}))
        job = await quiet.start(key, "seedream_5", {"prompt": "x"}, {}, "idem-4")
        quiet_control = fake_studio.Control(values={"silent": ["seedream_5"], "silent_wait": 0.01, "silent_polls": 2})
        quiet_fake = fake_studio.controlled_fake(quiet_control)
        quiet_fake.jobs, quiet_fake.seen = quiet.jobs, quiet.seen
        with pytest.raises(ProviderProblem, match="stopped answering"):
            await quiet_fake.follow(key, job["id"])
        await quiet_fake.start(key, "nano_banana_pro", {"prompt": "x"}, {}, "idem-5")   # another model still answers
    asyncio.run(run())


def test_the_control_file_is_read_again_when_it_changes(tmp_path):
    path = tmp_path / "control.json"
    control = fake_studio.Control(path)
    assert control.get("seconds") == 1.0
    path.write_text(json.dumps({"seconds": 4}), encoding="utf-8")
    assert control.get("seconds") == 4
    path.write_text(json.dumps({"seconds": 9, "silent": True}), encoding="utf-8")
    import os
    os.utime(path, ns=(time.time_ns(), time.time_ns() + 1_000_000_000))
    assert control.get("seconds") == 9 and control.get("silent") is True


def test_the_fakes_jobs_are_kept_across_a_restart(tmp_path):
    keep = tmp_path / "control.json.jobs.json"

    async def run():
        first = fake_studio.controlled_fake(fake_studio.Control(values={"seconds": 60}), keep)
        made = await first.start("fk_live_tests0001", "seedream_5", {"prompt": "x"}, {}, "idem-k")
        second = fake_studio.controlled_fake(fake_studio.Control(values={"seconds": 60}), keep)
        assert (await second.status("fk_live_tests0001", made["id"]))["status"] == "running"
        again = await second.start("fk_live_tests0001", "seedream_5", {"prompt": "x"}, {}, "idem-k")
        assert again["id"] == made["id"] and again["replayed"] is True
    asyncio.run(run())


# ---------------------------------------------------------------- Part 4: the provider stops answering


def test_a_provider_that_stops_answering_ends_the_job_with_a_reason_one_refund_and_others_go_on(client):
    register(client)
    fake = controlled(client, seconds=60, silent_wait=0.01, silent_polls=3)
    before = org_balance(client)
    stuck = client.post("/api/jobs", data={"settings": json.dumps(JOB)}).json()["id"]
    until(lambda: note(job_row(client, stuck)).get("job"))          # sent: the provider has it
    fake.control.values["silent"] = ["seedance_2_5"]                  # then it stops answering about that model
    fake.control.values["seconds"] = 0
    other = client.post("/api/jobs", data={"settings": json.dumps(dict(JOB, workflow="video/@kling_4_0"))}).json()["id"]
    row = ended(client, stuck)
    assert row["status"] == "failed" and "stopped answering" in row["error"], row["error"]
    assert row["credits_refunded"] == row["cost"] > 0
    assert [e["reason"] for e in events_of(client, stuck)].count("refund") == 1
    assert ended(client, other)["status"] == "done"                  # the other model's job was made
    assert org_balance(client) == before - job_row(client, other)["cost"]
    money_check(client)


# ---------------------------------------------------------------- Part 4: a restart during a paid job


def test_a_restart_during_a_paid_job_follows_the_same_provider_job_and_charges_once(client):
    register(client)
    fake = client.provider
    paid(client, "seedance_2_5")
    fake.polls = 10 ** 6                                              # still being made when the studio stops
    before = org_balance(client)
    answer = client.post("/api/jobs", data={"settings": json.dumps(JOB)})
    assert answer.status_code == 200, answer.text
    job_id = answer.json()["id"]
    sent = until(lambda: note(job_row(client, job_id)).get("job"))
    crash(client, job_id)
    assert job_row(client, job_id)["status"] == "running"
    restarted(client)
    until(lambda: job_row(client, job_id)["status"] == "running" and client.app.state.jobs.working)
    fake.polls = 0
    row = ended(client, job_id)
    assert row["status"] == "done", row["error"]
    assert note(row)["job"] == sent
    assert [c["op"] for c in fake.calls].count("start") == 1 and len(fake.jobs) == 1
    assert [e["reason"] for e in events_of(client, job_id)] == ["generation"]
    assert org_balance(client) == before - row["cost"]
    money_check(client)


# ---------------------------------------------------------------- Part 4: the balance changes while jobs queue


def test_grants_and_removals_racing_queued_jobs_never_go_below_zero_nor_over_the_limit(client):
    north, _, film = team(client)
    set_limits(client, north, member_day=700, admin_day=100000)
    jobs = client.app.state.jobs
    jobs.pause(True)
    credits = client.app.state.credits
    org_id = org_row(client, north)["id"]
    admin = user_id(client, ADMIN["email"])
    cat, bob = payer(client, north, CAT, film), payer(client, north, BOB, film)
    done, problems, lowest = [], [], []
    rng = random.Random(44)

    def queue(who):
        for _ in range(6):
            try:
                done.append((who.user_id, jobs.add(who.user_id, "x", "video/@seedance_2_5", dict(SETTINGS), "", None,
                                                   100, film, 5, payer=who)))
            except HTTPException as e:
                if e.status_code not in (402, 429):
                    problems.append(e.status_code)
            except Exception as e:
                problems.append(repr(e))

    def granting():
        for _ in range(12):
            try:
                credits.grant(org_id, rng.choice((100, 200, -100, -300)), admin, "tests")
            except HTTPException:
                pass   # a removal that would go below 0 is refused
            except Exception as e:
                problems.append(repr(e))
            lowest.append(org_balance(client, north))
    threads = [threading.Thread(target=queue, args=(w,)) for w in (cat, cat, bob, bob)] + [threading.Thread(target=granting)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert problems == []
    assert min(lowest) >= 0 and org_balance(client, north) >= 0
    cats = sum(100 for who, _ in done if who == cat.user_id)
    assert cats <= 700                                                # Cat's day limit held
    with as_everyone():
        charged = db_of(client).one("SELECT COUNT(*) AS n FROM credit_events WHERE reason = 'generation' AND org_id = ?",
                                    (org_id,))["n"]
    assert charged == len(done)                                       # one charge for each job filed, none without
    jobs.pause(False)
    money_check(client)


# ---------------------------------------------------------------- Part 4: 30 jobs at once from 5 people


def test_thirty_jobs_at_once_from_five_people_are_all_made_once(client):
    north, _, film = team(client)
    put_in_org(client, north, DAN, EVE, role="member")
    grant(client, north, 3000)
    set_limits(client, north, member_day=100000, admin_day=100000)
    fake = client.provider
    fake.polls = 2
    jobs = client.app.state.jobs
    jobs.pause(True)
    people = [payer(client, north, who, film) for who in (ADMIN, BOB, CAT, DAN, EVE)]
    made, problems = [], []

    def queue(who):
        for _ in range(6):
            try:
                made.append(jobs.add(who.user_id, "x", "video/@seedance_2_5", dict(SETTINGS), "", None, 100, film, 5,
                                     payer=who))
            except Exception as e:
                problems.append(repr(e))
    threads = [threading.Thread(target=queue, args=(p,)) for p in people]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert problems == [] and len(made) == 30 and len(set(made)) == 30
    started = time.monotonic()
    jobs.pause(False)
    rows = [ended(client, job_id, seconds=120) for job_id in made]   # none waits for ever
    assert all(r["status"] == "done" for r in rows), [r["error"] for r in rows if r["status"] != "done"]
    assert time.monotonic() - started < 120
    starts = [c for c in fake.calls if c["op"] == "start"]
    assert len(starts) == 30 and len({c["idempotency"] for c in starts}) == 30   # none sent twice
    assert len(fake.jobs) == 30
    for job_id in made:
        assert [e["reason"] for e in events_of(client, job_id)] == ["generation"]
    money_check(client)


# ---------------------------------------------------------------- Part 4: an older database


def _older_rows(url):
    """Made-up people, projects, items and credits at migration 0036. Returns what must be the same after."""
    from scene.security import hash_password
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        people = {}
        for n, (email, credits) in enumerate((("old-ada@example.com", 370), ("old-bob@example.com", 0),
                                              ("old-cat@example.com", 1250))):
            uid = conn.execute("INSERT INTO users (email, name, password_hash, created, credits) "
                               "VALUES (%s, %s, %s, now(), %s) RETURNING id",
                               (email, email[4:7].title(), hash_password("correct horse old"), credits)).fetchone()[0]
            if credits:
                conn.execute("INSERT INTO credit_events (user_id, amount, reason, created) VALUES (%s, %s, 'welcome', now())",
                             (uid, credits))
            people[email] = uid
            for p in range(2):
                pid = conn.execute("INSERT INTO projects (user_id, name, created) VALUES (%s, %s, now()) RETURNING id",
                                   (uid, "Old film {} {}".format(n, p))).fetchone()[0]
                conn.execute("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, "
                             "project_id) VALUES (%s, 'image/x', 'image', 'Frame', %s, '{}'::jsonb, '{}'::jsonb, now(), %s)",
                             (uid, "old_{}_{}.png".format(n, p), pid))
    return people


def _same_as_before(url, people):
    with psycopg.connect(url) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        credits = dict(conn.execute("SELECT email, credits FROM users").fetchall())
        has_org = conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'credit_events' "
                               "AND column_name = 'org_id'").fetchone()   # organizations came with 0039/0040
        events = dict(conn.execute("SELECT u.email, COALESCE(SUM(e.amount), 0) FROM users u LEFT JOIN credit_events e "
                                   "ON e.user_id = u.id{} GROUP BY u.email".format(" AND e.org_id IS NULL" if has_org else ""))
                      .fetchall())
        projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        items = conn.execute("SELECT COUNT(*) FROM generations WHERE project_id IS NOT NULL").fetchone()[0]
    return credits, events, projects, items


def test_an_older_database_goes_up_to_the_newest_and_its_projects_open_with_the_same_balances(tmp_path):
    from scene.config import Settings
    from scene.main import create_app
    from scene.security import new_token, token_hash
    with scratch_database() as url:
        with contextlib.redirect_stdout(sys.stderr):
            schema.upgrade(url, "0036", app_role="")
            people = _older_rows(url)
            before = _same_as_before(url, people)
            assert before[1] == before[0] and before[2] == 6 and before[3] == 6
            schema.upgrade(url, app_role="")
        after = _same_as_before(url, people)
        assert after == before, (before, after)

        with psycopg.connect(url, autocommit=True) as conn:   # the studio started here never reaches Zoro (0023's row)
            fake_studio.no_real_providers(conn)
        settings = Settings(database_url=url, claude_models="off", claude_connection="api_key",
                            storage_dir=str(tmp_path / "storage"), allow_signup=False, first_account_local=False,
                            web_dist_dir=str(built(tmp_path / "web")))
        with TestClient(create_app(settings)) as app:
            token = new_token()
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute("SELECT set_config('app.user_id', 'all', false)")
                conn.execute("INSERT INTO sessions (token_hash, user_id, created, expires) "
                             "VALUES (%s, %s, now(), now() + interval '1 day')",
                             (token_hash(token), people["old-cat@example.com"]))
            app.cookies.set("scene_session", token)
            app.headers["Sec-Fetch-Site"] = "same-origin"
            listed = app.get("/api/projects")
            assert listed.status_code == 200, listed.text
            mine = [p for p in listed.json()["projects"] if p["name"].startswith("Old film 2")]
            assert len(mine) == 2
            for project in mine:
                board = app.get("/api/boards/canvas", params={"project": project["id"]})
                assert board.status_code == 200, board.text
                items = app.get("/api/library", params={"all": 1, "project": project["id"]})
                assert items.status_code == 200 and len(items.json()["items"]) == 1, items.text

        with contextlib.redirect_stdout(sys.stderr):
            schema.downgrade(url, "0046")
            assert _same_as_before(url, people) == before
            schema.upgrade(url, app_role="")
        assert _same_as_before(url, people) == before
        with psycopg.connect(url) as conn:
            assert schema.version_of(conn) == schema.head()

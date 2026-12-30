"""Task 33 part 1 (30-home-models-bugs-invites.md): Home asks whether the ORGANIZATION has started, not the person.
/api/orgs says `started` for each organization (a yes or no, never who or where); the first result made by a job there,
by anyone, sets it for good (organizations.started, migration 0050) and tells everyone's open pages (org_changed).
An upload, an empty project or a text result never sets it; deleting the items later doesn't clear it."""

import time

import psycopg

from orgs_help import put_in_org
from scene import orgs, schema
from scene.db import as_everyone
from test_api import ADMIN, register
from test_boards_placement import finish
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_, upload

DAN = {"name": "Dan", "email": "dan@example.com", "password": "correct horse 4"}


def started(client, ref):
    found = {o["ref"]: o for o in client.get("/api/orgs").json()["orgs"]}
    return found[ref]["started"] if ref in found else None


def test_the_first_result_by_anyone_starts_the_organization_for_everyone_and_for_good(client, tmp_path):
    client.app.state.settings.signups_per_day = 0
    for who in (ADMIN, BOB, CAT, DAN):
        register(client, **who, org=False)
    as_(client, DAN)
    south = client.post("/api/orgs", json={"name": "South Studio"}).json()["ref"]   # another organization: stays no
    as_(client, ADMIN)
    north = client.post("/api/orgs", json={"name": "North Films"}).json()["ref"]
    put_in_org(client, north, BOB, role="member")
    said = []
    client.app.state.jobs.say = lambda person, words: said.append((person, words))
    # nothing generated: no, for the Owner and the member alike
    assert started(client, north) is False
    film = client.post("/api/projects", json={"name": "Film", "org": north}).json()["id"]
    empty = client.post("/api/projects", json={"name": "Empty", "org": north}).json()["id"]
    assert empty and upload(client, film).status_code == 200        # an upload and an empty project don't count
    assert started(client, north) is False
    # a text result (a transcript, shots found) is no result to show on Home
    bob = client.app.state.db.one("SELECT id FROM users WHERE email = ?", (BOB["email"],))["id"]
    finish(client, tmp_path, bob, film, "shots-found", workflow="edit/shots", made_kind="text")
    assert started(client, north) is False and said == []
    # Bob's first image in Ada's project (a module of it, even): yes for everyone there, told live to each of them
    module = client.post("/api/projects", json={"name": "Part 2", "parent_id": film}).json().get("id") or film
    first = finish(client, tmp_path, bob, module, "first-image")
    assert started(client, north) is True
    ada = client.app.state.db.one("SELECT id FROM users WHERE email = ?", (ADMIN["email"],))["id"]
    assert sorted(said) == sorted([(ada, {"org_changed": north}), (bob, {"org_changed": north})])
    # the answer says only yes or no: never who made it or where
    row = next(o for o in client.get("/api/orgs").json()["orgs"] if o["ref"] == north)
    assert set(row) - {"ref", "name", "role", "public_links", "created", "people", "requests", "started"} == set()
    # the next result tells nobody again; another organization stays as it was
    finish(client, tmp_path, ada, film, "second-image")
    assert len(said) == 2
    as_(client, DAN)
    assert started(client, south) is False
    # someone who joins today and has made nothing gets yes too
    as_(client, ADMIN)
    put_in_org(client, north, CAT, role="member")
    as_(client, CAT)
    assert started(client, north) is True
    # deleted later: still yes
    as_(client, ADMIN)
    with as_everyone():   # each deleted for good, as the library's Delete does
        client.app.state.db.run("DELETE FROM generations WHERE project_id IN (?, ?)", (film, module))
        assert client.app.state.db.one("SELECT COUNT(*) AS n FROM generations WHERE job_id IS NOT NULL")["n"] == 0
    assert started(client, north) is True and first


def test_mark_started_is_once_and_never_for_no_project(client):
    register(client)
    ref = client.get("/api/orgs").json()["orgs"][0]["ref"]
    film = client.post("/api/projects", json={"name": "Film", "org": ref}).json()["id"]
    db = client.app.state.db
    assert orgs.mark_started(db, None) is None
    assert orgs.mark_started(db, film)[1] == ref
    assert orgs.mark_started(db, film) is None      # once: the second result changes nothing
    with as_everyone():
        assert db.one("SELECT started FROM organizations WHERE ref = ?", (ref,))["started"] > 0


def test_the_migration_gives_yes_at_once_to_organizations_with_results_and_goes_back(scratch):  # noqa: F811
    schema.upgrade(scratch, "0049")
    now = time.time()
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        user = conn.execute("INSERT INTO users (email, name, password_hash, created) VALUES ('a@x.com', 'A', 'x', to_timestamp(%s)) "
                            "RETURNING id", (now,)).fetchone()[0]
        made = {}
        for ref, name in (("ORGaaaaaaaaaaaaa", "Made"), ("ORGbbbbbbbbbbbbb", "Uploads"), ("ORGcccccccccccc2", "Empty"),
                          ("ORGdddddddddddd3", "Module")):
            made[name] = conn.execute("INSERT INTO organizations (ref, name, created) VALUES (%s, %s, now()) RETURNING id",
                                      (ref, name)).fetchone()[0]

        def project(org, name, parent=None):
            return conn.execute("INSERT INTO projects (user_id, name, created, canvas_name, ref, org_id, parent_id) "
                                "VALUES (%s, %s, to_timestamp(%s), 'Module 1', %s, %s, %s) RETURNING id",
                                (user, name, now, "PRJ" + name.lower().ljust(13, "x")[:13], org, parent)).fetchone()[0]

        def item(project_id, job_id, kind="image", created=now):
            if job_id:   # a result is always its job's (generations.job_id is a key)
                conn.execute("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) "
                             "VALUES (%s, %s, %s, 'image/x', 'image', '{}', 'done', to_timestamp(%s))", (job_id, user, job_id, created))
            conn.execute("INSERT INTO generations (user_id, project_id, job_id, workflow, kind, name, filename, summary, "
                         "settings, context, created) VALUES (%s, %s, %s, 'image/x', %s, 'n', %s, '', '{}', '{}', to_timestamp(%s))",
                         (user, project_id, job_id, kind, "f{}.png".format(time.time_ns()), created))

        made_film = project(made["Made"], "made")
        item(made_film, "j1", created=now - 50)
        item(made_film, "j2", created=now - 10)
        item(project(made["Uploads"], "uploads"), None)                       # an upload: no job
        item(project(made["Uploads"], "texts"), "j3", kind="text")             # a text result
        top = project(made["Module"], "top")
        item(project(None, "part", parent=top), "j4")                          # in a module: its project's organization
    schema.upgrade(scratch, "0050")
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        found = dict(conn.execute("SELECT name, extract(epoch FROM started)::float8 FROM organizations").fetchall())
    assert abs(found["Made"] - (now - 50)) < 0.01 and abs(found["Module"] - now) < 0.01
    assert found["Uploads"] is None and found["Empty"] is None
    schema.downgrade(scratch, "0049")
    with psycopg.connect(scratch) as conn:
        assert not conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'organizations' "
                                "AND column_name = 'started'").fetchall()
    schema.upgrade(scratch, "0050")

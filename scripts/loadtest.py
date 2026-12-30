"""Load test: many users at once on Home, Library and Create, each with the live socket open, while some generate,
some have an agent plan running and some move frames on a canvas (Task 44).

    python scripts/loadtest.py [--users 50] [--seconds 60] [--items 200] [--job-users 5] [--plan-users 3]
                               [--canvas-users 3] [--job-seconds 3] [--fail-share 0] [--backend backend] [--out r.json]

It never touches the live studio: it starts a studio of its own (this tree's backend, or --backend's) on port 8781
(or SCENE_TEST_PORT_BASE + 81) with a throwaway database (scripts/testdb.py, beside SCENE_TEST_DATABASE_URL's), and
the tests' fake model provider (backend/tests/fake_studio.py: a job takes --job-seconds; no paid model is called;
--no-fake: the studio with no provider, as before Task 44). Each user has --items library items, signs in, keeps
/api/events open, and loads the pages one after another with the API requests a browser makes for them (recorded from
the React build, 10 Nov 2026), each page's requests at once as a browser sends them. Besides that:
  --job-users      press Generate (a picture) every second;
  --plan-users     each runs an agent plan (three pictures, approved as the card does), one after another;
  --canvas-users   each moves a frame on its project's canvas every half second (saved with its rev, as the page does).
At the end it waits for every job to end (--drain seconds at most) and prints requests per second, the latency (p50,
p95, p99) of each request kind and of a whole page, the time from Generate to its answer, the time a job waited in the
queue and the time until it was made, live messages per second, and the money check: every job has exactly one charge
(or a charge and a refund); a plan's steps are paid from its reservation (one), each organization's balance is the sum
of its events.
"""

import argparse
import asyncio
import json
import os
import random
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
PORT_BASE = int(os.environ.get("SCENE_TEST_PORT_BASE") or 8700)
PORT, CONSOLE_PORT = PORT_BASE + 81, PORT_BASE + 90
LIVE_PORTS = {8080, 8081, 8090, 3000, 5432, 8188}   # the live studio's and its services' (as backend/tests/fake_studio.py)


def refuse_live_ports(*ports):
    """Never start a load test studio on a live studio's port, with the fake provider or without (--no-fake)."""
    taken = sorted(set(ports) & LIVE_PORTS)
    if taken:
        raise SystemExit("loadtest: refused. Port {} is a live studio's; set SCENE_TEST_PORT_BASE to a test port base "
                         "(docs/ports.md).".format(", ".join(map(str, taken))))
PASSWORD = "Load-test-2026-pass"

# What each page asks for as it opens (a browser's requests, the React build of 10 Nov 2026): GETs at once, then the
# page's own. {flux} and {video} are workflows the page opens.
PAGES = {
    "home": ["/api/auth/me", "/api/agent/preferences", "/api/preferences", "/api/library?limit=60", "/api/workflows",
             "/api/projects", "/api/showcase", "/api/announcement", "/api/status", "/api/jobs",
             "/api/workflows/{flux}"],
    "library": ["/api/auth/me", "/api/agent/preferences", "/api/preferences", "/api/projects", "/api/announcement",
                "/api/status", "/api/jobs", "/api/library?limit=60"],
    "library search": ["/api/library?limit=60&q={word}"],
    "create": ["/api/auth/me", "/api/agent/preferences", "/api/preferences", "/api/library?limit=4", "/api/jobs",
               "/api/workflows", "/api/projects", "/api/announcement", "/api/status", "/api/workflows/{flux}"],
}
WORDS = "neon rain street night portrait dolly warm light shadow road glass".split()


def percentile(values, p):
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def start_studio(backend, database, home, fake=None):
    refuse_live_ports(PORT, CONSOLE_PORT)
    config = Path(home) / "config.json"
    config.write_text(json.dumps({
        "host": "127.0.0.1", "port": PORT, "console_host": "127.0.0.1", "console_port": CONSOLE_PORT,
        "storage_dir": str(Path(home) / "storage"),
        "secret_key_file": str(Path(home) / "secret.key"), "database_url": database, "backup_keep": 0,
        "signups_per_day": 0, "allow_signup": True, "claude_connection": "api_key", "first_account_local": False, "claude_models": "off",
        "web_dist_dir": str(ROOT / "apps/web/dist")}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("SCENE_")}
    env.update(SCENE_CONFIG=str(config), PYTHONUNBUFFERED="1")
    log = open(Path(home) / "studio.log", "w", encoding="utf-8")
    if fake is None:
        command = [PYTHON, "-m", "scene"]
    else:   # the same studio with the tests' fake model provider (tests only; it refuses any database testdb didn't make)
        control = Path(home) / "fake-control.json"
        control.write_text(json.dumps(fake), encoding="utf-8")
        command = [PYTHON, str(Path(backend) / "tests" / "fake_studio.py"), "--control", str(control)]
    return subprocess.Popen(command, cwd=str(backend), env=env, stdout=log, stderr=subprocess.STDOUT)


async def wait_until_up(httpx, base, studio, home):
    async with httpx.AsyncClient() as http:
        for _ in range(180):
            if studio.poll() is not None:
                raise SystemExit("The studio stopped:\n" + (Path(home) / "studio.log").read_text(encoding="utf-8")[-3000:])
            try:
                if (await http.get(base + "/api/auth/state")).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
    raise SystemExit("The studio did not answer within 90 s.")


def make_users(database, emails):
    """The test's users, each with credits for the jobs it queues and a session of its own (sign-ins, like sign-ups,
    are limited per address, and every user here comes from one): {email: session token}."""
    import psycopg
    sys.path.insert(0, str(ROOT / "backend"))
    from scene.security import hash_password, new_token, token_hash
    hashed = hash_password(PASSWORD)
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        types = dict(conn.execute("SELECT column_name, data_type FROM information_schema.columns "
                                  "WHERE table_name = 'users'").fetchall())
        at = "to_timestamp(%s)" if types["created"].startswith("timestamp") else "%s"
        tokens = {}
        for email in emails:
            user = conn.execute("INSERT INTO users (email, name, password_hash, role, credits, created) "
                                "VALUES (%s, %s, %s, 'user', 1000000, {}) RETURNING id".format(at),
                                (email, email[:12], hashed, time.time())).fetchone()[0]
            tokens[email] = new_token()
            conn.execute("INSERT INTO sessions (token_hash, user_id, created, expires) VALUES (%s, %s, {0}, {0})".format(at),
                         (token_hash(tokens[email]), user, time.time(), time.time() + 86400))
        conn.commit()
    return tokens


def seed(database, users, items):
    """Library items for every user, written straight into the throwaway database (no files: the pages list them)."""
    import psycopg
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        types = dict(conn.execute("SELECT column_name, data_type FROM information_schema.columns "
                                  "WHERE table_name = 'generations'").fetchall())
        cast = {c: ("to_timestamp(%s)" if types.get(c, "").startswith("timestamp") else
                    "%s::jsonb" if types.get(c) == "jsonb" else "%s")
                for c in ("user_id", "workflow", "kind", "name", "filename", "summary", "settings", "context", "created")}
        now = time.time()
        rows = []
        for user_id in users:
            for n in range(items):
                prompt = " ".join(random.sample(WORDS, 6))
                rows.append((user_id, "image/image_t2i_flux2_dev", "image", "Item {} {}".format(n, prompt[:20]),
                             "seed_{}_{}.png".format(user_id, n), prompt, json.dumps({"prompt": prompt}), "{}",
                             now - n * 60))
        with conn.cursor() as cursor:
            cursor.executemany("INSERT INTO generations ({}) VALUES ({})".format(", ".join(cast), ", ".join(cast.values())),
                               rows)
        conn.commit()


async def user_loop(httpx, websockets, base, token, deadline, results, workflows, sockets):
    async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"}, timeout=60,
                                 cookies={"scene_session": token}) as http:
        cookie = "scene_session=" + token
        socket_task = asyncio.create_task(listen(websockets, base, cookie, deadline, sockets))
        while time.monotonic() < deadline:
            for page in ("home", "library", "library search", "create"):
                paths = [p.format(flux=workflows["flux"], word=random.choice(WORDS)) for p in PAGES[page]
                         if workflows["flux"] or "{flux}" not in p]
                started = time.perf_counter()
                answers = await asyncio.gather(*(timed(http, path, results) for path in paths))
                results["pages"].setdefault(page, []).append(time.perf_counter() - started)
                results["errors"] += sum(1 for ok in answers if not ok)
                if time.monotonic() >= deadline:
                    break
        await socket_task


async def timed(http, path, results):
    started = time.perf_counter()
    try:
        answer = await http.get(path)
        ok = answer.status_code == 200
        results["status"][answer.status_code] = results["status"].get(answer.status_code, 0) + 1
    except Exception as error:
        ok = False
        results["status"][type(error).__name__] = results["status"].get(type(error).__name__, 0) + 1
    key = path.split("?")[0] + ("?q" if "q=" in path else "")
    key = "/api/workflows/<id>" if key.startswith("/api/workflows/") else key
    results["requests"].setdefault(key, []).append(time.perf_counter() - started)
    return ok


async def listen(websockets, base, cookie, deadline, sockets):
    try:
        async with websockets.connect(base.replace("http", "ws") + "/api/events", additional_headers={"Cookie": cookie},
                                      origin=base) as ws:
            sockets["open"] += 1
            while time.monotonic() < deadline:
                try:
                    await asyncio.wait_for(ws.recv(), timeout=max(0.1, deadline - time.monotonic()))
                    sockets["messages"] += 1
                except asyncio.TimeoutError:
                    break
    except Exception as error:
        sockets["failed"] += 1
        sockets["error"] = str(error)[:200]


async def job_loop(httpx, base, token, deadline, workflows, counts):
    """Generate a picture every second: the time from the press to the studio's answer is kept."""
    async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"}, timeout=60,
                                 cookies={"scene_session": token}) as http:
        while time.monotonic() < deadline:
            settings = {"workflow": workflows["flux"], "values": {workflows["prompt"]: random.choice(WORDS)}, "name": "load"}
            started = time.perf_counter()
            answer = await http.post("/api/jobs", files={"settings": (None, json.dumps(settings))})
            counts["answer"].append(time.perf_counter() - started)
            if answer.status_code == 200:
                counts["queued"] += 1
            else:
                counts["refused"] += 1
                counts["refusals"][str(answer.status_code)] = counts["refusals"].get(str(answer.status_code), 0) + 1
                counts.setdefault("said", answer.text[:200])
            await asyncio.sleep(1.0)


async def plan_loop(httpx, base, token, deadline, workflows, project, counts):
    """An agent plan of three pictures, approved as the card does, followed to its end; then the next one."""
    async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"}, timeout=60,
                                 cookies={"scene_session": token}) as http:
        while time.monotonic() < deadline:
            steps = [{"name": "Shot {}".format(n + 1), "kind": "image",
                      "settings": {"workflow": workflows["flux"], "name": "Shot {}".format(n + 1),
                                   "values": {workflows["prompt"]: " ".join(random.sample(WORDS, 4))}}} for n in range(3)]
            started = time.perf_counter()
            made = await http.post("/api/agent/plans", json={"steps": steps, "project_id": project, "tab": "agent"})
            if made.status_code != 200:
                counts["refused"] += 1
                counts["refusals"][str(made.status_code)] = counts["refusals"].get(str(made.status_code), 0) + 1
                counts.setdefault("said", made.text[:200])
                await asyncio.sleep(2)
                continue
            plan = made.json()
            approved = await http.post("/api/agent/plans/{}/approve".format(plan["id"]), json={"shown": plan.get("total")})
            if approved.status_code != 200:
                counts["refused"] += 1
                counts["refusals"][str(approved.status_code)] = counts["refusals"].get(str(approved.status_code), 0) + 1
                counts.setdefault("said", approved.text[:200])
                await asyncio.sleep(2)
                continue
            counts["approved"] += 1
            while True:   # followed as the card does, to its end (past the deadline: a plan is never left half-run)
                await asyncio.sleep(1.0)
                found = await http.get("/api/agent/plans/{}".format(plan["id"]))
                state = found.json().get("state") if found.status_code == 200 else ""
                if state not in ("running", "stopping", "draft", "approved", ""):
                    counts["ended"][state] = counts["ended"].get(state, 0) + 1
                    counts["seconds"].append(time.perf_counter() - started)
                    break
                if time.monotonic() > deadline + 120:
                    counts["ended"]["still running"] = counts["ended"].get("still running", 0) + 1
                    break


async def canvas_loop(httpx, base, token, deadline, project, counts):
    """A frame moved every half second, saved with the rev it started from; a 409 reads the kept copy and saves again."""
    async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"}, timeout=60,
                                 cookies={"scene_session": token}) as http:
        found = await http.get("/api/boards/canvas", params={"project": project})
        rev = (found.json() or {}).get("rev") or 0 if found.status_code == 200 else 0
        n = 0
        while time.monotonic() < deadline:
            n += 1
            data = {"rows": [{"id": 1, "name": "Shot 1", "keys": [1, 2]}], "count": 1, "picks": {},
                    "moved": {"x": n * 7 % 900, "y": n * 3 % 500}}
            started = time.perf_counter()
            saved = await http.put("/api/boards/canvas", json={"project": project, "data": data, "rev": rev})
            counts["save"].append(time.perf_counter() - started)
            if saved.status_code == 200:
                counts["saved"] += 1
                rev = saved.json().get("rev", rev)
            elif saved.status_code == 409:
                counts["conflicts"] += 1
                rev = saved.json().get("rev") or rev
            else:
                counts["failed"] += 1
            await asyncio.sleep(0.5)


def wait_for_jobs(database, seconds):
    """Waits until no job is waiting or being made (at most `seconds`). Returns how many still are."""
    import psycopg
    stop = time.monotonic() + seconds
    while True:
        with psycopg.connect(database) as conn:
            conn.execute("SELECT set_config('app.user_id', 'all', false)")
            open_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')").fetchone()[0]
        if open_jobs == 0 or time.monotonic() > stop:
            return open_jobs
        time.sleep(1)


def job_times_and_money(database):
    """The jobs' times (queue wait, made) and the money check, read from the throwaway database."""
    import psycopg
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        types = dict(conn.execute("SELECT column_name, data_type FROM information_schema.columns "
                                  "WHERE table_name = 'jobs'").fetchall())
        epoch = lambda c: "EXTRACT(EPOCH FROM {})".format(c) if types.get(c, "").startswith("timestamp") else c   # noqa: E731
        jobs = conn.execute("SELECT id, status, plan_id, {}, {}, {} FROM jobs".format(
            epoch("created"), epoch("started"), epoch("finished"))).fetchall()
        events = conn.execute("SELECT job_id, plan_id, reason, amount, note FROM credit_events").fetchall()
        orgs = conn.execute("SELECT o.id, o.credits, COALESCE((SELECT SUM(amount) FROM credit_events e WHERE e.org_id = o.id), 0) "
                            "FROM organizations o").fetchall()
        plans = conn.execute("SELECT id, state FROM agent_plans WHERE approved IS NOT NULL").fetchall()
    waits = [float(s) - float(c) for _, _, _, c, s, _ in jobs if s is not None and c is not None]
    made = [float(f) - float(c) for _, status, _, c, _, f in jobs if status == "done" and f is not None and c is not None]
    by_job = {}
    for job_id, _, reason, amount, _ in events:
        if job_id:
            by_job.setdefault(job_id, []).append((reason, amount))
    wrong = []
    for job_id, status, plan_id, *_ in jobs:
        found = by_job.get(job_id, [])
        charges = [a for r, a in found if r == "generation" and a < 0]
        refunds = [a for r, a in found if r == "refund"]
        ended_badly = status in ("failed", "cancelled")
        if plan_id:   # paid from its plan's reservation: no charge of its own, a refund when it was not made
            ok = not charges and len(refunds) == (1 if ended_badly else 0)
        else:
            ok = len(charges) == 1 and len(refunds) == (1 if ended_badly else 0) and \
                (not refunds or sum(refunds) == -sum(charges))
        if not ok:
            wrong.append({"job": job_id, "status": status, "plan": plan_id, "events": found})
    reservations = {}
    for job_id, plan_id, reason, amount, _ in events:
        if plan_id and not job_id and amount < 0:
            reservations[plan_id] = reservations.get(plan_id, 0) + 1
    plans_wrong = [p for p, _ in plans if reservations.get(p, 0) != 1]   # each approved plan: one reservation
    orgs_wrong = [{"org": o, "credits": c, "events": int(e)} for o, c, e in orgs if int(c) != int(e)]
    states = {}
    for _, status, *_ in jobs:
        states[status] = states.get(status, 0) + 1
    return {"jobs": len(jobs), "states": states, "queue_wait": waits, "made": made,
            "money": {"jobs_wrong": wrong[:20], "jobs_wrong_count": len(wrong), "plans_without_one_reservation": plans_wrong,
                      "orgs_not_their_events": orgs_wrong,
                      "ok": not wrong and not plans_wrong and not orgs_wrong}}


def timings(values):
    return {"n": len(values), "p50_ms": round(percentile(values, 50) * 1000, 1), "p95_ms": round(percentile(values, 95) * 1000, 1),
            "p99_ms": round(percentile(values, 99) * 1000, 1), "max_ms": round(max(values) * 1000, 1) if values else 0.0}


async def run(args):
    refuse_live_ports(PORT, CONSOLE_PORT)   # before any database is made
    import httpx
    import websockets
    database = subprocess.run([PYTHON, str(ROOT / "scripts/testdb.py"), "create"], capture_output=True, text=True,
                              check=True).stdout.strip()
    home = tempfile.mkdtemp(prefix="scene-load-")
    reached = database
    if args.via:   # the studio reaches its database through another address (a proxy that adds a network's delay)
        from urllib.parse import urlsplit, urlunsplit
        parts = urlsplit(database)
        reached = urlunsplit((parts.scheme, "{}@{}".format(parts.netloc.rsplit("@", 1)[0], args.via), parts.path, parts.query, ""))
    fake = None if args.no_fake else {"seconds": args.job_seconds, "fail_share": args.fail_share}
    studio = start_studio(Path(args.backend).resolve(), reached, home, fake)
    base = "http://127.0.0.1:{}".format(PORT)
    try:
        await wait_until_up(httpx, base, studio, home)
        emails = ["load-{}@local.test".format(n) for n in range(args.users)]
        async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"}) as http:
            made = await http.post("/api/auth/register", json={"email": "load-admin@local.test", "name": "Admin",
                                                               "password": PASSWORD})
            if made.status_code != 200:
                raise SystemExit("Could not make the admin: {}".format(made.text[:200]))
        tokens = make_users(database, emails)   # straight into the database: sign-ups are limited per address
        with __import__("psycopg").connect(database) as conn:
            conn.execute("SELECT set_config('app.user_id', 'all', false)")
            ids = [r[0] for r in conn.execute("SELECT id FROM users WHERE email LIKE 'load-%%@local.test' "
                                              "AND email <> 'load-admin@local.test'").fetchall()]
            # Since Task 5 credits belong to organizations: each load user owns one, given credits as a Studio admin
            # would (a grant event, so its balance is the sum of its events). A throwaway database only.
            for n, user_id in enumerate(ids):
                # model_source 'both': the fake's models are paid API models (a new organization starts on ComfyUI only)
                org = conn.execute("INSERT INTO organizations (ref, name, created, credits, model_source) "
                                   "VALUES (%s, %s, now(), 100000, 'both') RETURNING id",
                                   ("ORGload{:09d}".format(n)[:16].ljust(16, "0"), "Load {}".format(n))).fetchone()[0]
                conn.execute("INSERT INTO organization_members (org_id, user_id, role, joined) VALUES (%s, %s, 'owner', now())", (org, user_id))
                conn.execute("INSERT INTO credit_events (user_id, amount, reason, note, created, org_id) "
                             "VALUES (%s, 100000, 'admin grant', 'load test', now(), %s)", (user_id, org))
            conn.commit()
        seed(database, ids, args.items)
        # the models a user (not the admin: an admins-only model is "switched off" for others) is offered
        async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"},
                                     cookies={"scene_session": tokens[emails[0]]}) as http:
            listed = (await http.get("/api/workflows")).json()["workflows"]
            # a picture model of the fake provider (not an upscaler)
            flux = next((w["id"] for w in listed if w["kind"] == "image" and "upscale" not in w["id"]), None)
            prompt = "prompt"
            if flux is None:
                print("No image model is offered (no model provider is set up): no jobs are queued.")
            else:
                schema = (await http.get("/api/workflows/" + flux)).json()
                prompt = next((c["id"] for c in schema.get("controls", []) if c.get("role") == "prompt"), "prompt")
        workflows = {"flux": flux, "prompt": prompt}
        results = {"requests": {}, "pages": {}, "errors": 0, "status": {}}
        sockets = {"open": 0, "failed": 0, "messages": 0}
        jobs = {"queued": 0, "refused": 0, "refusals": {}, "answer": []}
        plans = {"approved": 0, "refused": 0, "refusals": {}, "ended": {}, "seconds": []}
        canvas = {"saved": 0, "conflicts": 0, "failed": 0, "save": []}
        # who does what besides browsing: the first ones generate, the next run plans, the next move frames
        job_users = emails[:args.job_users] if flux else []
        plan_users = emails[args.job_users:args.job_users + args.plan_users] if flux else []
        canvas_users = emails[args.job_users + args.plan_users:args.job_users + args.plan_users + args.canvas_users]
        projects = {}
        for email in plan_users + canvas_users:   # a project of the user's organization, made as the page makes one
            async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"},
                                         cookies={"scene_session": tokens[email]}) as http:
                ref = (await http.get("/api/orgs")).json()["orgs"][0]["ref"]
                projects[email] = (await http.post("/api/projects", json={"name": "Load film", "org": ref})).json()["id"]
        started = time.monotonic()
        deadline = started + args.seconds
        await asyncio.gather(
            *(user_loop(httpx, websockets, base, tokens[e], deadline, results, workflows, sockets) for e in emails),
            *(job_loop(httpx, base, tokens[e], deadline, workflows, jobs) for e in job_users),
            *(plan_loop(httpx, base, tokens[e], deadline, workflows, projects[e], plans) for e in plan_users),
            *(canvas_loop(httpx, base, tokens[e], deadline, projects[e], canvas) for e in canvas_users))
        elapsed = time.monotonic() - started
        still_open = wait_for_jobs(database, args.drain)
        made = job_times_and_money(database)
    finally:
        studio.terminate()
        try:
            studio.wait(timeout=20)
        except subprocess.TimeoutExpired:
            studio.kill()
        subprocess.run([PYTHON, str(ROOT / "scripts/testdb.py"), "drop", database], capture_output=True)

    every = [t for times in results["requests"].values() for t in times]
    report = {
        "backend": str(args.backend), "via": args.via or "", "users": args.users, "seconds": round(elapsed, 1), "items_each": args.items,
        "requests": len(every), "requests_per_second": round(len(every) / elapsed, 1), "errors": results["errors"],
        "p50_ms": round(percentile(every, 50) * 1000, 1), "p95_ms": round(percentile(every, 95) * 1000, 1),
        "p99_ms": round(percentile(every, 99) * 1000, 1), "statuses": results["status"],
        "fake_provider": fake or "none",
        "live_messages": {"sockets": sockets["open"], "failed": sockets["failed"], "messages": sockets["messages"],
                          "per_second": round(sockets["messages"] / elapsed, 2) if elapsed else 0.0},
        "generate": {"users": len(job_users), "queued": jobs["queued"], "refused": jobs["refused"], "refusals": jobs["refusals"], "first_refusal": jobs.get("said", ""),
                     "press_to_answer": timings(jobs["answer"])},
        "plans": {"users": len(plan_users), "approved": plans["approved"], "refused": plans["refused"],
                  "refusals": plans["refusals"], "first_refusal": plans.get("said", ""), "ended": plans["ended"], "approve_to_end": timings(plans["seconds"])},
        "canvas": {"users": len(canvas_users), "saved": canvas["saved"], "conflicts": canvas["conflicts"],
                   "failed": canvas["failed"], "save": timings(canvas["save"])},
        "jobs": {"all": made["jobs"], "states": made["states"], "still_open_after_drain": still_open,
                 "queue_wait": timings(made["queue_wait"]), "made_after": timings(made["made"])},
        "money": made["money"],
        "by_request": {k: {"n": len(v), "p50_ms": round(percentile(v, 50) * 1000, 1),
                           "p95_ms": round(percentile(v, 95) * 1000, 1)} for k, v in sorted(results["requests"].items())},
        "by_page": {k: {"n": len(v), "p50_ms": round(percentile(v, 50) * 1000, 1),
                        "p95_ms": round(percentile(v, 95) * 1000, 1)} for k, v in results["pages"].items()},
    }
    print(json.dumps(report, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--users", type=int, default=50)
    parser.add_argument("--job-users", type=int, default=5, help="how many of them keep queueing jobs")
    parser.add_argument("--plan-users", type=int, default=3, help="how many of them run agent plans")
    parser.add_argument("--canvas-users", type=int, default=3, help="how many of them move frames on a canvas")
    parser.add_argument("--job-seconds", type=float, default=3, help="seconds the fake provider takes for a job")
    parser.add_argument("--fail-share", type=float, default=0, help="share of jobs the fake provider fails (0..1)")
    parser.add_argument("--drain", type=int, default=120, help="seconds to wait at the end for the jobs to end")
    parser.add_argument("--no-fake", action="store_true", help="no model provider (as before Task 44): no job is made")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--items", type=int, default=200, help="library items of each user")
    parser.add_argument("--backend", default=str(ROOT / "backend"), help="the backend folder to run (for a before/after)")
    parser.add_argument("--out", help="also write the report here (JSON)")
    parser.add_argument("--via", help="host:port the studio reaches PostgreSQL at instead (a latency proxy, as a remote database is)")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()

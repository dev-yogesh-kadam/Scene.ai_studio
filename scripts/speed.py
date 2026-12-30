"""How fast the studio is on large projects (Task 45): the numbers Tasks 46 to 48 compare before and after.

    python scripts/speed.py [--items 500,2000] [--rounds 10] [--no-arrange] [--backend backend] [--out result.json]
    python scripts/speed.py --small          a quick proof run: projects of 50 and 200 items, 3 rounds

It never touches the live studio: like scripts/loadtest.py it starts a studio of its own (this tree's backend, or
--backend's) with a throwaway database (scripts/testdb.py, beside SCENE_TEST_DATABASE_URL's), on ports
SCENE_TEST_PORT_BASE + 82 and + 92 (8782 and 8792 when that is not set). It makes one person with an organization and
one project per --items size, fills each project's library with that many items (straight into the throwaway
database: no files), and prints, per project:

- canvas: what the canvas page asks for as it opens (GET /api/library?all=1&project=&view=canvas, /api/boards/canvas,
  /api/library/placement, at once): the whole answer's time, and the library answer's time and size (as sent, and
  unpacked);
- library page: GET /api/library?limit=60, and a search (&q=);
- live message: a ping on the live connection (/api/events) to its answer;
- arrange(): the canvas's arrange() on 100, 500, 2,000 and 5,000 frames of an unchanged layout (apps/web's
  arrange.speed.test.ts run by vitest with SCENE_SPEED=1; --no-arrange leaves it out).
Each time is given as median and 95th percentile (nearest rank) over --rounds rounds, in ms. A few minutes at most.
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
_BASE = int(os.environ.get("SCENE_TEST_PORT_BASE") or 0)
PORT, CONSOLE_PORT = (_BASE + 82, _BASE + 92) if _BASE else (8782, 8792)
PASSWORD = "Speed-test-2026-pass"
WORDS = "neon rain street night portrait dolly warm light shadow road glass".split()


def p95(values):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -(-95 * len(ordered) // 100) - 1))] if ordered else None


def summary(seconds):
    return {"median_ms": round(statistics.median(seconds) * 1000, 1), "p95_ms": round(p95(seconds) * 1000, 1),
            "n": len(seconds)} if seconds else None


def start_studio(backend, database, home):
    config = Path(home) / "config.json"
    config.write_text(json.dumps({
        "host": "127.0.0.1", "port": PORT, "console_host": "127.0.0.1", "console_port": CONSOLE_PORT,
        "storage_dir": str(Path(home) / "storage"),
        "secret_key_file": str(Path(home) / "secret.key"), "database_url": database, "backup_keep": 0,
        "signups_per_day": 0, "allow_signup": True, "claude_connection": "api_key", "first_account_local": False,
        "claude_models": "off", "web_dist_dir": str(ROOT / "apps/web/dist")}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("SCENE_")}
    env.update(SCENE_CONFIG=str(config), PYTHONUNBUFFERED="1")
    log = open(Path(home) / "studio.log", "w", encoding="utf-8")
    return subprocess.Popen([PYTHON, "-m", "scene"], cwd=str(backend), env=env, stdout=log, stderr=subprocess.STDOUT)


async def wait_until_up(httpx, base, studio, home):
    async with httpx.AsyncClient() as http:
        for _ in range(240):
            if studio.poll() is not None:
                raise SystemExit("The studio stopped:\n" + (Path(home) / "studio.log").read_text(encoding="utf-8")[-3000:])
            try:
                if (await http.get(base + "/api/auth/state")).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
    raise SystemExit("The studio did not answer within 120 s.")


def seed(database, user_id, project_id, items):
    """`items` library items in a project, written straight into the throwaway database (no files: the pages list
    them). Every fourth is made from the one before, as a canvas's continued shots are."""
    import psycopg
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        now = time.time()
        rows = []
        for n in range(items):
            prompt = " ".join(WORDS[(n + k) % len(WORDS)] for k in range(6))
            rows.append((user_id, project_id, "image/@speed", "image", "Item {} {}".format(n, prompt[:20]),
                         "speed_{}_{}.png".format(project_id, n), prompt, json.dumps({"prompt": prompt}),
                         json.dumps({"width": 1600, "height": 900}), now - (items - n)))
        types = dict(conn.execute("SELECT column_name, data_type FROM information_schema.columns "
                                  "WHERE table_name = 'generations'").fetchall())
        columns = ("user_id", "project_id", "workflow", "kind", "name", "filename", "summary", "settings", "context", "created")
        cast = [("to_timestamp(%s)" if types.get(c, "").startswith("timestamp") else
                 "%s::jsonb" if types.get(c) == "jsonb" else "%s") for c in columns]
        with conn.cursor() as cursor:
            cursor.executemany("INSERT INTO generations ({}) VALUES ({})".format(", ".join(columns), ", ".join(cast)), rows)
        conn.commit()


async def timed(http, path):
    started = time.perf_counter()
    answer = await http.get(path)
    took = time.perf_counter() - started
    if answer.status_code != 200:
        raise SystemExit("{} answered {}: {}".format(path, answer.status_code, answer.text[:200]))
    return took, answer.num_bytes_downloaded, len(answer.content)


async def measure_project(http, project, rounds):
    canvas, library, sent, unpacked, page, search = [], [], 0, 0, [], []
    for n in range(rounds):
        started = time.perf_counter()
        # view=canvas: the light list the canvas asks for since Task 46B (an older backend ignores it: the full list)
        answers = await asyncio.gather(timed(http, "/api/library?all=1&project={}&view=canvas".format(project)),
                                       timed(http, "/api/boards/canvas?project={}".format(project)),
                                       timed(http, "/api/library/placement?project={}".format(project)))
        canvas.append(time.perf_counter() - started)
        library.append(answers[0][0])
        sent, unpacked = answers[0][1], answers[0][2]
        page.append((await timed(http, "/api/library?limit=60&project={}".format(project)))[0])
        search.append((await timed(http, "/api/library?limit=60&project={}&q={}".format(project, WORDS[n % len(WORDS)])))[0])
    return {"canvas_open_answers": summary(canvas), "canvas_library_answer": summary(library),
            "canvas_library_bytes_sent": sent, "canvas_library_bytes": unpacked,
            "library_page": summary(page), "library_search": summary(search)}


async def measure_live(websockets, base, cookie, rounds):
    async with websockets.connect(base.replace("http", "ws") + "/api/events", additional_headers={"Cookie": cookie},
                                  origin=base) as ws:
        started = time.perf_counter()
        await asyncio.wait_for(ws.recv(), 30)
        first = time.perf_counter() - started
        pings = []
        for _ in range(rounds):
            started = time.perf_counter()
            await ws.send(json.dumps({"ping": 1}))
            await asyncio.wait_for(ws.recv(), 30)
            pings.append(time.perf_counter() - started)
    return {"first_message_ms": round(first * 1000, 1), "ping_to_answer": summary(pings)}


def measure_arrange():
    """arrange()'s times from apps/web's arrange.speed.test.ts (vitest, SCENE_SPEED=1), or why there are none."""
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        return {"error": "npx was not found"}
    env = dict(os.environ, SCENE_SPEED="1")
    done = subprocess.run([npx, "vitest", "run", "src/studio/pages/canvas/arrange.speed.test.ts", "--reporter=verbose"],
                          cwd=str(ROOT / "apps/web"), env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300)
    found = re.search(r"SCENE_SPEED (\{.*\})", done.stdout + done.stderr)
    if done.returncode != 0 or not found:
        return {"error": "vitest exit {}: {}".format(done.returncode, (done.stdout + done.stderr)[-600:])}
    return {"frames": json.loads(found.group(1)), "layout": "unchanged"}


async def run(args):
    import httpx
    import websockets
    sizes = [int(s) for s in args.items.split(",") if s.strip()]
    database = subprocess.run([PYTHON, str(ROOT / "scripts/testdb.py"), "create"], capture_output=True, text=True,
                              check=True).stdout.strip()
    home = tempfile.mkdtemp(prefix="scene-speed-")
    studio = start_studio(Path(args.backend).resolve(), database, home)
    base = "http://127.0.0.1:{}".format(PORT)
    report = {"backend": str(args.backend), "rounds": args.rounds, "projects": {}}
    try:
        await wait_until_up(httpx, base, studio, home)
        async with httpx.AsyncClient(base_url=base, headers={"Sec-Fetch-Site": "same-origin"}, timeout=120) as http:
            made = await http.post("/api/auth/register", json={"email": "speed@local.test", "name": "Speed",
                                                               "password": PASSWORD})
            if made.status_code != 200:
                raise SystemExit("Could not make the account: {}".format(made.text[:200]))
            user_id = made.json()["id"]
            org = await http.post("/api/orgs", json={"name": "Speed team"})
            if org.status_code != 200:
                raise SystemExit("Could not make the organization: {}".format(org.text[:200]))
            projects = {}
            for size in sizes:
                found = await http.post("/api/projects", json={"name": "Speed {}".format(size)})
                if found.status_code != 200:
                    raise SystemExit("Could not make a project: {}".format(found.text[:200]))
                projects[size] = found.json()["id"]
                seed(database, user_id, projects[size], size)
            for size, project in projects.items():
                await measure_project(http, project, 1)   # once first: what a cold start costs is not the measure
                report["projects"][str(size)] = await measure_project(http, project, args.rounds)
            cookie = "; ".join("{}={}".format(k, v) for k, v in http.cookies.items())
            report["live_message"] = await measure_live(websockets, base, cookie, args.rounds)
    finally:
        studio.terminate()
        try:
            studio.wait(timeout=20)
        except subprocess.TimeoutExpired:
            studio.kill()
        subprocess.run([PYTHON, str(ROOT / "scripts/testdb.py"), "drop", database], capture_output=True)
        shutil.rmtree(home, ignore_errors=True)
    if not args.no_arrange:
        report["arrange"] = measure_arrange()
    print(json.dumps(report, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--items", default="500,2000", help="the projects' sizes, in library items (comma separated)")
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--small", action="store_true", help="a quick proof run: 50 and 200 items, 3 rounds")
    parser.add_argument("--no-arrange", action="store_true", help="leave out arrange()'s times (no Node.js needed)")
    parser.add_argument("--backend", default=str(ROOT / "backend"), help="the backend folder to run (for a before/after)")
    parser.add_argument("--out", help="also write the report here (JSON)")
    args = parser.parse_args()
    if args.small:
        args.items, args.rounds = "50,200", 3
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

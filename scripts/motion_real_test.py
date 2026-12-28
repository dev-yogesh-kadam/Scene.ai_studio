"""Task 21's real test (docs/tasks/2026-12-25/18-hyperframes-full.md, "The real test, before the first go-live"): the
three motion videos of 23 December made again, with the real agent (Claude on this PC), on a test studio of this
working tree, so they compare with docs/research/motion-quality/after/<video>-a/.

It sends the same request and the same follow-up messages as the run of 23 December (its run.json "turns"), in the same
order. The studio's own "Continue the run" messages are not replayed as text: they are sent as the agent panel sends
them (apps/web/src/studio/features/agent/checks.ts), when a plan's steps have come to an end or a turn only saved its
work. A follow-up that was the old driver's fixed answer to an open question ("fallback_answer") is sent only while no
film is made yet; the other follow-ups were picks from the cards shown under a finished film, so each waits for the
agent to stop and wait for the user, with a film made. Plans are approved as the user's Approve does (no paid model:
the test studio has no paid provider switched on).

Credits are counted as then: the account's balance in the studio's stored units (10 = Rs 1), before and after.
Minutes: wall time, and apart from it the time this studio's HyperFrames steps waited in the machine's shared queue
(hfqueue.py) behind other copies' steps.

    # once: the test database, beside SCENE_TEST_DATABASE_URL's (source /c/Scene/wt/env/testenv-laned.sh first)
    python scripts/motion_real_test.py setup
    # the studio (keep it running; another shell)
    python scripts/motion_real_test.py serve
    # each video, then its files and numbers
    python scripts/motion_real_test.py run 1-kesar-chai
    python scripts/motion_real_test.py collect 1-kesar-chai

Never prints a password. Never touches the live studio, its folder or its database."""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("SCENE_REALTEST_HOME") or r"C:\Scene\wt\env\realtest-t21")
PORT = int(os.environ.get("SCENE_REALTEST_PORT") or 20300)
BASE = "http://127.0.0.1:{}".format(PORT)
DB_NAME = os.environ.get("SCENE_REALTEST_DB") or "scene_realtest_t21"
EARLIER = ROOT / "docs" / "research" / "motion-quality" / "after"
OUT = ROOT / "docs" / "research" / "motion-quality" / "after-release-a"
VIDEOS = {"1-kesar-chai": "1-kesar-chai-a", "2-emi-explainer": "2-emi-explainer-a", "3-flat-launch": "3-flat-launch-a"}
MODEL, EFFORT = "claude/claude-opus-5-5", "medium"   # Pro, as every user now ("opus" on 23 Dec was Opus 5.5 too)
LIVE_PORT = 8081
PAID = ("openrouter", "elevenlabs")
SAVED_ONLY = 3            # turns in a row that only saved their work and go on by themselves (shots.ts)
EXTRA_MOST = 3            # answers of our own (a card's first option) while no film is made and no follow-up fits
TURNS_MOST = 30
VIDEO_HOURS = 4           # a video still running after this long is stopped
QUEUE = Path(os.environ.get("SCENE_HF_QUEUE_DIR") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "scene" / "hyperframes-queue")
CONTINUE_SAVED = "Continue the run: you saved your work and planned nothing to make. Go on from the run's status."


def say(text):
    line = "[{}] {}".format(time.strftime("%H:%M:%S"), text)
    sys.stdout.buffer.write((line + "\n").encode("utf-8", "replace"))
    sys.stdout.flush()


def database_url():
    """The test studio's database: SCENE_TEST_DATABASE_URL's server and account, its own database."""
    base = os.environ.get("SCENE_TEST_DATABASE_URL", "")
    if not base:
        raise SystemExit("Source /c/Scene/wt/env/testenv-laned.sh first (SCENE_TEST_DATABASE_URL).")
    parts = urlsplit(base)
    return urlunsplit((parts.scheme, parts.netloc, "/" + DB_NAME, parts.query, ""))


def db():
    import psycopg
    from psycopg.rows import dict_row
    conn = psycopg.connect(database_url(), autocommit=True, row_factory=dict_row)
    # row-level security (db.py): every row, as the app's as_everyone() reads them; without it a read sees none
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    return conn


def live_studio_up():
    with socket.socket() as s:
        s.settimeout(1.5)
        return s.connect_ex(("127.0.0.1", LIVE_PORT)) == 0


# ------------------------------------------------------------------------------------------------------------ setup

def setup(_args):
    import psycopg
    base = os.environ.get("SCENE_TEST_DATABASE_URL", "")
    if not base:
        raise SystemExit("Source /c/Scene/wt/env/testenv-laned.sh first.")
    with psycopg.connect(base, autocommit=True) as conn:
        there = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)).fetchone()
        if not there:
            conn.execute('CREATE DATABASE "{}"'.format(DB_NAME))
            say("made database " + DB_NAME)
    sys.path.insert(0, str(ROOT / "backend"))
    from scene import schema
    schema.upgrade(database_url())
    with db() as conn:
        # no paid provider may run here (user rule): their rows (seeded by 0029/0031, no key) switched off, and checked
        conn.execute("UPDATE providers SET active = 0 WHERE kind = ANY(%s)", (list(PAID),))
        keys = conn.execute("SELECT p.kind, COUNT(k.id) AS n, SUM(CASE WHEN COALESCE(k.secret, '') <> '' THEN 1 ELSE 0 END) AS secret "
                            "FROM providers p LEFT JOIN provider_keys k ON k.provider_id = p.id GROUP BY p.kind, p.active").fetchall()
        for row in keys:
            say("provider {}: {} key rows, {} with a secret".format(row["kind"], row["n"], row["secret"] or 0))
        bad = [r for r in keys if r["kind"] in PAID and (r["secret"] or 0) > 0]
        if bad:
            raise SystemExit("A paid provider has a key in the test database: stop.")
        active = conn.execute("SELECT kind, name, base_url, active FROM providers ORDER BY id").fetchall()
        for row in active:
            say("provider row: {} '{}' active={} {}".format(row["kind"], row["name"], row["active"], row["base_url"]))
    HOME.mkdir(parents=True, exist_ok=True)
    skills = HOME / "skills"
    if not skills.is_dir():
        shutil.copytree(ROOT / "backend" / "scene" / "skills", skills)
    config = {
        "host": "127.0.0.1", "port": PORT, "console_host": "127.0.0.1", "console_port": PORT + 1,
        "storage_dir": str(HOME / "storage"), "secret_key_file": str(HOME / "secret.key"), "skills_dir": str(skills),
        "database_owner_url": "", "backup_keep": 0, "signups_per_day": 0, "allow_signup": False,
        "signup_credits": 200000, "first_account_local": True,
        "claude_connection": "this_pc", "agent_model": "claude-opus-5-5",
        "claude_models": "claude-opus-5-5, claude-opus-5-6, claude-sonnet-5-5, haiku, claude-haiku-4-5, claude-sonnet-5, "
                         "claude-opus-5, claude-opus-4-8, claude-opus-4-7, claude-opus-4-6",
        "claude_fast_model": "haiku", "claude_timeout": 600, "claude_context": 1000000,
        "web_dist_dir": str(HOME / "no-web"),
    }
    (HOME / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    if (HOME / "scene.env").exists():
        raise SystemExit("There is a scene.env in the test studio's folder: remove it (keys never go there).")
    say("config written to {}".format(HOME / "config.json"))


# ------------------------------------------------------------------------------------------------------------ serve

def serve(_args):
    """The test studio, in the foreground: lane D's backend, this folder's config, the test database, a clean
    environment (no SCENE_*, Claude Code session or key variables of whoever starts it)."""
    if live_studio_up():
        raise SystemExit("Live Studio answers on port {}: not starting.".format(LIVE_PORT))
    drop = ("SCENE_", "CLAUDE", "ANTHROPIC_", "OPENROUTER", "ELEVEN", "LANGFUSE")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}
    env.update(SCENE_CONFIG=str(HOME / "config.json"), SCENE_DATABASE_URL=database_url(), PYTHONUNBUFFERED="1",
               PYTHONIOENCODING="utf-8", SCENE_HF_QUEUE_LOG=str(HOME / "queue.log"))
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    say("starting the test studio on {} (console {})".format(BASE, PORT + 1))
    with open(HOME / "studio.log", "ab") as log:
        process = subprocess.Popen([str(python), "-m", "scene"], cwd=str(ROOT / "backend"), env=env, stdout=log,
                                   stderr=subprocess.STDOUT)
        (HOME / "studio.pid").write_text(str(process.pid), encoding="ascii")
        try:
            process.wait()
        except KeyboardInterrupt:
            process.terminate()


# ------------------------------------------------------------------------------------------------------------ queue

def studio_pid():
    """The process that listens on the studio's port (a venv's python.exe starts the real one as its child)."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(":{}".format(PORT)) and parts[3] == "LISTENING":
            return int(parts[4])
    return None


class QueueWatch(threading.Thread):
    """This studio's tickets in the shared HyperFrames queue: each one's wait (from its name's time to when it is
    gone, i.e. its turn came), and who held the turn meanwhile."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.pid, self.seen, self.waits, self.done = str(pid), {}, [], threading.Event()

    def run(self):
        tickets = QUEUE / "tickets"
        while not self.done.is_set():
            now = time.time()
            try:
                names = [n for n in os.listdir(tickets) if n.split("-")[1:2] == [self.pid]]
            except OSError:
                names = []
            holder = None
            try:
                holder = json.loads((QUEUE / "turn.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            for name in names:
                if name not in self.seen:
                    what = ""
                    try:
                        what = json.loads((tickets / name).read_text(encoding="utf-8")).get("what", "")
                    except (OSError, ValueError):
                        pass
                    self.seen[name] = {"what": what, "from": int(name.split("-")[0]) / 1e9, "behind": {}}
                if isinstance(holder, dict) and str(holder.get("pid")) != self.pid:
                    key = "{} {}".format(holder.get("pid"), str(holder.get("what", ""))[:60])
                    self.seen[name]["behind"][key] = self.seen[name]["behind"].get(key, 0) + 0.25
            for name in [n for n in self.seen if n not in names]:
                seen = self.seen.pop(name)
                self.waits.append(dict(seen, to=now, seconds=round(now - seen["from"], 2)))
            time.sleep(0.25)


def queue_steps(t0, t1):
    """This studio's HyperFrames steps between t0 and t1 from its queue log: [{what, start, end, seconds}]."""
    path = HOME / "queue.log"
    if not path.is_file():
        return []
    open_at, steps = {}, []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split(" ", 3)
        if len(parts) < 4:
            continue
        event, pid, at, what = parts[0], parts[1], float(parts[2]), parts[3]
        if event == "start":
            open_at[(pid, what)] = at
        elif event == "end" and (pid, what) in open_at:
            start = open_at.pop((pid, what))
            if t0 <= start <= t1:
                steps.append({"what": what.split(" ")[0], "start": start, "end": at, "seconds": round(at - start, 2)})
    return steps


# ------------------------------------------------------------------------------------------------------------ the run

class Studio:
    def __init__(self):
        import httpx
        self.httpx = httpx
        self.c = httpx.Client(base_url=BASE, timeout=httpx.Timeout(120, connect=20))
        login = HOME / "login.json"
        if not login.is_file():   # a made-up password for the made-up test admin, kept beside the test studio only
            login.write_text(json.dumps({"name": "Motion", "email": "motion@test.local", "password": uuid.uuid4().hex + "Aa1!"}),
                             encoding="utf-8")
        me = json.loads(login.read_text(encoding="utf-8"))
        got = self.c.post("/api/auth/login", json={"email": me["email"], "password": me["password"]})
        if got.status_code >= 400:
            made = self.c.post("/api/auth/register", json=me)
            made.raise_for_status()
        self.me = self.c.get("/api/auth/me").json()

    def balance(self):
        return self.c.get("/api/auth/me").json().get("credits")

    def org(self):
        found = self.c.get("/api/orgs").json().get("orgs") or []
        if found:
            return found[0]["ref"]
        made = self.c.post("/api/orgs", json={"name": "Motion test"})
        made.raise_for_status()
        return made.json()["ref"]

    def project(self, name):
        made = self.c.post("/api/projects", json={"name": name, "org": self.org()})
        made.raise_for_status()
        return made.json()

    def turn(self, project, run_id, text, history, shown=None, auto=False):
        """One message as the panel sends it (a turn of its own: it goes on if this connection drops). Returns
        (answer, events, seconds, error)."""
        turn_id = "rt" + uuid.uuid4().hex[:24]
        body = {"instruction": text, "project_id": project, "selection": [], "model": MODEL, "effort": EFFORT,
                "direction": "", "run": run_id, "tab": "Agent 1", "explain": False, "workflows": [],
                "history": history[-40:], "turn": turn_id, "shown": shown or text, "parts": [{"text": shown or text}],
                "auto": auto}
        started, events, answer, error, drafts = time.time(), [], None, None, 0

        def read(lines):
            nonlocal answer, error, drafts
            for line in lines:
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("type")
                if kind == "draft":
                    drafts += 1
                    continue
                if kind in ("ping",):
                    continue
                events.append(event)
                if kind == "activity" and event.get("text") and event.get("state") != "running":
                    say("   . " + str(event.get("text"))[:200])
                if kind == "plan":
                    answer = event
                elif kind in ("error", "stopped", "interrupted"):
                    error = event

        long = self.httpx.Timeout(None, connect=20)
        try:
            with self.c.stream("POST", "/api/agent/plan", json=body, headers={"Accept": "application/x-ndjson"}, timeout=long) as r:
                if r.status_code >= 400:
                    r.read()
                    return None, events, time.time() - started, {"type": "error", "status": r.status_code, "text": r.text[:1000]}
                read(r.iter_lines())
        except self.httpx.TransportError as e:
            say("   (the connection dropped: {}; watching the turn again)".format(type(e).__name__))
        while answer is None and error is None:   # dropped: the turn runs on in the studio; watch it again
            try:
                with self.c.stream("GET", "/api/agent/turns/{}/watch".format(turn_id), timeout=long) as r:
                    events.clear()
                    read(r.iter_lines())
            except self.httpx.TransportError:
                time.sleep(5)
            if answer is None and error is None:
                row = self.c.get("/api/agent/turns/{}".format(turn_id)).json().get("turn") or {}
                if row.get("state") not in (None, "running"):
                    answer = row.get("answer")
                    if answer is None:
                        error = {"type": "error", "state": row.get("state"), "text": row.get("error")}
        try:
            self.c.post("/api/agent/turns/{}/kept".format(turn_id))
        except self.httpx.HTTPError:
            pass
        if answer is not None:
            answer = dict(answer, drafts=drafts)
        return answer, events, time.time() - started, error

    def run_plan(self, project, run_id, answer):
        """The plan's steps, approved as the user's Approve does, waited for; the "Continue the run" lines (checks.ts)."""
        steps = answer.get("steps") or []
        made = self.c.post("/api/agent/plans", json={"steps": steps, "name": answer.get("title") or "", "tab": "agent-" + run_id,
                                                      "project_id": project})
        if made.status_code >= 400:
            return ["- “{}”: not made — {}".format(s.get("name"), made.text[:200]) for s in steps], None
        plan_id = made.json()["id"]
        total = answer.get("total")
        go = self.c.post("/api/agent/plans/{}/approve".format(plan_id), json={"shown": total} if isinstance(total, (int, float)) else None)
        if go.status_code >= 400:
            return ["- “{}”: not made — {}".format(s.get("name"), go.text[:200]) for s in steps], {"id": plan_id, "error": go.text[:500]}
        say("   plan {} approved ({} steps, {} units)".format(plan_id, len(steps), total))
        started = time.time()
        while True:
            plan = self.c.get("/api/agent/plans/{}".format(plan_id)).json()
            if plan.get("state") in ("done", "failed", "stopped"):
                break
            if time.time() - started > 3 * 3600:
                self.c.post("/api/agent/plans/{}/stop".format(plan_id))
                plan = self.c.get("/api/agent/plans/{}".format(plan_id)).json()
                break
            time.sleep(5)
        lines = []
        for step, got in zip(steps, plan.get("steps") or []):
            name = step.get("name")
            if got.get("skipped"):
                lines.append("- “{}”: skipped".format(name))
            elif got.get("made"):
                info = self.item(got["made"]) or {}
                kind = step.get("kind") or info.get("kind")
                size = ", {}×{}".format(info["width"], info["height"]) if info.get("width") and kind in ("image", "video") else ""
                seconds = ", {} s".format(info["duration"]) if info.get("duration") and kind in ("video",) else ""
                lines.append("- “{}”: item {} ({}{}{})".format(name, got["made"], kind, size, seconds))
            else:
                lines.append("- “{}”: not made — {}".format(name, got.get("error") or plan.get("error") or plan.get("state")))
        say("   plan {} {}: {}".format(plan_id, plan.get("state"), " | ".join(lines)))
        return lines, plan

    def item(self, item_id):
        got = self.c.get("/api/library/{}".format(item_id))
        if got.status_code >= 400:
            return None
        found = got.json()
        found = found.get("item", found) if isinstance(found, dict) else {}
        return found


def providers(_args):
    """The test studio's own admin console (port + 1): the ComfyUI key (Zoro, no secret) tested, so Zoro's workflows
    are read and offered; the paid providers checked to have no key and to be off."""
    import httpx
    me = json.loads((HOME / "login.json").read_text(encoding="utf-8"))
    console = httpx.Client(base_url="http://127.0.0.1:{}".format(PORT + 1), timeout=httpx.Timeout(300, connect=20))
    console.post("/api/console/login", json={"email": me["email"], "password": me["password"]}).raise_for_status()
    listing = console.get("/api/admin/providers").json()
    for p in listing.get("providers") or []:
        keys = p.get("keys") or []
        say("provider {} '{}' active={} keys={}".format(p.get("kind"), p.get("name"), p.get("active"), len(keys)))
        if p.get("kind") in PAID and (keys or p.get("active")):
            raise SystemExit("A paid provider has a key or is on: stop.")
        if p.get("kind") == "comfyui":
            for key in keys:
                got = console.post("/api/admin/providers/keys/{}/test".format(key["id"])).json()
                check = got.get("check") or {}
                say("  ComfyUI key {} tested: ok={} models={} {}".format(key["id"], check.get("ok"), check.get("models"),
                                                                         str(check.get("error") or "")[:200]))
    studio = Studio()
    offered = studio.c.get("/api/workflows").json().get("workflows") or []
    say("offered in the studio: {}".format(", ".join(sorted(w.get("id", "") for w in offered))))


def films_made(project_id):
    with db() as conn:
        return [r["id"] for r in conn.execute("SELECT id FROM generations WHERE project_id = %s AND kind = 'video' ORDER BY id",
                                              (project_id,)).fetchall()]


def first_options(answer):
    """The card's answer as the panel's dock sends it with every first option picked (actions.ts answer())."""
    if answer.get("question") and (answer["question"].get("options") or []):
        return answer["question"]["options"][0]
    questions = [q for q in answer.get("questions") or [] if q.get("options")]
    if questions:
        return "My answers:\n" + "\n".join("{}. {} — {}".format(i, q["text"], q.get("default") or q["options"][0])
                                           for i, q in enumerate(questions, 1))
    return None


def scripted(video):
    """The earlier run's request and follow-ups, in order, less the studio's own "Continue the run" messages: [(text,
    kind)], kind "request", "fallback" (sent only while no film is made) or "after_film"."""
    earlier = json.loads((EARLIER / VIDEOS[video] / "run.json").read_text(encoding="utf-8"))
    turns = earlier["turns"]
    found = [(earlier["request"], "request")]
    for i, t in enumerate(turns[1:], 1):
        text = t["sent"]
        if text.startswith("Continue the run"):
            continue
        fallback = turns[i - 1].get("fallback_answer") == text
        found.append((text, "fallback" if fallback else "after_film"))
    return found


def run(args):
    video = args.video
    if video not in VIDEOS:
        raise SystemExit("One of: " + ", ".join(VIDEOS))
    if live_studio_up():
        say("LIVE STUDIO IS RUNNING on port {}: not rendering. Stop here and tell the lead.".format(LIVE_PORT))
        raise SystemExit(3)
    folder = OUT / video
    folder.mkdir(parents=True, exist_ok=True)
    resume = bool(getattr(args, "resume", False))
    if (folder / "run.json").is_file() and not (args.again or resume):
        raise SystemExit("{} has a run already (--resume to go on after a driver stop, --again only for a studio failure).".format(folder))
    pid = studio_pid()
    if not pid:
        raise SystemExit("The test studio does not answer on port {}.".format(PORT))
    studio = Studio()
    messages = scripted(video)
    say("video {}: {} messages to send: {}".format(video, len(messages), [m[0][:40] for m in messages]))
    watch = QueueWatch(pid)
    watch.start()
    history, queue = [], list(messages[1:])
    if resume:
        # go on from the last finished turn: the history and the follow-ups still to send are what run.json says
        record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        record["paused"] = round(record.get("paused", 0) + time.time() - record.get("last_active", time.time()), 1)
        record.setdefault("driver_notes", []).append(
            "resumed at {} after a driver stop ({} s not counted)".format(time.strftime("%H:%M:%S"), record["paused"]))
        project, run_id = record["project"], record["run"]
        for t in record["turns"]:
            if t.get("answer") is None:
                continue
            history.append({"instruction": t["sent"], "reply": t["answer"].get("reply") or "",
                            "steps": [{"name": s.get("name"), "uses": [u.get("name") for u in s.get("uses") or []]}
                                      for s in t["answer"].get("steps") or []]})
            if t.get("kind") in ("fallback", "after_film"):
                for i, (q, _) in enumerate(queue):
                    if q == t["sent"]:
                        queue.pop(i)
                        break
        for skipped in record.get("skipped") or []:
            queue = [(q, k) for q, k in queue if q != skipped]
    else:
        project = studio.project(video)
        run_id = uuid.uuid4().hex[:12]
        record = {"request": messages[0][0], "model": MODEL, "effort": EFFORT, "turns": [], "started": time.time(),
                  "balance_before": studio.balance(), "project": project, "run": run_id, "studio_pid": pid,
                  "replayed": [{"text": t, "kind": k} for t, k in messages], "skipped": [], "own_answers": [], "paused": 0}
    earlier_waits = list(record.get("queue_waits") or [])

    def save():
        record["queue_waits"] = earlier_waits + list(watch.waits)
        record["last_active"] = time.time()
        (folder / "run.json").write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")

    state = {"saved_in_row": 0, "extra": len(record.get("own_answers") or [])}
    deadline = time.time() + VIDEO_HOURS * 3600

    with open(folder / "driver.log", "a", encoding="utf-8") as log_file:
        def log(line):
            log_file.write(line + "\n")
            log_file.flush()
            say(line[:300])

        def decide(answer, entry):
            """What the panel and the user (the earlier run's follow-ups) send next, or None when the run is over."""
            steps = answer.get("steps") or []
            if steps:
                lines, plan = studio.run_plan(project["id"], run_id, answer)
                entry["plan"] = plan
                state["saved_in_row"] = 0
                save()
                return ("Continue the run. The steps you planned have come to an end:\n" + "\n".join(lines) + "\n"
                        "Write what they made to the run's state (when the run keeps one), then go on from its status: plan what is "
                        "left of the work now, through to the final video, without waiting to be told.",
                        "continue", "Continue the run ({} {} done)".format(len(steps), "step" if len(steps) == 1 else "steps"), True)
            if answer.get("continues") and state["saved_in_row"] < SAVED_ONLY:
                state["saved_in_row"] += 1
                return CONTINUE_SAVED, "continue", "Continue the run", True
            state["saved_in_row"] = 0
            films = films_made(project["id"])
            while queue:
                candidate, ckind = queue[0]
                if ckind == "fallback" and films:
                    queue.pop(0)
                    record["skipped"].append(candidate)
                    log("   (not sent, a film is made already: {})".format(candidate))
                    continue
                if ckind == "after_film" and not films:
                    break
                text, kind = queue.pop(0)
                return text, kind, None, False
            if not films and state["extra"] < EXTRA_MOST:
                own = first_options(answer)
                if own:
                    state["extra"] += 1
                    record["own_answers"].append(own)
                    return own, "own_answer", None, False
            if queue:
                log("!! the agent waits, no film is made, and the next follow-up needs one: stopped ({} left)".format(len(queue)))
            return None

        if resume:
            log("\n.. resumed by the driver after its own fault (films seen: {})".format(films_made(project["id"])))
            last = next((t for t in reversed(record["turns"]) if t.get("answer") is not None), None)
            pending = decide(last["answer"], last) if last else (messages[0][0], "request", None, False)
        else:
            log(json.dumps({k: studio.me.get(k) for k in ("id", "email", "name", "role", "credits")}))
            pending = (messages[0][0], "request", None, False)
        while pending and len(record["turns"]) < TURNS_MOST:
            if time.time() > deadline:
                log("!! stopped: more than {} hours".format(VIDEO_HOURS))
                break
            text, kind, shown, auto = pending
            log("\n>> " + ("[{}] ".format(kind) if kind not in ("request", "after_film") else "") + (shown or text))
            answer, events, seconds, error = studio.turn(project["id"], run_id, text, history, shown=shown, auto=auto)
            entry = {"sent": text, "kind": kind, "auto": auto, "seconds": round(seconds, 1), "answer": answer, "events": events}
            record["turns"].append(entry)
            if error or answer is None:
                entry["error"] = error
                log("!! the turn failed: " + json.dumps(error, ensure_ascii=False)[:800])
                save()
                break
            seen = {}
            for event in events:
                if event.get("type") == "activity" and event.get("text"):
                    seen[event.get("id") or len(seen) + 100000] = event["text"]
            for line in seen.values():
                log_file.write("   · {}\n".format(line))
            reply = answer.get("reply") or ""
            log("<< " + reply[:1500])
            log("   ({} s, {} units, tokens {})".format(round(seconds), (answer.get("llm") or {}).get("credits"),
                                                         json.dumps(answer.get("tokens"))))
            history.append({"instruction": text, "reply": reply,
                            "steps": [{"name": s.get("name"), "uses": [u.get("name") for u in s.get("uses") or []]}
                                      for s in answer.get("steps") or []]})
            save()
            pending = decide(answer, entry)
    record["ended"] = time.time()
    record["seconds"] = round(record["ended"] - record["started"] - record.get("paused", 0), 1)
    time.sleep(1)
    watch.done.set()
    watch.join(5)
    record["balance_after"] = studio.balance()
    save()
    log_line = "DONE in {}s, units {} -> {}".format(record["seconds"], record["balance_before"], record["balance_after"])
    with open(folder / "driver.log", "a", encoding="utf-8") as f:
        f.write("\n" + log_line + "\n")
    say(log_line)
    collect(args)


# ------------------------------------------------------------------------------------------------------------ collect

def ffmpeg():
    sys.path.insert(0, str(ROOT / "backend"))
    from scene import media
    return media.ffmpeg_path()


def probe(path):
    out = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="replace").stderr
    found = {}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    if m:
        found["seconds"] = round(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)), 2)
    m = re.search(r"Video: .*?, (\d{2,5})x(\d{2,5})", out)
    if m:
        found["width"], found["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?) fps", out)
    if m:
        found["fps"] = float(m.group(1))
    found["audio"] = "Audio:" in out
    return found


def contact(video_path, target, seconds=None):
    """One frame a second, 4 across, 480 px each, its time on it (as the earlier contact sheets)."""
    rows = max(1, -(-int(round(seconds or 32)) // 4))
    stamp = "drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text='%{pts\\:hms}':x=8:y=6:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6,"
    subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path), "-vf",
                    "fps=1,scale=480:-2," + stamp + "tile=4x{}:padding=4:color=black".format(rows), "-frames:v", "1", "-q:v", "3",
                    str(target)], check=False)


def tools_of(record):
    """The activity rows of every turn, each once (a row is sent again with its id whenever it changes: the last wins)."""
    found = []
    for t in record["turns"]:
        rows = {}
        for e in t.get("events") or []:
            if e.get("type") == "activity" and e.get("text"):
                rows[e.get("id") or len(rows) + 100000] = e["text"]
        found.extend(rows.values())
    return found


def collect(args):
    video = args.video
    folder = OUT / video
    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    studio = Studio()
    project_id, user_id = record["project"]["id"], studio.me["id"]
    t0, t1 = record["started"], record.get("ended") or time.time()
    with db() as conn:
        items = conn.execute("SELECT id, kind, name, filename, workflow, created, context FROM generations WHERE project_id = %s ORDER BY id",
                             (project_id,)).fetchall()
        calls = conn.execute("SELECT purpose, model, COUNT(*) AS calls, SUM(seconds) AS seconds, SUM(prompt_tokens) AS prompt_tokens, "
                             "SUM(cached_tokens) AS cached_tokens, SUM(answer_tokens) AS answer_tokens, "
                             "SUM(CASE WHEN error <> '' THEN 1 ELSE 0 END) AS errors FROM agent_calls "
                             "WHERE user_id = %s AND started >= to_timestamp(%s) AND started <= to_timestamp(%s) GROUP BY purpose, model ORDER BY purpose",
                             (user_id, t0 - 1, t1 + 1)).fetchall()
        spent = conn.execute("SELECT reason, COUNT(*) AS n, SUM(amount) AS amount FROM credit_events WHERE user_id = %s AND created >= to_timestamp(%s) "
                             "AND created <= to_timestamp(%s) GROUP BY reason ORDER BY reason", (user_id, t0 - 1, t1 + 5)).fetchall()
    shown_items = []
    for row in items:
        name = "item{}_{}".format(row["id"], Path(row["filename"]).name)
        target = folder / name
        if not target.is_file():
            got = studio.c.get("/api/library/{}/file".format(row["id"]), timeout=300)
            if got.status_code < 400:
                target.write_bytes(got.content)
        entry = {"id": row["id"], "kind": row["kind"], "name": row["name"], "file": name, "workflow": row["workflow"]}
        if row["kind"] == "video" and target.is_file():
            sheet = folder / "item{}_contact.jpg".format(row["id"])
            entry.update(probe(target))
            if not sheet.is_file() or getattr(args, "sheets", False):
                contact(target, sheet, entry.get("seconds"))
            entry["contact_sheet"] = sheet.name
        shown_items.append(entry)
    motion = HOME / "storage" / "motion" / str(user_id) / str(project_id)
    if motion.is_dir():
        shutil.copytree(motion, folder / "motion_project", dirs_exist_ok=True)
    # the finals: the videos the last replies show
    finals = []
    for t in reversed(record["turns"]):
        reply = ((t.get("answer") or {}).get("reply") or "")
        ids = [int(i) for i in re.findall(r"\[\[show:item:(\d+)\]\]", reply)]
        if ids:
            finals = list(dict.fromkeys(ids))
            break
    if not finals:
        finals = [i["id"] for i in shown_items if i["kind"] == "video"][-1:]
    waits = record.get("queue_waits") or []
    steps = queue_steps(t0, t1)
    by_purpose = {"{} · {}".format(c["purpose"], c["model"]): {k: (round(float(c[k]), 1) if k == "seconds" else int(c[k] or 0))
                                                                for k in ("calls", "seconds", "prompt_tokens", "cached_tokens", "answer_tokens", "errors")}
                  for c in calls}
    credits = (record["balance_before"] or 0) - (record.get("balance_after") or record["balance_before"] or 0)
    summary = {
        "request": record["request"], "model": record["model"], "effort": record["effort"],
        "seconds": record.get("seconds"), "minutes": round((record.get("seconds") or 0) / 60, 1),
        "queue_wait_seconds": round(sum(w["seconds"] for w in waits), 1),
        "queue_waits": len(waits), "queue_waited_behind": sorted({b for w in waits for b in (w.get("behind") or {})})[:20],
        "hyperframes_steps": {k: sum(1 for s in steps if s["what"] == k) for k in sorted({s["what"] for s in steps})},
        "hyperframes_seconds": round(sum(s["seconds"] for s in steps), 1),
        "renders": sum(1 for s in steps if s["what"] == "render"),
        "credits": credits, "rupees": round(credits / 10, 1),
        "credit_events": [{"reason": s["reason"], "n": s["n"], "amount": float(s["amount"] or 0)} for s in spent],
        "claude_calls": sum(c["calls"] for c in by_purpose.values()),
        "claude_tokens": {k: sum(c[k] for c in by_purpose.values()) for k in ("prompt_tokens", "cached_tokens", "answer_tokens")},
        "calls_by_purpose": by_purpose,
        "finals": finals,
        "final_files": [str(folder / i["file"]) for i in shown_items if i["id"] in finals],
        "replayed": record.get("replayed"), "skipped": record.get("skipped"), "own_answers": record.get("own_answers"),
        "turns": [{"sent": t["sent"], "kind": t.get("kind"), "seconds": t["seconds"], "reply": (t.get("answer") or {}).get("reply"),
                   "credits": ((t.get("answer") or {}).get("llm") or {}).get("credits"), "tokens": (t.get("answer") or {}).get("tokens"),
                   "error": t.get("error")} for t in record["turns"]],
        "tools": tools_of(record),
        "items": shown_items,
    }
    old = folder / "summary.json"
    if old.is_file():   # faults written by hand after looking at the film are kept
        kept = json.loads(old.read_text(encoding="utf-8"))
        for key in ("faults", "checks", "note"):
            if key in kept:
                summary[key] = kept[key]
    old.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    say("collected {}: {} items, finals {}, units {}, {} min, queue wait {} s, {} renders, {} Claude calls".format(
        video, len(shown_items), finals, credits, summary["minutes"], summary["queue_wait_seconds"], summary["renders"],
        summary["claude_calls"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup")
    sub.add_parser("serve")
    sub.add_parser("providers")
    for name in ("run", "collect"):
        p = sub.add_parser(name)
        p.add_argument("video")
        p.add_argument("--again", action="store_true", help="run a video again (only after a studio failure)")
        p.add_argument("--resume", action="store_true", help="go on from run.json's last finished turn (after a driver stop)")
        p.add_argument("--sheets", action="store_true", help="make the contact sheets again")
    args = parser.parse_args()
    {"setup": setup, "serve": serve, "providers": providers, "run": run, "collect": collect}[args.command](args)


if __name__ == "__main__":
    main()

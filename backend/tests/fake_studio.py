"""A test studio that makes things (Task 44): the real studio (`python -m scene`), with the tests' fake model provider
(fake_models.FakeModels, the models of studio_models.py) added in-process, on a throwaway database. FOR TESTS ONLY.

    python tests/fake_studio.py [--control control.json]        (from backend/, with SCENE_CONFIG set, as studio.mjs does)

Used by the smoke test, Playwright (apps/web/tests/support/studio.mjs, `fake`) and the load test (scripts/loadtest.py).
The product never imports this file or fake_models (test_task44.py checks that), and it refuses to start on any
database that scripts/testdb.py did not make: the name must be scene_tmp_* AND the database must carry testdb's mark
(COMMENT ON DATABASE ... IS TESTDB_MARK). So it can never run on the live database, nor on pytest's.

What the fake does, from the control file (JSON, read again whenever it changes, so a test can change it mid-run):

    seconds      seconds each job runs before it ends (default 1)
    fail_share   0..1: the share of jobs that end failed ("The fake failed this job on purpose.")
    silent       true: the provider stops answering. Every call waits `silent_wait` seconds (default 2), then is a
                 ProviderProblem; a job being followed fails after `silent_polls` such polls (default 3) with "The
                 provider stopped answering." A list of model ids: only the calls about those models.
    lose_share   0..1: the share of starts whose answer is lost: the job IS made at the provider (and runs), but the
                 studio gets a ProviderProblem instead of its id (the idempotency key gives it back on a resend)
    prices       {model id: credits}: a model's price (per its pricing unit), set when the studio starts
                 (the models are saved once; a later change is used at the next start)
    paid         [model ids]: models the studio treats as a paid provider's (limits.paid, as OpenRouter's): once sent,
                 a job is made and charged whatever happens, and followed again after a restart (at start, too). A paid
                 model needs a price row of its own: its `prices` value (stored units) is written as its
                 credits_per_second (a video) or base_credits (anything else), as an admin would in the console

The fake's jobs are kept in <control>.jobs.json, so a studio started again on the same database finds the job it had
sent ("Studio restarts during a paid job")."""

import argparse
import asyncio
import json
import os
import random
import socket
import struct
import sys
import time
import zlib
from pathlib import Path
from urllib.parse import urlsplit

TESTS = Path(__file__).resolve().parent
BACKEND = TESTS.parent
for folder in (str(BACKEND), str(TESTS)):
    if folder not in sys.path:
        sys.path.insert(0, folder)

PREFIX = "scene_tmp_"
TESTDB_MARK = "scene testdb throwaway"      # scripts/testdb.py writes it on every database it makes
LIVE_PORTS = {8080, 8081, 8090, 3000, 5432, 8188}


class Refused(SystemExit):
    pass


def check_database(url):
    """Refuses (Refused, exit code 2) unless `url` is a database scripts/testdb.py made: named scene_tmp_* and carrying
    its mark. Returns the database's name."""
    name = urlsplit(url or "").path.lstrip("/")
    if not name.startswith(PREFIX):
        raise Refused("fake_studio: refused. {!r} is not a throwaway test database (scene_tmp_*, made by "
                      "scripts/testdb.py create).".format(name))
    import psycopg
    with psycopg.connect(url, autocommit=True) as conn:
        mark = conn.execute("SELECT shobj_description(oid, 'pg_database') FROM pg_database "
                            "WHERE datname = current_database()").fetchone()[0]
    if mark != TESTDB_MARK:
        raise Refused("fake_studio: refused. The database {} was not made by scripts/testdb.py (its mark is "
                      "missing).".format(name))
    return name


REAL_MODEL_KINDS = ("comfyui", "openrouter", "elevenlabs")   # as scripts/testdb.py's
DEAD_ADDRESS = "http://127.0.0.1:9"


def no_real_providers(conn):
    """The migrations make real model providers (ComfyUI at Zoro's address, OpenRouter, ElevenLabs): switched off here,
    and ComfyUI's pointed at nowhere, so a test studio never sends a job to a real one. A test adds its own."""
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    conn.execute("UPDATE providers SET active = 0 WHERE kind = ANY(%s)", (list(REAL_MODEL_KINDS),))
    conn.execute("UPDATE providers SET base_url = %s WHERE kind = 'comfyui'", (DEAD_ADDRESS,))


def png(width=8, height=8, rgb=(40, 90, 160)):
    """A real, tiny PNG (the studio reads a picture's size)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class Control:
    """The control file, read again when it changes."""
    DEFAULTS = {"seconds": 1.0, "fail_share": 0.0, "silent": False, "silent_wait": 2.0, "silent_polls": 3,
                "lose_share": 0.0, "prices": {}, "paid": []}

    def __init__(self, path=None, values=None):
        self.path = Path(path) if path else None
        self.values = dict(self.DEFAULTS, **(values or {}))
        self.read_at = None

    def get(self, key):
        if self.path is not None and self.path.exists():
            at = self.path.stat().st_mtime_ns
            if at != self.read_at:
                try:
                    self.values = dict(self.DEFAULTS, **json.loads(self.path.read_text(encoding="utf-8") or "{}"))
                    self.read_at = at
                except (OSError, ValueError):
                    pass   # being written: the last values stand
        return self.values.get(key, self.DEFAULTS.get(key))


def controlled_fake(control, keep=None):
    """A FakeModels (fake_models.py) driven by `control` (Control): jobs that take time, fail, are lost, or a provider
    that stops answering. `keep`: a file the fake's jobs are kept in across a restart."""
    import fake_models
    import studio_models
    from scene.providers.base import ProviderProblem

    fake_models.KINDS.update(studio_models.OUTPUT_KINDS)
    models = [json.loads(json.dumps(m)) for m in studio_models.MODELS]
    for model in models:
        price = (control.get("prices") or {}).get(model["id"])
        if isinstance(price, (int, float)) and price >= 0:
            unit = model["pricing"].get("unit") or "job"
            by = model["pricing"].get("by")
            resolutions = (model.get("limits") or {}).get("resolutions") or []
            credits = {r: price for r in resolutions} if by == "resolution" and resolutions else price
            model["pricing"] = {"unit": unit, "by": by if isinstance(credits, dict) else None, "credits": credits}
        if model["id"] in (control.get("paid") or []):
            model["limits"] = dict(model.get("limits") or {}, paid=True)

    class Controlled(fake_models.FakeModels):
        async def _quiet(self, model=None):
            silent = control.get("silent")
            if silent is True or (isinstance(silent, list) and model in silent):
                await asyncio.sleep(float(control.get("silent_wait") or 0))
                raise ProviderProblem("The provider did not answer in time.", "", "timeout")

        def _save(self):
            if keep is not None:
                Path(keep).write_text(json.dumps({"jobs": self.jobs, "seen": self.seen, "number": self.number}),
                                      encoding="utf-8")

        def load(self):
            if keep is not None and Path(keep).exists():
                kept = json.loads(Path(keep).read_text(encoding="utf-8"))
                self.jobs, self.seen, self.number = kept["jobs"], kept["seen"], kept["number"]
            return self

        async def whoami(self, key):
            await self._quiet()
            return await super().whoami(key)

        async def models(self, key):
            await self._quiet()
            return await super().models(key)

        async def start(self, key, model, input, metadata, idempotency_key):
            await self._quiet(model)
            known = idempotency_key in self.seen
            answer = await super().start(key, model, input, metadata, idempotency_key)
            job = self.jobs.get(answer.get("id"))
            if job is not None and not known:
                job["started"] = time.time()
                share = float(control.get("fail_share") or 0)
                job["will_fail"] = random.Random(job["id"]).random() < share
                self._save()
                lose = float(control.get("lose_share") or 0)
                if lose and random.Random("lose" + job["id"]).random() < lose:
                    raise ProviderProblem("The connection was lost before the answer came.", "", "connection_lost")
            return answer

        async def status(self, key, job_ref):
            await self._quiet((self.jobs.get(job_ref) or {}).get("model"))
            return await super().status(key, job_ref)

        async def follow(self, key, job_ref, on_change=None, cancelled=None, most=None):
            quiet, waited = 0, 0.0
            while True:
                await asyncio.sleep(0.2)
                waited += 0.2
                if cancelled is not None and cancelled():
                    return dict(await self.cancel(key, job_ref), status="cancelled", studio_cancelled=True)
                if most is not None and waited > most:
                    raise ProviderProblem("The provider had not finished this job in time.")
                try:
                    answer = await self.status(key, job_ref)
                    quiet = 0
                except ProviderProblem:
                    quiet += 1
                    if quiet >= int(control.get("silent_polls") or 3):
                        raise ProviderProblem("The provider stopped answering.", "", "timeout")
                    continue
                if on_change is not None:
                    on_change(answer)
                if answer["status"] in ("succeeded", "failed", "cancelled"):
                    return answer

        async def fetch_output(self, key, job_ref, n, target, outputs=None):
            await self._quiet((self.jobs.get(job_ref) or {}).get("model"))
            found = await super().fetch_output(key, job_ref, n, target, outputs)
            if self._capability(self.jobs[job_ref]) in ("image", "upscale_image"):
                Path(target).write_bytes(png())
            return found

        def _advance(self, job):
            if job["status"] in ("succeeded", "failed", "cancelled"):
                return
            job["looks"] += 1
            if time.time() - float(job.get("started") or 0) < float(control.get("seconds") or 0):
                job["status"] = "running"
            elif job.get("will_fail"):
                job.update(status="failed", error={"code": "failed", "message": "The fake failed this job on purpose."})
            else:
                super()._advance(job)
            self._save()

        async def cancel(self, key, job_ref):
            said = await super().cancel(key, job_ref)
            self._save()
            return said

        def _public(self, job):
            return {k: v for k, v in super()._public(job).items() if k not in ("started", "will_fail")}

    made = Controlled(models=models, live=(studio_models.KEY,), polls=0).load()
    made.prices = dict(control.get("prices") or {})
    return made


def install(state, fake):
    """Give the studio the fake as a provider: a "Test provider" of the fake's kind with one live key (made once; a
    studio started again on the same database finds it), its models saved, the router pointed at the fake."""
    import fake_models
    import studio_models
    from scene import model_rules
    from scene.providers import registry

    model_rules.KIND_SOURCE[fake_models.KIND] = "paid"   # a paid API model, as OpenRouter's are
    db = state.db
    found = [p for p in registry.providers(db) if p["kind"] == fake_models.KIND]
    if found:
        provider_id = found[0]["id"]
        key_id = registry.keys(db, provider_id)[0]["id"]
    else:
        provider_id = registry.add_provider(db, fake_models.KIND, "Test provider")
        key_id = registry.add_key(db, provider_id, studio_models.KEY, "tests", status="ok",
                                  info={"key": {"mode": "live", "max_concurrent": 4}})
    registry.save_models(db, provider_id, key_id, fake.offered)
    for model in fake.offered:   # a paid model's own price row (an admin's, in the console's Pricing)
        price = (fake.prices or {}).get(model["id"])
        if (model.get("limits") or {}).get("paid") and isinstance(price, (int, float)):
            column = "credits_per_second" if model["capability"] == "text_to_video" else "base_credits"
            folder = {"text_to_video": "video", "image": "image"}.get(model["capability"], "audio")
            db.run("INSERT INTO workflow_pricing (workflow, {0}) VALUES (?, ?) ON CONFLICT (workflow) DO UPDATE SET {0} = "
                   "excluded.{0}".format(column), ("{}/@{}".format(folder, model["id"]), price))
    state.credits.pricing_changed()
    state.router.adapters[provider_id] = fake
    state.router.forget()
    if state.catalog.providers is not None:
        state.catalog.providers.read_at = 0.0
    return provider_id


def listen(host, port):
    try:
        return socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
    except OSError as e:
        sys.exit("fake_studio can't listen on {}:{} ({}).".format(host, port, e.strerror or e))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--control", help="the control file (JSON); missing: the defaults")
    args = parser.parse_args(argv)

    from scene.config import load_settings
    settings = load_settings()
    check_database(settings.database_url)
    if settings.port in LIVE_PORTS or settings.console_port in LIVE_PORTS:
        raise Refused("fake_studio: refused. Port {} or {} is a live studio's.".format(settings.port, settings.console_port))

    import psycopg
    import fake_models
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        fake_models.allow_kind(conn)   # only on this throwaway database
        no_real_providers(conn)        # never a real model provider (testdb.py does it too)

    import uvicorn
    from scene.logs import configure as configure_logs
    from scene.main import Doors, create_app
    configure_logs(settings.log_format)
    app = create_app(settings)
    control = Control(args.control)
    keep = (args.control + ".jobs.json") if args.control else None
    fake = controlled_fake(control, keep)
    install(app.state, fake)
    sockets = [listen(settings.host, settings.port)]
    print("Scene.ai (fake models, tests only) is running at http://localhost:{}".format(settings.port), flush=True)
    if app.state.console is not None:
        sockets.append(listen(settings.console_host.split(",")[0].strip(), settings.console_port))
    try:
        uvicorn.Server(uvicorn.Config(Doors(app), log_level="warning", timeout_graceful_shutdown=3)).run(sockets=sockets)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

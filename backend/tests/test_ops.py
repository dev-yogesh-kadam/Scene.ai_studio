"""Ops and reliability (hardening pass, 10 Nov 2026): the health checks (database, Claude Code signed in, FFmpeg,
HyperFrames), the JSON logs cleaned of keys, the daily backups by the calendar, and the Docker files."""

import asyncio
import io
import json
import os
import re

import pytest

from scene import backup, health, media, motion, phone
from scene.db import offload
from scene.config import ROOT
from scene.logs import LONGEST, JsonLines
from test_api import console, register


# ---------------------------------------------------------------- JSON logs

def _logged(*writes):
    out = io.StringIO()
    stream = JsonLines(out, "error")
    for text in writes:
        stream.write(text)
    return [json.loads(line)["message"] for line in out.getvalue().splitlines()]


def test_a_json_log_line_never_holds_a_key_a_token_or_a_password():
    key = "sk-ant-api03-" + "A1b2C3d4" * 6
    lines = _logged("Claude failed with key {}\n".format(key),
                    "could not connect: postgresql://scene_app:hunter2-very-secret@localhost:5432/scene\n",
                    'the reply was {"api_key": "zz-abcdef123456"}\nAuthorization: Bearer ' + "q" * 40 + "\n")
    said = "\n".join(lines)
    for secret in (key, "hunter2-very-secret", "zz-abcdef123456", "q" * 40):
        assert secret not in said
    assert lines[0].startswith("Claude failed with key ") and "[redacted]" in lines[0]
    assert "postgresql://scene_app:[redacted]@localhost:5432/scene" in lines[1]   # where it was, without the password


def test_a_json_log_line_keeps_ordinary_words_and_cuts_a_huge_one():
    assert _logged("Scene.ai is running at http://localhost:8080\n") == ["Scene.ai is running at http://localhost:8080"]
    huge = _logged("A failure that quotes a whole prompt: " + "word " * 5000 + "\n")[0]
    assert len(huge) < LONGEST + 80 and huge.endswith("more characters not logged]")


# ---------------------------------------------------------------- health: the database

def test_a_database_that_does_not_answer_is_the_one_problem_and_reaches_the_phones(client, monkeypatch):
    register(client)
    state = client.app.state
    state.db.set_setting("phone_alerts", json.dumps({"ntfy_url": "https://ntfy.sh/scene-ops-test"}))
    sent = []

    async def fake_send(http, db, level, text):
        sent.append((level, text, (await offload(phone.config, db))["ntfy_url"]))   # the settings read while it answered
        return {}
    monkeypatch.setattr(phone, "send", fake_send)
    real = state.db.aone
    down = {"now": False}

    async def aone(sql, params=()):
        if down["now"]:
            raise OSError('connection to server at "localhost" failed: password=hunter22secret refused')
        return await real(sql, params)
    monkeypatch.setattr(state.db, "aone", aone)
    watcher = health.Watcher(state)

    async def scenario():
        assert await watcher.step([], now=900) == []
        down["now"] = True
        found = await health.problems(state)
        assert [(p["key"], p["level"]) for p in found] == [("database", "critical")]
        assert "hunter22secret" not in found[0]["text"] and "does not answer" in found[0]["text"]
        assert await watcher.step(found, now=1000) == []                      # once could be a hiccup
        assert await watcher.step(found, now=1060) == [("critical", found[0]["text"])]
        assert await watcher.step(found, now=1120) == []                      # sent once
        down["now"] = False
        said = await watcher.step([], now=1720)
        await watcher.http.aclose()
        return found[0]["text"], said
    text, said = asyncio.run(scenario())
    assert said == [("resolved", "The database answers again (after 12 min).")]
    assert sent == [("critical", text, "https://ntfy.sh/scene-ops-test"),
                    ("resolved", "The database answers again (after 12 min).", "https://ntfy.sh/scene-ops-test")]
    alerts = console(client).get("/api/admin/alerts").json()
    assert [(a["key"], a["started"], a["ended"]) for a in alerts["recent"]] == [("database", 1000, 1720)]


def test_the_database_check_says_how_long_it_took(client):
    found = asyncio.run(health.database(client.app.state))
    assert found["online"] is True and found["seconds"] < health.DATABASE_WAIT and found["detail"] == ""


# ---------------------------------------------------------------- health: the Claude connection works

def test_a_claude_connection_that_does_not_work_is_a_problem_that_says_why(client, monkeypatch):
    """The model's check is the connection's (claude_connection.status: Claude Code's sign-in here, or the API key), faked
    here; test_claude_connection.py tests the check itself."""
    from scene import claude_connection
    register(client)
    state = client.app.state

    async def status(run_claude=False, db=None):
        return dict(answer)
    answer = {"mode": "this_pc", "online": False, "detail": "Signed out. On this PC, run `claude`, then /login, then press Check.",
              "claude_version": "2.1.310", "signed_in": False, "key_works": None, "running": 0, "limit": 4, "testing": "x"}
    monkeypatch.setattr(claude_connection, "status", status)
    health.forget(state, "model")
    found = asyncio.run(health.problems(state))
    model = [p for p in found if p["key"] == "model"]
    assert model and "Signed out. On this PC, run `claude`" in model[0]["text"]
    shown = console(client).get("/api/admin/system").json()["model_server"]
    assert shown["online"] is False and shown["signed_in"] is False and shown["models"] == ["claude/sonnet", "claude/haiku"]

    answer.update(online=True, detail="", signed_in=True)
    health.forget(state, "model")
    assert not [p for p in asyncio.run(health.problems(state)) if p["key"] == "model"]


def test_without_a_claude_or_a_key_the_model_says_what_to_do(client):
    """The tests' studio has no `claude` (conftest) and no key: nothing is run, and the problem says what is missing."""
    register(client)
    health.forget(client.app.state, "model")
    shown = console(client).get("/api/admin/system").json()["model_server"]
    # live e81e2d3: the studio's own connection is always Claude on this PC (API billing can no longer be switched on)
    assert shown["online"] is False and "not installed on this PC" in shown["detail"] and shown["mode"] == "this_pc"


# ---------------------------------------------------------------- health: models offered

@pytest.mark.no_models
def test_a_studio_that_offers_no_models_has_a_critical_problem_until_a_provider_key_offers_some(client):
    """The render server's check is gone with it: what matters now is that some provider key offers models."""
    import studio_models
    register(client)
    state = client.app.state
    claude = {"online": True, "detail": ""}
    found = {p["key"]: p for p in asyncio.run(health.problems(state, model=claude))}
    assert found["models"]["level"] == "critical" and found["models"]["tab"] == "servers"
    assert "No models are offered" in found["models"]["text"] and "Providers" in found["models"]["text"]
    assert "render" not in found and health.RESOLVED["models"] == "Models are offered again"
    studio_models.install(state)
    assert "models" not in [p["key"] for p in asyncio.run(health.problems(state, model=claude))]


# ---------------------------------------------------------------- health: FFmpeg and HyperFrames

def test_ffmpeg_or_hyperframes_missing_is_a_problem(client, monkeypatch):
    register(client)
    state = client.app.state

    def no_ffmpeg():
        raise media.MediaError("ffmpeg is not installed.")
    monkeypatch.setattr(media, "ffmpeg_path", no_ffmpeg)
    monkeypatch.setattr(motion, "status", lambda node="": {"ready": False, "detail": "HyperFrames is not installed."})
    found = {p["key"]: p for p in asyncio.run(health.problems(state, model={"online": True, "detail": ""}))}
    assert found["ffmpeg"]["level"] == "serious" and "ffmpeg is not installed" in found["ffmpeg"]["text"]
    assert found["motion"]["level"] == "warning" and "HyperFrames is not installed" in found["motion"]["text"]
    assert "ffmpeg" in health.RESOLVED and "motion" in health.RESOLVED

    monkeypatch.setattr(media, "ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(motion, "status", lambda node="": {"ready": True, "detail": ""})
    keys = [p["key"] for p in asyncio.run(health.problems(state, model={"online": True, "detail": ""}))]
    assert "ffmpeg" not in keys and "motion" not in keys


def test_every_check_in_one_answer(client):
    register(client)
    found = asyncio.run(health.checks(client.app.state))
    assert set(found) == {"database", "model", "programs", "disk", "backup", "langfuse", "creative"}   # no render server any more
    assert found["database"]["online"] is True
    assert set(found["programs"]) == {"ffmpeg", "motion"} and found["langfuse"]["in_use"] is False
    assert found["disk"]["free"] > 0 and "last" in found["backup"]


# ---------------------------------------------------------------- backups by the calendar

class _Db:
    suffix = ".dump"

    def __init__(self):
        self.settings = {}

    def setting(self, key, default=None):
        return self.settings.get(key, default)


def _schedule(tmp_path, monkeypatch, **options):
    done = []

    def attempt(db, folder, config_file="", keep=14):
        if failing.get("database"):
            return None
        target = folder / "scene_{}.dump".format(today["day"])
        target.write_text("copy")
        done.append(("database", today["day"]))
        return target

    def attempt_files(db, folder, sources, keep=14):
        if failing.get("files"):
            return None
        done.append(("files", today["day"]))
        return 3
    today, failing = {"day": "2026-11-10"}, {}
    monkeypatch.setattr(backup, "attempt", attempt)
    monkeypatch.setattr(backup, "attempt_files", attempt_files)
    tmp_path.mkdir(exist_ok=True)
    schedule = backup.Schedule(_Db(), tmp_path, sources={"assets": tmp_path / "kit"}, **options)
    return schedule, done, today, failing


def test_the_daily_copies_follow_the_calendar_not_the_time_since_the_start(tmp_path, monkeypatch):
    schedule, done, today, failing = _schedule(tmp_path, monkeypatch)
    (tmp_path / "scene_2026-11-10.dump").write_text("made as the app started")

    def tick():
        return asyncio.run(schedule.tick(today["day"]))
    assert tick() == ["files"]                         # the start made today's copy; the files follow
    assert tick() == [] and tick() == []                # looked at every hour: nothing more that day
    today["day"] = "2026-11-11"                         # after midnight, the studio still running
    assert tick() == ["database", "files"]
    assert tick() == []
    today["day"] = "2026-11-12"
    failing.update(database=True, files=True)           # the backup disk unplugged
    assert tick() == [] and tick() == []
    failing.clear()                                     # plugged in again: made at the next look, not a day later
    assert tick() == ["database", "files"]
    assert done == [("files", "2026-11-10"), ("database", "2026-11-11"), ("files", "2026-11-11"),
                    ("database", "2026-11-12"), ("files", "2026-11-12")]


def test_a_part_of_the_schedule_that_fails_stops_neither_the_others_nor_the_schedule(tmp_path, monkeypatch, capsys):
    schedule, done, today, failing = _schedule(tmp_path, monkeypatch, restore_url="postgresql://x@localhost/postgres")

    def broken_restore(db, folder, url):
        raise ValueError("a counts file that is not JSON")
    monkeypatch.setattr(backup, "restore_test", broken_restore)
    assert asyncio.run(schedule.tick(today["day"])) == ["database", "files"]
    assert "The restore test of the backups could not run: a counts file that is not JSON" in capsys.readouterr().out
    today["day"] = "2026-11-11"
    assert asyncio.run(schedule.tick(today["day"])) == ["database", "files"]   # the next day goes on as usual


def test_the_schedule_looks_every_hour_and_the_studio_starts_it(tmp_path):
    """Task 43 changed this test: the studio no longer makes a copy before its first page (it was `backup.attempt(*copies)`
    in the start). The schedule it starts makes it, about a minute after the start."""
    assert backup.CHECK_EVERY <= 3600 and 30 <= backup.FIRST_WAIT <= 120
    main = (ROOT / "backend" / "scene" / "main.py").read_text(encoding="utf-8")
    assert "backup.run_forever(" in main and "first_wait=settings.backup_first_wait" in main
    assert "backup.attempt(" not in main and "backup.make(" not in main   # no copy before the first page


def test_the_files_copied_with_the_backups_include_the_kits_uploads(client):
    """The kit's uploads are kept in assets/<user id>/ (api/kit.py): that folder is one the backup copies."""
    state = client.app.state
    assert state.backup_files["assets"] == state.assets_dir
    assert state.backup_files["outputs"] == state.output_dir
    assert state.backup_files["motion"] == state.storage_dir / "motion"   # motion projects and film pages (pages.root)


def test_the_consoles_system_section_carries_every_check(client):
    from test_api import console, register
    register(client)
    checks = console(client).get("/api/admin/system").json()["checks"]
    assert {"database", "model", "programs", "disk", "backup", "langfuse"} <= set(checks) and "render" not in checks


# ---------------------------------------------------------------- Docker

def test_the_compose_stack_is_its_own_project_on_ports_that_can_move_and_its_logs_rotate():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert re.search(r"(?m)^name: scene-docker$", compose)                 # never mixed with the langfuse project
    block = compose.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    services = re.findall(r"(?m)^  ([a-z]+):$", block)
    assert services == ["db", "migrate", "app"]
    assert compose.count("logging: *logging") == len(services)
    assert 'max-size: "10m"' in compose and 'max-file: "5"' in compose
    for port in ("SCENE_DOCKER_PORT:-8080", "SCENE_DOCKER_CONSOLE_PORT:-8090"):
        assert "127.0.0.1:${%s}:${%s}" % (port, port) in compose
    assert "SCENE_PORT: ${SCENE_DOCKER_PORT:-8080}" in compose
    assert not re.search(r'"(127\.0\.0\.1:)?\d+:\d+"', compose)            # no port fixed in place


def test_the_zoro_stack_publishes_nothing_beyond_its_bind_addresses_and_keeps_its_secrets_in_its_env_file():
    """deploy/zoro: Docker-published ports bypass ufw, so each is on SCENE_BIND / SCENE_CONSOLE_BIND (127.0.0.1 unless
    set); the database is never published; every password and the vault key come from deploy/zoro/.env; backups are
    on; the first account is never made through the sign-in page (scene.manage create-admin makes it)."""
    compose = (ROOT / "deploy" / "zoro" / "docker-compose.yml").read_text(encoding="utf-8")
    block = compose.split("\nservices:\n", 1)[1].split("\nnetworks:\n", 1)[0]
    services = dict(re.findall(r"(?ms)^  ([a-z]+):\n(.*?)(?=^  [a-z]+:\n|\Z)", block))
    assert list(services) == ["db", "migrate", "app"]
    assert "ports:" not in services["db"] and "ports:" not in services["migrate"]
    published = re.findall(r'(?m)^      - "(.+)"$', services["app"].split("ports:", 1)[1].split("volumes:", 1)[0])
    assert published == ["${SCENE_BIND:-127.0.0.1}:${SCENE_STUDIO_PORT:-8080}:${SCENE_STUDIO_PORT:-8080}",
                         "${SCENE_CONSOLE_BIND:-127.0.0.1}:${SCENE_CONSOLE_PORT:-8090}:${SCENE_CONSOLE_PORT:-8090}"]
    assert "0.0.0.0" not in compose
    for secret in ("POSTGRES_PASSWORD", "SCENE_OWNER_PASSWORD", "SCENE_APP_PASSWORD", "SCENE_SECRET_KEY"):
        assert "${%s:?" % secret in compose, secret                         # no default: missing stops compose
    values = re.findall(r"(?m)^\s+\w*PASSWORD\w*: (.*)$", compose)
    assert len(values) == 3 and all(value.startswith("${") for value in values), values
    for setting in ('SCENE_BACKUP_DATABASE: "true"', 'SCENE_FIRST_ACCOUNT_LOCAL: "true"', "SCENE_OUTPUT_DIR: /outputs",
                    "SCENE_BACKUP_DIR: /backups"):
        assert setting in compose, setting
    assert compose.count("restart: unless-stopped") == 2 and compose.count("logging: *logging") == 3
    assert "external: true" in compose.split("\nnetworks:\n", 1)[1]
    example = (ROOT / "deploy" / "zoro" / ".env.example").read_text(encoding="utf-8")
    for line in example.splitlines():
        if re.match(r"(POSTGRES|SCENE_OWNER|SCENE_APP)_PASSWORD=|SCENE_SECRET_KEY=", line):
            assert line.split("=", 1)[1].startswith("<"), line              # placeholders only


def test_the_image_has_hyperframes_with_its_chrome_and_node():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"(?m)^FROM node:\S+ AS motion$", dockerfile)
    assert "npm ci" in dockerfile.split("AS motion", 1)[1].split("FROM ", 1)[0]
    assert "hyperframes.mjs browser ensure" in dockerfile
    assert "HYPERFRAMES_BROWSER_PATH=/opt/hyperframes/chrome-headless-shell" in dockerfile
    for copied in ("COPY --from=motion /usr/local/bin/node", "COPY --from=motion /app/motion motion",
                   "COPY --from=motion /opt/hyperframes /opt/hyperframes", "COPY apps/web/public/fonts"):
        assert copied in dockerfile, copied
    assert "chown scene /data /app/motion/.fonts" in dockerfile              # the one folder HyperFrames writes in
    assert str(motion.FONT.relative_to(ROOT)).replace(os.sep, "/").startswith("apps/web/public/fonts")


# ---------------------------------------------------------------- the start scripts

def test_the_start_scripts_rebuild_what_a_pull_changed_and_fetch_hyperframes_chrome():
    bat = (ROOT / "scripts" / "start.bat").read_text(encoding="utf-8")
    sh = (ROOT / "scripts" / "start.sh").read_text(encoding="utf-8")
    for script in (bat, sh):
        assert "start.stale.mjs packages" in script
        assert "stale.mjs" in script and "browser ensure" in script and "PYTHONUNBUFFERED=1" in script
        assert "apps/mobile" not in script
    assert (ROOT / "scripts" / "start.stale.mjs").is_file()


def test_the_stale_check_says_when_the_packages_are_due(tmp_path):
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "start.stale.mjs", tmp_path / "scripts")

    def due(what):
        return subprocess.run([node, str(tmp_path / "scripts" / "start.stale.mjs"), what], timeout=30).returncode == 0
    assert due("packages")                                # nothing installed
    for path in ("package.json", "package-lock.json", "packages/shared/src/x.ts"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("{}")
    later = 2_000_000_000
    for path, when in (("node_modules/.package-lock.json", later),):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("{}")
        os.utime(tmp_path / path, (when, when))
    assert not due("packages")                        # installed after every change
    os.utime(tmp_path / "package-lock.json", (later + 10, later + 10))       # a pull brought a new dependency
    os.utime(tmp_path / "packages/shared/src/x.ts", (later + 10, later + 10))
    assert due("packages")
    assert subprocess.run([node, str(tmp_path / "scripts" / "start.stale.mjs")], timeout=30,
                          capture_output=True).returncode == 2


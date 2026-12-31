"""Application settings: defaults, then config.json in the project root, then SCENE_* environment variables."""

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    # The model the agent uses unless the user picks another: Pro's (Opus 5.5); empty = the first one. Full ids, never the
    # short names "opus" and "sonnet": to Claude Code those mean the newest of the family, which changes with an update.
    agent_model: str = "claude-opus-5-5"
    # The agent's models are Anthropic's Claude, and only Claude, through Claude Code. Offered as "claude/<name>" in the
    # model picker.
    claude_models: str = "claude-opus-5-5, claude-opus-5-6, claude-sonnet-5-5, haiku, claude-haiku-4-5, claude-sonnet-5, claude-opus-5, claude-opus-4-8, claude-opus-4-7, claude-opus-4-6"   # the models to offer, as Claude Code names them
    claude_fast_model: str = "haiku"   # one of claude_models for the small jobs (captions, notes, checks); empty = the one in use
    # Models kept out of the composer's picker, comma separated: a Claude one by its claude_models name ("haiku": it
    # still does the small jobs as claude_fast_model), a ChatGPT one as "chatgpt/<model>"
    hidden_models: str = ""
    # The console's Join (admin_join.py): the Studio admin emails, comma separated, that may join any organization and
    # its projects as a listed member. Empty: nobody.
    org_join_emails: str = ""
    # The model that writes motion projects' pages (agent.builder), one of claude_models ("claude-opus-5-5"); empty = the
    # strongest offered (the first Opus). The user pays for its tokens: a cheaper one ("claude-sonnet-5-5") writes for
    # less, and less well.
    claude_motion_model: str = ""
    claude_timeout: int = 600     # seconds one call to Claude may take
    claude_context: int = 1000000   # tokens of context the Claude models have; a session is compacted at 90% of it
    # How the studio reaches Claude Code (claude_connection.py), set in the admin console's Servers & APIs, which then
    # wins over config.json; SCENE_* environment variables win over both. "this_pc": the `claude` on this PC runs here
    # with the account it is signed in with (a personal subscription: sign-up closed, the agent for admins). "api_key":
    # the same `claude` with anthropic_api_key.
    claude_connection: str = "this_pc"
    anthropic_api_key: str = ""
    host: str = "0.0.0.0"
    port: int = 8080
    # The admin console is a site of its own, on its own port, with its own sign-in. It listens only where console_host
    # says: 127.0.0.1 is this machine alone; a Tailscale address (100.x.y.z) lets your other machines in; several, comma-separated,
    # listen on each ("127.0.0.1,100.x.y.z"). Never point a public tunnel at it. console_port 0 turns it off.
    console_host: str = "127.0.0.1"
    console_port: int = 8090
    console_url: str = ""         # the console's address as an admin's browser reaches it, for the studio's link; empty = this host, console_port
    # The studio's address on the internet (https://studio.example.com), for the links people copy and send. Empty = the
    # address the browser opened the studio at (a link copied on this PC then names localhost).
    public_url: str = ""
    # The address(es) this machine reaches the web from (its router's public IP), comma-separated: a website capture never
    # goes there (capture.py). Empty = learned once from a public "what is my address" service and kept six hours.
    public_ip: str = ""
    console_hours: int = 12       # how long a sign-in to the console lasts
    share_days: int = 30          # how long a share link opens its item without signing in; 0 turns share links off
    storage_dir: str = "storage"
    # PostgreSQL, the only database, as postgresql://<account>:<password>@localhost:5432/scene: the account the app works
    # as, which only reads and writes rows. The owner account makes and changes the tables, through the migrations
    # (scripts/migrate.py), never when the app starts.
    database_url: str = ""
    database_owner_url: str = ""
    database_pool_size: int = 10     # connections the app keeps open at most (and threads that wait on them)
    # A database call that blocks the event loop (db.py): "warn" says where, once per place; "raise" refuses it (the
    # tests); "off" says nothing.
    database_loop_guard: str = "warn"
    # The studio's time zone: what a "day" is in the console's charts and the analytics, whatever the database server's
    # or the machine's own is. An IANA name.
    time_zone: str = "Asia/Kolkata"
    output_dir: str = ""          # where finished images and videos are kept; empty = "outputs" inside storage_dir
    # Where the media are kept (storage.py): "local", the folders on this PC, is the only choice. Any other value stops
    # the studio at start-up.
    storage_backend: str = "local"
    # Redis, for what several app processes share (shared.py): caches, live messages, rate limits. Empty = off, one
    # process, as always. For example redis://127.0.0.1:6379/0.
    redis_url: str = ""
    log_format: str = ""          # "json": each line the app writes as a JSON object (logs.py), for a log store
    # Search by meaning (semantic.py; needs pgvector and migration 0011's table): off by default. The vectors come from
    # an embedding API: "voyage" (Voyage AI, embedding_api_key) or "azure_openai" (embedding_endpoint, the deployment in
    # embedding_model, embedding_api_key).
    semantic_search: bool = False
    embedding_provider: str = "voyage"
    embedding_api_key: str = ""
    embedding_endpoint: str = ""
    embedding_model: str = ""
    backup_dir: str = ""          # where the daily copies of the database go; empty = "backups" inside storage_dir
    backup_keep: int = 14         # how many days of copies are kept; 0 = no backups
    # Which copies are made: the database's (pg_dump) and the media files'.
    backup_database: bool = True
    backup_files: bool = True
    # Seconds after the start before the first look at the backups (backup.FIRST_WAIT): the first pages go first.
    backup_first_wait: float = 60
    # A weekly test that the newest database copy restores: it is loaded into a scratch database made with this account
    # (one that may CREATE DATABASE, on the same server) and its rows counted. Empty = the test does not run.
    restore_test_url: str = ""
    # How many days of the agent's records are kept in the database (claude_events, agent_calls): older ones go, each
    # month, into compressed files in the backup folder (retention.py). 0 = keep everything. The audit log is never touched.
    retention_days: int = 0
    # Recently deleted (trash.py, Task 55): how many days a deleted item, project or module can be restored before the
    # daily pass deletes it for good.
    trash_days: int = 30
    config_file: str = ""         # the config.json these settings were read from, so it is backed up too
    # The key the secrets kept in the database are encrypted with (vault.py), made on first start. SCENE_SECRET_KEY, when
    # set, is used instead. Keep a copy of it apart from the backups: they can't be read without it.
    secret_key_file: str = "secret.key"
    # The web app the studio and the admin console serve: apps/web, built by `npm run build -w apps/web` into web_dist_dir
    # (dist/studio/ and dist/console/). An older config.json may still say "web_app" or "frontend_dir": they are ignored.
    web_dist_dir: str = "apps/web/dist"
    # The folder of the studio's skills (skills.FOLDER); empty = backend/scene/skills. A test studio gives a copy of its
    # own (apps/web/tests/support/studio.mjs), so publishing a skill in a test never writes into the real folder.
    skills_dir: str = ""
    node_path: str = ""           # the Node.js program that renders motion graphics; empty = the one that is installed
    default_workflow: str = ""
    # Who may make an account, after the first (the admin, made on this machine). Closed until an admin opens it, here or
    # in the admin console's Settings (which then wins): a fresh installation on the internet never lets strangers in
    # by accident. signup_invite: when set, an open sign-up also asks for this code, so only people given it get in.
    # A new account gets no credits (8-organization-credits-only.md): credits belong to organizations.
    allow_signup: bool = False
    signup_invite: str = ""
    first_account_local: bool = True   # the first account (the admin) can only be made from the machine the app runs on
    session_days: int = 30
    # A Studio sign-in ends after this many minutes with no person at the keyboard (Task 36): no mouse, key, scroll or
    # touch in any Studio tab; background requests don't count. 0 = never. Not the console's sign-in, nor "view as".
    idle_minutes: int = 120
    secure_cookies: bool = False  # set true when the app is served over https
    signups_per_day: int = 3      # new accounts one visitor address may make in a day, against abuse; 0 = no limit
    # Bug reports (bug_reports.py) go to a Slack channel through a Slack app's bot token (xoxb-..., a secret: scene.env
    # only) and the channel's id (C0123456789). With either one empty, reports are kept and wait until both are set.
    slack_bot_token: str = ""
    slack_bug_channel: str = ""

    def path(self, name):
        path = Path(getattr(self, name)).expanduser()
        return path if path.is_absolute() else ROOT / path


# Settings that hold a password or a key: they belong in the environment (SCENE_*, an env file),
# not in config.json. One there is still read, for one more release, with a warning at start.
SECRETS = ("database_url", "database_owner_url", "restore_test_url", "redis_url", "embedding_api_key", "anthropic_api_key",
           "slack_bot_token")

# Settings an older studio had and this one no longer reads: the Azure Blob storage (removed 2026-11-21) and the tools
# On this PC (removed 2026-12-19). One still set is ignored, with a warning at start, so a stale config.json or scene.env
# never stops the studio.
RETIRED = ("azure_storage_connection_string", "azure_storage_account_url", "azure_storage_container", "storage_sas_minutes",
           "local_tools", "local_tools_python",
           "signup_credits")   # since Task 5 a new account gets no credits: a value left in config.json gives nothing


def read_env_file(path):
    """KEY=VALUE lines (# for a comment): what an env file next to config.json, or SCENE_ENV_FILE, holds."""
    found = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            found[key.strip()] = value.strip().strip('"').strip("'")
    return found


def load_settings(config_file=None):
    settings = Settings()
    config_file = Path(config_file or os.environ.get("SCENE_CONFIG") or ROOT / "config.json")
    saved = json.loads(config_file.read_text(encoding="utf-8")) if config_file.is_file() else {}
    env_file = Path(os.environ.get("SCENE_ENV_FILE") or config_file.with_name("scene.env"))
    environment = {**(read_env_file(env_file) if env_file.is_file() else {}), **os.environ}   # the real environment wins
    settings.warnings = []
    settings.from_environment = set()   # the settings an environment variable gave: the console can't change those
    for field in fields(Settings):
        if "SCENE_" + field.name.upper() in environment:
            settings.from_environment.add(field.name)
        value = environment.get("SCENE_" + field.name.upper(), saved.get(field.name))
        if field.name in SECRETS and saved.get(field.name) and "SCENE_" + field.name.upper() not in environment:
            settings.warnings.append(
                "config.json holds {0}, a password or a key: move it to the environment variable SCENE_{1} (or to {2}); "
                "config.json's will not be read after the next release.".format(field.name, field.name.upper(), env_file))
        if value is None:
            continue
        if field.type is bool and isinstance(value, str):
            value = value.lower() in ("1", "true", "yes", "on")
        setattr(settings, field.name, field.type(value))
    for name in RETIRED:
        if name in saved or "SCENE_" + name.upper() in environment:
            settings.warnings.append("{} is set but no longer read: remove it from config.json or the environment.".format(name))
    settings.config_file = str(config_file) if config_file.is_file() else ""
    return settings

"""A studio for the evals, as the tests make one (tests/conftest.py): an emptied test database, the tests' fake Scene
provider for its models (tests/studio_models.py), and Claude either played by the case's recorded answers (replay) or the
real Claude Code (live)."""

import contextlib
import importlib.util
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
TESTS = BACKEND / "tests"


def test_support():
    """tests/conftest.py, loaded once under a name of its own: the test database's checks (never `scene`, one run at a
    time), empty_postgres, the built web app, with_claude and chat_session. Needs SCENE_TEST_DATABASE_URL."""
    mine = (TESTS / "conftest.py").resolve()
    found = next((m for m in list(sys.modules.values())   # under pytest, the conftest it loaded: one lock on the database
                  if getattr(m, "__file__", None) and Path(m.__file__).resolve() == mine), None)
    if found is None:
        sys.path.insert(0, str(BACKEND))
        if str(TESTS) not in sys.path:   # conftest imports the tests' own helpers (fake_models, studio_models)
            sys.path.insert(0, str(TESTS))
        spec =importlib.util.spec_from_file_location("scene_test_support", TESTS / "conftest.py")
        found = importlib.util.module_from_spec(spec)
        sys.modules["scene_test_support"] = found
        spec.loader.exec_module(found)
    return found


# Live: the turn's model, and the small one the studio uses for its small jobs (the skill pick, captions), as the
# studio's own settings have them (config.Settings: claude_fast_model "haiku", which claude_models lists).
LIVE_MODELS = "claude-sonnet-5-5, haiku"
LIVE_FAST = "haiku"


class NotReady(RuntimeError):
    """A live run that cannot reach Claude as the studio would: stopped before any call, with 0 tokens."""


def run_for(client, user_id):
    """Live: work with no chat behind it (a review, the creative judge, the skill pick outside a request) runs for the
    eval's own user, as it would in a request of theirs (claude.PICK with the user as its caller; claude_accounts.for_work).
    Without it such work has no caller and only an API key would do: "The agent isn't set up for your account yet"."""
    from scene import claude, claude_accounts
    from scene.db import as_everyone, offload
    db, settings = client.app.state.db, client.app.state.settings
    with as_everyone():
        row = db.one("SELECT id, role FROM users WHERE id = ?", (int(user_id),))
    caller = {"id": row["id"], "role": row["role"]}

    async def pick_account():
        return await offload(claude_accounts.for_work, db, settings, claude.CALLER.get() or caller)
    claude.PICK = pick_account
    return caller


def preflight(client, user_id):
    """Live: before the first real Claude call, what would stop it, in words ("" when nothing): an account the eval's
    user may run on, for a chat and for work with no chat; a small model for the skill pick and the small jobs. Spends
    no tokens."""
    from scene import claude_accounts
    from scene.db import as_everyone
    db, settings, agent = client.app.state.db, client.app.state.settings, client.app.state.agent
    with as_everyone():
        row = db.one("SELECT id, role FROM users WHERE id = ?", (int(user_id),))
    user = {"id": row["id"], "role": row["role"]}
    chat, _ = claude_accounts.for_chat(db, settings, user)
    if chat.get("refused"):
        return "no Claude account for a chat of the eval's user: {}".format(chat["refused"])
    work = claude_accounts.for_work(db, settings, user)
    if work.get("refused"):
        return "no Claude account for work with no chat (reviews, the judge): {}".format(work["refused"])
    if not agent.cheapest(None):
        return "there is no small Claude model (claude_fast_model) for the skill pick"
    return ""


@contextlib.contextmanager
def studio(folder, live=False):
    """A TestClient of the app on an emptied test database. live: Claude Code on this machine answers (claude_models
    as the studio's default); otherwise the agent's model is the tests' Claude, whose answers each case plays."""
    from fastapi.testclient import TestClient
    from scene.config import Settings
    from scene.main import create_app
    from scene import claude
    support = test_support()
    support.empty_postgres()
    web = folder / "web"
    if not web.exists():
        support.built(web)
    # As the tests' studio (conftest.client): replay reaches Claude by an API key it never uses; live, Claude Code here.
    connection = {} if live else {"claude_connection": "api_key"}
    settings = Settings(database_url=support.POSTGRES, database_loop_guard=support.LOOP_GUARD,
                        claude_models=LIVE_MODELS if live else "off", claude_fast_model=LIVE_FAST if live else "haiku",
                        storage_dir=str(folder / "storage"),
                        allow_signup=True, first_account_local=False, web_dist_dir=str(web), **connection)
    real, picked = claude.converse, claude.PICK
    # As the tests' funded_orgs (conftest): an organization made here may use every model (new ones start on ComfyUI
    # models only since Task 34, which would lock the fake provider's models) and has credits for its plans.
    from scene import orgs
    from scene.db import as_everyone
    made = orgs.create

    def create(db, user, name):
        org = made(db, user, name)
        with db.transaction(), as_everyone():
            db.run("UPDATE organizations SET model_source = 'both', credits = credits + ? WHERE id = ?",
                   (support.TEST_ORG_CREDITS, org["id"]))
        return dict(org, model_source="both", credits=org["credits"] + support.TEST_ORG_CREDITS)
    orgs.create = create
    try:
        with TestClient(create_app(settings)) as client:
            # The models: the tests' fake model provider (tests/studio_models.py).
            import studio_models
            client.provider = studio_models.install(client.app.state)
            if not live:
                support.with_claude(client.app.state.agent)
                claude.converse = support.chat_session(client.app.state.agent)
            yield client
    finally:
        orgs.create = made
        claude.converse, claude.PICK = real, picked

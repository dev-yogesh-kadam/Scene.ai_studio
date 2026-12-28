"""Task 17 (docs/tasks/2026-12-25/14-agent-modes.md): the agent's modes Lite, Pro and Ultra; no Fable; everyone starts
on Pro. The model list, the fallback for a model that is not offered, the efforts and prices of every offered model, the
strongest model staying Opus 5.5, and scripts/reset_agent_modes.py."""

import asyncio
import importlib.util
import json
import socket
import threading
import time
from pathlib import Path

import pytest

from scene import claude, credits
from scene.agent import Agent
from scene.config import ROOT, Settings

NEW_LIST = ["claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-5", "haiku", "claude-haiku-4-5", "claude-sonnet-5",
            "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6"]
MODES = {"lite": ("claude/claude-sonnet-5-5", "medium"), "pro": ("claude/claude-opus-5-5", "medium"),
         "ultra": ("claude/claude-opus-5-6", "high")}
ALL = list(claude.LEVELS)
# (levels, default effort) and Anthropic's prices (input, output, cache read, 1-hour cache write) of each offered model
EXPECTED = {
    "claude-opus-5-5": ((ALL, "medium"), (4, 20, 0.20, 8)),
    "claude-opus-5-6": ((ALL, "medium"), (4, 20, 0.20, 8)),
    "claude-sonnet-5-5": ((ALL, "high"), (2, 10, 0.10, 4)),   # Task 9: cache read $0.10 (platform.claude.com, 26 Dec)
    "haiku": ((ALL, "medium"), (0.10, 0.50, 0.01, 0.20)),
    "claude-haiku-4-5": (([], None), (1, 5, 0.10, 2)),
    "claude-sonnet-5": ((ALL, "high"), (2, 10, 0.20, 4)),
    "claude-opus-5": ((ALL, "high"), (5, 25, 0.50, 10)),
    "claude-opus-4-8": ((ALL, "high"), (5, 25, 0.50, 10)),
    "claude-opus-4-7": ((ALL, "high"), (5, 25, 0.50, 10)),
    "claude-opus-4-6": ((["low", "medium", "high", "max"], "high"), (5, 25, 0.50, 10)),
}


def names(text):
    return [m.strip() for m in text.split(",") if m.strip()]


def studio_brain():
    """The agent as main.py makes it from the default settings."""
    s = Settings()
    return Agent(s.agent_model, services=[claude.service(s.claude_models, 60, s.claude_fast_model, Path(ROOT) / "storage" / "x")])


def test_the_model_list_has_no_fable_and_full_ids_in_order():
    s = Settings()
    example = json.loads((Path(ROOT) / "config.example.json").read_text(encoding="utf-8"))
    for listed, default in ((s.claude_models, s.agent_model), (example["claude_models"], example["agent_model"])):
        assert names(listed) == NEW_LIST and default == "claude-opus-5-5"
        assert not any(w in listed.lower() for w in ("fable", "mythos"))
        assert "opus" not in names(listed) and "sonnet" not in names(listed)   # short names change with Claude Code
    assert set(EXPECTED) == set(NEW_LIST)
    assert all(m in ("claude/" + n for n in NEW_LIST) for m, _ in MODES.values())   # each mode's model is offered


def test_a_model_not_offered_falls_back_to_pros():
    brain = studio_brain()
    run = asyncio.run
    assert run(brain.pick_model()) == "claude/claude-opus-5-5"
    for gone in ("claude/claude-fable-5-2", "claude-fable-5-2", "claude/claude-fable-5-1", "claude/claude-mythos-5",
                 "claude/opus", "claude/sonnet", "gemini/flash"):
        assert run(brain.pick_model(gone)) == "claude/claude-opus-5-5", gone
    for mode, (model, _) in MODES.items():
        assert run(brain.pick_model(model)) == model, mode


def test_every_offered_model_has_its_efforts_and_prices():
    for name, (effort, prices) in EXPECTED.items():
        assert claude.efforts("claude/" + name) == effort, name
        assert credits.Credits.token_prices("claude/" + name) == prices, name
    assert credits.Credits.token_prices("claude/claude-opus-5-6") != credits.Credits.token_prices("claude/claude-opus-5")


def test_each_mode_sends_its_own_effort():
    """Lite's medium is sent with it, not left to Sonnet 5.5's default (high); Ultra's high to Opus 5.6's (medium)."""
    for mode, (model, effort) in MODES.items():
        assert claude.chosen_effort(model, effort) == effort, mode
    assert claude.efforts("claude/claude-sonnet-5-5")[1] == "high" and claude.efforts("claude/claude-opus-5-6")[1] == "medium"
    for level in claude.LEVELS:   # Opus 5.6 takes every level
        assert claude.chosen_effort("claude/claude-opus-5-6", level) == level


def test_old_records_keep_a_price_an_effort_and_a_name():
    """Chats, traces and credit records written before: Fable, claude/opus, claude/sonnet."""
    price = credits.Credits.token_prices
    # Task 9: plain "sonnet" is Sonnet 5.5, cache read $0.10; Fable 5.2 has its own price (it was charged as 5.1)
    assert price("claude/opus") == (4, 20, 0.20, 8) and price("claude/sonnet") == (2, 10, 0.10, 4)
    assert price("claude/claude-fable-5-1") == (10, 50, 0.25, 20) and price("claude/claude-fable-5-2") == (8, 40, 0.20, 16)
    assert claude.efforts("claude/opus") == (ALL, "medium") and claude.efforts("claude/claude-fable-5-2") == (ALL, "high")
    assert [claude.label(m) for m in ("claude/opus", "claude/sonnet", "claude/claude-fable-5-2", "claude/haiku")] == \
        ["Opus", "Sonnet", "Fable 5.2", "Haiku"]
    assert [claude.label("claude/" + m) for m in NEW_LIST] == ["Opus 5.5", "Opus 5.6", "Sonnet 5.5", "Haiku", "Haiku 4.5",
                                                                "Sonnet 5", "Opus 5", "Opus 4.8", "Opus 4.7", "Opus 4.6"]
    assert claude.label("claude/claude-haiku-4-5-20251001") == "Haiku 4.5" and claude.label("") == "" and claude.label(None) == ""


def test_the_strongest_model_stays_opus_5_5_in_every_mode():
    """Motion pages and second opinions are written by stronger(): the first Opus in the list, Opus 5.5, whichever
    mode the person is in. A change of the list's order must not change it unseen."""
    brain = studio_brain()
    for model, _ in [*MODES.values(), (None, None), ("claude/claude-fable-5-2", None)]:
        assert asyncio.run(brain.stronger(model)) == "claude/claude-opus-5-5"
        assert asyncio.run(brain.builder(model)) == "claude/claude-opus-5-5"


# scripts/reset_agent_modes.py

def script():
    spec = importlib.util.spec_from_file_location("reset_agent_modes", Path(ROOT) / "scripts" / "reset_agent_modes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def people(db):
    """Four people: one on Opus by its old short name, one with only an effort, one already on the default, one with no
    row. Returns their ids."""
    ids = [db.run("INSERT INTO users (email, name, password_hash, created) VALUES (?, ?, 'x', ?)",
                  ("p{}@a.b".format(n), "P{}".format(n), time.time())) for n in range(4)]
    a, b, c, d = ids
    db.set_setting("agent_prefs.{}".format(a), json.dumps({"model": "claude/opus", "effort": {"claude/opus": "high"},
                                                           "permission": "all", "explain": {"tab1": True}}))
    db.set_setting("agent_prefs.{}".format(b), json.dumps({"model": None, "effort": {"claude/claude-sonnet-5-5": "low"},
                                                           "permission": "videos"}))
    db.set_setting("agent_prefs.{}".format(c), json.dumps({"model": None, "effort": {}, "permission": "always"}))
    db.set_setting("agent_retry_once.{}".format(a), "1")
    return ids


def prefs(db, uid):
    found = db.setting("agent_prefs.{}".format(uid))
    return None if found is None else json.loads(found)


def test_the_reset_script_dry_run_apply_second_apply_and_restore(database, tmp_path):
    db, reset = database, script()
    ids = people(db)
    a, b, c, d = ids
    before = {uid: prefs(db, uid) for uid in ids}

    found = reset.survey(db)   # dry run: who would change, nothing written
    assert found["people"] == 4 and found["rows"] == 3 and sorted(found["change"]) == [a, b]
    assert {uid: prefs(db, uid) for uid in ids} == before and reset.done(db) is None

    moved = reset.apply(db, tmp_path / "backups")
    assert moved["moved"] == 2
    backup = json.loads(Path(moved["backup"]).read_text(encoding="utf-8"))["people"]
    assert backup == {str(a): {"model": "claude/opus", "effort": {"claude/opus": "high"}},
                      str(b): {"model": None, "effort": {"claude/claude-sonnet-5-5": "low"}}}
    assert prefs(db, a) == {"model": None, "effort": {}, "permission": "all", "explain": {"tab1": True}}   # the rest stays
    assert prefs(db, b) == {"model": None, "effort": {}, "permission": "videos"}
    assert prefs(db, c) == before[c] and prefs(db, d) is None   # nothing to change: untouched, no row made
    assert db.setting("agent_retry_once.{}".format(a)) == "1"
    assert reset.survey(db)["change"] == {}

    with pytest.raises(RuntimeError, match="Already done"):   # a second --apply stops and changes nothing
        reset.apply(db, tmp_path / "backups")
    assert len(list((tmp_path / "backups").iterdir())) == 1

    db.set_setting("agent_prefs.{}".format(b), json.dumps({"model": "claude/claude-opus-5-6", "effort": {"claude/claude-opus-5-6": "high"},
                                                           "permission": "videos"}))   # b chose Ultra since
    back = reset.restore(db, moved["backup"])
    assert back == {"restored": [a], "kept": [b], "gone": []}
    assert prefs(db, a) == before[a]
    assert prefs(db, b)["model"] == "claude/claude-opus-5-6" and prefs(db, d) is None
    assert reset.done(db)["restored_from"] == moved["backup"]


def test_the_reset_script_on_the_command_line(database, tmp_path, capsys, monkeypatch):
    db, reset = database, script()
    people(db)
    from conftest import POSTGRES
    monkeypatch.setattr(reset, "_open", lambda url: reset.scene_db.Database(POSTGRES, seed=False))
    monkeypatch.setattr(reset, "studio_running", lambda port: False)   # Studio stopped (its refusal: the test below)
    folder = str(tmp_path / "b")

    assert reset.main([]) == 0
    said = capsys.readouterr().out
    assert "People: 4; with agent settings: 3; would change: 2" in said and "Dry run: nothing changed" in said
    assert "model claude/opus, effort claude/opus high" in said

    assert reset.main(["--apply", "--backup-dir", folder]) == 0
    said = capsys.readouterr().out
    assert "Moved 2 people to Pro" in said and "Backup of the old values: " + folder in said

    assert reset.main(["--apply", "--backup-dir", folder]) == 1
    assert "Already done on" in capsys.readouterr().out
    assert reset.main([]) == 0
    assert "would change: 0" in capsys.readouterr().out

    backup = next(Path(folder).iterdir())
    assert reset.main(["--restore", str(backup)]) == 0
    said = capsys.readouterr().out
    assert "Restored 2 people" in said and "Skipped 0 no longer in users: none" in said


def test_the_reset_script_refuses_while_studio_answers_on_its_port(database, tmp_path, capsys, monkeypatch):
    db, reset = database, script()
    people(db)
    from conftest import POSTGRES
    monkeypatch.setattr(reset, "_open", lambda url: reset.scene_db.Database(POSTGRES, seed=False))
    folder, backup = tmp_path / "b", tmp_path / "old.json"
    backup.write_text(json.dumps({"people": {}}), encoding="utf-8")
    studio = socket.socket()
    studio.bind(("127.0.0.1", 0))
    studio.listen()
    port = studio.getsockname()[1]
    try:
        assert reset.studio_running(port)
        assert reset.main(["--apply", "--backup-dir", str(folder), "--port", str(port)]) == 2
        assert "Studio is running" in capsys.readouterr().out
        assert reset.main(["--restore", str(backup), "--port", str(port)]) == 2
        assert "Stop Studio first" in capsys.readouterr().out
        assert reset.done(db) is None and not folder.exists() and reset.survey(db)["change"]   # nothing changed
        assert reset.main(["--port", str(port)]) == 0   # a dry run writes nothing: it runs anyway
    finally:
        studio.close()
    assert not reset.studio_running(port)
    assert reset.main(["--apply", "--backup-dir", str(folder), "--port", str(port)]) == 0   # stopped: it goes ahead
    assert reset.done(db) is not None


def test_two_applies_at_once_the_second_waits_and_refuses(database, tmp_path):
    """The first --apply holds the script's lock from before it reads the marker; the second, started in the middle of
    it, waits, then finds the marker and changes nothing."""
    db, reset = database, script()
    people(db)
    from conftest import POSTGRES
    other = reset.scene_db.Database(POSTGRES, seed=False)
    inside, go_on, real_rows = threading.Event(), threading.Event(), reset._rows

    def rows(db_, lock=False):
        if threading.current_thread().name == "first":
            inside.set()
            assert go_on.wait(10)
        return real_rows(db_, lock)
    reset._rows = rows
    outcome = {}

    def run(name, base, where):
        try:
            outcome[name] = base and reset.apply(base, where)
        except RuntimeError as error:
            outcome[name] = error
    first = threading.Thread(target=run, args=("first", db, tmp_path / "one"), name="first")
    second = threading.Thread(target=run, args=("second", other, tmp_path / "two"), name="second")
    try:
        first.start()
        assert inside.wait(10)
        second.start()
        second.join(1.0)
        assert second.is_alive()   # waiting for the first one's lock, the marker not read yet
        go_on.set()
        first.join(10)
        second.join(10)
    finally:
        go_on.set()
        reset._rows = real_rows
        other.close()
    assert outcome["first"]["moved"] == 2
    assert isinstance(outcome["second"], RuntimeError) and "Already done" in str(outcome["second"])
    assert not (tmp_path / "two").exists()


def test_restore_skips_people_no_longer_in_users(database, tmp_path, capsys, monkeypatch):
    db, reset = database, script()
    a, b, c, d = people(db)
    moved = reset.apply(db, tmp_path / "b")
    db.run("DELETE FROM users WHERE id=?", (a,))
    assert reset.restore(db, moved["backup"]) == {"restored": [b], "kept": [], "gone": [a]}
    assert prefs(db, a) == {"model": None, "effort": {}, "permission": "all", "explain": {"tab1": True}}   # not written
    assert prefs(db, b)["effort"] == {"claude/claude-sonnet-5-5": "low"}

    from conftest import POSTGRES
    monkeypatch.setattr(reset, "_open", lambda url: reset.scene_db.Database(POSTGRES, seed=False))
    monkeypatch.setattr(reset, "studio_running", lambda port: False)
    db.set_setting("agent_prefs.{}".format(b), json.dumps({"model": None, "effort": {}, "permission": "videos"}))
    assert reset.main(["--restore", moved["backup"]]) == 0
    said = capsys.readouterr().out
    assert "Restored 1 person: {}".format(b) in said and "Skipped 1 no longer in users: {}".format(a) in said


# The mode button's choice, kept on the server (agent_prefs.<user id> "mode"): Custom with Pro's own model and effort
# still says Custom in another browser.

def test_the_chosen_mode_is_kept_on_the_server_and_a_bad_one_is_refused(client):
    from test_api import ADMIN, register
    register(client)
    assert "mode" not in client.get("/api/agent/preferences").json()   # none chosen: worked out from model and effort
    pro = {"model": "claude/claude-opus-5-5", "effort": {"claude/claude-opus-5-5": "medium"}}
    saved = client.put("/api/agent/preferences", json={**pro, "mode": "custom"}).json()
    assert saved["mode"] == "custom" and saved["model"] == pro["model"]
    client.post("/api/auth/logout")
    client.cookies.clear()   # another browser: nothing of the first one's
    assert client.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 200
    again = client.get("/api/agent/preferences").json()
    assert (again["mode"], again["model"], again["effort"]) == ("custom", pro["model"], pro["effort"])
    for bad in ("fable", "Custom", "", 3, ["pro"], {"mode": "pro"}, True):
        assert client.put("/api/agent/preferences", json={"mode": bad}).status_code == 400, bad
    assert client.get("/api/agent/preferences").json()["mode"] == "custom"   # a refused change changes nothing
    for mode in ("lite", "pro", "ultra"):
        assert client.put("/api/agent/preferences", json={"mode": mode}).json()["mode"] == mode
    client.put("/api/agent/preferences", json={"permission": "videos"})   # other fields leave it as it is
    assert client.get("/api/agent/preferences").json()["mode"] == "ultra"
    cleared = client.put("/api/agent/preferences", json={"mode": None}).json()
    assert "mode" not in cleared and cleared["permission"] == "videos"


def test_the_reset_script_clears_backs_up_and_restores_the_mode(database, tmp_path):
    db, reset = database, script()
    ids = [db.run("INSERT INTO users (email, name, password_hash, created) VALUES (?, ?, 'x', ?)",
                  ("m{}@a.b".format(n), "M{}".format(n), time.time())) for n in range(3)]
    a, b, c = ids
    # a: Custom on Pro's own model and effort; b: only a mode kept; c: on the default, no mode
    db.set_setting("agent_prefs.{}".format(a), json.dumps({"model": "claude/claude-opus-5-5", "effort": {"claude/claude-opus-5-5": "medium"},
                                                           "mode": "custom", "permission": "all"}))
    db.set_setting("agent_prefs.{}".format(b), json.dumps({"model": None, "effort": {}, "mode": "custom"}))
    db.set_setting("agent_prefs.{}".format(c), json.dumps({"model": None, "effort": {}}))
    before = {uid: prefs(db, uid) for uid in ids}

    assert sorted(reset.survey(db)["change"]) == [a, b]   # a set mode counts as a choice
    moved = reset.apply(db, tmp_path / "backups")
    assert moved["moved"] == 2
    backup = json.loads(Path(moved["backup"]).read_text(encoding="utf-8"))["people"]
    assert backup == {str(a): {"model": "claude/claude-opus-5-5", "effort": {"claude/claude-opus-5-5": "medium"}, "mode": "custom"},
                      str(b): {"model": None, "effort": {}, "mode": "custom"}}
    assert prefs(db, a) == {"model": None, "effort": {}, "permission": "all"}   # the mode is gone: the button says Pro
    assert prefs(db, b) == {"model": None, "effort": {}} and prefs(db, c) == before[c]
    assert reset.survey(db)["change"] == {}

    db.set_setting("agent_prefs.{}".format(b), json.dumps({"model": None, "effort": {}, "mode": "lite"}))   # b chose since
    back = reset.restore(db, moved["backup"])
    assert back == {"restored": [a], "kept": [b], "gone": []}
    assert prefs(db, a) == before[a] and prefs(db, b)["mode"] == "lite"

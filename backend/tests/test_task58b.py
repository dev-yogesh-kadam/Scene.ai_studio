"""Task 58B items 7 and 8 (55-token-use-part-2.md): a free hand in Ad film (skill text, on Task 59's v4, one version),
and soft token targets for each kind of turn (never a stop).

The model is always faked: no paid call is made."""

import pytest

from scene import skills, turn_targets
from test_api import console, register
from test_skills_37b import turn

pytestmark = pytest.mark.usefixtures("in_quick")


def test_ad_film_gives_a_free_hand_in_one_version_with_task_59s_ending():
    found = skills.find("ad-film")
    assert str(found["version"]) == "5"   # Task 60 made it v5 (motion-director), the free hand kept
    text = found["text"]
    assert 'is never invented unless the user leaves the product to you (see "A free hand")' in text
    assert "**A free hand.** When the user leaves the product to you" in text and '"surprise me"' in text
    assert "never a real one and never a real person" in text and "no prices, awards, health claims or promised results" in text
    assert text.index("**A free hand.**") < text.index("If nothing says what the ad is for")
    assert "/ad/motion" in text                                    # Task 59's v4 is the base (its designed ending)


@pytest.mark.parametrize("args,kind", [
    ((True, False, False, False, False), "card_answer"),
    ((False, False, True, False, False), "skill_first"),
    ((False, False, False, True, True), "run_turn"),
    ((False, False, False, False, True), "plan_steps"),
    ((False, True, False, False, False), "greeting"),
])
def test_each_turn_has_its_kind(args, kind):
    assert turn_targets.kind_of(*args) == kind


def test_targets_are_set_in_the_console_and_a_turn_over_its_target_is_marked_never_stopped(client, monkeypatch, tmp_path):
    register(client)
    desk = console(client)
    report = desk.get("/api/admin/agent").json()
    assert report["targets"] == turn_targets.DEFAULTS and "15,000 to 30,000" in report["review_goal"]
    assert len(report["over_target"]) == 7
    saved = desk.put("/api/admin/agent/targets", json={"greeting": 5_000})
    assert saved.status_code == 200 and saved.json()["targets"]["greeting"] == 5_000
    assert desk.put("/api/admin/agent/targets", json={"nope": 5_000}).status_code == 400
    assert desk.put("/api/admin/agent/targets", json={"greeting": 10}).status_code == 400
    db = client.app.state.db
    record = turn_targets.mark(db, tmp_path, "run-1", "greeting", 9_000)
    assert record == {"kind": "greeting", "read": 9_000, "target": 5_000, "over": True}
    assert turn_targets.of_run(tmp_path, "run-1") == record
    assert turn_targets.over_by_day(db, 1)[0]["over"] == 1
    assert not turn_targets.mark(db, tmp_path, "run-2", "greeting", 4_000)["over"]
    plan, _, _ = turn(client, monkeypatch, "hi", main=[{"tool": "finish", "reply": "Hello."}])
    assert plan["reply"] == "Hello." and plan["turn_stats"]["target"]["kind"] == "greeting"   # answered, only marked

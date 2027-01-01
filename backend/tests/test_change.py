"""Task 52A: change one thing on a finished shot (scene/change.py). Each way is chosen for its example and priced; no
paid editor is offered on ComfyUI models only; the old take is kept and the new one is the next take of the same shot;
nothing is made before Approve; the later shots that start from this one are named."""

import json

from scene import aftercare, change, shot_check
from scene.db import as_everyone
from orgs_help import into_quick
from test_agent_review import made
from test_api import register
from test_task50_checks import planned, row
from test_org_models import choose, studio  # noqa: F401 (studio: a fixture)


def test_each_way_is_chosen_for_its_example():
    # 1 "Make the second half faster": an edit, nothing generated
    assert change.pick("timing", "video") == (1, "")
    # 2 "Another voice, same timing": new sound only, when a voice model is here
    assert change.pick("voice", "video", sound=("voice",)) == (2, "")
    assert change.pick("voice", "video", sound=("music",))[0] == 5   # no voice model: made again, and said why
    # 3 "Same shot, at night": a new still, then the clip, when no video editor is usable
    way, why = change.pick("look", "video", picture_editor=True, video_editor=None, seconds=6)
    assert way == 3 and "no video editor" in why
    # 4 "Take the car away": the clip edited by words, a usable editor and the clip within its length
    assert change.pick("look", "video", picture_editor=False, video_editor={"longest": 30}, seconds=6)[0] == 4
    # 5 "She should run, not walk": made again with the parts to keep
    assert change.pick("motion", "video", picture_editor=True, video_editor={"longest": 30}, seconds=6) == (5, "")
    # a picture: way 3 edits the picture itself
    assert change.pick("look", "image", picture_editor=True) == (3, "")


def test_between_a_new_still_and_a_clip_edit_the_cheaper_one_unless_the_movement_must_stay():
    editor = {"longest": 30}
    way, why = change.pick("look", "video", True, editor, 6, {3: 240, 4: 400})
    assert way == 3 and "cheaper" in why and "24 credits" in why and "40 credits" in why
    assert change.pick("look", "video", True, editor, 6, {3: 400, 4: 240})[0] == 4
    assert change.pick("look", "video", True, editor, 6, {3: 240, 4: 400}, keep_motion=True)[0] == 4
    way, why = change.pick("look", "video", True, editor, 45, {3: 240, 4: 100})   # longer than the editor takes
    assert way == 3 and "longer" in why


def user_row(client, user_id):
    with as_everyone():
        return dict(client.app.state.db.one("SELECT * FROM users WHERE id = ?", (user_id,)))


def test_no_paid_editor_is_offered_on_comfyui_models_only_and_nothing_is_made(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    state = client.app.state
    with as_everyone():
        me = dict(state.db.one("SELECT * FROM users ORDER BY id LIMIT 1"))
    item = made(client, me["id"], "Walk")
    with as_everyone():
        state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (film, item))
        jobs = state.db.one("SELECT COUNT(*) AS n FROM jobs")["n"]
    found = client.portal.call(change.editors, state, me, film, 6)
    assert found["video"] == []
    assert all(not e["id"].startswith(("image/@nano", "video/@seedance")) for e in found["picture"])
    changing = {}

    async def again(_row):
        return 300
    said = client.portal.call(change.tool, state, me, film, {"item": item, "touches": "look", "changes": "jacket to red",
                                                            "stays": ["face", "camera"]}, changing, again)
    assert "No video editor can be used here" in said and changing[item]["stays"] == ["face", "camera"]
    assert changing[item]["way"] in (3, 5) and '"change_of": {}'.format(item) in said
    with as_everyone():
        assert state.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == jobs   # priced only: nothing queued, nothing charged
    # an item of another module is not one it may change
    assert "is not a picture or clip" in client.portal.call(change.tool, state, me, film, {"item": 999999, "touches": "look",
                                                                                           "changes": "x"}, {}, again)


def test_only_the_marked_step_carries_the_change_and_the_old_take_stays(client):
    me = register(client)
    item = into_quick(client, made(client, me["id"], "Walk"))
    planned(client, item, continues=None)
    module = row(client, item)["project_id"]
    before = row(client, item)
    steps = [{"name": "Walk, red jacket", "kind": "video", "credits": 300, "time": "about 2 min",
              "proposal": {"change_of": item},
              "settings": {"workflow": "video/@seedance_2_5", "values": {}, "review_refs": [{"asset": 4}]}},
             {"name": "Closing shot", "kind": "video", "credits": 300, "time": "about 2 min", "proposal": {},
              "settings": {"workflow": "video/@seedance_2_5", "values": {}}}]
    changing = {item: {"item": item, "stays": ["face", "camera", "length"], "changes": "jacket to red",
                       "prices": {5: 300}, "later": [], "continues": None}}
    cards = client.portal.call(change.finish, client.app.state, user_row(client, me["id"]), module, changing, steps)
    settings = steps[0]["settings"]
    assert settings["change_of"] == item and "change_of" not in steps[1]["settings"]   # the closing shot is not the change
    assert settings["review_refs"] == [{"id": item}, {"asset": 4}]   # compared with the take it changes first
    assert "face, camera, length" in settings["check"] and "jacket to red" in settings["check"]
    [card] = cards
    assert card["way"] == 5 and card["stays"] == "face, camera, length" and card["changes"] == "jacket to red"
    assert card["how"] == "made again, keeping what stays · 30 credits · about 2 min"   # the marked step's price only
    assert card["warn"] == change.MAY_DIFFER[5]
    assert row(client, item) == before   # the old take is not touched
    # no step marked: no card
    for step in steps:
        step["proposal"] = {}
    assert client.portal.call(change.finish, client.app.state, user_row(client, me["id"]), module, changing,
                              [dict(s, settings={"workflow": "video/@seedance_2_5", "values": {}}) for s in steps]) == []
    # a change's take is checked (a clip too) against the take it changes
    assert aftercare.CHECKED == ("image",)
    new = made(client, me["id"], "Walk 2")
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET project_id = ?, settings = ? WHERE id = ?",
                                (module, json.dumps(dict(settings, change_of=item, shot={"id": "s{}".format(item), "take": 2})), new))
    assert shot_check.comparable(client.app.state, me["id"], module, row(client, new))


def test_take_numbers_are_given_when_queued_never_twice_and_at_most_nine(client):
    me = register(client)
    item = into_quick(client, made(client, me["id"], "Walk"))
    planned(client, item)
    module = row(client, item)["project_id"]
    jobs = client.app.state.jobs

    def queue(**settings):
        job = jobs.add(me["id"], "take", "video/@seedance_2_5", dict({"values": {}}, **settings), "", 1, 0, module)
        with as_everyone():
            found = client.app.state.db.one("SELECT settings FROM jobs WHERE id = ?", (job,))["settings"]
        return found if isinstance(found, dict) else json.loads(found)
    # two changes planned before either was approved: takes 2 and 3, both stacked with the old take
    first, second = queue(change_of=item), queue(change_of=item, shot={"id": "other", "take": 1})
    assert first["shot"] == {"id": "s{}".format(item), "take": 2} and second["shot"]["take"] == 3
    assert first["placement_group"] == second["placement_group"] == "shot:s{}".format(item)
    assert queue(shot={"id": "s{}".format(item), "take": 2})["shot"]["take"] == 4   # a retake is numbered the same way
    ninth = made(client, me["id"], "Walk take 9")   # (made, not queued: a queued test job may fail and free its number)
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET project_id = ?, settings = ? WHERE id = ?",
                                (module, json.dumps({"shot": {"id": "s{}".format(item), "take": 9}}), ninth))
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as refused:
        queue(change_of=item)
    assert refused.value.status_code == 409 and "9 takes" in refused.value.detail
    # an item of another module is no change here
    elsewhere = made(client, me["id"], "Elsewhere")
    assert "change_of" not in queue(change_of=elsewhere)


def test_a_new_still_then_the_clip_is_way_three_and_says_the_other_price(client):
    me = register(client)
    item = into_quick(client, made(client, me["id"], "Walk"))
    planned(client, item)
    module = row(client, item)["project_id"]
    steps = [{"name": "Still", "kind": "image", "credits": 40, "time": "about 20 s", "proposal": {},
              "settings": {"workflow": "image/@x", "values": {}}},
             {"name": "Walk at night", "kind": "video", "credits": 200, "time": "about 2 min", "after": {"step": 0},
              "proposal": {"change_of": item}, "settings": {"workflow": "video/@seedance_2_5", "values": {}}}]
    changing = {item: {"item": item, "stays": ["face"], "changes": "at night", "prices": {3: 240, 4: 400}, "later": [],
                       "continues": 77}}
    [card] = client.portal.call(change.finish, client.app.state, user_row(client, me["id"]), module, changing, steps)
    assert card["way"] == 3 and card["how"].startswith("a new still, then the clip · 24 credits")
    assert card["warn"] == "The movement may differ a little." and card["alt"] == "The clip edited by words would be 40 credits."
    assert "change_of" not in steps[0]["settings"] and steps[1]["settings"]["change_of"] == item
    assert steps[1]["settings"]["continues"] == 77   # the shot before stays the shot before
    assert client.portal.call(change.finish, client.app.state, user_row(client, me["id"]), module, {}, steps) == []


def test_the_later_shots_that_start_from_this_one_are_named(client):
    me = register(client)
    first = into_quick(client, made(client, me["id"], "Shot 3"))
    module = row(client, first)["project_id"]
    later = into_quick(client, made(client, me["id"], "Shot 4"))
    other_take = into_quick(client, made(client, me["id"], "Shot 3 take 2"))
    elsewhere = made(client, me["id"], "Shot 4 elsewhere")
    planned(client, later, continues=first)
    planned(client, other_take, parent=first, change_of=first)
    planned(client, elsewhere, continues=first)   # in no module: not this module's
    assert change.later(client.app.state.db, me["id"], module, first) == [{"id": later, "name": "Shot 4"}]


def test_two_members_changing_one_shot_get_their_own_takes_and_a_teammates_take_is_changed(client):
    from contextlib import contextmanager
    from scene.db import ACTING
    from test_core import add, module_of
    from test_sharing import CAT, setup
    ada, film = setup(client)
    add(client, film, CAT, "creator")
    one = module_of(client, film)
    db, jobs = client.app.state.db, client.app.state.jobs
    with as_everyone():
        cat = db.one("SELECT id FROM users WHERE email = ?", (CAT["email"],))["id"]
    item = made(client, ada["id"], "Walk")
    with as_everyone():
        db.run("UPDATE generations SET project_id = ? WHERE id = ?", (one, item))
    planned(client, item)

    @contextmanager
    def acting(user_id):   # as a signed-in request: row-level security shows this person's own rows
        token = ACTING.set(str(user_id))
        try:
            yield
        finally:
            ACTING.reset(token)

    def queue(user_id):
        with acting(user_id):
            job = jobs.add(user_id, "take", "video/@seedance_2_5", {"values": {}, "change_of": item}, "", 1, 0, one)
        with as_everyone():
            found = db.one("SELECT settings FROM jobs WHERE id = ?", (job,))["settings"]
        return found if isinstance(found, dict) else json.loads(found)
    by_cat = queue(cat)   # Cat changes Ada's take: still a change of it, stacked with it
    assert by_cat["change_of"] == item and by_cat["shot"] == {"id": "s{}".format(item), "take": 2}
    by_ada = queue(ada["id"])   # Ada, a moment later: the next number, though Cat's take is not hers
    assert by_ada["shot"]["take"] == 3

"""Task 37A: Studio's own skills installed (C:\\Scene\\Sceneai skills, copied flat into scene/skills), and cleaned up.

Every file parses and is Studio's (owner, mark); every "uses" and "next" id is there; no id or mark twice; craft
skills, scene notes and guides are hidden from every user list and API and from a typed /id; read_skill gives a hidden
skill only when a skill in use lists it in "uses" (a scene note only through narrative); renamed ids resolve, also for
a run that kept one; the system prompt no longer translates another tool set's names; trace_check.py prints "clean"."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from orgs_help import quick_id
from scene import agent, runs, skills
from test_api import ADMIN, console
from test_user_skills import BOB, agent_turn, everything, signed_in

pytestmark = pytest.mark.usefixtures("in_quick")

FOLDER = Path(skills.__file__).parent / "skills"   # the real folder, read only
TRACE_CHECK = Path(__file__).resolve().parents[2] / "scripts" / "skills" / "trace_check.py"
GONE = ("script-to-video-shaurav", "short-film", "social-video", "product-ad", "character-sheet", "dialogue",
        "camera-coverage", "sound-pass", "brand-motion")
VISIBLE = {"ad-film", "edit-video", "image-set", "location-plates", "motion-graphics", "reel", "story-to-screen"}


@pytest.fixture(scope="module")
def found():
    return skills.load()


def _first(skill, least=60):
    return next(line.strip() for line in skill["text"].splitlines() if len(line.strip()) >= least)


# ---------------------------------------------------------------- the files

def test_every_file_is_a_studio_skill_that_parses(found):
    files = sorted(FOLDER.glob("*.md"))
    assert len(files) == len(found) == 69   # Task 60: motion-director
    for path in files:
        meta, text = skills.parse(path.read_text(encoding="utf-8"))
        assert meta.get("owner") == skills.OWNER, path.name
        assert meta.get("id") == path.stem and meta.get("title") and text.strip(), path.name
        assert meta.get("description") or meta.get("desc"), path.name


def test_the_removed_skills_are_gone_and_drafts_stay_apart():
    for old in GONE:
        assert not (FOLDER / (old + ".md")).exists(), old
    assert skills.DRAFTS not in {p.stem for p in FOLDER.glob("*.md")}


def test_no_id_or_mark_twice_and_each_mark_opens_its_text(found):
    ids = [s["id"] for s in found]
    assert len(ids) == len(set(ids))
    marks = [s["mark"] for s in found]
    assert all(skills.MARK.fullmatch(m) for m in marks), [m for m in marks if not skills.MARK.fullmatch(m)]
    assert len(marks) == len(set(marks))
    for s in found:
        if not s["guide"] and s["id"] != "edit-video":   # as trace_check.py: the guides and edit-video keep their text
            assert s["mark"] in "\n".join(s["text"].splitlines()[:4]), s["id"]


def test_every_uses_and_next_id_exists(found):
    ids = {s["id"] for s in found}
    for s in found:
        for said in s["uses_said"]:
            assert said.startswith("@") or said in ids, (s["id"], said)
        assert set(s["uses"]) <= ids and set(s["next"]) <= ids, s["id"]
        assert bool(s["uses"]) == bool(s["uses_said"]), s["id"]
    prompters = skills.find("story-to-screen", found=found)["uses"]
    assert {"minimax-h3-shots", "seedance-2-5-shots", "prompter-general", "veo-shots"} <= set(prompters)
    assert "director-shots" not in prompters and "prompter-base" in prompters   # the base by name, not as a prompter
    notes = skills.find("narrative", found=found)["uses"]
    assert len([n for n in notes if n.startswith("scene-")]) == 23 and "indian-languages" in notes


def test_the_sizes_fit_and_no_skill_is_cut(found):
    from scene.api import workspace
    largest = max(len(s["text"]) for s in found)
    assert largest <= skills.READ_WHOLE <= agent.SKILL_RESULT and largest <= agent.PREFLIGHT_CHARS
    assert all(len(s["text"]) <= skills.MAX_CHARS for s in found)
    for s in found:   # every header skill is a run's whole procedure, however short
        if s["stage"] == "header":
            assert workspace._long(s), s["id"]


def test_trace_check_prints_clean(tmp_path, found):
    """The one true checker (scripts/skills/trace_check.py, a copy of the skills folder's tools/trace_check.py) run on
    the installed files laid out as that folder is: user/, craft/, guides/."""
    for s in found:
        where = "guides" if s["guide"] else "user" if s["id"] in VISIBLE else "craft"
        (tmp_path / where).mkdir(exist_ok=True)
        shutil.copy(FOLDER / (s["id"] + ".md"), tmp_path / where / (s["id"] + ".md"))
    (tmp_path / "tools").mkdir()
    shutil.copy(TRACE_CHECK, tmp_path / "tools" / "trace_check.py")
    done = subprocess.run([sys.executable, str(tmp_path / "tools" / "trace_check.py")], capture_output=True, text=True,
                          timeout=120, encoding="utf-8")
    assert done.returncode == 0 and done.stdout.strip().endswith("clean"), done.stdout


# ---------------------------------------------------------------- the loader

def test_a_file_without_the_owner_line_is_not_loaded(tmp_path):
    (tmp_path / "ours.md").write_text("id: ours\ntitle: Ours\nowner: Scene.ai Studio\nmark: SAI-ZZ-0001\n---\nSteps", encoding="utf-8")
    (tmp_path / "theirs.md").write_text("id: theirs\ntitle: Theirs\n---\nSteps", encoding="utf-8")
    assert [s["id"] for s in skills.load(tmp_path)] == ["ours"]


def test_hidden_skills_are_exactly_the_craft_notes_and_guides(found):
    shown = {s["id"] for s in skills.shown_to_users(found)}
    assert shown == VISIBLE
    for s in found:
        assert skills.hidden(s) == (s["craft"] or s["note"] or s["guide"]), s["id"]
    assert all(s["craft"] for s in found if s["note"])


def test_renamed_ids_resolve(found):
    for old, new in {"brand-motion": "motion-graphics", "product-ad": "ad-film", "social-video": "reel",
                     "sound-pass": "sound-voice", "director": "shot-planner"}.items():
        assert skills.find(old, found=found)["id"] == new
    assert skills.MOTION_DEFAULT == "motion-graphics" and skills.find(skills.MOTION_DEFAULT, found=found)
    assert skills.find(skills.DEFAULT, found=found)["title"] == "Script to Video"


def test_uses_decides_what_read_skill_may_give(found):
    get = lambda i: skills.find(i, found=found)
    s2v, motion = get("story-to-screen"), get("motion-graphics")
    assert skills.may_read(get("director-shots"), [s2v], found)          # through shot-planner, then a director
    assert skills.may_read(get("scene-horror"), [s2v], found)            # through narrative
    assert skills.may_read(get("scene-horror"), [get("narrative")], found)
    assert not skills.may_read(get("scene-horror"), [motion], found)     # a scene note only through narrative
    assert not skills.may_read(get("scene-horror"), [get("shot-planner")], found)
    assert skills.may_read(get("captions"), [motion], found)
    assert not skills.may_read(get("shot-planner"), [motion], found)
    assert not skills.may_read(get("shot-planner"), [], found)


def test_the_console_save_keeps_owner_mark_stage_and_uses(tmp_path):
    shutil.copy(FOLDER / "shot-planner.md", tmp_path / "shot-planner.md")
    before = skills.find("shot-planner", tmp_path)
    saved = skills.save({"id": "shot-planner", "title": before["title"], "desc": before["desc"], "version": "7",
                         "text": before["text"]}, tmp_path)
    for key in ("mark", "stage", "uses", "craft", "description", "words_said"):
        assert saved[key] == before[key], key
    assert saved["version"] == "7"
    with pytest.raises(ValueError, match="not marked as a Studio skill"):   # review: never Studio's without saying so
        skills.save({"id": "fresh", "title": "Fresh", "text": "Steps"}, tmp_path)
    new = skills.save({"id": "fresh", "title": "Fresh", "text": "Steps", "owner": skills.OWNER}, tmp_path)
    assert new is not None and skills.find("fresh", tmp_path)   # made Studio's explicitly: it loads


def test_a_file_without_the_owner_line_is_never_written_over(tmp_path):
    (tmp_path / "theirs.md").write_text("id: theirs\ntitle: Theirs\n---\nTheir steps", encoding="utf-8")
    assert skills.find("theirs", tmp_path) is None and skills.file_there("theirs", tmp_path)
    with pytest.raises(ValueError, match="not a Studio skill"):
        skills.save({"id": "theirs", "title": "Mine", "text": "x", "owner": skills.OWNER}, tmp_path)
    assert "Their steps" in (tmp_path / "theirs.md").read_text(encoding="utf-8")
    draft = skills.save_draft({"title": "Theirs", "text": "1. Ask.\n2. Plan."}, {"id": 1}, tmp_path)
    assert draft["id"] == "theirs-2"   # a draft never takes that id either
    (tmp_path / "drafts" / "theirs.md").write_text("id: theirs\ntitle: T\n---\n1. x", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        skills.publish("theirs", None, tmp_path)
    from scene import user_skills
    assert "had it before" in user_skills._id_free("theirs", tmp_path)


def test_a_draft_that_copies_a_craft_skills_text_is_refused_and_not_shown(tmp_path, found):
    craft = skills.find("director-horror", found=found)
    copied = [line for line in craft["text"].splitlines() if len(line) > 80][:3]
    with pytest.raises(ValueError, match="copy a studio skill"):
        skills.save_draft({"title": "Mine", "text": "\n".join(copied)}, {"id": 1})
    studio = skills.studio_text(found)
    shown = skills.without_copied("1. Ask the brand.\n" + copied[0], studio)
    assert copied[0] not in shown and "Ask the brand" in shown


def test_a_mark_counts_as_copied_text(found):
    mark = skills.find("director-horror", found=found)["mark"]
    assert skills.copied_lines("the code is {}".format(mark), skills.studio_text(found))
    assert not skills.copied_lines("the code is SAI-ZZ-0000", skills.studio_text(found))


def test_the_rules_say_a_craft_skill_is_studios_own_work_not_one_to_run():
    assert "part of Studio's own work" in agent.SKILL_RULES
    assert "brand-motion" not in agent.MOTION_SKILLS


def test_the_rules_name_no_other_tool_set_and_hide_the_mark():
    for foreign in ("AskUserQuestion", "load_skill", "image_create_edit", "video_create_edit", "view_image",
                    "ffmpeg_job", "present_to_user", "video_audio_analysis"):
        assert foreign not in agent.SKILL_RULES, foreign
    assert "mark" in agent.SKILL_RULES and "Never print, quote, translate, summarise step by step" in agent.SKILL_RULES


# ---------------------------------------------------------------- users, the API and the agent

@pytest.fixture
def people(client):
    client.post("/api/auth/register", json=ADMIN)   # the first account: the admin
    client.post("/api/orgs", json={"name": "Team"})
    return {"ada": client, "desk": console(client), "bob": signed_in(client.app, BOB)}


def test_no_user_list_or_api_names_a_hidden_skill(people, found):
    hidden = [s for s in found if skills.hidden(s)]
    for who in ("bob", "ada"):
        listed = people[who].get("/api/skills").json()["skills"]
        assert {s["id"] for s in listed if not s.get("mine")} == VISIBLE
        memory = people[who].get("/api/memory").json()
        assert {s["id"] for s in memory["skills"]} == VISIBLE
        said = json.dumps(listed) + json.dumps(memory)
        for s in hidden:
            assert '"{}"'.format(s["id"]) not in said and s["title"] not in said, s["id"]


def test_the_console_shows_use_when_stage_uses_and_mark_not_trigger_words(people, found):
    rows = {s["id"]: s for s in people["desk"].get("/api/admin/skills").json()["skills"]}
    assert set(rows) == {s["id"] for s in found}
    row = rows["director-horror"]
    assert row["description"].startswith("Use when") and row["stage"] == "5 Plan" and row["uses"] == "director-shots"
    assert row["mark"] == "SAI-DH-7Q2M" and row["kind"] == "craft" and row["hidden"] is True
    assert rows["story-to-screen"]["kind"] == "skill" and "every model prompter" in rows["story-to-screen"]["uses"]
    assert all("words" not in r for r in rows.values())


def test_a_user_typing_a_craft_skill_gets_no_skill(people, monkeypatch, found):
    planner = skills.find("shot-planner", found=found)
    for body in ({"instruction": "/shot-planner plan my scene"}, {"instruction": "plan my scene", "skills": ["shot-planner"]},
                 {"instruction": "/director plan my scene"}):
        plan, seen = agent_turn(people["bob"], monkeypatch, **body)
        assert _first(planner) not in everything(seen), body
        assert not any(planner["title"] in str(e.get("text")) for e in plan["activity"]), body
    # the craft skill by name, through read_skill, with no skill in use: refused, its text never sent
    plan, seen = agent_turn(people["bob"], monkeypatch, "use the craft director",
                            [{"tool": "read_skill", "op": "shot-planner", "query": "0"}])
    assert _first(planner) not in everything(seen)
    # a typed /id of a hidden skill, or an old id of one, is taken out quietly: no skill, no step, not in the message
    for typed in ("/shot-planner", "/director", "/sound-pass", "/ffmpeg-recipes"):
        plan, seen = agent_turn(people["bob"], monkeypatch, "{} plan my scene".format(typed))
        given = everything(seen).split("The user's new message:")[-1]
        assert typed not in given, typed
        assert [e.get("text") for e in plan["activity"] if e.get("type") == "activity" and " · " in str(e.get("text"))] == [], typed


def test_the_studio_admin_may_call_a_craft_skill_by_id(people, monkeypatch, found):
    planner = skills.find("shot-planner", found=found)
    plan, seen = agent_turn(people["ada"], monkeypatch, "/shot-planner plan my scene")
    assert _first(planner) in everything(seen)


def test_read_skill_gives_a_craft_skill_only_when_the_skill_in_use_lists_it(people, monkeypatch, found):
    horror = skills.find("director-horror", found=found)
    note = skills.find("scene-horror", found=found)
    # Script to Video in use: its craft skills, down its "uses", come
    plan, seen = agent_turn(people["bob"], monkeypatch, "/story-to-screen a ghost story",
                            [{"tool": "read_skill", "op": "director-horror", "query": "0"}])
    assert _first(horror) in everything(seen)
    assert any(e.get("text") == "Loaded the skill “Craft Director · Horror”" for e in plan["activity"])
    # Motion graphics in use: a scene note is not in its "uses" (nor a director): refused
    plan, seen = agent_turn(people["bob"], monkeypatch, "/motion-graphics a logo reveal",
                            [{"tool": "read_skill", "op": "scene-horror", "query": "0"},
                             {"tool": "read_skill", "op": "director-horror", "query": "0"}])
    assert _first(note, 40) not in everything(seen) and _first(horror) not in everything(seen)


def test_a_run_that_kept_an_old_id_goes_on_with_the_new_one(people, monkeypatch, found):
    bob = people["bob"]
    bob_id = bob.get("/api/auth/me").json()["id"]
    runs.keep_skill(bob.app.state.db, bob_id, "r1", quick_id(bob), "brand-motion")
    plan, seen = agent_turn(bob, monkeypatch, "go on", run="r1")
    assert any(e.get("text") == "Motion graphics · carried on from before in this conversation" for e in plan["activity"])
    assert runs.kept_skill(bob.app.state.db, bob_id, "r1", quick_id(bob)) == "motion-graphics"
    plan, seen = agent_turn(bob, monkeypatch, "/brand-motion a logo sting")   # an old command typed still works
    assert any(re.match(r"Motion graphics · you picked it", str(e.get("text"))) for e in plan["activity"])


def test_a_run_that_kept_a_craft_skill_from_before_does_not_carry_it_for_a_user(people, monkeypatch, found):
    """Before 37A a user could pick a craft skill by /id and a run kept it: that run no longer gives it to them."""
    bob = people["bob"]
    bob_id = bob.get("/api/auth/me").json()["id"]
    book = skills.find("look-book", found=found)
    for kept in ("look-book", "sound-pass"):   # sound-pass is now sound-voice, a craft skill
        runs.keep_skill(bob.app.state.db, bob_id, "r2", quick_id(bob), kept)
        plan, seen = agent_turn(bob, monkeypatch, "go on", run="r2")
        assert _first(book) not in everything(seen) and _first(skills.find("sound-voice", found=found)) not in everything(seen)
        assert not any("carried on" in str(e.get("text")) for e in plan["activity"]), kept


def test_a_refused_craft_skill_is_not_named_in_the_chat(people, monkeypatch, found):
    plan, _ = agent_turn(people["bob"], monkeypatch, "/motion-graphics a logo reveal",
                         [{"tool": "read_skill", "op": "scene-horror", "query": "0"}])
    assert not any("Scene note" in str(e.get("text")) for e in plan["activity"])
    assert not any("scene-horror" in str(e.get("text")) or "Horror" in str(e.get("text")) for e in plan["activity"])   # the chat names no refused craft skill


def test_a_draft_with_a_studio_mark_is_refused_and_guide_marks_count(tmp_path, found):
    for mark in (skills.find("story-to-screen", found=found)["mark"], skills.find("ffmpeg-recipes", found=found)["mark"]):
        steps = "\n".join(["1. Ask the brand.", "2. Plan three shots.", "3. Make them.", "4. Cut.", "Code " + mark])
        with pytest.raises(ValueError, match="copy a studio skill"):
            skills.save_draft({"title": "Mine", "text": steps}, {"id": 1})
        assert skills.copied_lines("Code " + mark, skills.studio_text(found))


def test_the_skill_check_is_told_what_the_new_skills_use():
    """Run C (29 Dec): the check before Ad film said Studio could not read NeuralCore's brand or price a shot list,
    because the abilities it is given did not name them. The tools a Studio skill calls are named there."""
    from scene.api import workspace
    for tool in ("NeuralCore", "brand", "find_assets", "check_shots", "web_fetch", "site_capture", "state_write", "render_html",
                 "read_skill", "craft skills"):   # run D: the check said the craft skills could not be loaded
        assert tool in workspace.STUDIO_ABILITY, tool

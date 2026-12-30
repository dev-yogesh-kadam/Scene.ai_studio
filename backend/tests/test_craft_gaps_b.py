"""Part B of the craft-skills brief: the gaps filled in Look Book, Shot Planner and the Seedance 2.5 shot writer. Every
skill still parses with the same id, craft mark, auto and hand-ons; the new state fields are in the skills that write
and read them; and the rules Studio removed on purpose stay out."""

from pathlib import Path

import pytest

from scene import skills

FOLDER = Path(skills.__file__).parent / "skills"
CHANGED = ("look-book", "shot-planner", "seedance-2-5-shots", "seedance-2-shots", "story-to-screen")
# what each changed skill was before Part B: id, craft, auto, next (Task 37A: shot-planner has no "auto: story")
BEFORE = {"look-book": (True, "", []), "shot-planner": (True, "", []), "seedance-2-5-shots": (True, "", []),
          "seedance-2-shots": (True, "", []), "story-to-screen": (False, "", [])}


def text(skill_id):
    return skills.find(skill_id)["text"]


@pytest.mark.parametrize("skill_id", CHANGED)
def test_each_changed_skill_parses_with_its_header_unchanged(skill_id):
    skill = skills.find(skill_id)
    assert skill and skill["id"] == skill_id and int(skill["version"]) >= 2
    assert (skill["craft"], skill["loads_for"], skill["next"]) == BEFORE[skill_id]


def test_every_skill_in_the_folder_still_parses():
    found = skills.load()
    assert len(found) == len(list(FOLDER.glob("*.md")))
    assert all(s["text"].strip() and s["title"] for s in found)


def test_the_state_paths_the_code_knows_stay_in_the_skills():
    # Task 37A replaced Part B's texts with Studio's own skills (C:\\Scene\\Sceneai skills); what the code reads of
    # them stays: the director's and the anchors' state paths, Studio's image model, the run's status
    plan = text("shot-planner")
    for path in ("/director/episode", "/director/scenes/<n>"):
        assert path in plan, path
    assert "/director/scenes/<n>" in text("director-shots")
    assert "on the run's picture model" in text("look-book")   # Task 39: no paid model named (was Seedream 5.0 Pro)
    assert "/anchors/<k>" in text("blocking") and "from_shot" in text("blocking")
    assert "/s2v/status" in text("story-to-screen")


@pytest.mark.parametrize("skill_id", ("seedance-2-shots", "seedance-2-5-shots"))
def test_the_seedance_writers_never_ask_for_a_100_percent_match(skill_id):
    import re
    assert "100% matches the reference" not in re.sub(r"Never (write )?[`\"]100% matches the reference[`\"]", "", text(skill_id))

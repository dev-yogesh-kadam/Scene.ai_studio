"""Part B of the craft-skills brief: the gaps filled in Look Book, Shot Planner and the Seedance 2.5 shot writer. Every
skill still parses with the same id, craft mark, auto and hand-ons; the new state fields are in the skills that write
and read them; and the rules Studio removed on purpose stay out."""

from pathlib import Path

import pytest

from scene import skills

FOLDER = Path(skills.__file__).parent / "skills"
CHANGED = ("look-book", "shot-planner", "seedance-2-5-shots", "seedance-2-shots", "story-to-screen")
# what each changed skill was before Part B: id, craft, auto, next
BEFORE = {"look-book": (True, "", []), "shot-planner": (True, "story", []), "seedance-2-5-shots": (True, "", []),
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


def test_look_book_designs_people_and_props_and_keeps_given_looks():
    book = text("look-book")
    assert "## Character design" in book and book.index("## Character design") < book.index("## State")
    assert "**Features** (pick, don't invent)" in book and "designed by **Character design** below" in book
    assert "Props: material, colours, size against a hand" in book
    assert "A story prop gets its own sheet even when seen once or carried by one character" in book
    assert "generic AI face" in book
    assert "Character design never changes an existing face, outfit or product" in book
    assert "/props/<name>/sheet, look" in book and "/props/<name>/look" in book
    assert "image/@seedream-5-0-pro" in book and "seedream-5-5" not in book   # Studio's image model kept


def test_shot_planner_times_scenes_tracks_props_and_has_the_fantasy_and_two_people_parts():
    plan = text("shot-planner")
    assert len(plan) < 32_000
    assert "- **Seconds** — its screen time" in plan and "within 10%" in plan
    assert "type, seconds, tier" in plan                                   # State
    assert "Lantern – on the table, lit" in plan and 'NAME says "<line>"' in plan and "names its cause" in plan
    assert "never written as rigged, mounted or strapped" in plan and "rigged to the body" not in plan
    for part in ("## Fantasy scenes", "**Everyone in frame.**", "**Faces.**", "- **artifact**", "## Scenes between two people",
                 "- **distance**", "- **rival**", "- **secret**", "- **motif**"):
        assert part in plan, part
    assert "near-future sci-fi" not in plan                                # fantasy's default era left out
    assert "creative_direction_guide`: the plan is written by you" in plan and "With CDG" not in plan
    for path in ("/director/episode", "/director/scenes/<n>", "/director/scenes/<n>/beats/<b>", "/director/scenes/<n>/shots/<m>"):
        assert path in plan                                                 # story-to-screen and blocking read these


def test_story_to_screen_passes_line_times_seconds_and_from_shot():
    screen = text("story-to-screen")
    assert "`lines`: `/s2v/input/lines`" in screen and "each scene with its `seconds`" in screen
    assert "positions and `from_shot`" in screen and "starts at Shot 1" in screen


def test_seedance_2_5_binds_the_staging_image_to_its_first_shot():
    writer = text("seedance-2-5-shots")
    assert "from_shot (the shot its staging begins on)" in writer
    assert "as Shot <from_shot> begins" in writer and "Later shots follow SHOTS, not this image." in writer
    assert "faces and looks come from" in writer and "never as a first frame" in writer
    assert "/anchors/<k>" in text("blocking") and "from_shot" in text("blocking")   # the writer of from_shot


@pytest.mark.parametrize("skill_id", ("seedance-2-shots", "seedance-2-5-shots"))
def test_the_seedance_writers_never_ask_for_a_100_percent_match(skill_id):
    assert "100% matches the reference" not in text(skill_id).replace("Never `100% matches the reference`", "")

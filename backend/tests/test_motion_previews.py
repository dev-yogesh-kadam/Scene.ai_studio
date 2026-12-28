"""Previews of ready-made motion items in the agent's reply ([[preview:<name>]], Task 21 Part 8): only an item offered
to everyone (tested here, not held back, not another company's look) is kept and its still served."""

import pytest

from scene import agent, library
from test_api import register

fetched = (library.REGISTRY_DIR / "registry.json").is_file() and library.STILLS_DIR.is_dir()
needs_library = pytest.mark.skipif(not fetched, reason="the library and its stills are not here (scripts/test_motion_library.py)")


@needs_library
def test_only_offered_items_are_previewed():
    chips, said = agent.chips_in("Charts:\n[[preview:bar-chart-race]] [[preview:india-map]] [[preview:youtube-lower-third]] "
                                 "[[preview:no-such-thing]]", {}, {})
    assert chips == {"preview:bar-chart-race": {"name": library.catalogue()["bar-chart-race"]["title"], "kind": "preview"}}
    assert "[[preview:bar-chart-race]]" in said and "india-map" not in said and "no-such-thing" not in said


@needs_library
def test_a_still_is_served_to_someone_signed_in_and_only_for_an_offered_item(client):
    assert client.get("/api/motion/library/bar-chart-race/still").status_code in (401, 403)
    register(client)
    got = client.get("/api/motion/library/bar-chart-race/still")
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg" and got.content[:2] == b"\xff\xd8"
    assert client.get("/api/motion/library/india-map/still").status_code == 404      # held back until the user has seen it
    assert client.get("/api/motion/library/..%2F..%2Fconfig/still").status_code == 404
    brand = next(n for n, it in library.catalogue().items() if it["brand"] and library.offered(it, it["brand"]))
    assert client.get("/api/motion/library/{}/still".format(brand)).status_code == 404   # another company's look


# ---------------------------------------------------------------- "what can you do": a varied few, shown as previews

@needs_library
def test_options_with_no_subject_give_a_varied_few_that_can_all_be_previewed():
    for asked in ("what can you do", "show me options", "", "motion graphics options"):
        found = [f["name"] for f in library.find(asked)]
        assert found[:3] == list(library.SHOWCASE[:3]), asked
        everything = library.catalogue()
        assert all(library.previewable(everything[n]) and library.still_of(n) is not None for n in found)
    chips, said = agent.chips_in("\n".join("[[preview:{}]] a few words".format(n) for n in library.SHOWCASE[:3]), {}, {})
    assert set(chips) == {"preview:" + n for n in library.SHOWCASE[:3]}
    # a subject still finds by its words, and a kind is still kept
    assert library.find("bar chart race")[0]["name"] == "bar-chart-race"
    assert all("aurora" != f["name"] for f in library.find("options", kind="chart"))


@needs_library
def test_asked_what_it_can_do_the_agent_shows_previews_and_its_step_says_it_plainly(client, monkeypatch):
    from test_agent_shots import hosted
    register(client)
    module = client.post("/api/projects", json={"name": "Ideas"}).json()["id"]
    shown = "\n".join("[[preview:{}]] {}".format(n, w) for n, w in zip(library.SHOWCASE[:3], ("a chart race", "your product in 3D", "a moving background")))
    hosted(monkeypatch, client, {"tool": "motion_find", "query": "what can you do"},
           {"tool": "finish", "reply": "Three of the things I can make:\n" + shown + "\n[[preview:india-map]]", "steps": []})
    plan = client.post("/api/agent/plan", json={"instruction": "What can you make? Show me some options",
                                                     "project_id": module}).json()
    assert "chips" in plan, plan
    assert set(k for k in plan["chips"] if k.startswith("preview:")) == {"preview:" + n for n in library.SHOWCASE[:3]}
    assert "india-map" not in plan["reply"]                            # held back: taken out
    rows = [r.get("text") for r in plan["activity"] if r.get("type") == "activity"]
    assert any(t and t.startswith("Found ") and "ready-made styles" in t for t in rows), rows
    assert not any("credit" in (t or "").lower() for t in rows)


def test_the_motion_steps_say_it_in_plain_words():
    from scene import steps
    # the name comes from what was found (the kind they all share), else the kind asked for, never the query's words
    assert steps.found_words(3, "", ["chart", "chart", "chart"]) == "Found 3 chart styles"
    assert steps.found_words(3, "", ["chart", "3d", "title"]) == "Found 3 ready-made styles"
    assert steps.found_words(2, "map", ["chart", "title"]) == "Found 2 maps"
    assert steps.found_words(1, "", ["transition"]) == "Found 1 transition"
    assert steps.found_words(3, "3d", []) == "Found 3 pieces in 3D"          # never "3 3D pieces"
    assert steps.found_words(5, "", []) == "Found 5 ready-made styles"
    assert steps.found_words(0, "map") == "Found no ready-made map"           # no claim of what happens next
    assert steps.found_words(0, "") == "Found no ready-made style"
    assert steps.film_words("grade", {"compare": [{}, {}, {}]}) == ("Putting 3 looks side by side", "Put 3 looks side by side")
    assert steps.film_words("grade", {"grade": {}})[1] == "Changed the clip's colours"
    assert steps.film_words("hide", {"what": "box"})[1] == "Hid that part of the picture"
    assert steps.film_words("hide", {})[1] == "Hid the faces"                 # faces by default (film.py)
    assert steps.film_words("hide", {"what": "faces"})[1] == "Hid the faces"
    assert steps.words_of("film", {"op": "hide", "what": "face"})[2] == "Hid the face"
    assert steps.words_of("motion_use", {"item": "bar-chart-race"})[1] == "Putting your words in the bar chart race"
    assert steps.words_of("site_capture", {})[2] == "Read the web page"
    assert steps.words_of("brand", {"op": "show"})[2] == "Read your brand's colours, logo and fonts"
    for op, (running, done) in steps.FILM_WORDS.items():   # no internal words in a user's row
        assert not any(w in (running + done).lower() for w in ("credit", "hyperframes", "ffmpeg op", "json")), op


@needs_library
def test_mixed_queries_are_named_by_what_was_found_not_by_their_words():
    from scene import steps
    everything = library.catalogue()
    for query in ("country flags carousel", "product launch title", "status bar for a phone", "data table lower third"):
        found = library.find(query)
        kinds = [library.kind_of(everything[f["name"]]) for f in found]
        said = steps.found_words(len(found), "", kinds)
        if len(set(kinds)) == 1:
            assert said == "Found {} {}".format(len(found), steps.FOUND_NAMES[kinds[0]][1]), query
        else:
            assert said == "Found {} ready-made styles".format(len(found)), (query, kinds)
        # a word of the query never names them: "launch" is no number, "product" no 3D piece, "bar" no chart
        if "counter" not in kinds:
            assert "number" not in said, query
        if "3d" not in kinds:
            assert "3D" not in said, query
        if "chart" not in kinds:
            assert "chart" not in said, query

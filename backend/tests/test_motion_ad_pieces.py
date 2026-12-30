"""Task 61: the studio's own ad pieces (motion/library/items/ad-*) and finding the right few for an ad (library.find's
family and fits, motion_find's fields). No render here: scripts/test_motion_library.py draws every item."""

import json
import re

import pytest

from scene import agent_tools, library

OWN = sorted(p.parent for p in library.OWN_DIR.glob("ad-*/registry-item.json"))
ENDING = set(library.ENDING)


def test_sixteen_ad_pieces_in_five_families():
    assert len(OWN) == 16
    families = [json.loads((f / "registry-item.json").read_text(encoding="utf-8"))["families"] for f in OWN]
    assert {fam for fs in families for fam in fs} == set(library.FAMILIES)
    count = {fam: sum(fam in fs for fs in families) for fam in library.FAMILIES}
    assert count == {"product reveal": 3, "logo": 3, "lockup": 4, "type": 3, "transition": 3}


@pytest.mark.parametrize("folder", OWN, ids=[f.name for f in OWN])
def test_each_piece_is_a_whole_item(folder):
    data = json.loads((folder / "registry-item.json").read_text(encoding="utf-8"))
    page = (folder / "{}.html".format(folder.name)).read_text(encoding="utf-8")
    assert data["name"] == folder.name and (folder / "README.md").is_file()
    assert data["shapes"] == ["16:9", "9:16", "1:1"] and "dimensions" not in data   # fits its mount: one page, three frames
    assert set(data["families"]) <= set(library.FAMILIES) and data["fits"] and data["needs"]
    low, high = data["seconds"]
    assert 0 < low <= data["duration"] <= high
    declared = json.loads(re.search(r"data-composition-variables='([^']*)'", page).group(1))
    assert declared == data["variables"]   # the page and the manifest say the same variables
    assert 'window.__timelines["{}"]'.format(folder.name) in page or "var ID = \"{}\"".format(folder.name) in page
    assert "<template>" in page and "container-type: size" in page.replace("container-type:size", "container-type: size")
    assert not re.search(r"Math\.random|Date\.now|setTimeout|setInterval|fetch\(|repeat:\s*-1", page)
    assert not re.search(r"(?:src|href)\s*=\s*[\"']https?://(?!cdn\.jsdelivr\.net/npm/gsap@3\.14\.2/)|url\(\s*[\"']?https?:", page)   # nothing from the web but gsap
    sizes = re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(px|vw|vh)\b", re.sub(r"<!--.*?-->", "", page, flags=re.S))
    assert all(unit == "px" and float(n) <= 2 for n, unit in sizes), "sizes are cq units (a px only as a hairline floor)"
    for v in data["variables"]:
        if v["id"] == "font":   # every family offered is named in the page's CSS, so the render stages it
            for family in v["options"]:
                assert re.search(r"font-family:\s*\"{}\"".format(re.escape(family)), page), family


def test_the_lock_pins_every_file_of_the_pieces():
    lock = json.loads(library.LOCK_FILE.read_text(encoding="utf-8"))["own"]
    for folder in OWN:
        for path in folder.iterdir():
            rel = "{}/{}".format(folder.name, path.name)
            assert lock.get(rel) == library._file_hash(path), rel


def test_registry_items_get_the_fields_by_rule_only():
    assert library.by_rule({"name": "cta-close", "tags": ["cta", "end-card"], "variables": [{"id": "title"}],
                            "duration": 4, "width": 1920, "height": 1080}) == \
        {"families": ["lockup"], "fits": [], "needs": ["words"], "seconds": [4, 4], "shapes": ["16:9"]}
    assert library.by_rule({"name": "cursor-drag-drop", "tags": ["product-demo"]})["families"] == []   # not "product"
    assert library.by_rule({"name": "x", "tags": ["coffee", "logo"]})["fits"] == ["drinks"]
    assert library.by_rule({"name": "x", "tags": []}) == {k: [] for k in library.FIELDS}
    item = library.catalogue()["ad-light-sweep"]
    assert library.fields_of(item)["shapes"] == ["16:9", "9:16", "1:1"] and "cost" in library.fields_of(item)


def test_words_say_the_family_subject_and_shape():
    assert library.families_asked("ending") == ENDING
    assert library.families_asked("lockup, product reveal") == {"lockup", "product reveal"}
    assert library.subjects_asked("a cola for summer") == {"drinks"} and library.subjects_asked("skincare serum") == {"beauty"}
    assert library.shape_asked("drink ad ending 9:16") == "portrait" and library.shape_asked("16:9") == "landscape"
    assert library.shape_asked("square post") == "square" and library.shape_asked("a logo") == ""


@pytest.fixture
def all_work(monkeypatch):
    for it in library.catalogue().values():   # as if every item had worked here
        monkeypatch.setitem(it, "test", {"status": "works", "render_per_second": 3.0})


def test_a_drink_ads_ending_in_9_16_gets_the_studios_own_pieces_first(all_work):
    found = library.find("drink ad ending 9:16")
    assert 1 <= len(found) <= library.FIND_MOST
    names = [f["name"] for f in found]
    items = library.catalogue()
    assert all(items[n]["own"] for n in names)   # 13 own pieces fit an ending: no registry item before them
    assert all(set(items[n]["families"]) & ENDING for n in names)
    assert {"lockup", "product reveal", "transition"} <= {fam for n in names for fam in items[n]["families"]}
    assert all("9:16" in items[n]["shapes"] for n in names)
    assert all(json.dumps(f, ensure_ascii=False).count("\n") == 0 for f in found)   # one line each
    assert found[0]["family"] and found[0]["size"].startswith("fits its mount")
    # the same through the fields motion_find passes
    assert {f["name"] for f in library.find("", shape="portrait", family="ending", fits="drinks")} == set(names)


def test_family_and_fits_narrow_and_own_come_first(all_work):
    found = library.find("", family="type")
    assert found and all("type" in library.catalogue()[f["name"]]["families"] for f in found)
    assert library.catalogue()[found[0]["name"]]["own"]
    lockups = [f["name"] for f in library.find("", family="lockup", fits="bank")]
    assert lockups and all("lockup" in library.catalogue()[n]["families"] for n in lockups)
    # an item made only for other subjects is left out
    reveal = library.catalogue()["ad-reflection-rise"]
    assert "finance" not in reveal["fits"]
    assert "ad-reflection-rise" not in [f["name"] for f in library.find("", family="product reveal", fits="bank")]


def test_plain_queries_find_as_before(all_work):
    assert library.find("bar chart race")[0]["name"] == "bar-chart-race"
    assert library.find("whip pan", kind="transition")[0]["name"] in ("whip-pan-cut", "whip-pan")


def test_motion_find_offers_family_and_fits():
    props = agent_tools.SCHEMAS["motion_find"][1]["properties"] if hasattr(agent_tools, "SCHEMAS") else None
    if props is None:
        found = next(v for k, v in vars(agent_tools).items() if isinstance(v, dict) and "motion_find" in v)
        props = found["motion_find"][1]["properties"]
    assert {"query", "kind", "shape", "family", "fits"} <= set(props)


def test_the_pieces_name_one_sample_brand():
    # a piece's sample brand is the same fictional AUREL everywhere (no leftover sample names such as "Halden")
    for folder in OWN:
        data = json.loads((folder / "registry-item.json").read_text(encoding="utf-8"))
        for v in data["variables"]:
            if v["id"] == "name" and v.get("default"):
                assert v["default"].lower().startswith("aurel"), (folder.name, v["default"])


def test_ending_words_without_an_ad_search_as_before(all_work):
    # "ending" or "outro" alone is not an ad's ending: the plain search runs, registry items come as ever
    items = library.catalogue()
    credits = [f["name"] for f in library.find("ending credits roll")]
    assert any(not items[n]["own"] for n in credits)
    assert not all(set(items[n]["families"]) & ENDING for n in credits)
    assert "logo-outro" in [f["name"] for f in library.find("youtube outro")]
    # with an ad word or a subject, it is one
    for words in ("brand outro", "cola ending", "drink ad ending 9:16"):
        assert all(items[f["name"]]["own"] and set(items[f["name"]]["families"]) & ENDING for f in library.find(words)), words


def test_frame_words_set_the_shape_only_for_an_ads_pieces(all_work):
    # "vertical bar chart" is a kind of chart: landscape charts are not hidden
    assert "bar-chart-race" in [f["name"] for f in library.find("vertical bar chart")]
    assert [f["name"] for f in library.find("horizontal bar chart")] == [f["name"] for f in library.find("bar chart")]


def test_fits_alone_keeps_the_words_ranking(all_work):
    # a subject without a family drops items made for other subjects only; the words still rank the rest
    assert library.find("bar chart race", fits="finance")[0]["name"] == "bar-chart-race"
    assert library.find("logo", fits="tech")[0]["name"] == library.find("logo")[0]["name"]
    assert "ad-reflection-rise" not in [f["name"] for f in library.find("product reveal", fits="bank")]

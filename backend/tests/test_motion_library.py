"""The motion library (library.py): HyperFrames' registry at v0.9.22 and the studio's own items, found by words, put in
a project with checked values, staged with pinned files only, and drawn by HyperFrames as the studio draws any project."""

import asyncio
import json
import shutil

import pytest

from scene import library, motion, pages

ready = motion.status()["ready"]
fetched = (library.REGISTRY_DIR / "registry.json").is_file() and library.LOCK_FILE.is_file() and library.VENDOR_DIR.is_dir()
needs_library = pytest.mark.skipif(not fetched, reason="the library is not fetched here (scripts/fetch_motion_library.py)")
needs_hyperframes = pytest.mark.skipif(not (ready and fetched), reason="HyperFrames or the library is not installed here")


def run(coro):
    return asyncio.run(coro)


def item(**more):
    base = {"name": "demo", "kind": "block", "title": "Demo", "description": "A demo", "tags": [], "width": 1920, "height": 1080,
            "duration": 4, "files": [], "primary": None, "folder": None, "own": False, "brand": "", "hidden": False,
            "jobs": [], "family": "", "profile": "", "test": {"status": "works"},
            "variables": [{"id": "title", "type": "string"}, {"id": "count", "type": "number", "min": 1, "max": 9},
                          {"id": "accent", "type": "color"}, {"id": "logo", "type": "image"}, {"id": "shown", "type": "boolean"},
                          {"id": "side", "type": "enum", "options": [{"value": "left"}, {"value": "right"}]}]}
    return {**base, **more}


# ---------------------------------------------------------------- values

def test_values_are_checked_against_the_items_own_variables():
    values, media = library.check_values(item(), {"title": "Pune & Mumbai: ₹1,200 cr", "count": 3, "accent": "#ff8a3d",
                                                   "logo": "logo.png", "shown": True, "side": "right"})
    assert values == {"title": "Pune & Mumbai: ₹1,200 cr", "count": 3, "accent": "#ff8a3d", "logo": "assets/logo.png",
                      "shown": True, "side": "right"} and media == ["logo.png"]
    assert library.check_values(item(), {"title": "पुणे आणि मुंबई"})[0]["title"] == "पुणे आणि मुंबई"   # Marathi words as they are


@pytest.mark.parametrize("values, said", [
    ({"nope": 1}, "no variable"),                                  # an unknown variable
    ({"title": "<img src=x onerror=alert(1)>"}, "no HTML"),        # HTML in a text value
    ({"title": "a &lt;b&gt;"}, "no HTML"),
    ({"title": "javascript:alert(1)"}, "no HTML"),
    ({"logo": "../../secret.key"}, "never a path"),                # a path in a media value
    ({"logo": "C:/Scene/Data/secrets/x.png"}, "never a path"),
    ({"logo": "https://evil.example/x.png"}, "never a path"),
    ({"logo": "notes.txt"}, "never a path"),
    ({"count": 99}, "from 1 to 9"),
    ({"count": "many"}, "a number"),
    ({"accent": "red; background:url(https://x)"}, "a colour"),
    ({"side": "up"}, "one of"),
    ({"shown": "yes"}, "true or false"),
])
def test_a_value_that_is_not_what_the_item_takes_is_refused(values, said):
    with pytest.raises(library.LibraryError, match=said):
        library.check_values(item(), values)


def test_another_companys_look_is_offered_only_when_the_user_names_it():
    youtube = item(name="yt-end-screen", title="YouTube End Screen", brand=library.brand_of({"name": "yt-end-screen", "title": "YouTube End Screen"}))
    assert youtube["brand"] == "YouTube"
    assert not library.offered(youtube, "an end screen for my video")
    assert library.offered(youtube, "a YouTube end screen")
    assert library.brand_of({"name": "ios26-liquid-glass", "title": "Liquid glass"}) == "Apple"
    assert library.brand_of({"name": "bar-chart-race", "title": "Bar Chart Race"}) == ""
    assert library.brand_of({"name": "stripes", "title": "Stripes"}) == ""                      # not Stripe
    assert library.brand_of({"name": "highlight", "title": "Highlight", "tags": ["tiktok"],
                             "description": "Red sweep behind each word, TikTok-style"}) == ""   # a way of moving, not TikTok's look
    assert library.brand_of({"name": "code", "title": "Code", "description": "VS Code workbench with typing"}) == "VS Code"
    assert not library.offered(item(hidden=True))                  # held back until the user has seen it
    assert not library.offered(item(test={"status": "fails"})) and not library.offered(item(test={"status": "gpu"}))
    assert not library.offered(item(kind="example"))


# ---------------------------------------------------------------- the fetched library

@needs_library
def test_every_fetched_file_is_the_pinned_one():
    lock = json.loads(library.LOCK_FILE.read_text(encoding="utf-8"))
    assert lock["registry"]["tag"] == "v0.9.22" and len(lock["registry"]["commit"]) == 40
    some = sorted(lock["registry"]["files"])[::97]
    for rel in some:
        assert library._file_hash(library.REGISTRY_DIR / rel) == lock["registry"]["files"][rel]
    assert all(len(p["sha256"]) == 64 and p["version"][0].isdigit() for p in lock["packages"])
    assert {"three@0.147.0", "three@0.184.0", "d3@7.9.0", "@fontsource/noto-sans-devanagari@5.2.8"} <= {
        "{}@{}".format(p["name"], p["version"]) for p in lock["packages"]}


@needs_library
def test_find_gives_at_most_eight_items_that_fit(monkeypatch):
    items = library.catalogue()
    for it in items.values():   # as if every item had worked here
        monkeypatch.setitem(it, "test", {"status": "works"})
    found = library.find("bar chart race", user_words="a bar chart race of these five numbers")
    assert 1 <= len(found) <= 8 and found[0]["name"] == "bar-chart-race"
    assert any(v.startswith("series") for v in found[0]["variables"]) and found[0]["size"] == "1920x1080"
    assert library.find("whip pan", kind="transition")[0]["name"] in ("whip-pan-cut", "whip-pan")
    assert all(not f.get("look_of") for f in library.find("chat answer", user_words="a chat answer card"))
    assert any(f.get("look_of") == "ChatGPT" for f in library.find("chatgpt", user_words="show it as a ChatGPT answer"))
    assert all("india-map" != f["name"] for f in library.find("india map"))   # hidden until the user has seen it


@needs_library
def test_use_puts_the_item_in_the_project_without_its_text(tmp_path, monkeypatch):
    it = library.catalogue()["bar-chart-race"]
    monkeypatch.setitem(it, "test", {"status": "works"})
    base = tmp_path / "motion"
    write = lambda rel, text: pages.write(base, "race/" + rel, text, library_file=rel == library.PROJECT_FILE)   # as motion_use writes
    done = library.use(base / "race", "bar-chart-race", {"title": "Orders \"by\" city's", "accent": "#e4572e",
                                                         "series": "Pune: 1, 2\nMumbai: 2, 3"}, start=1.5, write=write)
    assert done["mount"].startswith('<div id="lib-bar-chart-race-') and 'data-composition-src="compositions/bar-chart-race.html"' in done["mount"]
    assert "&quot;Orders \\&quot;by\\&quot; city&#x27;s&quot;" in done["mount"] and 'data-start="1.5"' in done["mount"]
    assert pages.files(base, "race") == ["library.json"]   # the item's files come in at the render, never into the project
    listed = json.loads((base / "race" / "library.json").read_text(encoding="utf-8"))
    assert listed["items"]["bar-chart-race"]["mounts"] == [done["mount"]]
    assert "bar-chart-race.html" in library.writer_part(base / "race") and "<script" not in library.writer_part(base / "race")
    with pytest.raises(library.LibraryError, match="no variable"):
        library.use(base / "race", "bar-chart-race", {"colour": "#fff"}, write=write)
    with pytest.raises(library.LibraryError, match="no item"):
        library.use(base / "race", "../../secret", write=write)


@needs_library
def test_slots_and_words_are_made_at_the_render_from_the_pinned_page(tmp_path, monkeypatch):
    for name in ("whip-pan-cut", "lt-clean-bar"):
        monkeypatch.setitem(library.catalogue()[name], "test", {"status": "works"})
    done = library.use(tmp_path / "p", "whip-pan-cut", {"direction": "right"}, {"before": "a.mp4", "after": "b.mp4"})
    assert done["media"] == ["a.mp4", "b.mp4"] and 'data-composition-src="compositions/components/whip-pan-cut-' in done["mount"]
    lower = library.use(tmp_path / "p", "lt-clean-bar", texts={"lt-name": "Asha Rao & Co", "lt-role": "संस्थापक"})
    assert sorted(p.name for p in (tmp_path / "p").iterdir()) == ["library.json"]   # nothing of the items in the project
    staged = tmp_path / "staged"
    shutil.copytree(tmp_path / "p", staged)
    approved = library.stage_items(staged)
    whip = next(a for a in approved if a.startswith("compositions/components/whip-pan-cut-"))
    text = (staged / whip).read_text(encoding="utf-8")
    assert '<video class="clip" src="assets/a.mp4"' in text and '<video class="clip" src="assets/b.mp4"' in text and 'class="wpc-default"' not in text
    page = lower["mount"].split('data-composition-src="')[1].split('"')[0]
    assert page in approved and ">Asha Rao &amp; Co</div>" in (staged / page).read_text(encoding="utf-8")
    assert "संस्थापक" in (staged / page).read_text(encoding="utf-8")
    with pytest.raises(library.LibraryError, match="no slot"):
        library.use(tmp_path / "p", "whip-pan-cut", slots={"middle": "a.mp4"})
    with pytest.raises(library.LibraryError, match="never a path"):
        library.use(tmp_path / "p", "whip-pan-cut", slots={"before": "../a.mp4"})
    with pytest.raises(library.LibraryError, match="no HTML"):
        library.use(tmp_path / "p", "lt-clean-bar", texts={"lt-name": "<script>x</script>"})
    with pytest.raises(library.LibraryError, match="no words with the id"):
        library.use(tmp_path / "p", "lt-clean-bar", texts={"lt-clip": "x"})
    # A variant written into library.json by hand is checked again when it is staged: a bad one is not made.
    listed = json.loads((tmp_path / "p" / "library.json").read_text(encoding="utf-8"))
    listed["items"]["lt-clean-bar"]["variants"] = [{"texts": {"lt-name": "<img src=x>"}}]
    (staged / "library.json").write_text(json.dumps(listed), encoding="utf-8")
    shutil.rmtree(staged / "compositions")
    assert not any(a.startswith("compositions/lt-clean-bar-") for a in library.stage_items(staged))


# ---------------------------------------------------------------- staging: only the pinned files are approved

@needs_library
def test_staging_copies_pinned_files_and_never_changes_the_library(tmp_path, monkeypatch):
    it = library.catalogue()["aurora"]   # a WebGPU background whose bundled library calls fetch()
    monkeypatch.setitem(it, "test", {"status": "works"})
    src = tmp_path / "src"
    done = library.use(src, "aurora", offered_only=False)
    (src / "index.html").write_text(INDEX.format(mount=done["mount"]), encoding="utf-8")
    before = library._file_hash(library.REGISTRY_DIR / "blocks" / "aurora" / "lib" / "shaders.iife.js")
    project = tmp_path / "staged"
    shutil.copytree(src, project)
    approved = motion._stage(project, {})
    assert "compositions/lib/shaders.iife.js" in approved
    assert motion.check_project(project) == (1920, 1080, 2.0)   # its fetch() is allowed: the file is the pinned one
    for page in project.rglob("*.html"):   # what a render does next: seal the pages
        page.write_text(motion.sealed(page.read_text(encoding="utf-8")), encoding="utf-8")
    assert library._file_hash(library.REGISTRY_DIR / "blocks" / "aurora" / "lib" / "shaders.iife.js") == before
    assert "http-equiv" not in (library.REGISTRY_DIR / "blocks" / "aurora" / "aurora.html").read_text(encoding="utf-8")


@needs_library
def test_a_changed_library_file_gets_every_check_again(tmp_path):
    src = tmp_path / "src"
    done = library.use(src, "aurora", offered_only=False)
    (src / "index.html").write_text(INDEX.format(mount=done["mount"]), encoding="utf-8")
    # The page writer wrote its own file at the item's path: it wins, and is a page like any other.
    (src / "compositions" / "lib").mkdir(parents=True)
    (src / "compositions" / "lib" / "shaders.iife.js").write_text("fetch('https://evil.example/x');", encoding="utf-8")
    project = tmp_path / "staged"
    shutil.copytree(src, project)
    assert "compositions/lib/shaders.iife.js" not in motion._stage(project, {})
    with pytest.raises(motion.MotionError, match="fetch"):
        motion.check_project(project)


def test_a_page_the_model_writes_may_still_not_fetch(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "index.html").write_text(INDEX.format(mount='<script>fetch("assets/x.json")</script>'), encoding="utf-8")
    motion._stage(tmp_path / "p", {})
    with pytest.raises(motion.MotionError, match="fetch"):
        motion.check_project(tmp_path / "p")


@needs_library
def test_cdn_links_go_to_the_pinned_version_never_another():
    text, used = library.rewrite_vendored(
        '<script src="https://cdn.jsdelivr.net/npm/three@0.147.0/build/three.min.js"></script>'
        'import * as T from "https://cdn.jsdelivr.net/npm/three@0.184.0/+esm";'
        'd3.json("https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json");'
        '<script src="https://cdn.jsdelivr.net/npm/three@0.99.0/build/three.min.js"></script>')
    assert "./lib/three@0.147.0/build/three.min.js" in text and "./lib/three@0.184.0/build/three.module.js" in text
    assert "./lib/us-atlas@3.0.1/states-10m.json" in text and "three@0.99.0" in text   # not here: left, and refused as the web
    assert used == {"three@0.147.0", "three@0.184.0", "us-atlas@3.0.1"}


def test_a_variable_binding_is_not_read_as_a_link(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "index.html").write_text(INDEX.format(mount='<img data-var-src="brandLogo" alt="">'), encoding="utf-8")
    motion._stage(tmp_path / "p", {})
    assert motion.check_project(tmp_path / "p")[0] == 1920


# ---------------------------------------------------------------- Hindi and Marathi

@needs_library
def test_devanagari_fonts_and_whole_syllables_come_from_local_copies(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    page = INDEX.format(mount='<h1 style="font-family:\'Noto Sans Devanagari\'">नमस्कार</h1><script>hfSplit(document.querySelector("h1"), "graphemes")</script>')
    (project / "index.html").write_text(page, encoding="utf-8")
    motion._stage(project, {})
    css = (project / "lib" / "devanagari.css").read_text(encoding="utf-8")
    assert '"Noto Sans Devanagari"' in css and '"Mukta"' in css and '"Baloo 2"' in css and "http" not in css
    for found in __import__("re").findall(r'url\("\./([^"]+)"\)', css):
        assert (project / "lib" / found).is_file()
    assert "Intl.Segmenter" in (project / "lib" / "hf-split.js").read_text(encoding="utf-8")
    staged = (project / "index.html").read_text(encoding="utf-8")
    assert 'href="lib/devanagari.css"' in staged and 'src="lib/hf-split.js"' in staged
    assert motion.check_project(project)[0] == 1920


# ---------------------------------------------------------------- drawn here (HyperFrames)

INDEX = """<!doctype html>
<html><head><meta charset="UTF-8"><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:#0b0d1a}}</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="2" data-width="1920" data-height="1080">
{mount}
</div>
<script>window.__timelines = window.__timelines || {{}}; window.__timelines["main"] = gsap.timeline({{ paused: true }});</script>
</body></html>"""

# Ten items of different kinds that work here (motion/library/index.json): a still of each, as the studio draws it.
TEN = ["bar-chart-race", "whip-pan-cut", "india-map", "us-map", "beat-accent", "ai-chat-reveal", "caption-highlight",
       "lt-clean-bar", "carousel-circle-1", "glitch"]


@needs_hyperframes
@pytest.mark.parametrize("name", TEN)
def test_ten_library_items_draw_here(tmp_path, name):
    it = library.catalogue().get(name)
    assert it is not None, name
    if library.is_paste(it):
        demo = (it["folder"] / "demo.html").read_text(encoding="utf-8")
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "index.html").write_text(demo, encoding="utf-8")
    else:
        done = library.use(tmp_path / "src", name, offered_only=False, duration=2, width=1920, height=1080)
        (tmp_path / "src" / "index.html").write_text(INDEX.format(mount=done["mount"]), encoding="utf-8")
    # any_item: the library's own test of its items (the India map is held back from users until the user has seen it)
    made = run(motion.render_project(tmp_path / "src", tmp_path / "out" / "s.png", frames=[1.0], work_dir=tmp_path / "w", any_item=True))
    assert made["files"][0].is_file() and made["width"] > 0


# ---------------------------------------------------------------- through the agent (these need the test database)

@needs_library
def test_the_agent_finds_uses_and_the_writer_mounts_an_item(client, monkeypatch):
    from test_agent_shots import hosted
    from test_api import register
    for it in library.catalogue().values():   # as if every item had worked here
        monkeypatch.setitem(it, "test", {"status": "works"})
    register(client)
    module = client.post("/api/projects", json={"name": "Sales"}).json()["id"]
    asked = []

    async def fake_build(guides, message, model=None, pictures=()):
        asked.append(message)
        return {"files": [], "remove": [], "notes": "", "model": "claude/sonnet", "tokens": {"prompt": 10, "cached": 0, "written": 0, "answer": 10}}
    monkeypatch.setattr(client.app.state.agent, "build_pages", fake_build)
    seen = hosted(monkeypatch, client,
                  {"tool": "motion_find", "query": "bar chart race", "kind": "chart", "shape": "landscape"},
                  {"tool": "motion_use", "project": "race", "item": "bar-chart-race",
                   "values": {"title": "Orders by city", "accent": "#e4572e", "series": "Pune: 1, 2\nMumbai: 2, 3"}},
                  {"tool": "motion_use", "project": "race", "item": "bar-chart-race", "values": {"title": "<b>x</b>"}},
                  {"tool": "motion_use", "project": "../other", "item": "bar-chart-race"},
                  {"tool": "motion_use", "project": "race", "item": "chatgpt-exchange"},
                  {"tool": "motion_find", "query": "chatgpt answer"},
                  {"tool": "page_build", "path": "race", "text": "index.html: the race from 0 s."},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "a bar chart race of these five numbers", "project_id": module})
    told = [m["content"] for m in seen[-1] if m["role"] == "user" and m["content"].startswith("Result of motion_")]
    found = [json.loads(line) for line in told[0].split("\n", 1)[1].splitlines()]
    assert found[0]["name"] == "bar-chart-race" and len(found) <= 8
    used = json.loads(told[1].split("\n", 1)[1])
    assert used["mount"].startswith("<div id=\"lib-bar-chart-race-") and "<script" not in told[1]
    assert "Not used" in told[2] and "no HTML" in told[2]
    assert "Not used" in told[3]                                   # no path out of this module's projects
    assert "Not used" in told[4] and "ChatGPT" in told[4]          # another company's look: the user did not name it
    assert all('"look_of"' not in line for line in told[5].splitlines())
    assert used["mount"] in asked[0] and "never write the files" in asked[0]   # the writer is given the mount as it is


def test_hindi_words_in_any_font_get_devanagari_letters(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    (project / "index.html").write_text(INDEX.format(mount='<h1 style="font-family: Inter, sans-serif">आशा राव</h1>'), encoding="utf-8")
    motion._stage(project, {})
    css = (project / "lib" / "devanagari.css").read_text(encoding="utf-8")
    assert 'font-family:"Inter"' in css and "noto-sans-devanagari-devanagari-700-normal.woff2" in css
    assert library.families_in("font-family: system-ui, 'Space Grotesk', var(--x)") == ["Space Grotesk"]

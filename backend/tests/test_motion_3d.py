"""Task 21 Part 6: 3D, transitions and backgrounds. A 3D model (.glb) as media, checked when it comes in and again before
a render uses it; the library's 3D, glass, transition and background items found and filled with the user's own media;
the studio's shader-transition item between two pictures; the expected render time of a heavy film said before it
starts. Done when a product turntable of a made-up product renders the same way twice. Nothing is downloaded and no
model is called: the products are made here (glb_maker.py)."""

import asyncio
import json
import re
import subprocess
import time

import psycopg
import pytest
from PIL import Image, ImageDraw

from glb_maker import bottle
from scene import glb, library, media, motion, schema
from test_api import after, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, as_

ready = motion.status()["ready"]
fetched = (library.REGISTRY_DIR / "registry.json").is_file() and library.LOCK_FILE.is_file() and library.VENDOR_DIR.is_dir()
needs_library = pytest.mark.skipif(not fetched, reason="the library is not fetched here (scripts/fetch_motion_library.py)")
needs_hyperframes = pytest.mark.skipif(not (ready and fetched), reason="HyperFrames or the library is not installed here")

INDEX = """<!doctype html>
<html><head><meta charset="UTF-8"><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:#e9e4da}}</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{seconds:g}" data-width="1920" data-height="1080">
{mount}
</div>
<script>window.__timelines = window.__timelines || {{}}; window.__timelines["main"] = gsap.timeline({{ paused: true }});</script>
</body></html>"""


def run(coro):
    return asyncio.run(coro)


def heavy_film(folder):
    """A 40 s film with the product turntable four times (0, 6, 12 and 18 s): a heavy one."""
    mounts = [library.use(folder, "product-turntable", {"model_url": "m.glb", "turns": n + 1}, start=6 * n, duration=6)["mount"]
              for n in range(4)]
    (folder / "index.html").write_text(INDEX.format(seconds=40, mount="\n".join(mounts)), encoding="utf-8")


def project_with(folder, name, values=None, seconds=2.0, **more):
    """A project at `folder` with one library item mounted for `seconds`, as the agent and its writer make it."""
    done = library.use(folder, name, values or {}, duration=seconds, **more)
    (folder / "index.html").write_text(INDEX.format(seconds=seconds, mount=done["mount"]), encoding="utf-8")
    return done


# ---------------------------------------------------------------------------------------------- the .glb itself

def test_a_made_up_bottle_is_a_glb_the_render_may_use():
    facts = glb.check(bottle())
    assert facts["meshes"] == 3 and facts["pictures"] == 1 and facts["triangles"] > 500


@pytest.mark.parametrize("data, said", [
    (bottle(external_buffer=True), "points outside itself"),                           # its geometry in another file
    (bottle(external_image="https://evil.example/label.png"), "points outside itself"),   # a picture on the web
    (bottle(external_image="../../secret.key"), "points outside itself"),               # a path off its folder
    (bottle(external_image="file:///C:/Scene/Data/secrets/x.png"), "points outside itself"),
    (bottle(draco=True), "Draco"),                                                       # needs a decoder that isn't here
    (bottle(version=1), "version 1"),
    (bottle()[:-8], "header says"),                                                      # cut short
    (b"<html><script>fetch('https://x')</script></html>" * 4, "not a binary glTF"),     # a page named .glb
], ids=["buffer-file", "picture-on-web", "picture-path", "picture-file-url", "draco", "version-1", "cut-short", "a-page"])
def test_a_glb_that_points_outside_or_cant_be_read_is_refused(data, said):
    with pytest.raises(glb.GlbError, match=said):
        glb.check(data)


def test_a_glb_over_the_limit_is_refused_before_it_is_read(tmp_path):
    big = tmp_path / "big.glb"
    big.write_bytes(bottle(pad_to=glb.GLB_MOST + 1024))
    with pytest.raises(glb.GlbError, match="larger than 40 MB"):
        glb.check_file(big)
    with pytest.raises(glb.GlbError, match="larger than 40 MB"):
        glb.check(big.read_bytes())


def _glb_of(scene, binary=b""):
    """A .glb of this JSON (and binary chunk), its header right: for the malformed cases."""
    import struct
    text = scene if isinstance(scene, bytes) else json.dumps(scene).encode()
    text += b" " * (-len(text) % 4)
    body = struct.pack("<II", len(text), 0x4E4F534A) + text
    if binary:
        binary += b"\0" * (-len(binary) % 4)
        body += struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


MESH = {"asset": {"version": "2.0"}, "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}]}


def test_an_accessor_with_no_data_of_its_own_is_refused():
    """The zero-fill bomb: 200 bytes asking the loader for 2 billion zeroed VEC4s (32 GB in Chrome)."""
    bomb = _glb_of(dict(MESH, accessors=[{"componentType": 5126, "count": 2_000_000_000, "type": "VEC4"}]))
    assert len(bomb) < 300
    with pytest.raises(glb.GlbError, match="no data of its own"):
        glb.check(bomb)


def test_a_picture_over_8192_px_is_refused_from_its_header():
    import io
    wide = io.BytesIO()
    Image.new("L", (8200, 4)).save(wide, "PNG")   # a few hundred bytes, 8200 px wide: never decoded by the check
    with pytest.raises(glb.GlbError, match="8200x4 px; a texture is at most 8192"):
        glb.check(bottle(picture=wide.getvalue()))
    jpeg = io.BytesIO()
    Image.new("RGB", (64, 32)).save(jpeg, "JPEG")
    assert glb._picture_size(jpeg.getvalue()) == (64, 32)
    with pytest.raises(glb.GlbError, match="not a PNG or JPEG"):
        glb.check(bottle(picture=b"GIF89a" + b"\0" * 64))


@pytest.mark.parametrize("scene, said", [
    (dict(MESH, extensionsUsed=[{"a": 1}]), "not a list of names"),
    (dict(MESH, extensionsUsed="KHR_draco_mesh_compression"), "extensionsUsed is not a list"),   # never split into letters
    (dict(MESH, extensionsRequired=5), "extensionsRequired is not a list"),
    ({"asset": {"version": "2.0"}, "meshes": [{"primitives": 5}]}, "primitives are not a list"),
    ({"asset": {"version": "2.0"}, "meshes": [{"primitives": [5]}]}, "primitive can't be read"),
    ({"asset": {"version": "2.0"}, "meshes": [5]}, "a mesh can't be read"),
    ({"asset": {"version": "2.0"}, "meshes": {"a": 1}}, "meshes is not a list"),
    ({"asset": "2.0", "meshes": []}, "glTF 2.0"),
    (dict(MESH, buffers=[5]), "buffer is larger"),
    (dict(MESH, accessors=[{"bufferView": "x", "componentType": 5126, "count": 1, "type": "VEC3"}]), "names data that isn't there"),
    (dict(MESH, images=[{"bufferView": None}]), "not inside the file"),
    (b'{"asset":{"version":"2.0"},"x":' + b"[" * 100_000 + b"]" * 100_000 + b"}", "nests more than"),
    (b'{"asset":{"version":"2.0"},"x":' + b"[" * 200 + b"]" * 200 + b"}", "nests more than"),
], ids=["ext-object", "ext-string", "ext-number", "primitives-number", "primitive-number", "mesh-number", "meshes-object",
        "asset-string", "buffer-number", "view-string", "picture-none", "deep-100000", "deep-200"])
def test_a_malformed_scene_is_a_clean_refusal(scene, said):
    with pytest.raises(glb.GlbError, match=said):
        glb.check(_glb_of(scene))


def test_staging_a_malformed_glb_is_a_clean_motion_error(tmp_path):
    bad = tmp_path / "bad.glb"
    bad.write_bytes(_glb_of(b'{"asset":{"version":"2.0"},"x":' + b"[" * 100_000 + b"]" * 100_000 + b"}"))
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "index.html").write_text(INDEX.format(seconds=1, mount=""), encoding="utf-8")
    with pytest.raises(motion.MotionError, match="3D model m.glb can't be used: its scene nests"):
        motion._stage(tmp_path / "p", {"m.glb": bad})


@needs_library
def test_a_link_or_a_path_is_never_an_items_words():
    exploded = library.catalogue()["exploded-stack"]
    for bad in ("https://x.example/a", "/etc/passwd", "%2e%2e/x", "C:/x", "javascript:alert(1)", "data:text/html,hi"):
        with pytest.raises(library.LibraryError, match="plain words"):   # javascript: is refused as HTML first
            library.check_values(exploded, {"title": bad})
    for fine in ("Pune: 1, 2", "Coming soon...", "Order at brand.com", "12:30"):
        assert library.check_values(exploded, {"layer_1": fine[:22]})[0]["layer_1"] == fine[:22]


# ---------------------------------------------------------------------------------------------- the items

@needs_library
def test_3d_items_take_their_variables_from_their_pages():
    items = library.catalogue()
    turntable = library.summary(items["product-turntable"])
    assert "model_url (model: a .glb media name)" in turntable["variables"] and "renders" in turntable
    logo = [v["id"] for v in items["extruded-logo"]["variables"]]
    assert logo[:2] == ["text", "tagline"] and "finish" in logo
    with pytest.raises(library.LibraryError, match="at most 8 characters"):   # the page's own maxLength holds
        library.check_values(items["extruded-logo"], {"text": "TOOLONGWORD"})
    assert library.check_values(items["glass-hero"], {"headline": "MIST", "shape": "ring"})[0] == {"headline": "MIST", "shape": "ring"}


@needs_library
def test_a_model_is_a_glb_of_the_renders_media_and_nothing_else():
    turntable = library.catalogue()["product-turntable"]
    values, wanted = library.check_values(turntable, {"model_url": "monsoon-mist.glb", "product_name": "MIST"})
    assert values == {"model_url": "assets/monsoon-mist.glb", "product_name": "MIST"} and wanted == ["monsoon-mist.glb"]
    assert library.check_values(turntable, {"model_url": ""}) == ({"model_url": ""}, [])   # the item's own can
    for bad in ("https://evil.example/m.glb", "//evil.example/m.glb", "m.gltf", "../m.glb", "C:/Scene/m.glb", "label.png",
                "\\\\zoro\\share\\m.glb", "m.glb?x=1"):
        with pytest.raises(library.LibraryError, match="never a path or a link"):
            library.check_values(turntable, {"model_url": bad})


@needs_library
def test_the_agent_finds_3d_transitions_backgrounds_and_glass():
    names = lambda found: [f["name"] for f in found]
    assert names(library.find("product turntable"))[0] == "product-turntable"
    assert {"extruded-logo", "exploded-stack", "product-turntable"} <= set(names(library.find("3d", kind="3d")))
    assert "shader-transition" in names(library.find("shader transition between two shots", kind="transition"))
    assert "glass-hero" in names(library.find("glass"))
    backgrounds = library.find("moving background", kind="background")
    assert backgrounds and all(library.offered(library.catalogue()[b["name"]]) for b in backgrounds)
    assert "lottie-character-walk" in names(library.find("lottie character"))


@needs_library
def test_the_shader_transition_takes_two_pictures_never_a_clip():
    item = library.catalogue()["shader-transition"]
    assert library.offered(item) and item["own"]
    values, wanted = library.check_values(item, {"from": "a.png", "to": "b.jpg", "shader": "whip-pan", "seconds": 1})
    assert values["from"] == "assets/a.png" and wanted == ["a.png", "b.jpg"]
    with pytest.raises(library.LibraryError, match="never a path or a link"):
        library.check_values(item, {"from": "shot.mp4"})
    with pytest.raises(library.LibraryError, match="one of"):
        library.check_values(item, {"shader": "path-traced"})
    shaders = (library.OWN_DIR / "shader-transition" / "shaders.js").read_text(encoding="utf-8")
    assert all('"{}"'.format(o) in shaders for o in item["variables"][2]["options"])
    assert "fetch(" not in shaders and "http" not in shaders.split("*/", 1)[1]


@needs_library
def test_a_moving_background_plays_as_long_as_it_is_mounted(tmp_path):
    items = library.catalogue()
    assert library.endless(items["aurora"]) and not library.endless(items["product-turntable"])
    done = library.use(tmp_path / "p", "aurora", {}, duration=12)
    assert 'data-duration="12"' in done["mount"] and "its own length" not in done["note"]
    entry = library.project_items(tmp_path / "p")["items"]["aurora"]
    target, page = library.variant_page(items["aurora"], entry["variants"][0])
    assert target in done["mount"] and re.search(r'data-duration="12"[^>]*data-no-timeline', page)
    pinned = items["aurora"]["primary"]["source"].read_text(encoding="utf-8")
    assert page.replace('data-duration="12"', 'data-duration="2"', 1) == pinned   # nothing else of the pinned page changes
    staged = tmp_path / "staged"
    import shutil
    shutil.copytree(tmp_path / "p", staged)
    assert target in library.stage_items(staged)   # approved, as the item's own page is
    turntable = library.use(tmp_path / "q", "product-turntable", {}, duration=12)   # a timeline item: its own length
    assert 'data-duration="6"' in turntable["mount"] and "its own length" in turntable["note"]
    with pytest.raises(library.LibraryError, match="at most 180 s"):
        library.use(tmp_path / "r", "aurora", {}, duration=200)
    with pytest.raises(library.LibraryError, match="its own length"):
        library.variant_page(items["product-turntable"], {"seconds": 12})
    odd = dict(items["aurora"], primary=dict(items["aurora"]["primary"], source=tmp_path / "odd.html"))
    (tmp_path / "odd.html").write_text('<div data-composition-id="aurora" data-no-timeline data-duration=2></div>', encoding="utf-8")
    with pytest.raises(library.LibraryError, match="length can't be changed"):   # no quoted length to change: refused
        library.variant_page(odd, {"seconds": 12})


@needs_library
def test_path_traced_3d_is_not_offered():
    item = library.catalogue()["path-traced-3d"]
    assert item["kind"] == "example" and not library.offered(item) and not library.stageable(item)
    assert library.find("path traced 3d") == [] or "path-traced-3d" not in [f["name"] for f in library.find("path traced 3d")]


# ---------------------------------------------------------------------------------------------- expected render time

@needs_library
def test_a_heavy_film_knows_its_render_time_from_part_1(tmp_path):
    heavy = tmp_path / "heavy"
    heavy_film(heavy)
    expected = library.expected_render(heavy)
    rate = library.catalogue()["product-turntable"]["test"]["render_per_second"]
    assert expected["items"] == ["product-turntable"] and expected["seconds"] >= library.HEAVY_SECONDS
    # Part 1's plain page, the check, 40 s of page, and the item's start once and its 24 s of turning
    assert expected["seconds"] == round(7.3 + library.CHECK_SECONDS + 40 + rate * (library.ITEM_ONCE + library.ITEM_EACH * 24))
    one = tmp_path / "one"
    project_with(one, "product-turntable", {"model_url": "m.glb"}, seconds=6)
    assert library.expected_render(one)["seconds"] < library.HEAVY_SECONDS   # one 6 s turn: no time said (23 s here)
    assert library.expected_render(heavy, fps=60)["seconds"] > expected["seconds"]   # twice the frames
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "index.html").write_text(INDEX.format(seconds=3, mount="<h1>Hello</h1>"), encoding="utf-8")
    assert library.expected_render(plain)["seconds"] < library.HEAVY_SECONDS and library.expected_render(plain)["items"] == []
    assert library.expected_render(tmp_path / "none") is None
    gone = tmp_path / "gone"   # mounted once, then left out of index.html by the writer: not counted
    project_with(gone, "product-turntable", {"model_url": "m.glb"}, seconds=6)
    (gone / "index.html").write_text(INDEX.format(seconds=6, mount="<h1>Hello</h1>"), encoding="utf-8")
    assert library.expected_render(gone)["items"] == [] and library.expected_render(gone)["seconds"] == \
        library.expected_render(plain)["seconds"] + 3
    assert library.said_time(20) == "under half a minute" and library.said_time(44) == "about 40 s" and library.said_time(200) == "about 3 min"


# ---------------------------------------------------------------------------------------------- what a render may reach

@needs_library
def test_staging_checks_the_glb_again(tmp_path):
    src = tmp_path / "p"
    project_with(src, "product-turntable", {"model_url": "m.glb"})
    good, bad = tmp_path / "good.glb", tmp_path / "bad.glb"
    good.write_bytes(bottle())
    bad.write_bytes(bottle(external_image="https://evil.example/x.png"))
    staged = tmp_path / "staged"
    import shutil
    shutil.copytree(src, staged)
    motion._stage(staged, {"m.glb": good})
    assert (staged / "assets" / "m.glb").read_bytes() == good.read_bytes()
    again = tmp_path / "again"
    shutil.copytree(src, again)
    with pytest.raises(motion.MotionError, match="3D model m.glb can't be used: it points outside itself"):
        motion._stage(again, {"m.glb": bad})
    assert not (again / "assets" / "m.glb").exists()


@pytest.mark.parametrize("value", ["https://evil.example/m.glb", "//evil.example/m.glb", "../../secret.glb", "C:/Scene/Data/m.glb",
                                   "\\\\zoro\\share\\m.glb", "file:///C:/x.glb", "http://127.0.0.1:8188/view?x=m.glb",
                                   "https://x.example/model", "/abs/path.glb", "%2e%2e/secret.glb", "%252e%252e%252fsecret.glb",
                                   "\\abs\\m.glb", "data:model/gltf-binary;base64,Z2xURg==", "https://brand.example"])
def test_a_page_may_not_give_an_item_a_link_or_a_path(tmp_path, value):
    project = tmp_path / "p"
    project.mkdir()
    values = json.dumps({"model_url": value}).replace('"', "&quot;")
    mount = ('<div id="m" class="clip" data-composition-id="product-turntable" data-composition-src="compositions/x.html" '
             'data-start="0" data-duration="1" data-track-index="1" data-variable-values="{}"></div>'.format(values))
    (project / "index.html").write_text(INDEX.format(seconds=1, mount=mount), encoding="utf-8")
    (project / "compositions").mkdir()
    (project / "compositions" / "x.html").write_text("<template><div data-composition-id='product-turntable'></div></template>", encoding="utf-8")
    motion._stage(project, {})
    with pytest.raises(motion.MotionError, match="is a link or a path") as refused:
        motion.check_project(project)
    assert "gsap" not in str(refused.value)   # the one problem is the value


def test_words_that_name_a_site_stay_words(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    values = json.dumps({"caption": "Order at https://monsoonmist.example", "cta": "monsoonmist.example",
                         "line": "Pune: 1, 2", "soon": "Coming soon...", "time": "12:30", "sale": "Sale: 50% off",
                         "path_like": "Ready/Set/Go"}).replace('"', "&quot;")
    mount = '<div id="m" class="clip" data-start="0" data-duration="1" data-variable-values="{}"></div>'.format(values)
    (project / "index.html").write_text(INDEX.format(seconds=1, mount=mount), encoding="utf-8")
    motion._stage(project, {})
    assert motion.check_project(project)[0] == 1920


def test_a_page_that_loads_a_model_from_the_web_is_refused(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    page = INDEX.format(seconds=1, mount='<script type="module">import { GLTFLoader } from '
                                         '"https://evil.example/GLTFLoader.js"; new GLTFLoader().load("assets/m.glb");</script>')
    (project / "index.html").write_text(page, encoding="utf-8")
    motion._stage(project, {})
    with pytest.raises(motion.MotionError, match="an import of https://evil.example"):
        motion.check_project(project)
    fetching = INDEX.format(seconds=1, mount='<script>fetch("https://evil.example/m.glb")</script>')
    (project / "index.html").write_text(fetching, encoding="utf-8")
    motion._stage(project, {})
    with pytest.raises(motion.MotionError, match="fetch"):
        motion.check_project(project)
    assert "http" not in motion.POLICY and "connect-src" not in motion.POLICY   # connections fall back to 'self'


# ---------------------------------------------------------------------------------------------- the library kind

def test_0045_model_kind_up_down_up(scratch):  # noqa: F811
    def add(conn, kind):
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        user = conn.execute("INSERT INTO users (email, name, password_hash, role, created) VALUES (%s, 'M', 'x', 'user', now()) "
                            "RETURNING id", ("m{}@example.com".format(time.time_ns()),)).fetchone()[0]
        conn.execute("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, created) "
                     "VALUES (%s, 'upload/file', %s, 'm', 'm.glb', '', '{}', '{}', now())", (user, kind))

    schema.upgrade(scratch, "0045")
    with psycopg.connect(scratch, autocommit=True) as conn:
        add(conn, "model")
        with pytest.raises(psycopg.errors.CheckViolation):
            add(conn, "spreadsheet")
    with pytest.raises(Exception, match="3D models are in the library"):   # refused while a model is there
        schema.downgrade(scratch, "0044")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("DELETE FROM generations WHERE kind = 'model'")
    schema.downgrade(scratch, "0044")
    with psycopg.connect(scratch, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            add(conn, "model")
    schema.upgrade(scratch, "0045")
    with psycopg.connect(scratch, autocommit=True) as conn:
        add(conn, "model")


# ---------------------------------------------------------------------------------------------- through the studio

def _upload(client, module, data, name="monsoon-mist.glb"):
    return client.post("/api/library/upload", files={"file": (name, data, "model/gltf-binary")}, data={"project_id": str(module)})


def _project_folder(client, user_id, module, name):
    from scene import pages
    folder = pages.root(client.app.state.assets_dir.parent, user_id, module) / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def test_a_glb_comes_in_through_the_library_upload(client):
    register(client)
    module = client.post("/api/projects", json={"name": "Mist"}).json()["id"]
    made = _upload(client, module, bottle())
    assert made.status_code == 200, made.text
    item = made.json()
    assert item["kind"] == "model" and item["context"] == {"meshes": 3, "triangles": item["context"]["triangles"], "pictures": 1}
    assert client.get("/api/library/{}/file".format(item["id"])).content == bottle()
    outside = _upload(client, module, bottle(external_image="https://evil.example/x.png"))
    assert outside.status_code == 400 and "points outside itself" in outside.json()["detail"]
    assert _upload(client, module, bottle(draco=True)).status_code == 400
    assert _upload(client, module, b"<html>not a model</html>" * 10).status_code == 400
    big = _upload(client, module, bottle(pad_to=glb.GLB_MOST + 4096))
    assert big.status_code == 413 and "40 MB" in big.json()["detail"]
    kinds = [r["kind"] for r in client.app.state.db.all("SELECT kind FROM generations")]
    assert kinds == ["model"]   # nothing refused was kept


@needs_library
def test_another_persons_glb_is_never_a_render_media(client):
    bob = register(client, **BOB)
    ada = register(client)
    ada_module = client.post("/api/projects", json={"name": "Mist"}).json()["id"]
    ada_model = _upload(client, ada_module, bottle()).json()["id"]
    as_(client, BOB)
    module = client.post("/api/projects", json={"name": "Spin"}).json()["id"]
    project_with(_project_folder(client, bob["id"], module, "spin"), "product-turntable", {"model_url": "m.glb"})
    body = {"op": "html", "project": "spin", "project_id": module, "frames": [0.5]}
    theirs = client.post("/api/edit/film", json=dict(body, media=[{"name": "m.glb", "item": ada_model}]))
    assert theirs.status_code == 404 and ada["id"] != bob["id"]
    own = _upload(client, module, bottle()).json()["id"]
    as_png = client.post("/api/edit/film", json=dict(body, media=[{"name": "m.png", "item": own}]))
    assert as_png.status_code == 400 and "3D model must be named" in as_png.json()["detail"]
    picture = client.post("/api/library/upload", files={"file": ("p.png", _png((10, 20, 30)), "image/png")},
                          data={"project_id": str(module)}).json()["id"]
    named_glb = client.post("/api/edit/film", json=dict(body, media=[{"name": "m.glb", "item": picture}]))
    assert named_glb.status_code == 400 and "only a 3D model may be" in named_glb.json()["detail"]


@needs_library
def test_a_heavy_film_says_its_render_time_before_it_starts(client):
    me = register(client)
    module = client.post("/api/projects", json={"name": "Mist"}).json()["id"]
    model = _upload(client, module, bottle()).json()["id"]
    folder = _project_folder(client, me["id"], module, "spin")
    heavy_film(folder)
    from scene.db import as_everyone   # a 40 s film costs more than a test organization starts with (27 Dec: films are paid)
    with as_everyone():
        client.app.state.db.run("UPDATE organizations SET credits = credits + 5000 WHERE id = ?",
                                (client.app.state.credits.payer_for(me, module).org_id,))
    queued = client.post("/api/edit/film", json={"op": "html", "project": "spin", "project_id": module,
                                                 "media": [{"name": "m.glb", "item": model}]}).json()
    client.delete("/api/jobs/{}".format(queued["job"]))   # only what it says before it starts is tested here
    expected = library.expected_render(folder)["seconds"]
    assert queued["expected"] == expected >= library.HEAVY_SECONDS
    job = after(client, queued["job"])
    assert job["est_seconds"] == expected and "{} to render".format(library.said_time(expected)) in job["summary"]
    assert "credit" not in job["summary"].lower()
    stills = client.post("/api/edit/film", json={"op": "html", "project": "spin", "project_id": module, "frames": [1],
                                                 "media": [{"name": "m.glb", "item": model}]}).json()
    client.delete("/api/jobs/{}".format(stills["job"]))
    assert "expected" not in stills   # stills are quick: no time said


def test_the_agent_is_told_an_attached_model_is_one():
    from scene.api.workspace import attachment_line
    assert attachment_line({"tag": "@1", "name": "Monsoon Mist", "kind": "model"}) == \
        "@1 Monsoon Mist (a 3D model (.glb), for the 3D motion items)"


# ---------------------------------------------------------------------------------------------- drawn here

def _png(colour, size=(320, 180), mark=None):
    import io
    picture = Image.new("RGB", size, colour)
    if mark:
        ImageDraw.Draw(picture).ellipse([size[0] // 3, size[1] // 4, size[0] * 2 // 3, size[1] * 3 // 4], fill=mark)
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def _frames_md5(video):
    found = subprocess.run([media.ffmpeg_path(), "-v", "error", "-i", str(video), "-f", "framemd5", "-"], capture_output=True,
                           text=True, check=True).stdout
    return [line.rsplit(",", 1)[1].strip() for line in found.splitlines() if line and not line.startswith("#")]


@needs_hyperframes
def test_done_when_a_product_turntable_renders_the_same_way_twice(tmp_path):
    """The made-up Monsoon Mist bottle (.glb) on the library's product turntable, rendered twice from the same project:
    every frame the same, bit for bit (no tolerance: HyperFrames seeks a paused timeline and Chrome's software WebGL draws
    the same pixels each time; measured on 27 Dec 2026, two renders gave the same file)."""
    src = tmp_path / "src"
    project_with(src, "product-turntable", {"model_url": "monsoon-mist.glb", "caption": "Monsoon Mist · 50 ml",
                                             "background": "#e9e4da"}, seconds=1.5)
    model = tmp_path / "monsoon-mist.glb"
    model.write_bytes(bottle())
    videos = []
    for n in (1, 2):
        made = run(motion.render_project(src, tmp_path / "out{}".format(n) / "turn.mp4", work_dir=tmp_path / "w{}".format(n),
                                         media_files={"monsoon-mist.glb": model}, review=False))
        assert made["width"] == 1920 and abs(made["seconds"] - 1.5) < 0.1
        videos.append(made["files"][0])
    first, second = _frames_md5(videos[0]), _frames_md5(videos[1])
    assert len(first) == 45 and first == second
    assert len(set(first)) > 30   # it turns: the frames differ from each other
    # the bottle, not the item's own can: its teal glass at the middle of the frame
    still = tmp_path / "mid.png"
    subprocess.run([media.ffmpeg_path(), "-v", "error", "-y", "-ss", "0.75", "-i", str(videos[0]), "-frames:v", "1", str(still)], check=True)
    r, g, b = Image.open(still).convert("RGB").getpixel((960, 420))
    assert g > r + 10 and b > r + 10, (r, g, b)   # the can there is a yellow label: blue far under red


@needs_hyperframes
def test_the_shader_transition_lays_a_shader_between_two_pictures(tmp_path):
    src = tmp_path / "src"
    project_with(src, "shader-transition", {"from": "a.png", "to": "b.png", "shader": "cross-warp-morph", "seconds": 1}, seconds=2)
    (tmp_path / "a.png").write_bytes(_png((200, 30, 30), mark=(250, 220, 40)))
    (tmp_path / "b.png").write_bytes(_png((30, 60, 200), mark=(240, 240, 240)))
    made = run(motion.render_project(src, tmp_path / "out" / "s.png", frames=[0.0, 0.5, 1.5], work_dir=tmp_path / "w",
                                     media_files={"a.png": tmp_path / "a.png", "b.png": tmp_path / "b.png"}))
    at = {e["at"]: f for e, f in zip(made["each"], made["files"])}
    corner = lambda t: Image.open(at[t]).convert("RGB").getpixel((40, 40))
    assert corner(0.0)[0] > 150 and corner(0.0)[2] < 80          # the first picture before the cut
    assert corner(1.5)[2] > 150 and corner(1.5)[0] < 80          # the second after it
    mid = Image.open(at[0.5]).convert("RGB")
    assert mid.tobytes() not in (Image.open(at[0.0]).convert("RGB").tobytes(), Image.open(at[1.5]).convert("RGB").tobytes())


@needs_hyperframes
def test_the_agent_puts_the_users_bottle_on_the_turntable(client, monkeypatch):
    """motion_use with the user's .glb, the writer's page with its mount, render_html with the model as media: stills."""
    from test_looks import scripted
    me = register(client)
    module = client.post("/api/projects", json={"name": "Mist"}).json()["id"]
    model = _upload(client, module, bottle()).json()["id"]

    async def fake_build(guides, message, model=None, pictures=()):
        mount = re.search(r"`(<div id=\"lib-product-turntable-[^`]+)`", message).group(1)
        return {"files": [{"path": "index.html", "text": INDEX.format(seconds=2, mount=mount)}], "remove": [], "notes": "",
                "model": "claude/sonnet", "tokens": {"prompt": 10, "cached": 0, "written": 0, "answer": 10}}
    monkeypatch.setattr(client.app.state.agent, "build_pages", fake_build)
    told = []

    def note(call):
        def make(messages):
            if messages[-1]["content"].startswith("Result of"):
                told.append(messages[-1]["content"])
            return call
        return make
    scripted(monkeypatch, client, [note(c) for c in (
        {"tool": "motion_use", "project": "spin", "item": "product-turntable", "values": {"model_url": "monsoon-mist.glb"}, "duration": 2},
        {"tool": "page_build", "path": "spin", "text": "index.html: the turntable from 0 s for 2 s."},
        {"tool": "render_html", "project": "spin", "frames": [0.5], "media": [{"name": "monsoon-mist.glb", "item": model}]},
        {"tool": "finish", "reply": "Here it is.", "steps": []})] + [note({"tool": "finish", "reply": "ok", "steps": []})])
    client.post("/api/agent/plan", json={"instruction": "turn my bottle on a turntable", "project_id": module})
    used = json.loads(told[0].split("\n", 1)[1])
    assert used["media"] == ["monsoon-mist.glb"] and "assets/monsoon-mist.glb" in used["mount"].replace("&quot;", '"')
    assert "heavy to draw" in used["note"]
    drawn = told[2]
    assert "Style frame" in drawn, drawn[:600]
    still = client.app.state.db.one("SELECT filename FROM generations WHERE user_id = ? AND name LIKE 'Style frame%'", (me["id"],))
    picture = Image.open(client.app.state.outputs.folder(me["id"]) / still["filename"]).convert("RGB")
    r, g, b = picture.getpixel((960, 420))
    assert g > r + 10 and b > r + 10, (r, g, b)   # the user's teal bottle, not the item's own yellow can

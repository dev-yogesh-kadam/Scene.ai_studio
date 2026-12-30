"""Test every item of the motion library once, here, as the studio will use it, and write motion/library/index.json.

    .venv/Scripts/python scripts/test_motion_library.py [--only name,name] [--redo] [--limit N] [--kind block|component]

For each item: a project whose index.html mounts it with its defaults (library.use), staged and checked as a render is
(motion._stage, check_project, HyperFrames' whole check), one still at its middle (kept as a JPEG in
motion/library/stills/), and a short render (its first RENDER_SECONDS) timed. The index says, for each item: works,
gpu (needs the graphics card: WebGPU or WebGL that headless Chrome here can't give), slow (more than SLOW seconds of
render a second of film), or fails, with the reason. Run with heavy.sh, one render at a time; it resumes where it
stopped (an item whose files are unchanged is not tested again unless --redo).

No model is called and nothing is downloaded: the items, libraries and fonts are the fetched, pinned copies.
"""

import argparse
import asyncio
import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from scene import library, motion  # noqa: E402

RENDER_SECONDS = 2.0
SLOW = 10.0              # seconds of render a second of film (at the item's own size, 30 fps), past the start-up
HARNESS = 2             # results of an older way of testing are tested again
BASE = {"seconds": 0.0}  # what a render of a plain page of the same span takes here (Chrome's start, the encoder)
STILL_SIDE = 1280
GPU_WORDS = ("webgpu", "navigator.gpu", "requestadapter", "gpu adapter", "webgl", "getcontext", "context lost")


def host_page(width, height, seconds, mount, lang="en", extra_head=""):
    """A plain host for one mounted item, with the design tokens the components read (as their demos set them)."""
    return """<!doctype html>
<html lang="{lang}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width={w}, height={h}">
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: #080b14; }}
#root {{ --bg: #080b14; --fg: #f8fafc; --muted: #94a3b8; --surface: #182033; --border: #3b4863; --brand: #22c55e;
  --accent: #38bdf8; --accent-2: #c5a3ff; --font-display: Inter, system-ui, sans-serif; --font-body: Inter, system-ui, sans-serif;
  --radius: 22px; --space-1: 8px; --space-2: 16px; --space-3: 32px; position: relative; width: {w}px; height: {h}px; overflow: hidden; }}
#root > [data-composition-src] {{ position: absolute; inset: 0; width: 100%; height: 100%; container-type: size; overflow: hidden; }}
</style>
{extra_head}
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-width="{w}" data-height="{h}" data-duration="{s:g}" data-fps="30">
{mount}
</div>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<script>window.__timelines = window.__timelines || {{}}; window.__timelines["main"] = window.__timelines["main"] || gsap.timeline({{ paused: true }});</script>
</body>
</html>
""".format(lang=lang, w=width, h=height, s=seconds, mount=mount, extra_head=extra_head)


def item_hash(item):
    h = hashlib.sha256()
    for f in item["files"]:
        h.update(f["target"].encode())
        h.update(Path(f["source"]).read_bytes())
    return h.hexdigest()[:16]


def blank(png):
    from PIL import Image, ImageStat
    with Image.open(png) as picture:
        stat = ImageStat.Stat(picture.convert("L").resize((160, 90)))
    return stat.stddev[0] < 1.5


def save_still(png, name):
    from PIL import Image
    library.STILLS_DIR.mkdir(parents=True, exist_ok=True)
    with Image.open(png) as picture:
        picture = picture.convert("RGB")
    picture.thumbnail((STILL_SIDE, STILL_SIDE))
    picture.save(library.STILLS_DIR / "{}.jpg".format(name), "JPEG", quality=82, optimize=True)


def kind_of_failure(text, item):
    said = text.lower()
    needs_gpu = "webgpu" in " ".join(item["tags"]).lower() or any(w in said for w in GPU_WORDS)
    return "gpu" if needs_gpu else "fails"


async def test_one(item, work):
    """{"status", "reason"?, "render_per_second"?, "check_seconds", "warnings"?}. A mountable item is mounted in a
    plain host as the studio mounts it; a "paste" component (markup to put in a scene, no composition of its own) is
    tested with its own demo page, which holds that markup."""
    seconds = float(item["duration"] or library._component_seconds(item) or 4)
    seconds = max(0.5, min(seconds, 30.0))
    width, height = int(item["width"] or 1920), int(item["height"] or 1080)
    folder = work / "src"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    paste = library.is_paste(item)
    extra = set()
    if paste:
        demo = item["folder"] / "demo.html"
        if not demo.is_file():
            return {"status": "fails", "reason": "a paste component with no demo to test it by", "paste": True}
        text = demo.read_text(encoding="utf-8")
        found = __import__("re").search(r'data-duration="([0-9.]+)"', text)
        seconds = float(found.group(1)) if found else seconds
        (folder / "index.html").write_text(text, encoding="utf-8")
        extra.add("index.html")   # the demo is the library's own page: its design is the item's
    else:
        used = library.use(folder, item["name"], words=item["name"] + " " + item["brand"], duration=seconds, start=0,
                           width=width, height=height, offered_only=False)
        (folder / "index.html").write_text(host_page(width, height, seconds, used["mount"]), encoding="utf-8")
    out = {"seconds": seconds, "size": "{}x{}".format(width, height), **({"paste": True} if paste else {})}
    with tempfile.TemporaryDirectory(dir=work / "tmp", ignore_cleanup_errors=True) as tmp:
        project = Path(tmp) / "project"
        shutil.copytree(folder, project)
        began = time.monotonic()
        try:
            approved = motion._stage(project, {}, any_item=True) | extra
            width, height, seconds = motion.check_project(project, approved)
            for page in project.rglob("*.html"):
                if page.relative_to(project).parts[0] != "lib":
                    page.write_text(motion.sealed(page.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            notes = await motion._check(project, None, approved)
        except motion.MotionError as error:
            return {**out, "status": kind_of_failure(str(error), item), "reason": str(error)[:600]}
        out["check_seconds"] = round(time.monotonic() - began, 1)
        if notes:
            out["warnings"] = [n[:200] for n in notes[:3]]
        at = round(seconds / 2, 2)
        shots = Path(tmp) / "stills"
        try:
            await motion._run([motion.node_path(), str(motion.CLI), "snapshot", str(project), "--at", "{:g}".format(at), "--no-end",
                               "--output", str(shots)], project.parent, timeout=300, scratch=tmp)
        except motion.MotionError as error:
            return {**out, "status": kind_of_failure(str(error), item), "reason": "still: " + str(error)[:500]}
        stills = sorted(shots.glob("*.png"))
        if not stills:
            return {**out, "status": "fails", "reason": "no still was made"}
        save_still(stills[0], item["name"])
        if blank(stills[0]):
            return {**out, "status": kind_of_failure("", item) if "webgpu" in " ".join(item["tags"]).lower() else "fails",
                    "reason": "the still at {:g} s is one flat colour".format(at)}
        # A WebGPU item renders whole on the graphics card (motion._run gives it --browser-gpu): HyperFrames 0.9.22 renders a
        # range (--end) by its span pipeline, which always uses SwiftShader and so finds no WebGPU adapter.
        gpu = motion.wants_gpu(project)
        span = seconds if gpu else min(RENDER_SECONDS, seconds)
        if gpu:
            out["gpu"] = True
        video = Path(tmp) / "short.mp4"
        began = time.monotonic()
        try:
            await motion._run([motion.node_path(), str(motion.CLI), "render", str(project), "--output", str(video), "--fps", "30",
                               *([] if gpu else ["--end", "{:g}".format(span)]), "--quiet"], project.parent, timeout=600, scratch=tmp)
        except motion.MotionError as error:
            return {**out, "status": kind_of_failure(str(error), item), "reason": "render: " + str(error)[:500]}
        took = time.monotonic() - began
        if not video.is_file() or not video.stat().st_size:
            return {**out, "status": "fails", "reason": "the render made no video"}
        # An item that says it works in several frames (the studio's own ad pieces): checked and a still made in each other
        # frame too, kept as <name>@<w>x<h>.jpg; one that fails or comes out flat there fails.
        for shape in (item.get("shapes") or []) if item["own"] else []:   # a registry item's shapes are only its own size
            other = SHAPES.get(shape)
            if not other or other == (width, height):
                continue
            problem = await shape_still(item, work, other, seconds)
            if problem:
                return {**out, "status": "fails", "reason": "{}: {}".format(shape, problem)[:600]}
            out.setdefault("shapes_checked", []).append(shape)
    out["render_seconds"] = round(took, 1)
    out["render_per_second"] = round(max(0.1, took - BASE["seconds"]) / span, 1)
    out["status"] = "slow" if out["render_per_second"] > SLOW else "works"
    return out


SHAPES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}


async def shape_still(item, work, size, seconds):
    """An item mounted at another frame's size: staged, checked as a render is, and a still at its end state (90% of its
    length), kept as <name>@<w>x<h>.jpg. Returns "" or what went wrong."""
    width, height = size
    folder = work / "shape"
    if folder.exists():
        shutil.rmtree(folder)
    used = library.use(folder, item["name"], duration=seconds, start=0, width=width, height=height, offered_only=False)
    (folder / "index.html").write_text(host_page(width, height, seconds, used["mount"]), encoding="utf-8")
    with tempfile.TemporaryDirectory(dir=work / "tmp", ignore_cleanup_errors=True) as tmp:
        project = Path(tmp) / "project"
        shutil.copytree(folder, project)
        try:
            approved = motion._stage(project, {}, any_item=True)
            motion.check_project(project, approved)
            for page in project.rglob("*.html"):
                if page.relative_to(project).parts[0] != "lib":
                    page.write_text(motion.sealed(page.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            await motion._check(project, None, approved)
            at = round(seconds * 0.9, 2)
            shots = Path(tmp) / "stills"
            await motion._run([motion.node_path(), str(motion.CLI), "snapshot", str(project), "--at", "{:g}".format(at), "--no-end",
                               "--output", str(shots)], project.parent, timeout=300, scratch=tmp)
        except motion.MotionError as error:
            return str(error)
        stills = sorted(shots.glob("*.png"))
        if not stills:
            return "no still was made"
        save_still(stills[0], "{}@{}x{}".format(item["name"], width, height))
        if blank(stills[0]):
            return "the still at {:g} s is one flat colour".format(at)
    return ""


async def baseline(work):
    """Seconds a render of RENDER_SECONDS of a plain page takes (start-up and encoding), the best of two."""
    best = None
    for _ in range(2):
        with tempfile.TemporaryDirectory(dir=work / "tmp", ignore_cleanup_errors=True) as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "index.html").write_text(host_page(1920, 1080, RENDER_SECONDS, '<div class="clip" data-start="0" data-duration="2" '
                                                          'data-track-index="1" style="color:#fff;font-size:80px">Base</div>'), encoding="utf-8")
            motion._stage(project, {}, any_item=True)
            began = time.monotonic()
            await motion._run([motion.node_path(), str(motion.CLI), "render", str(project), "--output", str(Path(tmp) / "b.mp4"),
                               "--fps", "30", "--quiet"], project.parent, timeout=600, scratch=tmp)
            took = time.monotonic() - began
            best = took if best is None else min(best, took)
    return best


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--redo", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--kind", default="")
    parser.add_argument("--work", default=str(ROOT / "motion" / ".library-test"))
    parser.add_argument("--fields", action="store_true", help="only write every tested item's families, fits, needs, "
                                                               "seconds, shapes and cost in the index (no render)")
    args = parser.parse_args()
    work = Path(args.work)
    (work / "tmp").mkdir(parents=True, exist_ok=True)
    try:
        index = json.loads(library.INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    index.setdefault("items", {})
    items = library.catalogue()
    if args.fields:   # Task 61's fields for items tested before them, by rule (a registry item) or its manifest (an own one)
        for name, result in index["items"].items():
            if name in items:
                result.update(library.fields_of({**items[name], "test": result}))
        library.INDEX_FILE.write_text(json.dumps(index, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        print("fields written for {} items".format(len(index["items"])))
        return
    names = [n for n in sorted(items) if items[n]["kind"] != "example"]
    if args.only:
        names = [n for n in args.only.split(",") if n in items]
    if args.kind:
        names = [n for n in names if items[n]["kind"] == args.kind]
    BASE["seconds"] = await baseline(work)
    index["base_render_seconds"] = round(BASE["seconds"], 1)
    print("a plain page's {:g} s render takes {:.1f} s here".format(RENDER_SECONDS, BASE["seconds"]), flush=True)
    done = 0
    for name in names:
        item = items[name]
        digest = item_hash(item)
        had = index["items"].get(name)
        if had and had.get("files") == digest and had.get("harness") == HARNESS and not args.redo:
            continue
        began = time.monotonic()
        try:
            result = await test_one(item, work)
        except library.LibraryError as error:
            result = {"status": "fails", "reason": "use: " + str(error)[:400]}
        except Exception as error:   # one item's fault never stops the rest
            result = {"status": "fails", "reason": "{}: {}".format(type(error).__name__, str(error)[:400])}
        result.update(files=digest, harness=HARNESS, kind=item["kind"], tested="{:.0f} s".format(time.monotonic() - began))
        result.update(library.fields_of({**item, "test": result}))   # families, fits, needs, seconds, shapes, cost (Task 61)
        if item["brand"]:
            result["look_of"] = item["brand"]
        index["items"][name] = result
        index["hyperframes"] = "0.9.22"
        index["registry_commit"] = json.loads(library.LOCK_FILE.read_text(encoding="utf-8"))["registry"]["commit"]
        library.INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
        library.INDEX_FILE.write_text(json.dumps(index, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        print("{:<40} {:<6} {}".format(name, result["status"], str(result.get("render_per_second") or result.get("reason", ""))[:160])
              .encode("ascii", "replace").decode(), flush=True)
        done += 1
        if args.limit and done >= args.limit:
            break
    counts = {}
    for r in index["items"].values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("index:", counts)


if __name__ == "__main__":
    asyncio.run(main())

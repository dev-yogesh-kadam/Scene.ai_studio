"""Task 21 Part 7 samples and timings, made by hand through heavy.sh (nothing paid, no model):

  python scripts/sample_part7.py <out folder>

A 30 s film of six scenes (1920x1080, 30 fps, each scene its own file, the fourth with a spelling mistake) is rendered
whole; the mistake is fixed with retouch.change (no page writer) and the film made again with retouch.update (only the
fourth scene drawn, the rest copied and proved frame by frame), and once more whole to compare. Then exports of it.

- part7-spelling-fix.mp4 and part7-spelling-before-after.png (the fourth scene before and after, side by side);
- part7-4k-vs-1080p.png: the same words cut from a 1080p and a 4K export, at the same size on screen;
- part7-see-through.mov (ProRes 4444 with alpha) and part7.gif;
- part7-timing.md: the whole render against the one-scene re-render, and each export's time.
"""

import asyncio
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from PIL import Image, ImageDraw  # noqa: E402

from scene import exports, layers, media, motion, pages, retouch  # noqa: E402

W, H, SCENES, EACH, FPS = 1920, 1080, 6, 5, 30
GROUNDS = ["#3b1f5c", "#0f4c5c", "#5c3b1f", "#1f5c3b", "#5c1f2e", "#26324f"]
WORDS = ["Kesar Chai", "Brewed slow", "Saffron from Pampore", "Recieve it in 20 minutes", "Every cup, fresh", "Order now"]


def scene(n, words, ground):
    cid = "s{}".format(n)
    return """<template><style>#root{position:absolute;inset:0;background:%s;overflow:hidden}
  .t{position:absolute;left:160px;top:420px;font-family:"Montserrat";font-weight:800;font-size:96px;color:#fbf3e4;letter-spacing:-1px}
  .u{position:absolute;left:160px;top:560px;height:10px;width:0;background:#f2b33d}
  .d{position:absolute;right:220px;top:300px;width:240px;height:240px;border-radius:50%%;background:#f2b33d;opacity:.85}</style>
  <div id="root" data-composition-id="%s" data-width="%d" data-height="%d">
    <div id="%s-d" class="clip d" data-start="0" data-duration="%d"></div>
    <div id="%s-t" class="clip t" data-start="0" data-duration="%d">%s</div>
    <div id="%s-u" class="clip u" data-start="0" data-duration="%d"></div></div>
  <script>const tl = gsap.timeline({ paused: true });
    tl.fromTo("#%s-t", { y: 60, opacity: 0 }, { y: 0, opacity: 1, duration: 0.8, ease: "expo.out" }, 0.2);
    tl.to("#%s-u", { width: 640, duration: 1.2, ease: "power3.inOut" }, 0.6);
    tl.fromTo("#%s-d", { scale: 0.6, rotation: -20 }, { scale: 1.1, rotation: 25, duration: %d, ease: "sine.inOut" }, 0);
    window.__timelines["%s"] = tl;</script></template>""" % (
        ground, cid, W, H, cid, EACH, cid, EACH, words, cid, EACH, cid, cid, cid, EACH, cid)


def index():
    hosts = "\n".join(' <div id="h{n}" data-composition-id="s{n}" data-composition-src="compositions/s{n}.html" data-start="{a}" '
                      'data-duration="{d}" data-track-index="1" data-width="{w}" data-height="{h}"></div>'.format(
                          n=n, a=(n - 1) * EACH, d=EACH, w=W, h=H) for n in range(1, SCENES + 1))
    return """<!doctype html><html><head><meta charset="UTF-8">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{margin:0;width:%dpx;height:%dpx;overflow:hidden;background:#000}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="%d" data-width="%d" data-height="%d">
%s
</div>
<script>window.__timelines = window.__timelines || {}; window.__timelines["main"] = gsap.timeline({ paused: true });</script>
</body></html>""" % (W, H, SCENES * EACH, W, H, hosts)


def frame(video, at, out):
    subprocess.run([media.ffmpeg_path(), "-v", "error", "-y", "-ss", str(at), "-i", str(video), "-frames:v", "1", str(out)], check=True)
    return Image.open(out).convert("RGB")


def md5s(path):
    said = subprocess.run([media.ffmpeg_path(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"],
                          capture_output=True, text=True)
    return [line.rsplit(",", 1)[-1].strip() for line in said.stdout.splitlines() if line and not line.startswith("#")]


async def timed(rows, what, coro):
    started = time.monotonic()
    made = await coro
    rows.append((what, time.monotonic() - started))
    print("{}: {:.1f} s".format(what, rows[-1][1]), flush=True)
    return made


async def main(out):
    out.mkdir(parents=True, exist_ok=True)
    work = out / "part7-work"
    shutil.rmtree(work, ignore_errors=True)
    store, outputs = work / "store", work / "outputs"
    pages.write(store, "kesar/index.html", index())
    for n in range(1, SCENES + 1):
        pages.write(store, "kesar/compositions/s{}.html".format(n), scene(n, WORDS[n - 1], GROUNDS[n - 1]))
    source = store / "kesar"
    rows = []
    old = outputs / "film.mp4"
    await timed(rows, "Whole film, first render (30 s, 1920x1080, 30 fps, review sheets off)",
                motion.render_project(source, old, FPS, review=False, work_dir=work / "tmp"))
    layers.keep_rendered(outputs, 1, source)   # the version that made it, as the studio keeps it
    started = time.monotonic()
    said = await retouch.change(store, "kesar", [{"op": "text", "find": "Recieve", "to": "Receive"}], work / "history")
    rows.append(("The fix itself (retouch.change: no page writer, no Claude call)", time.monotonic() - started))
    print(said)
    fixed = outputs / "fixed.mp4"
    made = await timed(rows, "Film again after the fix: one scene rendered, joined, proved (retouch.update)",
                       retouch.update(source, old, layers.rendered_dir(outputs, 1), fixed, FPS, {}, work_dir=work / "tmp"))
    whole = outputs / "whole.mp4"
    await timed(rows, "Film again after the fix, rendered whole (to compare)",
                motion.render_project(source, whole, FPS, review=False, work_dir=work / "tmp"))
    was, now, full = md5s(old), md5s(fixed), md5s(whole)
    a, b = (round(t * FPS) for t in made["partial"]["span"]) if made.get("partial") else (0, 0)
    same_outside = now[:a] == was[:a] and now[b:] == was[b:]
    shutil.copy(fixed, out / "part7-spelling-fix.mp4")
    at = 3 * EACH + 2.5
    before, after = frame(old, at, work / "b.png"), frame(fixed, at, work / "a.png")
    sheet = Image.new("RGB", (W, H // 2 + 60), "#111111")
    sheet.paste(before.resize((W // 2, H // 2)), (0, 60))
    sheet.paste(after.resize((W // 2, H // 2)), (W // 2, 60))
    draw = ImageDraw.Draw(sheet)
    draw.text((20, 20), "Before (item as made)", fill="#ffffff")
    draw.text((W // 2 + 20, 20), "After page_change + render_html update: only scene 4 rendered", fill="#ffffff")
    sheet.save(out / "part7-spelling-before-after.png")

    base = {"id": 1, "name": "Kesar launch", "workflow": "edit/html", "settings": {"project_dir": str(source), "fps": FPS, "media": []}}

    async def lookup(key):
        raise exports.ExportError("no media")

    made_exports = {}
    for fmt, size, fps in (("mp4", "same", 30), ("mp4", "4k", 30), ("mov", "same", 30), ("gif", "same", 25)):
        target = outputs / "export-{}-{}.{}".format(fmt, size, fmt)
        done = await timed(rows, "Export {} {} {} fps".format(fmt.upper(), size, fps),
                           exports.export(base, lookup, target, exports.choice({"format": fmt, "size": size, "fps": fps}), outputs,
                                          work_dir=work / "tmp"))
        made_exports[(fmt, size)] = done
    shutil.copy(made_exports[("mov", "same")]["files"][0], out / "part7-see-through.mov")
    shutil.copy(made_exports[("gif", "same")]["files"][0], out / "part7.gif")
    # the same words from the 1080p and the 4K export, shown at the same size: the 4K one drawn sharper
    small = frame(made_exports[("mp4", "same")]["files"][0], 2.5, work / "f1080.png")
    big = frame(made_exports[("mp4", "4k")]["files"][0], 2.5, work / "f4k.png")
    box = (150, 400, 750, 560)
    left = small.crop(box).resize(((box[2] - box[0]) * 2, (box[3] - box[1]) * 2), Image.NEAREST)
    right = big.crop(tuple(v * 2 for v in box))
    crops = Image.new("RGB", (left.width * 2 + 20, left.height + 50), "#111111")
    crops.paste(left, (0, 50))
    crops.paste(right, (left.width + 20, 50))
    draw = ImageDraw.Draw(crops)
    draw.text((10, 15), "1080p export, shown at 2x", fill="#ffffff")
    draw.text((left.width + 30, 15), "4K export (drawn again from the page, not blown up)", fill="#ffffff")
    crops.save(out / "part7-4k-vs-1080p.png")

    lines = ["# Task 21 Part 7: timings on LUFI ({})".format(time.strftime("%Y-%m-%d %H:%M")), "",
             "Film: 6 scenes of 5 s, 1920x1080, 30 fps (one HyperFrames render at a time, the machine's queue).", "",
             "| Step | Seconds |", "| --- | --- |"]
    lines += ["| {} | {:.1f} |".format(what, seconds) for what, seconds in rows]
    lines += ["", "One-scene re-render: {} (span {} s of {} s).".format(
        ", ".join(made["partial"]["scenes"]) if made.get("partial") else "not used: " + str(made.get("whole")),
        made.get("partial", {}).get("span"), made.get("partial", {}).get("of_seconds")),
              "Frames outside the span identical to the first film, bit for bit: {} ({} frames).".format(same_outside, len(now)),
              "A whole render's frames outside the span identical to the first film: {}.".format(full[:a] == was[:a] and full[b:] == was[b:])]
    (out / "part7-timing.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))

"""Samples of the video looks (Task 21 Part 4), made with the studio's own functions, for the user to look at. Run through
heavy.sh (renders one at a time):

    .venv/Scripts/python scripts/sample_looks.py <a clip of a person> <out folder> [--prefix part4-]

Makes: <prefix>grade-compare.png (four grades of one frame, as the agent sees them), <prefix>graded-warm.mp4,
<prefix>speed-ramp.mp4 (+ a sheet), <prefix>hide-face.mp4 and <prefix>hide-plate.mp4 (+ their check frames),
<prefix>cutout.png (the person over a checkerboard), <prefix>title-behind.mp4 (+ a still): "make this warmer and put the
title behind her". No paid service is used; the person's clip is the user's (here: NASA, public domain)."""

import argparse
import asyncio
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from scene import looks, matte, media, motion   # noqa: E402

WARM = {"adjust": {"temperature": 0.35, "tint": 0.04, "vibrance": 0.12}}
GRADES = [{"label": "Warm daylight (preset)", "grade": {"preset": "warm-daylight"}},
          {"label": "Warmer, by hand", "grade": WARM},
          {"label": "Film memory", "grade": {"preset": "vintage-wash", "details": {"grain": 0.2, "vignette": 0.25}}},
          {"label": "VHS", "grade": {"preset": "vhs-playback"}}]

TITLE_PAGE = """<!doctype html><html><head><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:{w}px;height:{h}px;overflow:hidden;background:#000}}
#root{{position:relative;width:{w}px;height:{h}px;overflow:hidden}}
video{{position:absolute;left:0;top:0;width:{w}px;height:{h}px;object-fit:cover}}
#title{{position:absolute;left:0;right:0;top:{top}px;margin:0;text-align:center;font:400 {size}px/1 "Anton";color:#ffd27a;
letter-spacing:{spacing}px;transform-origin:50% 50%;text-shadow:0 6px 30px rgba(0,0,0,.25)}}
.front{{position:absolute;inset:0}}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-width="{w}" data-height="{h}" data-duration="{d}">
<video id="clip" class="clip" src="clip.mp4" data-start="0" data-media-start="0" data-duration="{d}" data-track-index="0" data-has-audio="true" playsinline></video>
<h1 id="title" class="clip" data-start="0" data-duration="{d}" data-track-index="1" data-track-kind="graphics">ARTEMIS</h1>
<div class="front"><video id="person" class="clip" src="person.webm" data-start="0" data-media-start="0" data-duration="{d}" data-track-index="2" muted playsinline></video></div>
</div>
<script>window.__timelines = window.__timelines || {{}}; const tl = gsap.timeline({{paused: true}});
tl.from("#title", {{y: {rise}, opacity: 0, duration: 0.9, ease: "power3.out"}}, 0.4);
tl.to("#title", {{scale: 1.06, duration: {d} - 1.3, ease: "none"}}, 0.4);
window.__timelines["main"] = tl;</script></body></html>"""


async def sheet(video, out, every=0.5, across=6):
    await media._ffmpeg("-loglevel", "error", "-i", video, "-vf", "fps={},scale=320:-2,tile={}x2".format(1 / every, across),
                        "-frames:v", "1", out)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("clip")
    parser.add_argument("out")
    parser.add_argument("--prefix", default="part4-")
    args = parser.parse_args()
    clip, out = Path(args.clip), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = lambda n: out / (args.prefix + n)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        took = {}

        t = time.time()
        made = await looks.compare(clip, "video", work / "x.mp4", GRADES, at=4.0, work_dir=work / "w")
        shutil.copy(made["files"][0], name("grade-compare.png"))
        took["grade compare"] = time.time() - t

        t = time.time()
        await looks.grade(clip, "video", name("graded-warm.mp4"), WARM, work_dir=work / "w")
        took["grade"] = time.time() - t

        t = time.time()
        made = await looks.speed(clip, name("speed-ramp.mp4"), points=[(0, 1), (2.0, 1), (2.6, 0.2), (4.6, 0.2), (5.2, 2.5)],
                                 work_dir=work / "w")
        await sheet(name("speed-ramp.mp4"), name("speed-ramp-sheet.jpg"), every=made["seconds"] / 12)
        took["speed ramp ({:.1f} s)".format(made["seconds"])] = time.time() - t

        t = time.time()
        made = await looks.hide(clip, name("hide-face.mp4"), 1.0, 9.0, "face", style="blur", work_dir=work / "w")
        for f in made["files"][1:]:
            shutil.copy(f, name("hide-face-" + Path(f).name.split("_check_")[1]))
            Path(f).unlink()
        took["hide face"] = time.time() - t

        plate = work / "plate_src.mp4"   # a made-up number plate driving by and a made-up email (no real plate, no real person)
        font = (ROOT / "backend" / "scene" / "fonts" / "Poppins-Bold.ttf").as_posix().replace(":", "\\:")
        await media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x6b7f8f:s=1280x720:r=30:d=6", "-vf",
                            "drawtext=fontfile='{0}':text='MH12 AB 4321':x=218+t*120:y=508:fontsize=30:fontcolor=0x111111:"
                            "box=1:boxcolor=0xf2f2f2:boxborderw=12,"
                            "drawtext=fontfile='{0}':text='asha.rao@example.com':x=40:y=40:fontsize=36:fontcolor=white".format(font),
                            "-pix_fmt", "yuv420p", plate)
        t = time.time()
        await looks.hide(plate, work / "h1.mp4", 0.0, 6.0, "box", box=[180 / 1280, 486 / 720, 300 / 1280, 80 / 720],
                         box_to=[(180 + 720) / 1280, 486 / 720, 300 / 1280, 80 / 720], style="pixelate", work_dir=work / "w")
        made2 = await looks.hide(work / "h1.mp4", name("hide-plate.mp4"), 0.0, 6.0, "box", box=[24 / 1280, 26 / 720, 520 / 1280, 70 / 720],
                                 style="blur", work_dir=work / "w")
        for f in made2["files"][1:]:
            shutil.copy(f, name("hide-plate-" + Path(f).name.split("_check_")[1]))
            Path(f).unlink()
        took["hide plate and email"] = time.time() - t

        t = time.time()
        graded = name("graded-warm.mp4")
        cut = await matte.cut_out(graded, "video", work / "cutout_her.webm", work_dir=work / "w")
        took["cutout ({} frames on {})".format(cut["frames"], cut["device"])] = time.time() - t
        await media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x9a9a9a:s=1280x720,geq=lum='if(mod(floor(X/40)+floor(Y/40)\\,2)\\,200\\,120)'",
                            "-c:v", "libvpx-vp9", "-ss", "4", "-i", cut["files"][0], "-filter_complex", "[0:v][1:v]overlay=format=auto",
                            "-frames:v", "1", name("cutout.png"))

        t = time.time()
        info = await media.probe(graded)
        w, h, d = info["width"] // 2 * 2, info["height"] // 2 * 2, round(min(10.0, info["seconds"] - 0.1), 2)
        page = TITLE_PAGE.format(w=w, h=h, d=d, top=round(h * 0.06), size=round(h * 0.34), spacing=4, wide=round(w * 0.012),
                                 rise=round(h * 0.08))
        made = await motion.render_page(page, w, h, d, name("title-behind.mp4"), fps=30,
                                        media_files={"clip.mp4": graded, "person.webm": cut["files"][0]}, work_dir=work / "w")
        await media.frame_at(name("title-behind.mp4"), 3.0, name("title-behind.jpg"), width=1280)
        took["title behind her ({:.0f} s at {}x{})".format(d, w, h)] = time.time() - t
    for what, seconds in took.items():
        print("{:<40} {:6.1f} s".format(what, seconds))


if __name__ == "__main__":
    asyncio.run(main())

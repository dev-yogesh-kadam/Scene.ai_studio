"""Task 21 Part 6 samples, made here with made-up products and nothing downloaded (run through heavy.sh):

    part6-turntable.mp4    the made-up "Monsoon Mist" bottle (.glb made by backend/tests/glb_maker.py) on the library's
                           product turntable, 6 s, with HyperFrames' check and review sheets as a user's film has them
    part6-transition.mp4   two made-up products' stills, the studio's shader-transition item (light leak) at the cut
    part6-background.mp4   a moving WebGPU background (aurora, on the graphics card) under a made-up product's title
    part6-contact-sheet.jpg  four frames of each

    python scripts/sample_part6.py [out folder]   (default C:/Scene/wt/env/shots/task21)
Each render's time is printed beside the time library.expected_render said before it."""

import asyncio
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from glb_maker import bottle  # noqa: E402
from scene import library, media, motion  # noqa: E402

HEAD = """<!doctype html>
<html><head><meta charset="UTF-8"><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:{ground}}}
.title{{position:absolute;left:0;right:0;text-align:center;color:#fff8ee;font-family:Fraunces,serif}}</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{seconds:g}" data-width="1920" data-height="1080">
{body}
</div>
<script>window.__timelines = window.__timelines || {{}}; const tl = gsap.timeline({{ paused: true }});
{script}
window.__timelines["main"] = tl;</script>
</body></html>"""


def page(folder, seconds, body, ground="#0b0d12", script=""):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(HEAD.format(seconds=seconds, body=body, ground=ground, script=script), encoding="utf-8")


async def render(src, out, media_files, work, frames=None, review=True):
    expected = library.expected_render(src)
    began = time.monotonic()
    made = await motion.render_project(src, out, frames=frames, work_dir=work, media_files=media_files, review=review)
    took = time.monotonic() - began
    if not frames:
        print("{}: {:.0f} s to render (expected beforehand {} s, {})".format(out.name, took, expected["seconds"],
                                                                         library.said_time(expected["seconds"])), flush=True)
    return made


def frames_of(video, seconds, count=4):
    pictures = []
    for n in range(count):
        at = seconds * (n + 0.5) / count
        found = subprocess.run([media.ffmpeg_path(), "-v", "error", "-ss", "{:.3f}".format(at), "-i", str(video), "-frames:v", "1",
                                "-vf", "scale=480:270", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
        import io
        pictures.append((at, Image.open(io.BytesIO(found)).convert("RGB")))
    return pictures


def contact_sheet(videos, target):
    rows = [(label, frames_of(video, seconds)) for label, video, seconds in videos]
    sheet = Image.new("RGB", (4 * 480 + 5 * 12, len(rows) * (270 + 44) + 12), (18, 20, 26))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=22)
    for r, (label, pictures) in enumerate(rows):
        y = 12 + r * (270 + 44)
        draw.text((12, y), label, fill=(235, 232, 225), font=font)
        for c, (at, picture) in enumerate(pictures):
            x = 12 + c * (480 + 12)
            sheet.paste(picture, (x, y + 32))
            draw.text((x + 8, y + 32 + 246), "{:.1f} s".format(at), fill=(255, 255, 255), font=ImageFont.load_default(size=16))
    sheet.save(target, "JPEG", quality=88)


async def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mist, dusk = tmp / "monsoon-mist.glb", tmp / "saffron-dusk.glb"
        mist.write_bytes(bottle())
        dusk.write_bytes(bottle(name="SAFFRON DUSK", glass=(0.86, 0.5, 0.16), ink=(110, 46, 18)))

        # 1. the turntable, as a user's film is made (check, render, review sheets)
        src = tmp / "turntable"
        done = library.use(src, "product-turntable", {"model_url": "monsoon-mist.glb", "caption": "Monsoon Mist · eau de toilette · 50 ml",
                                                       "background": "#e9e4da"}, duration=6)
        page(src, 6, done["mount"], ground="#e9e4da")
        made = await render(src, tmp / "o1" / "turntable.mp4", {"monsoon-mist.glb": mist}, tmp / "w1")
        shutil.copyfile(made["files"][0], out / "part6-turntable.mp4")

        # 2. two made-up products' stills, a shader transition at the cut
        stills = {}
        for name, model, ground, caption in (("a", mist, "#e9e4da", "Monsoon Mist · 50 ml"), ("b", dusk, "#2a1d17", "Saffron Dusk · 50 ml")):
            folder = tmp / ("still-" + name)
            done = library.use(folder, "product-turntable", {"model_url": "p.glb", "caption": caption, "background": ground}, duration=2)
            page(folder, 2, done["mount"], ground=ground)
            shot = await render(folder, tmp / ("s-" + name) / "s.png", {"p.glb": model}, tmp / ("ws-" + name), frames=[0.6])
            stills[name] = shot["files"][0]
        src = tmp / "transition"
        done = library.use(src, "shader-transition", {"from": "mist.png", "to": "dusk.png", "shader": "light-leak", "seconds": 1.4},
                           start=1, duration=3)
        page(src, 4, '<img class="clip" src="assets/mist.png" data-start="0" data-duration="1" data-track-index="0" '
                     'style="position:absolute;inset:0;width:1920px;height:1080px;object-fit:cover" alt="">\n' + done["mount"])
        made = await render(src, tmp / "o2" / "transition.mp4", {"mist.png": stills["a"], "dusk.png": stills["b"]}, tmp / "w2")
        shutil.copyfile(made["files"][0], out / "part6-transition.mp4")

        # 3. a moving background (WebGPU, on the graphics card) under a made-up product's title
        src = tmp / "background"
        done = library.use(src, "aurora", {}, duration=5)
        page(src, 5, done["mount"] +
             '\n<div class="clip" data-start="0" data-duration="5" data-track-index="2" style="position:absolute;inset:0;z-index:5">'
             '<div class="title" id="t1" style="top:410px;font-size:132px;font-weight:600">Saffron Dusk</div>'
             '<div class="title" id="t2" style="top:590px;font-size:44px;font-family:Inter,sans-serif;letter-spacing:0.12em">'
             'EAU DE PARFUM · 50 ML</div></div>',
             script='tl.fromTo("#t1", {opacity: 0, y: 30}, {opacity: 1, y: 0, duration: 1.2, ease: "power2.out"}, 0.3);\n'
                    'tl.fromTo("#t2", {opacity: 0}, {opacity: 0.9, duration: 1, ease: "power1.out"}, 1.0);\n'
                    'tl.to({}, {duration: 5}, 0);')
        made = await render(src, tmp / "o3" / "background.mp4", {}, tmp / "w3")
        shutil.copyfile(made["files"][0], out / "part6-background.mp4")

    contact_sheet([("Product turntable: made-up Monsoon Mist (.glb)", out / "part6-turntable.mp4", 6),
                   ("Shader transition (light leak) between two made-up products", out / "part6-transition.mp4", 4),
                   ("Moving background (aurora, WebGPU) under a made-up title", out / "part6-background.mp4", 5)],
                  out / "part6-contact-sheet.jpg")
    for name in ("part6-turntable.mp4", "part6-transition.mp4", "part6-background.mp4", "part6-contact-sheet.jpg"):
        print(out / name, (out / name).stat().st_size, flush=True)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("C:/Scene/wt/env/shots/task21")))

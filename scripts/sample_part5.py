"""Task 21 Part 5 samples, made by hand through heavy.sh (nothing paid; the capture reads one public page):

  python scripts/sample_part5.py <out folder> [--rows <folder of the batch test's row frames>]

- part5-brand.mp4: a library item (bar-chart-race) and a title taking a made-up brand (Mithai & Co.): its colours, its
  logo and its own font file (an OFL font from the studio's copies, given as if it were the user's file);
- part5-batch-sheet.jpg: the ten batch videos' frames (from the Done-when test, SCENE_PART5_SHOTS), each labelled;
- part5-capture.jpg and part5-capture.mp4: a capture of https://example.com through the studio's own path (capture.run:
  its filtering proxy, no test hook), and a short film made from it.
"""

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from scene import brand, capture, fonts, library, media, motion  # noqa: E402

BLOCKED = {"names": set(), "ips": set()}   # the sample has no studio settings; the address checks run as always


def font_file():
    """An OFL font of the studio's copies, standing in for a user's own file."""
    for family in ("Rozha One", "Abril Fatface", "Anton"):
        for face in fonts.faces(family):
            name, package, version = fonts.FAMILY_OF[family.lower()]
            path = fonts.package_dir(package, version) / face["file"]
            if path.is_file() and face["weight"] == "400" and "latin-400" in path.name:
                return path
    raise SystemExit("no local font found")


def logo(path):
    im = Image.new("RGBA", (360, 360), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((20, 20, 340, 340), fill=(242, 193, 78, 255))
    d.ellipse((80, 80, 280, 280), fill=(122, 30, 50, 255))
    d.polygon([(180, 110), (250, 250), (110, 250)], fill=(242, 193, 78, 255))
    im.save(path)


BRAND_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
#root{position:absolute;inset:0;background:var(--brand-ground);overflow:hidden}
#logo{position:absolute;left:48px;top:40px;width:110px;height:110px}
#title{position:absolute;left:180px;top:46px;margin:0;font-family:"Mithai Display",serif;font-size:72px;color:var(--brand-1)}
#line{position:absolute;left:184px;top:136px;margin:0;font-family:"Inter",sans-serif;font-size:22px;color:var(--brand-text)}
#chart{position:absolute;left:96px;top:190px}
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="6" data-width="1280" data-height="720">
<img id="logo" class="clip" data-start="0" data-duration="6" src="assets/brand-logo.png" alt="">
<h1 id="title" class="clip" data-start="0" data-duration="6">Mithai &amp; Co.</h1>
<p id="line" class="clip" data-start="0" data-duration="6">Boxes sold in Pune, by shop</p>
__MOUNT__
</div>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<script>window.__timelines = window.__timelines || {}; const tl = gsap.timeline({paused: true});
tl.from("#logo", {scale: 0.6, opacity: 0, duration: 0.5}, 0).from("#title", {x: -30, opacity: 0, duration: 0.5}, 0.15);
window.__timelines["main"] = tl;</script></body></html>"""


async def brand_sample(out, work):
    font = font_file()
    project = work / "brand"
    (project / "assets").mkdir(parents=True)
    logo(work / "logo.png")
    found = brand.check_font(font.read_bytes(), font.name)
    made_up = {"colours": ["#f2c14e", "#7a1e32"], "ground": "#1d0b10", "text": "#fbe9d0", "fonts": ["Mithai Display"],
               "rules": ["Logo always on the dark ground"], "logo": {"asset": 1, "path": work / "logo.png"},
               "font_files": [{"family": "Mithai Display", "format": found["format"], "path": font, "sha256": found["sha256"], "asset": 2}]}
    item = library.catalogue()["bar-chart-race"]
    values = {"title": "Kaju katli boxes", "subtitle": "Mithai & Co. shops, by month", "periods": "Jan, Feb, Mar, Apr",
              "series": "Kothrud: 120, 180, 260, 340\nBaner: 90, 150, 240, 380\nCamp: 160, 170, 210, 250\nAundh: 60, 110, 190, 300",
              "barCount": 4, "periodDuration": 1.2, "valuePrefix": "", "valueSuffix": ""}
    values = dict(brand.item_values(item, made_up, values), **values)   # the brand's accent, by itself
    done = library.use(project, "bar-chart-race", values, start=0.3, duration=5.7, width=1088, height=500)
    (project / "index.html").write_text(BRAND_PAGE.replace("__MOUNT__", done["mount"].replace('<div id="', '<div style="position:absolute;left:96px;top:190px" id="', 1)),
                                        encoding="utf-8")
    made = await motion.render_project(project, out / "part5-brand.mp4", 30, "mp4", {}, review=False, brand=made_up)
    print("brand:", made["files"][0], values.get("accent"))
    await media.frame_at(out / "part5-brand.mp4", 4.5, out / "part5-brand.png")


def contact_sheet(rows, out):
    frames = sorted(Path(rows).glob("part5-batch-row*.png"))
    if not frames:
        print("no row frames in", rows)
        return
    w, h, cols = 320, 180, 5
    caught = caught_rows()
    band = 26 * (len(caught) + 1) + 12
    sheet = Image.new("RGB", (cols * w, -(-len(frames) // cols) * (h + 28) + band), (16, 16, 16))
    draw = ImageDraw.Draw(sheet)
    try:
        label = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        label = ImageFont.load_default()
    for n, path in enumerate(frames):
        x, y = (n % cols) * w, (n // cols) * (h + 28)
        with Image.open(path) as im:
            sheet.paste(im.convert("RGB").resize((w, h)), (x, y))
        draw.text((x + 8, y + h + 4), "row {}".format(int(path.stem[-2:])), fill=(235, 235, 235), font=label)
    y = -(-len(frames) // cols) * (h + 28) + 6
    draw.text((8, y), "Caught at the plan in the first sheet (the same template, light grounds), nothing made for them:",
              fill=(255, 205, 110), font=label)
    for n, line in enumerate(caught, start=1):
        draw.text((8, y + 26 * n), line[:150], fill=(235, 235, 235), font=label)
    sheet.save(out / "part5-batch-sheet.jpg", quality=90)
    for n in (1, 2):
        video = Path(rows) / "part5-batch-row{:02d}.mp4".format(n)
        if video.is_file():
            shutil.copyfile(video, out / video.name)
    print("sheet:", out / "part5-batch-sheet.jpg")


def caught_rows():
    """The rows of the first sample sheet (light grounds) the plan now refuses, each with why (batch.plan)."""
    from scene import batch, film_templates
    flat = (ROOT / "backend" / "tests" / "test_motion_batch.py").read_text(encoding="utf-8").split('FLAT = """')[1].split('"""')[0]
    grounds = ["#0b132b", "#1c2541", "#3a506b", "#5bc0be", "#6fffe9", "#283618", "#606c38", "#bc6c25", "#dda15e", "#540b0e"]
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "src"
        source.mkdir()
        (source / "index.html").write_text(flat.replace("__D__", "1"), encoding="utf-8")
        spec = film_templates.keep(Path(tmp) / "store", 1, 1, "flat-launch", source,
                                   [{"id": "name", "kind": "text", "value": "Skyline Heights", "label": "Project name"},
                                    {"id": "price", "kind": "text", "value": "₹45 lakh"},
                                    {"id": "ground", "kind": "colour", "value": "#1e3a5f"}], 1, [], (320, 180, 1, 30))
        sheet = "Project name,price,ground\n" + "".join("Tower {},₹{} lakh,{}\n".format(n + 1, 40 + 3 * n, g) for n, g in enumerate(grounds))
        try:
            batch.plan(spec, sheet, lambda s, k: None)
            return []
        except batch.BatchError as error:
            return [part.strip() for part in str(error).split(":", 1)[1].split(" · ")]


CAPTURE_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
#root{position:absolute;inset:0;background:__GROUND__;overflow:hidden}
#shot{position:absolute;left:80px;top:90px;width:640px;border-radius:10px;box-shadow:0 20px 60px rgba(0,0,0,.4)}
#title{position:absolute;left:760px;top:180px;width:440px;margin:0;font-family:"Inter",sans-serif;font-size:46px;color:#ffffff}
#line{position:absolute;left:762px;top:330px;width:420px;margin:0;font-family:"Inter",sans-serif;font-size:20px;color:#d8dce6}
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="4" data-width="1280" data-height="720">
<img id="shot" class="clip" data-start="0" data-duration="4" src="assets/screen.png" alt="">
<h1 id="title" class="clip" data-start="0" data-duration="4">__TITLE__</h1>
<p id="line" class="clip" data-start="0" data-duration="4">Captured from the public page, its own colours and words.</p>
</div>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<script>window.__timelines = window.__timelines || {}; const tl = gsap.timeline({paused: true});
tl.from("#shot", {y: 40, opacity: 0, duration: 0.6}, 0).from("#title", {opacity: 0, duration: 0.5}, 0.4);
window.__timelines["main"] = tl;</script></body></html>"""


async def capture_sample(out, work):
    found = await capture.run("https://example.com/", work / "cap", BLOCKED, set())
    print("capture:", {k: found[k] for k in ("title", "colours", "fonts", "ok", "status", "reached", "bytes")}, "refused:", found["refused"])
    shot = found["screens"][0]
    with Image.open(shot) as im:
        im.convert("RGB").save(out / "part5-capture.jpg", quality=90)
    project = work / "capproj"
    (project / "assets").mkdir(parents=True)
    dark = lambda c: (0.2126 * int(c[1:3], 16) + 0.7152 * int(c[3:5], 16) + 0.0722 * int(c[5:7], 16)) / 255 < 0.3
    ground = next((c for c in found["colours"] if dark(c) and c != "#000000"), "#1b2340")   # a captured colour dark enough for white words
    import html
    (project / "index.html").write_text(CAPTURE_PAGE.replace("__GROUND__", ground).replace("__TITLE__", html.escape(found["title"] or "Example Domain")),
                                        encoding="utf-8")
    await motion.render_project(project, out / "part5-capture.mp4", 30, "mp4", {"screen.png": shot}, review=False)
    print("capture film:", out / "part5-capture.mp4")


async def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    rows = sys.argv[sys.argv.index("--rows") + 1] if "--rows" in sys.argv else None
    with tempfile.TemporaryDirectory() as tmp:
        if rows:
            contact_sheet(rows, out)
        if "--sheet-only" in sys.argv:
            return
        if "--capture-only" not in sys.argv:
            await brand_sample(out, Path(tmp))
        await capture_sample(out, Path(tmp))


if __name__ == "__main__":
    asyncio.run(main())

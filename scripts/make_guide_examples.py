"""The Guide's motion graphics pictures (Task 21 Part 8), rendered here with HyperFrames, made-up names, no model calls
and nothing downloaded (run through heavy.sh):

    python scripts/make_guide_examples.py [out folder]   (default apps/web/public/img/guide/motion)

Each is a 1920x1080 page (or a library item in one) rendered as one still at a chosen moment, then made a 480x270 JPEG
of a few kB for apps/web/public/img/guide/motion/<name>.jpg: served as a static file, never in the web bundle. The older
pictures there (bar-chart-race, lower-third-hindi, moving-background) came from the library's test stills and the
samples of Part 1."""

import asyncio
import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

from PIL import Image  # noqa: E402

from glb_maker import bottle  # noqa: E402
from scene import library, motion  # noqa: E402

SIZE = (480, 270)
QUALITY = 76

HEAD = """<!doctype html>
<html><head><meta charset="UTF-8"><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:{ground}}}
*{{box-sizing:border-box}} .abs{{position:absolute}} {style}</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{seconds:g}" data-width="1920" data-height="1080">
{body}
</div>
<script>window.__timelines = window.__timelines || {{}}; const tl = gsap.timeline({{ paused: true }});
tl.to({{}}, {{duration: {seconds:g}}}, 0);
window.__timelines["main"] = tl;</script>
</body></html>"""


def page(folder, body, ground="#101318", style="", seconds=2):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(HEAD.format(seconds=seconds, body=body, ground=ground, style=style), encoding="utf-8")


def clip(inner, track=1, seconds=2, style="position:absolute;inset:0"):
    return '<div class="clip" data-start="0" data-duration="{}" data-track-index="{}" style="{}">{}</div>'.format(
        seconds, track, style, inner)


async def still(src, at, work, media=None):
    """One picture of the project at `at` seconds, as a PIL image."""
    made = await motion.render_project(src, work / "out" / "s.png", frames=[at], work_dir=work / "w", media_files=media or {},
                                       review=False, any_item=True)
    return Image.open(made["files"][0]).convert("RGB")


def keep(picture, target):
    small = picture.resize(SIZE, Image.LANCZOS)
    buffer = io.BytesIO()
    small.save(buffer, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    target.write_bytes(buffer.getvalue())
    print(target.name, len(buffer.getvalue()), "bytes", flush=True)


# ------------------------------------------------------------------------------------------------------------- pages

def sound_body():
    """A voice track and a music bed whose volume line dips while the voice speaks (music under your voice)."""
    voice = [(300, 640), (920, 1240), (1500, 1720)]   # x spans where the voice speaks
    bars, music = [], []
    for i in range(96):
        x = 140 + i * 17
        speaking = any(a <= x <= b for a, b in voice)
        h = (40 + (i * 37 % 90)) if speaking else 4
        bars.append('<div class="abs" style="left:{}px;top:{}px;width:10px;height:{}px;border-radius:5px;background:#5fd0c0"></div>'
                    .format(x, 330 - h // 2, h))
        m = 30 + (i * 53 % 50)
        m = m * (0.35 if speaking else 1)
        music.append('<div class="abs" style="left:{}px;top:{:.0f}px;width:10px;height:{:.0f}px;border-radius:5px;background:#f0b24a"></div>'
                     .format(x, 690 - m / 2, m))
    points = ["140,600"]  # loud, down to 720 while the voice speaks
    for a, b in voice:
        points += ["{},600".format(a - 20), "{},720".format(a + 10), "{},720".format(b), "{},600".format(b + 30)]
    points.append("1780,600")
    line = ('<svg class="abs" style="left:0;top:0" width="1920" height="1080"><polyline points="{}" fill="none" stroke="#fff6e6" '
            'stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/></svg>').format(" ".join(points))
    labels = ('<div class="abs lab" style="left:140px;top:170px">Voice</div>'
              '<div class="abs lab" style="left:140px;top:530px">Music</div>'
              '<div class="abs big" style="left:140px;top:860px">The music dips while you speak</div>')
    return clip("".join(bars) + "".join(music) + line + labels), ".lab{font:600 54px Inter,sans-serif;color:#c8ccd6}" \
        ".big{font:700 76px Inter,sans-serif;color:#fff6e6}"


def title_behind_body():
    """A backlit person at sunset standing in front of a title: the title sits behind them."""
    person = ('<svg class="abs" style="left:0;top:0" width="1920" height="1080" viewBox="0 0 1920 1080">'
              '<path fill="#14101c" d="M960 250c-70 0-118 56-118 132 0 58 26 104 60 126l-8 64c-150 24-262 92-300 190'
              'l-36 318h804l-36-318c-38-98-150-166-300-190l-8-64c34-22 60-68 60-126 0-76-48-132-118-132z"/></svg>')
    title = '<div class="abs title">MONSOON</div>'
    sea = '<div class="abs" style="left:0;right:0;top:700px;bottom:0;background:linear-gradient(#3a2440,#1d1426)"></div>'
    sun = '<div class="abs" style="left:1480px;top:500px;width:240px;height:240px;border-radius:50%;background:#ffd08a;opacity:.9"></div>'
    return (clip(sun + sea, 0, style="position:absolute;inset:0;z-index:0") + clip(title, 1, style="position:absolute;inset:0;z-index:1") +
            clip(person, 2, style="position:absolute;inset:0;z-index:2"),
            ".title{left:0;right:0;top:170px;text-align:center;font:800 330px/1 'Bebas Neue',Inter,sans-serif;letter-spacing:.02em;"
            "color:#fff1dc}")


def captions_body():
    """A made-up speaker at a window with karaoke captions in Hindi, the word being said lit."""
    person = ('<svg class="abs" style="left:0;top:0" width="1920" height="1080" viewBox="0 0 1920 1080">'
              '<path fill="#1b2430" d="M1180 210c-70 0-118 56-118 132 0 58 26 104 60 126l-8 64c-150 24-262 92-300 190'
              'l-36 318h804l-36-318c-38-98-150-166-300-190l-8-64c34-22 60-68 60-126 0-76-48-132-118-132z"/></svg>')
    window = ('<div class="abs" style="left:160px;top:120px;width:620px;height:640px;border-radius:18px;'
              'background:linear-gradient(#9fd3e6,#e8f3e0)"></div>')
    words = ("आज", "हम", "चाय", "की", "बात", "करेंगे")
    pill = "".join('<span class="w{}">{}</span>'.format(" lit" if i == 2 else "", w) for i, w in enumerate(words))
    return (clip(window, 0, style="position:absolute;inset:0;z-index:0") + clip(person, 1, style="position:absolute;inset:0;z-index:1") +
            clip('<div class="abs cap">{}</div>'.format(pill), 2, style="position:absolute;inset:0;z-index:2"),
            ".cap{left:0;right:0;top:800px;text-align:center}.cap span{display:inline-block;margin:0 10px;padding:6px 26px;"
            "border-radius:40px;font:700 96px/1.25 Mukta,sans-serif;color:#fff;background:rgba(10,12,16,.82)}"
            ".cap span.lit{background:#ffcf4a;color:#14161b}")


def brand_body():
    """A made-up sweet shop's end card in its own colours, logo and fonts, with its line in Hindi."""
    logo = ('<svg class="abs" style="left:250px;top:330px" width="260" height="260" viewBox="0 0 100 100"><circle cx="50" cy="50" r="48" '
            'fill="#f2b84b"/><path d="M50 22 L76 70 H24 Z" fill="#7a1f2b"/></svg>')
    words = ('<div class="abs name">Mithai &amp; Co.</div>'
             '<div class="abs line">हर डिब्बे में मिठास</div>')
    dots = "".join('<div class="abs" style="left:{}px;top:800px;width:90px;height:90px;border-radius:50%;background:{}"></div>'
                   .format(600 + i * 120, c) for i, c in enumerate(("#f2b84b", "#7a1f2b", "#fff4e0", "#2c0f14")))
    return (clip(logo + words + dots),
            ".name{left:600px;top:330px;font:700 170px/1 Fraunces,serif;color:#f2b84b}"
            ".line{left:600px;top:540px;font:500 92px/1.2 Mukta,sans-serif;color:#fff4e0}")


def batch_body():
    """One template, four rows of a sheet: four videos with their own shop and price."""
    rows = (("Baner", "₹349"), ("Kothrud", "₹329"), ("Wakad", "₹359"), ("Aundh", "₹339"))
    cards = []
    for i, (shop, price) in enumerate(rows):
        x, y = 90 + (i % 2) * 900, 70 + (i // 2) * 480
        cards.append('<div class="abs card" style="left:{}px;top:{}px"><div class="row">Row {}</div>'
                     '<div class="shop">{}</div><div class="what">Kaju katli · 500 g</div><div class="price">{}</div></div>'
                     .format(x, y, i + 1, shop, price))
    return (clip("".join(cards)),
            ".card{width:840px;height:430px;border-radius:28px;background:#2c0f14;padding:48px 56px;color:#fff4e0;"
            "font-family:Inter,sans-serif}.row{font:600 34px Inter,sans-serif;color:#f2b84b;letter-spacing:.08em;text-transform:uppercase}"
            ".shop{font:700 104px/1.1 Fraunces,serif;margin-top:18px}.what{font:500 40px Inter,sans-serif;opacity:.8;margin-top:8px}"
            ".price{position:absolute;right:56px;bottom:40px;font:800 96px Inter,sans-serif;color:#f2b84b}")


def website_body():
    """A made-up tea shop's web page and the promo frame made from its colours and words."""
    site = ('<div class="abs win" style="left:90px;top:150px"><div class="bar"><i></i><i></i><i></i><span>neelgiri-tea.example</span></div>'
            '<div class="nav">NEELGIRI TEA &nbsp;·&nbsp; Shop &nbsp;·&nbsp; Story</div>'
            '<div class="hero">Tea from<br>the hills</div><div class="btn">Order now</div></div>')
    arrow = ('<svg class="abs" style="left:1060px;top:470px" width="160" height="100"><path d="M10 50 H130 M100 18 L140 50 L100 82" '
             'fill="none" stroke="#d9e8dc" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    promo = ('<div class="abs promo" style="left:1270px;top:110px"><div class="pt">Tea from the hills</div>'
             '<div class="pl">NEELGIRI TEA</div><div class="pb">Order now</div></div>')
    return (clip(site + arrow + promo),
            ".win{width:940px;height:780px;border-radius:22px;background:#f3efe4;overflow:hidden;font-family:Inter,sans-serif}"
            ".bar{height:70px;background:#ddd6c6;display:flex;align-items:center;gap:14px;padding:0 26px}"
            ".bar i{width:20px;height:20px;border-radius:50%;background:#b9b09c;display:block}.bar span{margin-left:24px;font:500 28px Inter;color:#5b5446}"
            ".nav{padding:36px 56px 0;font:700 30px Inter;color:#2f5d3a;letter-spacing:.06em}"
            ".hero{padding:70px 56px 0;font:700 120px/1.02 Fraunces,serif;color:#1f3d27}"
            ".btn{margin:56px 56px 0;display:inline-block;padding:22px 40px;border-radius:40px;background:#2f5d3a;color:#f3efe4;font:600 34px Inter}"
            ".promo{width:520px;height:860px;border-radius:36px;background:#2f5d3a;padding:90px 50px;color:#f3efe4}"
            ".pt{font:700 104px/1.02 Fraunces,serif}.pl{margin-top:40px;font:700 30px Inter;letter-spacing:.14em;color:#cfe3bf}"
            ".pb{position:absolute;left:50px;bottom:80px;padding:22px 40px;border-radius:40px;background:#f3efe4;color:#2f5d3a;font:700 34px Inter}")


def looks_body():
    """One frame of a made-up product under four grades of HyperFrames' own colour grading, side by side."""
    grades = (("As it is", None), ("Warm daylight", "warm-daylight"), ("Vintage wash", "vintage-wash"), ("Halftone", "editorial-halftone"))
    tiles = []
    for i, (label, preset) in enumerate(grades):
        x, y = (i % 2) * 960, (i // 2) * 540
        grade = " data-color-grading='{{\"preset\":\"{}\"}}'".format(preset) if preset else ""
        tiles.append('<img class="clip" src="assets/frame.png" alt="" data-start="0" data-duration="2" data-track-index="{}"{} '
                     'style="position:absolute;left:{}px;top:{}px;width:960px;height:540px;object-fit:cover">'.format(i, grade, x, y))
        tiles.append(clip('<div class="abs lab" style="left:{}px;top:{}px">{}</div>'.format(x + 30, y + 450, label), 10 + i,
                          style="position:absolute;inset:0"))
    return "".join(tiles), ".lab{font:700 40px Inter,sans-serif;color:#fff;background:#111;padding:8px 22px;border-radius:30px}"


# ------------------------------------------------------------------------------------------------------------- make

async def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mist, dusk = tmp / "monsoon-mist.glb", tmp / "saffron-dusk.glb"
        mist.write_bytes(bottle())
        dusk.write_bytes(bottle(name="SAFFRON DUSK", glass=(0.86, 0.5, 0.16), ink=(110, 46, 18)))

        # the made-up product on the library's turntable
        src = tmp / "turntable"
        done = library.use(src, "product-turntable", {"model_url": "monsoon-mist.glb", "caption": "Monsoon Mist · 50 ml",
                                                       "background": "#e9e4da"}, duration=2, offered_only=False)
        page(src, done["mount"], ground="#e9e4da")
        turntable = await still(src, 0.8, tmp / "t", {"monsoon-mist.glb": mist})
        keep(turntable, out / "turntable.jpg")
        frame = tmp / "frame.png"
        turntable.save(frame)

        # a burn shader transition between two made-up products, in the middle of the cut
        shots = {}
        for name, model, ground in (("a", mist, "#e9e4da"), ("b", dusk, "#2a1d17")):
            folder = tmp / ("shot-" + name)
            done = library.use(folder, "product-turntable", {"model_url": "p.glb", "caption": " ", "background": ground}, duration=2,
                               offered_only=False)
            page(folder, done["mount"], ground=ground)
            shots[name] = tmp / ("shot-" + name + ".png")
            (await still(folder, 0.6, tmp / ("s" + name), {"p.glb": model})).save(shots[name])
        src = tmp / "transition"
        done = library.use(src, "shader-transition", {"from": "a.png", "to": "b.png", "shader": "ridged-burn", "seconds": 1.4},
                           start=0.5, duration=2.5, offered_only=False)
        page(src, '<img class="clip" src="assets/a.png" data-start="0" data-duration="0.5" data-track-index="0" '
                  'style="position:absolute;inset:0;width:1920px;height:1080px;object-fit:cover" alt="">\n' + done["mount"], seconds=3)
        keep(await still(src, 1.2, tmp / "x", {"a.png": shots["a"], "b.png": shots["b"]}), out / "shader-transition.jpg")

        # four grades of one frame
        src = tmp / "looks"
        body, style = looks_body()
        page(src, body, style=style)
        keep(await still(src, 1.0, tmp / "l", {"frame.png": frame}), out / "looks.jpg")

        for name, made, ground in (("music-under-voice", sound_body, "#141821"), ("captions-hindi", captions_body, "#c9b8a2"), ("title-behind", title_behind_body, "#2a1830"),
                                   ("brand", brand_body, "#3b1219"), ("batch", batch_body, "#140a0c"),
                                   ("website", website_body, "#17241b")):
            src = tmp / name
            body, style = made()
            if name == "title-behind":
                ground = "linear-gradient(180deg,#a83a5c 0%,#7a2f66 40%,#4a2260 66%,#2a1830 100%)"
            page(src, body, ground=ground, style=style)
            keep(await still(src, 1.0, tmp / ("p-" + name)), out / (name + ".jpg"))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "apps" / "web" / "public" / "img" / "guide" / "motion"))

"""Where each caption style puts its words, measured (Task 21 Part 2): one project per frame shape with every style
mounted for 2 s in turn over black, one HyperFrames snapshot run, and the rows and columns of the words found in each
still. Prints the middle of the words in the style's own laid-out frame (captions.frame_for), for captions.ITEM_Y.
Run through heavy.sh: python scripts/calibrate_captions.py 1080x1920 [1080x1080 1920x1080]"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from PIL import Image  # noqa: E402

from scene import captions, library, motion  # noqa: E402

LINE = [("काकी", 0.2), ("रहते", 0.6), ("थे", 1.0), ("सदा", 1.3)]


async def shape(width, height, styles):
    vw, vh, scale = captions.frame_for(width, height)
    words = [{"text": t, "start": s, "end": s + 0.3} for t, s in LINE]
    entries, mounts = {}, []
    for k, style in enumerate(styles):
        item = library.catalogue()[captions.STYLES[style][0]]
        variant = {"captions": {"style": style, "words": words, "seconds": 2, "size": [width, height]}}
        target, _ = library.variant_page(item, variant)
        root = library._root_id(item["primary"]["source"].read_text(encoding="utf-8")) or item["name"]
        entries[item["name"]] = {"title": item["title"], "variants": [variant]}
        mounts.append('<div id="m{}" class="clip" data-composition-id="{}" data-composition-src="{}" data-start="{}" data-duration="2" '
                      'data-track-index="{}" data-width="{}" data-height="{}"></div>'.format(k, root, target, 2 * k, 1 + k % 2, vw, vh))
    seconds = 2 * len(styles)
    index = """<!doctype html><html lang="hi"><head><meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:{w}px;height:{h}px;overflow:hidden;background:#000}}
#layer{{position:absolute;left:0;top:0;width:{vw}px;height:{vh}px;transform-origin:0 0;transform:scale({s:.5f})}}</style></head>
<body><div id="root" data-composition-id="main" data-start="0" data-width="{w}" data-height="{h}" data-duration="{d}">
<div id="layer">{m}</div></div>
<script>window.__timelines=window.__timelines||{{}};window.__timelines["main"]=gsap.timeline({{paused:true}});</script>
</body></html>""".format(w=width, h=height, vw=vw, vh=vh, s=scale, d=seconds, m="\n".join(mounts))
    with tempfile.TemporaryDirectory() as work:
        project = Path(work) / "p"
        project.mkdir()
        (project / "index.html").write_text(index, encoding="utf-8")
        (project / "library.json").write_text(json.dumps({"items": entries}, ensure_ascii=False), encoding="utf-8")
        out = Path(work) / "out" / "s.png"
        made = await motion.render_project(project, out, frames=[2 * k + 1.5 for k in range(len(styles))], review=False)
        found = {}
        for k, style in enumerate(styles):
            still = next((f for f in made["files"] if f.name.endswith("_at{:g}s.png".format(2 * k + 1.5))), None)
            if still is None:
                found[style] = None
                continue
            im = Image.open(still).convert("L")
            px, w, h = im.load(), im.width, im.height
            rows = [y for y in range(h) if sum(1 for x in range(0, w, 3) if px[x, y] > 50) > 2]
            cols = [x for x in range(w) if sum(1 for y in range(0, h, 3) if px[x, y] > 50) > 2]
            if not rows:
                found[style] = None
                continue
            found[style] = {"y": round((rows[0] + rows[-1]) / 2 / scale), "top": round(rows[0] / scale), "bottom": round(rows[-1] / scale),
                            "x": [round(cols[0] / scale), round(cols[-1] / scale)], "vh": vh}
    return found


def main():
    for size in sys.argv[1:] or ["1080x1920"]:
        w, h = (int(v) for v in size.split("x"))
        styles = list(captions.STYLES)
        found = {}
        for at in range(0, len(styles), library.ITEMS_MOST):   # a project mounts at most ITEMS_MOST items
            found.update(asyncio.run(shape(w, h, styles[at:at + library.ITEMS_MOST])))
        print(size, json.dumps(found, ensure_ascii=False))


if __name__ == "__main__":
    main()

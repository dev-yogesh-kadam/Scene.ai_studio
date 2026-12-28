"""Part 1's "Done when", made with fixtures and no model: three requests, each answered by a library item with the
user's own words and colours, rendered as the studio renders a project (staged, checked, drawn), and timed.

    .venv/Scripts/python scripts/sample_motion_library.py --out C:/Scene/wt/env/shots/task21 [--only race,map,whip,india,hindi]

Writes part1-<name>.mp4 and part1-<name>.png (a still at its middle), india-map.mp4/.png, and timings.json.
"""

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from scene import library, media, motion  # noqa: E402
from test_motion_library import host_page  # noqa: E402


def fixture_clip(path, source):
    """A 3 s 1920x1080 clip made by ffmpeg's own test sources (no model, no download): two that look nothing alike."""
    subprocess.run([media.ffmpeg_path(), "-y", "-v", "error", "-f", "lavfi", "-i", source + "=s=1920x1080:r=30", "-t", "3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)


REQUESTS = {
    # "a bar chart race of these five numbers", in the user's words and brand colour
    "race": {"item": "bar-chart-race", "seconds": 8, "values": {
        "title": "Monthly orders by city", "subtitle": "Kesar Chai, Jan to Apr 2026", "periods": "Jan, Feb, Mar, Apr",
        "series": "Pune: 120, 180, 260, 410\nMumbai: 300, 340, 380, 395\nNashik: 40, 90, 150, 240\nNagpur: 60, 75, 120, 160\n"
                  "Kolhapur: 20, 45, 110, 210",
        "barCount": 5, "periodDuration": 1.8, "valuePrefix": "", "valueSuffix": " orders", "accent": "#d9822b"},
        "texts": {"bcr-source": "Source: Kesar Chai's own orders"}},
    # "an India map with Pune and Mumbai lit"
    "map": {"item": "india-map", "seconds": 8, "values": {
        "title": "Now open in Pune and Mumbai", "subtitle": "Same-day delivery from 1 January", "highlight": "Maharashtra",
        "cities": "Mumbai, Pune", "accent": "#d9822b", "background": "#10151f", "land": "#2a3346"}},
    # "a whip pan between these two clips"
    "whip": {"item": "whip-pan-cut", "seconds": 1.2, "values": {"direction": "left", "whip_at": 0.4, "accent": "blue"},
             "slots": {"before": "clip-a.mp4", "after": "clip-b.mp4"}},
    # the India map with every feature: states, cities, bubbles and flows (shown to the user before it is offered)
    "india": {"item": "india-map", "seconds": 8, "values": {
        "title": "Orders this week", "subtitle": "By city, with the routes from our two kitchens", "highlight": "Maharashtra, Karnataka, Delhi",
        "cities": "Mumbai, Pune, Bengaluru, Delhi, Kolkata, Guwahati, Leh", "bubbles": "Mumbai: 4200\nPune: 2600\nBengaluru: 3100\nDelhi: 3900",
        "flows": "Mumbai to Delhi\nPune to Bengaluru\nMumbai → Kolkata", "accent": "#ff8a3d"}, "out": "india-map"},
}


LANGUAGES = {
    "hindi": {"lang": "hi", "headline": "कम, लेकिन बेहतर", "kicker": "हमारा सिद्धांत", "name": "आशा राव", "role": "संस्थापक · केसर चाय",
              "caption": "हर अच्छी कहानी एक छोटे से पल से शुरू होती है। क्षमा, त्रुटि, श्रद्धा।"},
    "marathi": {"lang": "mr", "headline": "कमी, पण अधिक चांगले", "kicker": "आमचे तत्त्व", "name": "आशा राव", "role": "संस्थापिका · केसर चहा",
                "caption": "प्रत्येक चांगली गोष्ट एका छोट्या क्षणापासून सुरू होते। ज्ञान, क्षेत्र, श्रीमंत।"},
}
CAPTION = """<div id="cap" class="clip" data-start="0" data-duration="7.8" data-track-index="5" style="position:absolute;left:240px;right:240px;
  top:90px;text-align:center;font-family:'Mukta';font-weight:700;font-size:54px;line-height:1.35;color:#fff;
  background:rgba(8,11,20,.88);border-radius:18px;padding:14px 28px">{caption}</div>
<script>
  (function () {{
    var spans = hfSplit(document.getElementById("cap"), "graphemes");
    window.__timelines = window.__timelines || {{}};
    var tl = window.__timelines["main"] = window.__timelines["main"] || gsap.timeline({{ paused: true }});
    spans.forEach(function (s, i) {{ tl.fromTo(s, {{ opacity: 0, y: 18 }}, {{ opacity: 1, y: 0, duration: 0.25, ease: "power2.out" }}, 0.2 + i * 0.06); }});
  }})();
</script>"""


async def language(key, out_dir, work):
    """Titles, a lower third and captions in Hindi or Marathi: library items with the words in, and a caption line split
    into whole syllables (hfSplit), on a plain ground. The fonts are the local Devanagari ones."""
    words = LANGUAGES[key]
    folder = work / key
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    title = library.use(folder, "titlecard-calm", {"headline": words["headline"], "kicker": words["kicker"]}, duration=3,
                        width=1920, height=1080, offered_only=False)
    lower = library.use(folder, "lt-clean-bar", texts={"lt-name": words["name"], "lt-role": words["role"]}, start=3, duration=4.8,
                        track=2, width=1920, height=1080, offered_only=False)
    mounts = "\n".join([title["mount"], lower["mount"], CAPTION.format(caption=words["caption"])])
    gsap = '<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>'
    (folder / "index.html").write_text(host_page(1920, 1080, 7.8, mounts, lang=words["lang"], extra_head=gsap), encoding="utf-8")
    target = out_dir / "part1-{}.mp4".format(key)
    began = time.monotonic()
    made = await motion.render_project(folder, target, review=False, work_dir=work / "tmp", any_item=True)
    took = time.monotonic() - began
    stills = []
    for at, tag in ((1.6, "title"), (5.5, "lower")):
        still = out_dir / "part1-{}-{}.png".format(key, tag)
        subprocess.run([media.ffmpeg_path(), "-y", "-v", "error", "-ss", str(at), "-i", str(made["files"][0]), "-frames:v", "1", str(still)], check=True)
        stills.append(str(still))
    return {"video": str(made["files"][0]), "stills": stills, "render_seconds": round(took, 1), "seconds_of_film": round(made["seconds"], 2),
            "notes": made.get("notes", [])[:4]}


async def one(key, spec, out_dir, work):
    folder = work / key
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    media_files = {}
    for name in (spec.get("slots") or {}).values():
        clip = work / name
        if not clip.is_file():
            fixture_clip(clip, "testsrc2" if name.endswith("a.mp4") else "mandelbrot")
        media_files[name] = clip
    used = library.use(folder, spec["item"], spec["values"], spec.get("slots"), duration=spec["seconds"], width=1920,
                       height=1080, offered_only=False, texts=spec.get("texts"))
    (folder / "index.html").write_text(host_page(1920, 1080, spec["seconds"], used["mount"]), encoding="utf-8")
    name = spec.get("out", "part1-" + key)
    target = out_dir / (name + ".mp4")
    began = time.monotonic()
    made = await motion.render_project(folder, target, media_files=media_files, review=False, work_dir=work / "tmp", any_item=True)
    took = time.monotonic() - began
    video = made["files"][0]
    still = out_dir / (name + ".png")
    subprocess.run([media.ffmpeg_path(), "-y", "-v", "error", "-ss", "{:.2f}".format(made["seconds"] * 0.75), "-i", str(video),
                    "-frames:v", "1", str(still)], check=True)
    return {"item": spec["item"], "video": str(video), "still": str(still), "seconds_of_film": round(made["seconds"], 2),
            "render_seconds": round(took, 1), "render_per_second_of_film": round(took / max(made["seconds"], 0.1), 1),
            "mount": used["mount"][:300], "notes": made.get("notes", [])[:4]}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", default="race,map,whip,india")
    args = parser.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for key in args.only.split(","):
            try:
                results[key] = await (language(key, out_dir, Path(tmp)) if key in LANGUAGES else one(key, REQUESTS[key], out_dir, Path(tmp)))
            except (motion.MotionError, library.LibraryError) as error:
                results[key] = {"error": str(error)[:800]}
            print(key, json.dumps(results[key], ensure_ascii=False)[:600], flush=True)
    timings = out_dir / "timings.json"
    old = json.loads(timings.read_text(encoding="utf-8")) if timings.is_file() else {}
    old.update(results)
    timings.write_text(json.dumps(old, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())

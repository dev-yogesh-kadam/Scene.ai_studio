"""Captions on a clip, by hand, for samples and checks (Task 21 Part 2): what the film tool's captions op makes, without
the studio running. Run it through heavy.sh, one at a time (a render starts its own Chrome).

  python scripts/sample_captions.py <clip.mp4> <transcript.json> <style> <out.mp4> [--place auto|bottom|middle|top]
         [--fix "heard=right" ...] [--stills 2,10,30]

With --stills it makes only stills of those moments (out_at<t>s.png), as render_html "frames" does. Without it, the
captioned clip and its SRT and VTT beside it. Prints what was done and the seconds it took.
"""

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from scene import captions, library, media, motion  # noqa: E402


async def stills(clip, transcript, style, out, place, fixes, times):
    words, _ = captions.apply_fixes(captions.words_of(transcript), captions.check_fixes(fixes))
    found = await media.probe(clip)
    width, height, seconds = found["width"] // 2 * 2, found["height"] // 2 * 2, found["seconds"]
    with tempfile.TemporaryDirectory() as work:
        why = ""
        if place == "auto":
            place, why = await captions.look_at(clip, seconds, width, height, work)
        project = Path(work) / "captions"
        project.mkdir()
        item = library.catalogue()[captions.STYLES[style][0]]
        for name, text in captions.project_files(style, item, words, round(seconds, 3), width, height, place, "clip.mp4").items():
            (project / name).write_text(text, encoding="utf-8", newline="\n")
        made = await motion.render_project(project, Path(out), media_files={"clip.mp4": clip}, frames=times, review=False)
    return {"place": place, "why": why, "files": [str(f) for f in made["files"]]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("clip")
    parser.add_argument("transcript")
    parser.add_argument("style")
    parser.add_argument("out")
    parser.add_argument("--place", default="auto")
    parser.add_argument("--fix", action="append", default=[])
    parser.add_argument("--stills", default="")
    args = parser.parse_args()
    fixes = dict(f.split("=", 1) for f in args.fix)
    transcript = Path(args.transcript).read_text(encoding="utf-8")
    started = time.time()
    if args.stills:
        done = asyncio.run(stills(args.clip, transcript, args.style, args.out, args.place, fixes,
                                  [float(t) for t in args.stills.split(",")]))
    else:
        done = asyncio.run(captions.make(Path(args.clip), transcript, Path(args.out), args.style, args.place, fixes))
        done["files"] = [str(f) for f in done["files"]]
    done["took"] = round(time.time() - started, 1)
    print(json.dumps(done, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

"""A stills sheet of the studio's own ad pieces (motion/library/items/ad-*), each in 16:9 and 9:16, for the user to see
them side by side: motion/library/stills/ad-pieces-sheet.jpg.

    .venv/Scripts/python scripts/motion_library_sheet.py [--media FOLDER] [--only name,name]

FOLDER may hold plate.jpg, plate2.jpg, product.png and logo.png: put in the items' slots (plate for plate and from,
plate2 for to). Without it every slot shows its own plain default. Each still is the item's end state (a transition:
the middle of its move). Renders here, one at a time: run it under the heavy lock. No model is called.
"""

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from scene import library, motion  # noqa: E402
from test_motion_library import host_page  # noqa: E402

SHEET = library.STILLS_DIR / "ad-pieces-sheet.jpg"
SHAPES = (("16:9", 1920, 1080), ("9:16", 1080, 1920))
CELL_H = 300
COLUMNS = 4


async def still(item, width, height, media):
    seconds = float(item["duration"] or 4)
    transition = "transition" in item["families"]
    at = round(seconds * (0.42 if transition else 0.92), 2)
    slots = {}
    for slot in library._slots(item):
        name = {"plate": "plate.jpg", "from": "plate.jpg", "to": "plate2.jpg", "product": "product.png", "logo": "logo.png"}.get(slot)
        if name and name in media:
            slots[slot] = name
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        used = library.use(src, item["name"], {}, slots, duration=seconds, width=width, height=height, offered_only=False)
        (src / "index.html").write_text(host_page(width, height, seconds, used["mount"]), encoding="utf-8")
        made = await motion.render_project(src, Path(tmp) / "out" / "s.png", frames=[at], work_dir=Path(tmp) / "w",
                                           any_item=True, media_files={n: media[n] for n in slots.values()})
        from PIL import Image
        with Image.open(made["files"][0]) as picture:
            return picture.convert("RGB").copy()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", default="")
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    from PIL import Image, ImageDraw, ImageFont
    folder = Path(args.media) if args.media else None
    media = {p.name: p for p in folder.iterdir()} if folder and folder.is_dir() else {}
    items = [i for n, i in sorted(library.catalogue().items()) if i["own"] and n.startswith("ad-")]
    if args.only:
        items = [i for i in items if i["name"] in args.only.split(",")]
    order = {f: n for n, f in enumerate(library.FAMILIES)}
    items.sort(key=lambda i: (order.get((i["families"] or ["~"])[0], 9), i["name"]))
    cells = []
    for item in items:
        pictures = []
        for _, width, height in SHAPES:
            picture = await still(item, width, height, media)
            pictures.append(picture.resize((int(picture.width * CELL_H / picture.height), CELL_H), Image.LANCZOS))
        cells.append((item, pictures))
        print("{:<24} done".format(item["name"]), flush=True)
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    cell_w = sum(p.width for p in cells[0][1]) + 12
    rows = (len(cells) + COLUMNS - 1) // COLUMNS
    sheet = Image.new("RGB", (COLUMNS * (cell_w + 24) + 24, rows * (CELL_H + 64) + 24), (22, 22, 24))
    draw = ImageDraw.Draw(sheet)
    for n, (item, pictures) in enumerate(cells):
        x, y = 24 + (n % COLUMNS) * (cell_w + 24), 24 + (n // COLUMNS) * (CELL_H + 64)
        for picture in pictures:
            sheet.paste(picture, (x, y))
            x += picture.width + 12
        draw.text((24 + (n % COLUMNS) * (cell_w + 24), y + CELL_H + 10),
                  "{} · {}".format(item["name"], ", ".join(item["families"])), fill=(230, 230, 230), font=font)
    library.STILLS_DIR.mkdir(parents=True, exist_ok=True)
    sheet.save(SHEET, "JPEG", quality=86, optimize=True)
    print(SHEET)


if __name__ == "__main__":
    asyncio.run(main())

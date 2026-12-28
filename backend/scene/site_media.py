"""Site media (Task 28): the clips and pictures an admin uploads in the console for the landing page and Home. The
pages show only these (never anyone's library), and each page's own built-in media until a place has some.

The list is one setting, "site_media": {"version": "<new on every edit>", "places": {"landing-hero": [item, ...], ...}},
each place's items in the order they are shown. An item: {key, kind, width, height, duration (a video's), title,
sentence, label, note, name (the uploaded file's), size, added}. Its files are in storage/site_media, named by its key
only: a video's "<key>.mp4" and its poster "<key>-poster.webp", a picture's "<key>.webp" (its own poster). A file is
served only when its item is in the setting (find_file), and a replaced file gets a new key, so a link never changes
what it shows (the files are sent as immutable).

What an upload becomes: a video is made muted and web-ready with the studio's ffmpeg (H.264, inside 1920 x 1920, CRF
22, +faststart, no sound) with a 1600 px WebP poster from a frame about 1 s in; a picture becomes a WebP at most 2400 px
wide. The work is done in a folder of its own (storage/tmp/site-media) and put in place only when whole, at most two at
a time, off the event loop.

Files no item names (one a download held open on Windows while it was deleted, or one a stopped studio made but never
listed) are tidied away at start-up and after each delete (sweep)."""

import json
import logging
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

from . import media
from .security import sniff

log = logging.getLogger(__name__)

SETTING = "site_media"

# Each place, in the order the console shows them (the landing's, then Home's), with how many items it holds at most.
PLACES = {
    "landing-hero": 4,
    "landing-plan": 3,
    "landing-takes": 4,
    "landing-same-face": 3,
    "landing-wall": 12,
    "signin": 1,
    "home-hero": 4,
    "welcome": 24,
    "first-steps": 4,
}
# The words an item carries, and how long each may be. Every item keeps all four; the console shows a place's own.
FIELDS = {"title": 80, "sentence": 600, "label": 80, "note": 120}

VIDEOS = {".mp4": "mp4", ".mov": "mov", ".webm": "webm"}   # the type, and the reader (ffmpeg -f) it is opened with only
PICTURES = {".jpg": ("JPEG", "MPO"), ".jpeg": ("JPEG", "MPO"), ".png": ("PNG",), ".webp": ("WEBP",)}
TYPES_SAID = "mp4, mov, webm, jpg, png or webp"
MB = 1024 * 1024
MAX_VIDEO_BYTES = 300 * MB
MAX_PICTURE_BYTES = 30 * MB
MAX_SECONDS = 30
LONGER_BY = 0.1   # a clip of "30 s" often measures a few hundredths more
MAX_PIXELS = 100_000_000   # a picture larger than this (a decompression bomb, or a scan) is refused before it is read
MAX_VIDEO_SIDE = 4096
MAX_VIDEO_PIXELS = 4096 * 2160   # 4K (DCI) at most, lying or standing: a larger frame is refused before it is converted
MAX_FPS = 60   # a faster clip is made 60 frames a second
FFMPEG_THREADS = 4   # the live studio keeps the rest of the processor

VIDEO_BOX = 1920   # a video fits inside 1920 x 1920: at most 1920 wide, or 1920 high standing
VIDEO_CRF = 22
POSTER_WIDTH = 1600
POSTER_AT = 1.0
PICTURE_WIDTH = 2400
WEBP_QUALITY = 82
CONVERT_LIMIT = 900   # seconds one ffmpeg may take: far beyond a 30 s clip's, so only a hung one meets it
LEFTOVER_AGE = 2 * 3600   # a work file this old was left by a stopped studio: swept at the next upload
ORPHAN_AGE = 600   # a file in the folder that no item names is tidied away once it is this old (another process may be
                   # about to list it)

KEY = re.compile(r"k[0-9a-f]{9}")
FILE_NAME = re.compile(r"(k[0-9a-f]{9})(-poster)?\.(mp4|webp)")
MEDIA_TYPES = {".mp4": "video/mp4", ".webp": "image/webp"}

CONVERTING = threading.BoundedSemaphore(2)   # conversions at once, for the whole process
EDITING = threading.Lock()   # one change of the list at a time: each reads it, changes it and saves it
MAKING = set()   # keys whose files are in the folder but not yet in the list (make, then add): never tidied away
_MAKING_LOCK = threading.Lock()


class SiteMediaError(ValueError):
    """Why an upload or a change was refused, in words the console shows. `status`: the HTTP status to answer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- the list

def _clean_item(item):
    if not isinstance(item, dict) or not KEY.fullmatch(str(item.get("key") or "")) or item.get("kind") not in ("video", "image"):
        return None
    return item


def load(db):
    """The list as saved: every place (empty ones too), in PLACES' order; anything that is not a known place or a
    well-formed item is left out."""
    try:
        data = json.loads(db.setting(SETTING) or "{}")
    except ValueError:
        data = {}
    saved = data.get("places") if isinstance(data.get("places"), dict) else {}
    places = {}
    for place in PLACES:
        items = saved.get(place) if isinstance(saved.get(place), list) else []
        places[place] = [i for i in (_clean_item(i) for i in items) if i]
    return {"version": str(data.get("version") or ""), "places": places}


def save(db, data):
    data["version"] = secrets.token_hex(6)
    db.set_setting(SETTING, json.dumps({"version": data["version"], "places": data["places"]}))


def files_of(item):
    """The names of an item's files in the folder."""
    if item["kind"] == "video":
        return [item["key"] + ".mp4", item["key"] + "-poster.webp"]
    return [item["key"] + ".webp"]


def public_item(item):
    """An item as the pages get it (the contract in apps/web/src/common/siteMedia.ts)."""
    src = "/api/site-media/file/" + files_of(item)[0]
    shown = {"key": item["key"], "kind": item["kind"], "src": src,
             "poster": "/api/site-media/file/" + files_of(item)[-1],
             "width": int(item.get("width") or 0), "height": int(item.get("height") or 0)}
    if item["kind"] == "video":
        shown["duration"] = round(float(item.get("duration") or 0), 2)
    shown.update({field: str(item.get(field) or "") for field in FIELDS})
    return shown


def public(data):
    """What GET /api/site-media answers: the places with items, in their order."""
    return {"version": data["version"],
            "places": {place: [public_item(i) for i in items] for place, items in data["places"].items() if items}}


def for_console(data):
    """The same, plus each item's file name and when it was added, and each place's limit (every place)."""
    shown = public(data)
    for place, items in shown["places"].items():
        for item, kept in zip(items, data["places"][place]):
            item.update({"name": str(kept.get("name") or ""), "added": kept.get("added") or 0})
    shown["limits"] = dict(PLACES)
    return shown


def _find(data, key):
    for place, items in data["places"].items():
        for item in items:
            if item["key"] == key:
                return place, item
    return None, None


def find_file(db, folder, name):
    """The path of a file the pages may have: `name` must be one of the files of an item in the list. The path is
    made from the item's own key, never from the request."""
    found = FILE_NAME.fullmatch(str(name or ""))
    if not found:
        return None
    place, item = _find(load(db), found.group(1))
    if item is None:
        return None
    for kept in files_of(item):
        if kept == name:
            path = Path(folder) / kept
            return path if path.is_file() else None
    return None


def _text(value, field):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SiteMediaError("{} is a text.".format(field.capitalize()))
    return " ".join(value.split())[:FIELDS[field]]


def check_place(place):
    if not isinstance(place, str) or place not in PLACES:
        raise SiteMediaError("Pick where it shows: one of {}.".format(", ".join(PLACES)))
    return place


def _full(place):
    most = PLACES[place]
    return SiteMediaError("{} holds {} at most: delete one there first.".format(
        place, "1 item" if most == 1 else "{} items".format(most)))


def check_room(db, place):
    """Refused when the place is unknown or full. The console's upload names its place in the address, so this is
    asked before the body is read; add() asks again, under the lock, when the item is put in the list."""
    check_place(place)
    items = load(db)["places"][place]
    if len(items) >= PLACES[place]:
        raise _full(place)


def add(db, place, made, fields):
    """Put a converted upload (`made`, from make()) at the end of `place`. Returns the saved item."""
    check_place(place)
    item = dict(made, **{field: _text(fields.get(field), field) for field in FIELDS})
    with EDITING:
        data = load(db)
        if len(data["places"][place]) >= PLACES[place]:
            raise _full(place)
        data["places"][place].append(item)
        save(db, data)
    return item


def change(db, key, body):
    """Change an item's words, or move it to the end of another place: body {title?, sentence?, label?, note?,
    place?}. Returns (the place it was in, the place it is in now, what changed)."""
    with EDITING:
        data = load(db)
        was, item = _find(data, key)
        if item is None:
            raise SiteMediaError("No such item in the site media.", 404)
        changed = []
        for field in FIELDS:
            if field in body:
                value = _text(body[field], field)
                if value != item.get(field, ""):
                    item[field] = value
                    changed.append(field)
        now = was
        if body.get("place") not in (None, "", was):
            now = check_place(body["place"])
            if len(data["places"][now]) >= PLACES[now]:
                raise _full(now)
            data["places"][was].remove(item)
            data["places"][now].append(item)
            changed.append("place")
        if changed:
            save(db, data)
        return was, now, changed


def order(db, place, keys):
    """The place's items in the order of `keys`; its items left out keep their order after them, and keys that are
    not of this place are passed over. Returns the new order of keys."""
    check_place(place)
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise SiteMediaError("keys is a list of the place's item keys, in the new order.")
    with EDITING:
        data = load(db)
        items = data["places"][place]
        by_key = {i["key"]: i for i in items}
        first = [by_key.pop(k) for k in dict.fromkeys(keys) if k in by_key]
        data["places"][place] = first + [i for i in items if i["key"] in by_key]
        save(db, data)
        return [i["key"] for i in data["places"][place]]


def remove(db, key):
    """Take an item out of the list (from then on its files are never served). Returns (its place, the item): the
    caller deletes its files (delete_files) once the change is in the audit log."""
    with EDITING:
        data = load(db)
        place, item = _find(data, key)
        if item is None:
            raise SiteMediaError("No such item in the site media.", 404)
        data["places"][place].remove(item)
        save(db, data)
    return place, item


def delete_files(folder, item):
    """Delete an item's files. One that can't be deleted now (on Windows, a file still being downloaded) is left, and
    said in the log: it is no longer served, and the next sweep removes it. Returns the names left."""
    left = []
    for name in files_of(item):
        try:
            media._gone(Path(folder) / name)
        except OSError as error:
            left.append(name)
            log.warning("Site media: %s could not be deleted now (%s); the next tidy-up removes it.", name, error)
    return left


def listed_keys(db):
    return {i["key"] for items in load(db)["places"].values() for i in items}


def sweep(folder, work, listed):
    """Tidy the site media's folders: in the folder, the files of keys no item names (`listed()` reads them) and that are
    not being made, once ORPHAN_AGE old; in the work folder, what a stopped conversion left. Only files named as this
    module names them are ever deleted. Returns the names removed. Call it off the event loop."""
    removed = []
    folder = Path(folder)
    found = [p for p in folder.glob("*") if FILE_NAME.fullmatch(p.name)] if folder.is_dir() else []
    if found:
        with _MAKING_LOCK:   # after the folder was read: a key made since is in MAKING, or already in the list
            making = set(MAKING)
        named = listed()
        now = time.time()
        for path in found:
            key = FILE_NAME.fullmatch(path.name).group(1)
            try:
                if key in named or key in making or now - path.stat().st_mtime < ORPHAN_AGE:
                    continue
                path.unlink()
                removed.append(path.name)
            except OSError:
                pass   # still held open: next time
    _sweep_work(work)
    return removed


# ---------------------------------------------------------------- an upload

def kind_of(filename):
    """"video" or "image" by the file's type, or refused with the types that are taken."""
    suffix = Path(str(filename or "")).suffix.lower()
    if suffix in VIDEOS:
        return "video", suffix
    if suffix in PICTURES:
        return "image", suffix
    label = Path(str(filename or "")).name or "That file"
    raise SiteMediaError("{} can't be used: upload an {} file.".format(label, TYPES_SAID))


def display_name(filename):
    """The uploaded file's own name, as the console shows it: never used to tell its type (kind_of reads the whole)."""
    return str(filename or "").replace("\\", "/").rsplit("/", 1)[-1][:120] or "The file"


def most_bytes(kind):
    return MAX_VIDEO_BYTES if kind == "video" else MAX_PICTURE_BYTES


def too_large(label, kind):
    return SiteMediaError("{} is larger than {} MB, the most a {} may be.".format(
        label, most_bytes(kind) // MB, "video" if kind == "video" else "picture"), 413)


def receive(source, work, suffix, most, label, kind):
    """Copy an upload (a file object) into the work folder, refused as soon as it is over `most` bytes. Returns its
    path. Call it off the event loop."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    _sweep_work(work)
    target = work / "{}.upload{}".format(secrets.token_hex(8), suffix)
    size = 0
    try:
        with open(target, "wb") as out:
            while True:
                chunk = source.read(MB)
                if not chunk:
                    break
                size += len(chunk)
                if size > most:
                    raise too_large(label, kind)
                out.write(chunk)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    if not size:
        target.unlink(missing_ok=True)
        raise SiteMediaError("{} is empty.".format(label))
    return target


def _sweep_work(work):
    """Work files left by a studio stopped in the middle of a conversion."""
    if not Path(work).is_dir():
        return
    for left in Path(work).glob("*"):
        try:
            if left.is_file() and time.time() - left.stat().st_mtime > LEFTOVER_AGE:
                left.unlink()
        except OSError:
            pass


def _new_key(folder):
    while True:
        key = "k" + secrets.token_hex(5)[:9]
        if key not in MAKING and not any((Path(folder) / name).exists()
                                         for name in (key + ".mp4", key + "-poster.webp", key + ".webp")):
            return key


def _ffmpeg(args, limit=CONVERT_LIMIT):
    """Run the studio's ffmpeg (media.ffmpeg_path) and return what it said (its stderr) and its exit code."""
    try:
        done = subprocess.run([media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", *[str(a) for a in args]],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=limit)
    except subprocess.TimeoutExpired:
        raise SiteMediaError("Converting took longer than {} minutes and was stopped.".format(limit // 60))
    return done.stderr.decode("utf-8", "replace"), done.returncode


def _reading(path, reader):
    """ffmpeg's options to read an upload: only as the type its name says, and only from a local file (so a playlist
    or a file of links named .mp4 never makes ffmpeg open another file or an address)."""
    return ["-protocol_whitelist", "file", "-f", reader, "-i", str(path)]


# What ffmpeg says of its input: only its own lines count, never a tag of the file's (a title, a stream's DURATION)
# that could say anything. The container's length is the "  Duration:" line right under "Input #0".
DURATION = re.compile(r"^  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", re.M)
VIDEO_STREAM = re.compile(r"^  Stream #0:\d+\S*: Video: (\w+).*?, (\d{1,5})x(\d{1,5})\b(.*)$", re.M)


def seconds_of(text):
    """The length ffmpeg read from the container, or 0 when it can't tell ("Duration: N/A")."""
    found = DURATION.search(text or "")
    return int(found.group(1)) * 3600 + int(found.group(2)) * 60 + float(found.group(3)) if found else 0.0


def probe(path, reader=None):
    """{seconds, width, height, fps, video, codec, audio} of a video file, as ffmpeg reads it (0 for what it can't
    tell). The length is the container's: what a conversion makes is measured again (-t and the check after it)."""
    text, _ = _ffmpeg(_reading(path, reader) if reader else ["-i", str(path)])
    stream = VIDEO_STREAM.search(text)
    rate = re.search(r", (\d+(?:\.\d+)?) fps\b", stream.group(4)) if stream else None
    return {"seconds": seconds_of(text), "video": bool(stream), "codec": stream.group(1) if stream else "",
            "width": int(stream.group(2)) if stream else 0, "height": int(stream.group(3)) if stream else 0,
            "fps": float(rate.group(1)) if rate else 0.0,
            "audio": bool(re.search(r"^  Stream #0:\d+\S*: Audio:", text, re.M))}


def _video_head_matches(path, suffix):
    with open(path, "rb") as f:
        head = f.read(16)
    if (sniff(head) or "").startswith("video"):
        return True
    # an older QuickTime file may start with another atom than "ftyp"
    return suffix == ".mov" and head[4:8] in (b"moov", b"wide", b"mdat", b"free", b"skip", b"pnot")


def _put(partial, target):
    media._put_in_place(Path(partial), Path(target))


def _make_video(source, suffix, label, folder, work, key):
    if not _video_head_matches(source, suffix):
        raise SiteMediaError("{} is not the {} video its name says it is.".format(label, suffix[1:]))
    seen = probe(source, VIDEOS[suffix])
    if not seen["video"] or not seen["width"] or not seen["height"]:
        raise SiteMediaError("{} can't be read as a video.".format(label))
    if (max(seen["width"], seen["height"]) > MAX_VIDEO_SIDE or seen["width"] * seen["height"] > MAX_VIDEO_PIXELS):
        raise SiteMediaError("{} is {} × {} pixels: a video may be 4K at most (4096 × 2160, or 2160 × 4096 standing)."
                             .format(label, seen["width"], seen["height"]))
    if seen["seconds"] > MAX_SECONDS + LONGER_BY:
        raise SiteMediaError("{} is {:.1f} s long: a clip may be {} s at most. Trim it and upload it again.".format(
            label, seen["seconds"], MAX_SECONDS))
    clip, still, frame = work / (key + ".partial.mp4"), work / (key + "-poster.partial.webp"), work / (key + ".frame.png")
    try:
        # Muted and web-ready: H.264 in an MP4 whose index comes first, inside a VIDEO_BOX square (never made larger;
        # an even size), at most MAX_FPS frames a second, no sound, subtitles or metadata (a phone's place and name).
        # -t: a clip whose length ffmpeg could not tell, or that says less than it holds, is cut a little past the
        # limit, and refused below if it is longer.
        scale = ("scale=w='min({0},iw)':h='min({0},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,"
                 "setsar=1,format=yuv420p".format(VIDEO_BOX))
        text, code = _ffmpeg(["-loglevel", "error", "-threads", FFMPEG_THREADS, *_reading(source, VIDEOS[suffix]),
                              "-map", "0:v:0", "-t", MAX_SECONDS + 1, "-an", "-sn", "-dn", "-map_metadata", "-1",
                              "-map_chapters", "-1", "-vf", scale, "-fpsmax", MAX_FPS, "-c:v", "libx264",
                              "-preset", "medium", "-crf", VIDEO_CRF, "-profile:v", "high", "-threads", FFMPEG_THREADS,
                              "-movflags", "+faststart", "-f", "mp4", clip])
        if code != 0 or not clip.is_file() or not clip.stat().st_size:
            raise SiteMediaError("{} can't be converted: {}".format(label, media.ffmpeg_said(text) or "ffmpeg could not read it."))
        made = probe(clip)
        if not made["video"] or made["seconds"] <= 0:
            raise SiteMediaError("{} can't be read as a video.".format(label))
        if made["seconds"] > MAX_SECONDS + LONGER_BY:
            raise SiteMediaError("{} is longer than {} s: a clip may be {} s at most. Trim it and upload it again.".format(
                label, MAX_SECONDS, MAX_SECONDS))
        at = min(POSTER_AT, made["seconds"] / 2)
        for start in (at, 0):   # a clip with no frame where asked still has its first
            _ffmpeg(["-loglevel", "error", "-threads", FFMPEG_THREADS, "-ss", "{:.3f}".format(start), "-i", clip, "-frames:v", "1",
                     "-vf", "scale='min({},iw)':-2".format(POSTER_WIDTH), "-update", "1", frame])
            if frame.is_file() and frame.stat().st_size:
                break
        else:
            raise SiteMediaError("{} has no frame to make its poster from.".format(label))
        from PIL import Image
        with Image.open(frame) as picture:
            picture.convert("RGB").save(still, "WEBP", quality=WEBP_QUALITY, method=4)
        _put(clip, Path(folder) / (key + ".mp4"))
        try:
            _put(still, Path(folder) / (key + "-poster.webp"))
        except BaseException:
            media._gone(Path(folder) / (key + ".mp4"))
            raise
        return {"kind": "video", "width": made["width"], "height": made["height"], "duration": round(made["seconds"], 2)}
    finally:
        for left in (clip, still, frame):
            left.unlink(missing_ok=True)


def _make_picture(source, suffix, label, folder, work, key):
    from PIL import Image, ImageOps
    with open(source, "rb") as f:
        head = f.read(16)
    wanted = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".png": b"\x89PNG\r\n\x1a\n"}.get(suffix)
    if (head[:len(wanted)] != wanted) if wanted else not (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        raise SiteMediaError("{} is not the {} picture its name says it is.".format(label, suffix[1:]))
    still = work / (key + ".partial.webp")
    try:
        try:
            with Image.open(source) as picture:
                if picture.format not in PICTURES[suffix]:
                    raise SiteMediaError("{} is not the {} picture its name says it is.".format(label, suffix[1:]))
                if picture.width * picture.height > MAX_PIXELS:
                    raise SiteMediaError("{} is {} × {} pixels: a picture may have {} million at most.".format(
                        label, picture.width, picture.height, MAX_PIXELS // 1_000_000))
                shown = ImageOps.exif_transpose(picture)   # a phone's photo stands as it was taken
                alpha = shown.mode in ("RGBA", "LA", "PA") or (shown.mode == "P" and "transparency" in shown.info)
                shown = shown.convert("RGBA" if alpha else "RGB")
                if shown.width > PICTURE_WIDTH:
                    shown = shown.resize((PICTURE_WIDTH, max(1, round(shown.height * PICTURE_WIDTH / shown.width))),
                                         Image.LANCZOS)
                shown.save(still, "WEBP", quality=WEBP_QUALITY, method=4)   # no EXIF: a phone's place stays out
                size = shown.size
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            if isinstance(error, SiteMediaError):
                raise
            raise SiteMediaError("{} can't be read as a picture.".format(label))
        _put(still, Path(folder) / (key + ".webp"))
        return {"kind": "image", "width": size[0], "height": size[1]}
    finally:
        still.unlink(missing_ok=True)


def make(source, kind, suffix, label, folder, work):
    """Convert an upload (the file at `source`, of the `kind` and `suffix` kind_of read from its whole name; `label`
    its name as shown) into the folder. Returns the new item without its place and words: {key, kind, width, height,
    duration?, name, size, added}. Its key stays in MAKING until the caller calls made_listed(key), after add().
    Raises SiteMediaError, and then leaves no file of it behind. At most two run at once (the rest wait). Call it off
    the event loop."""
    if (VIDEOS if kind == "video" else PICTURES).get(suffix) is None:
        raise SiteMediaError("{} can't be used: upload an {} file.".format(label, TYPES_SAID))
    folder, work = Path(folder), Path(work)
    folder.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    with CONVERTING:
        with _MAKING_LOCK:
            key = _new_key(folder)
            MAKING.add(key)
        try:
            maker = _make_video if kind == "video" else _make_picture
            made = maker(Path(source), suffix, label, folder, work, key)
            size = sum((folder / name).stat().st_size for name in files_of(dict(made, key=key)))
        except BaseException:
            made_listed(key)
            raise
    return dict(made, key=key, name=label, size=size, added=time.time())


def made_listed(key):
    """The item of `key` is in the list now (or never will be): its files are the sweep's to judge again."""
    with _MAKING_LOCK:
        MAKING.discard(key)


def media_type(path):
    return MEDIA_TYPES.get(Path(path).suffix.lower(), "application/octet-stream")

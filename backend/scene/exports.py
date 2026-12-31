"""Export choices of a film made as a page or a motion project (Task 21 Part 7): the agent and the download menu know the
same list. Formats: MP4, see-through MOV (ProRes 4444) and WebM, GIF, PNG frames as a ZIP; sizes 1080p, 1440p and 4K;
24, 25, 30, 50 and 60 frames a second.

A bigger export is rendered again from the page, never blown up: Chrome draws the page at a higher pixel density
(HyperFrames' --resolution), so words and graphics are sharp at the new size, while a clip or picture inside the page keeps
the resolution it has (a 1080p clip is not sharper in a 4K export). 1440p has no HyperFrames preset: the film is drawn at
4K and brought down to 1440p (lanczos), never up. MOV and PNG frames need a lot of disk: free space is checked first, and
the export is refused with what it needs. Every HyperFrames command is a fixed list of options built here; nothing the
user or the model writes becomes an option, a path or a link. A cancelled or failed export leaves no file.
"""

import asyncio
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from . import brand as brands, layers, media, motion, premiere, sound

FORMATS = {"mp4": ".mp4", "mov": ".mov", "webm": ".webm", "gif": ".gif", "frames": ".zip"}
KINDS = {"mp4": "video", "mov": "video", "webm": "video", "gif": "image"}   # the library kind of each (frames: a download)
HF_FORMAT = {"mp4": "mp4", "mov": "mov", "webm": "webm", "gif": "gif", "frames": "png-sequence"}
SEE_THROUGH = ("mov", "webm")
SIZES = {"same": 0, "1080p": 1080, "1440p": 1440, "4k": 2160}   # the short side ("same": the film's own size)
FPS = motion.PAGE_FPS                                           # 24, 25, 30, 50, 60
GIF_FPS = (24, 25, 30, 50)    # a browser plays a GIF at most 50 frames a second
GIF_SIDE = 1080               # a GIF is a preview: at most 1080p
WORKFLOW = "edit/export"            # an export filed in the library (the film op "export")
FRAMES = "edit/export-frames"       # PNG frames: a ZIP for one download, like an export for Premiere
ZIP = "Export.zip"                  # its file in the job's folder (the download route serves it)
MARGIN = 512 * 1024 ** 2            # bytes of disk kept free past an export's own need
MOV_BYTES = 0.6                     # bytes a pixel a frame of ProRes 4444 (premiere's own estimate)
PNG_BYTES = 1.6                     # bytes a pixel a frame of RGBA PNG frames, once on disk and once in the ZIP each
GIF_BYTES = 0.5                     # bytes a pixel a frame its GIF path holds while it makes the palette and the file
GIF_FRAMES = 1500                   # a GIF's frames at most (60 s at 25 fps): longer is a video
SHAPES = {   # HyperFrames' presets by shape: (name, width, height)
    "landscape": [("landscape-720p", 1280, 720), ("landscape", 1920, 1080), ("landscape-4k", 3840, 2160)],
    "portrait": [("portrait-720p", 720, 1280), ("portrait", 1080, 1920), ("portrait-4k", 2160, 3840)],
    "square": [("square-720p", 720, 720), ("square", 1080, 1080), ("square-4k", 2160, 2160)]}
SHARPER = ("Rendered again from the page at {}x{}: its words and graphics are drawn sharp at that size{}.")
CLIPS_NOT = ("; a clip or picture inside it keeps its own resolution (a 1080p clip is not sharper than it was)")
ALPHA_NOTE = ("See-through: only what the page draws is kept; the grounds of the page and its scenes are left out.")


class ExportError(ValueError):
    pass


def choice(body):
    """The export asked for ({"format", "size", "fps"}), every value one of the list. Raises ExportError."""
    body = body if isinstance(body, dict) else {}
    fmt, size, fps = body.get("format", "mp4"), str(body.get("size") or "same").lower(), body.get("fps")
    if fmt not in FORMATS:
        raise ExportError("format is one of {}.".format(", ".join(FORMATS)))
    if size not in SIZES:
        raise ExportError("size is one of 1080p, 1440p, 4k or same.")
    if fps is not None and (isinstance(fps, bool) or fps not in FPS):
        raise ExportError("fps is one of {}.".format(", ".join(map(str, FPS))))
    if fmt == "gif" and fps is not None and fps not in GIF_FPS:
        raise ExportError("A GIF plays at most 50 frames a second in a browser: choose 24, 25, 30 or 50 fps.")
    if fmt == "gif" and SIZES[size] > GIF_SIDE:
        raise ExportError("A GIF is made at most 1080p (it's for previews): choose MP4, MOV or WebM for 1440p or 4K.")
    return {"format": fmt, "size": size, "fps": fps}


def shape_of(width, height):
    """landscape, portrait or square, when the frame is 16:9, 9:16 or 1:1 (to a pixel or two), else None."""
    for name, (w, h) in (("landscape", (16, 9)), ("portrait", (9, 16)), ("square", (1, 1))):
        if abs(width * h - height * w) <= max(w, h) * 2:
            return name
    return None


def plan(width, height, size):
    """How a film whose page is width x height is made at `size`: {"width", "height" (the export's), "preset" (HyperFrames'
    --resolution, or None to draw the page at its own size), "render" ((w, h) drawn), "down": (w, h) to bring it down to,
    or None, "bigger": its words are drawn sharper than the page's own size}. Raises ExportError."""
    short = SIZES[size]
    if not short or short == min(width, height):
        return {"width": width, "height": height, "preset": None, "render": (width, height), "down": None, "bigger": False}
    shape = shape_of(width, height)
    if shape is None:
        raise ExportError("Only 16:9, 9:16 and square films are made in 1080p, 1440p or 4K; this one is {}x{}. It can be "
                          "exported at its own size.".format(width, height))
    long_side = short * 16 // 9 if shape != "square" else short
    tw, th = (long_side, short) if shape == "landscape" else (short, long_side) if shape == "portrait" else (short, short)
    fits = lambda w: w < width or w % width == 0   # HyperFrames draws at a whole multiple of the page, or smaller
    exact = next((name for name, w, h in SHAPES[shape] if (w, h) == (tw, th) and fits(w)), None)
    if exact:
        return {"width": tw, "height": th, "preset": exact, "render": (tw, th), "down": None, "bigger": tw > width}
    if width >= tw:   # the page itself is bigger: drawn at its size, brought down
        return {"width": tw, "height": th, "preset": None, "render": (width, height), "down": (tw, th), "bigger": False}
    above = next(((name, w, h) for name, w, h in SHAPES[shape] if w >= tw and w % width == 0), None)
    if above is None:
        raise ExportError("This film's page ({}x{}) can't be drawn at {}: export it at {} or at its own size.".format(
            width, height, size, "1080p or 4K"))
    return {"width": tw, "height": th, "preset": above[0], "render": (above[1], above[2]), "down": (tw, th), "bigger": True}


def need_bytes(fmt, made, frames):
    """Bytes of disk an export needs while it is made (MOV and PNG frames only; the others are small)."""
    w, h = made
    if fmt == "mov":
        return int(w * h * frames * MOV_BYTES) + MARGIN
    if fmt == "frames":
        return int(w * h * frames * PNG_BYTES * 2) + MARGIN
    if fmt == "gif":
        return int(w * h * frames * GIF_BYTES) + MARGIN
    return 0


def check_disk(fmt, plan_, seconds, fps, *folders):
    """Refuses (ExportError) a MOV, PNG frames or GIF export the disk has no room for, with what it needs and has."""
    frames = int(round(seconds * fps)) + 1
    biggest = plan_["render"]
    need = need_bytes(fmt, biggest, frames) + (need_bytes(fmt, plan_["down"], frames) if plan_["down"] else 0)
    if not need:
        return
    for folder in folders:
        free = premiere.free_bytes(folder)
        if free < need:
            raise ExportError("There isn't enough free disk for this {} ({:.1f} GB needed, {:.1f} GB free). Choose a smaller "
                              "size, fewer frames a second, or MP4.".format({"mov": "MOV", "gif": "GIF"}.get(fmt, "set of PNG frames"),
                                                                           need / 1024 ** 3, free / 1024 ** 3))


def exportable(base):
    """Why a library item can't be exported in these choices ("" when it can): a film made as a page or a motion project
    (edit/html), a video, not stills."""
    settings = base.get("settings") or {}
    if base.get("workflow") != "edit/html" or not (settings.get("html") or settings.get("project_dir")):
        return ("Only a film made as a page or a motion project is rendered again for an export; this video was made "
                "another way, so it is downloaded as it is.")
    if settings.get("frames"):
        return "These are stills of a project, not a film."
    # a page drawn as a picture is a still (free): it is never made again as a film here (films are paid, 27 Dec)
    if str(settings.get("format") or "mp4").lower() == "png" or base.get("kind") == "image":
        return "This is a still of a page, not a film: render the page as a video to have a film of it."
    return ""


ROOT_SIZE = re.compile(r"\b(data-width|data-height|data-duration)\s*=\s*[\"']([^\"']*)[\"']", re.IGNORECASE)


def _page_size(project):
    """(width, height, seconds) its index.html's root says."""
    page = (Path(project) / "index.html").read_text(encoding="utf-8", errors="replace")
    root = next((tag for _, tag in motion.sound.tags(page, motion.TAG_OPEN) if motion.ROOT_ANY.search(tag)), "")
    said = {k.lower(): v for k, v in ROOT_SIZE.findall(root)}
    try:
        return int(float(said["data-width"])), int(float(said["data-height"])), float(said["data-duration"])
    except (KeyError, ValueError):
        raise ExportError("The film's page has no size.")


def _has_video(project):
    """Whether the staged page plays a clip (its export's budget and its note say so)."""
    return bool(re.search(r"<\s*video\b", "".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(project).rglob("*.html")
                                                  if p.relative_to(project).parts[0] != "lib"), re.IGNORECASE))


def _see_through(project):
    """The page's own grounds made see-through for a MOV or WebM (layers.SEE_THROUGH): only what it draws stays."""
    index = Path(project) / "index.html"
    text = index.read_text(encoding="utf-8", errors="replace")
    style = layers.SEE_THROUGH.replace("__SCENES__", "")
    text = re.sub(r"(</head\s*>)", lambda m: style + m.group(1), text, count=1, flags=re.IGNORECASE) \
        if re.search(r"</head\s*>", text, re.IGNORECASE) else style + text
    index.write_text(text, encoding="utf-8")


async def _down(source, target, fmt, size, fps, frames_dir=None):
    """A render brought down to `size` (lanczos), in its own format: never up."""
    w, h = size
    scale = "scale={}:{}:flags=lanczos".format(w, h)
    if fmt == "frames":
        target.mkdir(parents=True, exist_ok=True)
        await media._ffmpeg("-loglevel", "error", "-framerate", str(fps), "-i", Path(frames_dir) / "frame_%06d.png", "-vf", scale,
                            "-pix_fmt", "rgba", "-start_number", "1", target / "frame_%06d.png", limit=motion.PROJECT_TIMEOUT)
        return
    codec = {"mp4": ["-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
             "mov": ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"],
             "webm": ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "18", "-b:v", "0", "-auto-alt-ref", "0"]}[fmt]
    decode = ["-c:v", "libvpx-vp9"] if fmt == "webm" else []   # libvpx keeps a WebM's alpha when it decodes it
    await media._ffmpeg("-loglevel", "error", *decode, "-i", source, "-map", "0:v:0", "-map", "0:a?", "-vf", scale, *codec,
                        "-c:a", "copy", target, limit=motion.PROJECT_TIMEOUT)


def _zip(frames_dir, target):
    """The PNG frames in one ZIP (stored: a PNG is compressed already), named frame_000001.png..."""
    found = sorted(Path(frames_dir).glob("frame_*.png"))
    if not found:
        raise ExportError("HyperFrames made no frames.")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED, allowZip64=True) as out:
        for path in found:
            out.write(path, path.name)
    return len(found)


async def export(base, lookup, target, wanted, owner_folder=None, node="", work_dir=None, progress=None, brand=None):
    """The film `base` (its library row, as layers.stage reads it) made again from its page as `wanted` (choice()),
    written to `target` (its type set by the format: a ZIP of PNG frames for "frames"). progress(step, steps, words).
    Returns {"seconds", "width", "height", "files", "each", "notes", "export"}. Nothing is left at `target` when it
    fails or is cancelled."""
    why = exportable(base)
    if why:
        raise ExportError(why)
    fmt = wanted["format"]
    target = Path(target).with_suffix(FORMATS[fmt])
    target.parent.mkdir(parents=True, exist_ok=True)
    say = progress or (lambda *a: None)
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir, prefix="scene-export-", ignore_cleanup_errors=True) as tmp, \
            motion._kept_only_if_made([target]):
        say(1, 4, "Getting the film's page ready")
        project, files, prefix, older, _ = await layers.stage(base, lookup, tmp, owner_folder)
        settings = base["settings"]
        if not settings.get("project_dir") and brand:   # a page film (checked whole when it was made): its brand, as
            await asyncio.to_thread(brands.stage, project, brand)   # render_page stages it (file work: off the loop)
        if settings.get("project_dir"):   # a project film's music under its voice, as render_project writes it
            await sound.apply_ducks(project)
        width, height, seconds = await asyncio.to_thread(_page_size, project)
        fps = wanted["fps"] or int(settings.get("fps") or 30)
        if fmt == "gif" and fps not in GIF_FPS:
            fps = 30
        how = plan(width, height, wanted["size"])
        if fmt == "gif" and min(how["width"], how["height"]) > GIF_SIDE:
            raise ExportError("A GIF is made at most 1080p (it's for previews): choose MP4, MOV or WebM for a bigger film.")
        if fmt == "gif" and round(seconds * fps) > GIF_FRAMES:
            raise ExportError("A GIF holds at most {} frames ({:.0f} s at {} fps): choose fewer frames a second, or "
                              "MP4.".format(GIF_FRAMES, GIF_FRAMES / fps, fps))
        check_disk(fmt, how, seconds, fps, tmp, target.parent)   # early, so nothing waits for its turn in vain...
        has_video = await asyncio.to_thread(_has_video, project)
        motion.project_budget(*how["render"], seconds, fps, has_video)
        if fmt in SEE_THROUGH:
            await asyncio.to_thread(_see_through, project)
        drawn = Path(tmp) / ("frames" if fmt == "frames" else "drawn" + FORMATS[fmt])
        command = [motion.node_path(node), str(motion.CLI), "render", str(project), "--output", str(drawn), "--fps", str(fps),
                   "--format", HF_FORMAT[fmt], *(["--resolution", how["preset"]] if how["preset"] else []),
                   *(["--gif-loop", "0"] if fmt == "gif" else []), "--quiet"]
        say(2, 4, "Rendering it at {}x{}, {} fps".format(*how["render"], fps))
        async with motion.one_at_a_time():
            # ...and again with the turn: a render that went before may have filled the disk
            await asyncio.to_thread(check_disk, fmt, how, seconds, fps, tmp, target.parent)
            # an ordinary render: it may go to the second render machine (render_machines.py) when its job was given it
            await motion._run(command, project.parent, timeout=motion.PROJECT_TIMEOUT, scratch=tmp,
                              **motion.remote_render(motion._APPROVED.get(str(project.resolve()), set())))
        if fmt == "frames" and not any(drawn.glob("frame_*.png")) or fmt != "frames" and not (drawn.is_file() and drawn.stat().st_size):
            raise ExportError("HyperFrames finished without making the export.")
        if how["down"]:
            say(3, 4, "Bringing it down to {}x{}".format(*how["down"]))
            smaller = Path(tmp) / ("frames-down" if fmt == "frames" else "down" + FORMATS[fmt])
            await _down(drawn, smaller, fmt, how["down"], fps, frames_dir=drawn)
            drawn = smaller
        say(4, 4, "Packing the frames" if fmt == "frames" else "Filing it")
        if fmt == "frames":
            count = await asyncio.to_thread(_zip, drawn, Path(tmp) / "frames.zip")
            await asyncio.to_thread(shutil.move, str(Path(tmp) / "frames.zip"), str(target))
            found = {"seconds": count / fps, "width": how["width"], "height": how["height"]}
        else:
            if fmt == "mp4" and (await media.probe(drawn))["audio"]:   # one loudness, as the film was levelled
                levelled = Path(tmp) / "levelled.mp4"
                await media.level(drawn, levelled)
                drawn = levelled
            await asyncio.to_thread(shutil.move, str(drawn), str(target))
            found = await media.probe(target)
    notes = []
    if how["bigger"]:
        notes.append(SHARPER.format(how["width"], how["height"], CLIPS_NOT if has_video or files else ""))
    if fmt in SEE_THROUGH:
        notes.append(ALPHA_NOTE)
    if older:
        notes.append("This film was made before Studio kept the version it was made from: it was rendered again from "
                     "today's project.")
    said = {"format": fmt, "size": "{}x{}".format(how["width"], how["height"]), "fps": fps}
    return {"seconds": found["seconds"], "width": found["width"] or how["width"], "height": found["height"] or how["height"],
            "files": [target], "each": [{"_kind": KINDS.get(fmt, "video"), "_name": name_of(base.get("name", "Film"), said)}],
            "notes": notes, "export": said}


async def frames_job(directory, item_id, lookup, settings, progress, owner_folder, node="", brand_of=None):
    """The PNG frames of a film, made again from its page into `directory`/Export.zip (jobs: one download, like an export
    for Premiere). Returns what the download says ({"notes", "summary", "export"}). Raises premiere.ExportError."""
    try:
        base = await lookup(item_id)
        wanted = choice({"format": "frames", "size": settings.get("size"), "fps": settings.get("fps")})
        made = await export(base, lookup, Path(directory) / ZIP, wanted, owner_folder, node, directory, progress,
                            await brand_of(base) if brand_of else None)
    except (ExportError, motion.MotionError, media.MediaError) as error:
        raise premiere.ExportError(str(error))
    said = made["export"]
    return {"notes": made["notes"], "summary": "PNG frames, {}, {} fps".format(said["size"], said["fps"]), "export": said}


def lookup_for(db, user_id, folder, outputs=None):
    """lookup(id) -> the row of a library item this person may use (theirs, or any of its module's by their project
    role: sharing.module_item) with its safe local "path" in its maker's folder (`outputs`; `folder`, the person's own,
    without), its settings and context read (what layers.stage reads); raises ExportError for anything else."""
    import json
    from . import sharing
    cache = {}

    async def lookup(key):
        if key not in cache:
            from .db import offload
            row = await offload(sharing.module_item, db, int(user_id), int(key))
            if not row:
                raise ExportError("Item {} is not here, or you may only look at it here.".format(key))
            place = Path(outputs.folder(row["user_id"]) if outputs is not None else folder).resolve()
            path = (place / row["filename"]).resolve()
            folder_ok = path.is_relative_to(place)
            if not folder_ok or not path.is_file():
                raise ExportError("The file of {} is missing.".format(row["name"]))
            if row["kind"] not in ("video", "audio", "image") or not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", path.suffix):
                raise ExportError("A file of the film is not a picture, clip or sound.")
            cache[key] = dict(row, settings=json.loads(row["settings"]), context=json.loads(row["context"]), path=path)
        return cache[key]

    return lookup


def name_of(film, said):
    """The export's name in the library: "Film · 4K MOV · 3840x2160, 30 fps"."""
    label = {"mp4": "MP4", "mov": "see-through MOV", "webm": "see-through WebM", "gif": "GIF", "frames": "PNG frames"}[said["format"]]
    return "{} · {} · {}, {} fps".format(str(film)[:60], label, said["size"], said["fps"])


def choices_for(width, height, fps):
    """What the download menu offers for a film of this size: [{"size", "label", "width", "height", "ok", "why"?}], and
    the formats and frame rates."""
    sizes = []
    for size in SIZES:
        try:
            found = plan(width, height, size)
            sizes.append({"size": size, "width": found["width"], "height": found["height"], "bigger": found["bigger"], "ok": True})
        except ExportError as error:
            sizes.append({"size": size, "ok": False, "why": str(error)})
    return {"formats": list(FORMATS), "sizes": sizes, "fps": list(FPS), "own_fps": fps, "gif_fps": list(GIF_FPS),
            "see_through": list(SEE_THROUGH), "width": width, "height": height}

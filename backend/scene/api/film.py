"""The frame-exact work of a film made on its audio, queued as edits: free, made on this machine (see film.py), but
for two (user, 27 Dec): a motion film (op html as an MP4, WebM or GIF: a page, a project, a scene of one again) costs a
motion graphic of its length (credits.MOTION), and a website capture its own price (credits.CAPTURE). Both are charged
as they are queued and given back by the queue when they fail or are cancelled; stills and frames stay free.

POST /api/edit/film takes {"op", "name"?, "project_id"?, "run"?, ...the op's own fields}; every item it names must be
one of the user's library items of the right kind, and every number is checked here, before anything is queued.
"""

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import captions, core, credits as credits_module, detect, edits, exports, ffjob, film, kit, library, looks, matte, montage, motion, motion_check, pages, placement, reframe, runs, sharing, sound
from ..media import FPS, MediaError
from .deps import costly, current_user
from .workspace import _project_id
from ..db import offload

router = APIRouter(prefix="/api", tags=["film"])

RUN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")   # the run a working file belongs to
MAX_FRAMES = FPS * 3 * 3600                       # three hours: the longest master a slice or a trim may reach
MAX_CLIP_FRAMES = FPS * 60                        # one trimmed clip or one timing track: a minute at most
SIZES = range(64, 2161)
MAX_PAD_SECONDS = 30                              # a slice padded with silence to this at most
MONTAGE_OPS = ("shots", "keyframes", "board", "beats", "beat_cut", "multicam", "gif", "composite", "audio_check")
KEPT_OPS = ("shots", "keyframes", "board", "beats")   # the ones whose findings or files can be kept in a run (save_to)
PICKS = ("first", "middle", "last")
MAX_STILLS = 64                                   # the stills one board op lays out (on as many boards as they need)


def _number(value, low, high, what, whole=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (whole and value != int(value)) or not low <= value <= high:
        raise HTTPException(400, "{} must be a {} from {} to {}.".format(what, "whole number" if whole else "number", low, high))
    return int(value) if whole else float(value)


def _list(value, most, what):
    if not isinstance(value, list) or not 1 <= len(value) <= most:
        raise HTTPException(400, "Give {} as a list of 1 to {}.".format(what, most))
    return value


def _span(value, what):
    if not isinstance(value, list) or len(value) != 2:
        raise HTTPException(400, "{} must be [start, end] in seconds.".format(what))
    s, e = (_number(v, 0, MAX_FRAMES / FPS, what) for v in value)
    if e < s:
        raise HTTPException(400, "{} ends before it starts.".format(what))
    return [s, e]


def _text(value, most):
    return " ".join(str(value or "").split())[:most]


@router.post("/edit/film", dependencies=[costly("render")])
async def film_edit(body: dict, request: Request, user: dict = Depends(current_user)):
    """Queue one film operation. Costs no credits (it needs no GPU), but for a motion film and a website capture
    (queue). Returns {"job", "name"}."""
    return await offload(queue, request, user, body)


def queue(request, user, body, module=None):
    """Check one film operation and queue it (the endpoint above, and the agent's "film" tool). Raises HTTPException
    with the reason when anything in it is wrong; nothing is queued then. module: the agent's module (0 outside a
    project): every item the operation names must be of that module (the user's own call names any of theirs)."""
    state = request.app.state
    op = body.get("op")
    if op not in edits.FILM:
        raise HTTPException(400, "The operation must be one of: {}.".format(", ".join(edits.FILM)))
    workflow, title, _, _ = edits.FILM[op]
    folder = state.outputs.folder(user["id"])
    target = _project_id(request, user, body.get("project_id")) or None   # where the result is filed

    def own(item_id, kinds, what):
        """The id of an item of one of these kinds this person may use, whose file is there: theirs, or any of the
        module's when their project role lets them make things (31 Dec, the user's rule: inside a module nothing is
        personal; sharing.module_item), never another module's or another organization's."""
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            raise HTTPException(400, "Name {} by its library id.".format(what))
        row = sharing.module_item(state.db, user["id"], item_id, kinds)
        if row is not None and not sharing.source_fits(state.db, user["id"], row, target):
            row = None   # an organization's item is never copied out of its organization (sharing.source_fits)
        if row is not None and module is not None and (row["project_id"] or 0) != module:
            raise HTTPException(403, kit.ELSEWHERE)
        if row is None or not sharing.item_file(state.outputs, row).is_file():
            raise HTTPException(404, "{} is not here: it is in another module or project, or you may only look at it here."
                                .format(what[0].upper() + what[1:]))
        own.rows[row["id"]] = row
        return row["id"]

    own.rows = {}
    own.outputs = state.outputs   # the files of what own() let through are in their makers' folders (_looks)

    def kind_of(item_id):
        """The library kind of one of the user's items, already checked by own()."""
        return own.rows[item_id]["kind"] if item_id in own.rows else             sharing.module_item(state.db, user["id"], item_id)["kind"]

    def size():
        given = body.get("size", list(film.SQUARE))
        if not isinstance(given, list) or len(given) != 2:
            raise HTTPException(400, "size must be [width, height].")
        w, h = (_number(v, SIZES.start, SIZES.stop - 1, "The frame size", whole=True) for v in given)
        return [w // 2 * 2, h // 2 * 2]

    settings, facts = {"workflow_title": title}, ""
    if op == "reference":
        settings["image"] = own(body.get("image"), ("image",), "the picture")
        facts = "longer side {} px".format(film.REF_SIDE)
    elif op == "slice":
        f_in = _number(body.get("f_in"), 0, MAX_FRAMES - 1, "f_in", whole=True)
        f_out = _number(body.get("f_out"), f_in + 1, MAX_FRAMES, "f_out", whole=True)
        settings.update(audio=own(body.get("audio"), ("audio", "video"), "the master audio"), f_in=f_in, f_out=f_out,
                        pad=_number(body.get("pad", 0), 0, MAX_PAD_SECONDS, "pad"))
        facts = "frames {}–{} · {:.2f} s".format(f_in, f_out, (f_out - f_in) / FPS) + (
            " · padded to {:g} s".format(settings["pad"]) if settings["pad"] > (f_out - f_in) / FPS else "")
    elif op == "track":
        frames = [_number(n, 1, MAX_CLIP_FRAMES, "Each block's frames", whole=True) for n in _list(body.get("frames"), 60, "the blocks' frames")]
        if sum(frames) > MAX_CLIP_FRAMES:
            raise HTTPException(400, "A timing track lasts a minute at most.")
        settings["frames"] = frames
        facts = "{} blocks · {} frames".format(len(frames), max(sum(frames), film.MIN_FRAMES))
    elif op in ("trim", "retime"):
        settings.update(video=own(body.get("video"), ("video",), "the clip"),
                        frames=_number(body.get("frames"), 1, MAX_CLIP_FRAMES, "frames", whole=True), size=size())
        if op == "trim":
            settings.update(stretch=_number(body.get("stretch", 1), 0.5, 2.0, "stretch"),
                            max_pad=_number(body.get("max_pad", film.MAX_PAD), 0, FPS, "max_pad", whole=True))
        else:
            settings["lines"] = [{"master": _span(l.get("master"), "A line's master span"), "clip": _span(l.get("clip"), "A line's clip span")}
                                 for l in _list(body.get("lines"), 40, "the lines spoken on screen") if isinstance(l, dict)]
        facts = "{} frames".format(settings["frames"])
    elif op == "proof":
        marks = [{"at": _number(m.get("at"), 0, MAX_FRAMES / FPS, "A mark's time"), "label": _text(m.get("label"), 40)}
                 for m in _list(body.get("marks"), 1200, "the frames to show") if isinstance(m, dict)]
        settings.update(video=own(body.get("video"), ("video",), "the film"), marks=marks)
        facts = "{} frames · {} sheet{}".format(len(marks), -(-len(marks) // film.SHEET_MAX), "" if len(marks) <= film.SHEET_MAX else "s")
    if op == "subtitles":
        lines = []
        for l in _list(body.get("lines"), 5000, "the transcript's lines"):
            if isinstance(l, dict):
                start, end = _span([l.get("start"), l.get("end")], "A line's start and end")
                lines.append({"start": start, "end": end, "text": _text(l.get("text"), 500), "speaker": _text(l.get("speaker"), 60),
                              "lead": l.get("lead") is True})
        settings.update(video=own(body.get("video"), ("video",), "the film"), lines=lines,
                        narrator=_text(body.get("narrator"), 60) or "narrator")
        if body.get("style") is not None:
            if not isinstance(body["style"], dict):
                raise HTTPException(400, "style is the subtitles' look: {\"font\", \"size\", \"colour\", ...}.")
            try:
                film.subtitle_style(body["style"])
            except MediaError as error:
                raise HTTPException(400, str(error))
            settings["style"] = body["style"]
        if body.get("words_from") is not None:   # a transcription with its words' times, for karaoke
            settings["words_from"] = own(body.get("words_from"), ("text",), "the transcription with the words' times")
        facts = "{} lines".format(len(lines)) + (" · styled" if settings.get("style") else "")
    elif op == "captions":
        style = str(body.get("style") or "pill-karaoke").removeprefix("caption-")   # motion_find's name, or without "caption-"
        if style != captions.SUBTITLES and style not in captions.STYLES:
            raise HTTPException(400, "style is one of: {}, {}.".format(", ".join(captions.STYLES), captions.SUBTITLES))
        place = body.get("place") or "auto"
        if place not in captions.PLACES:
            raise HTTPException(400, "place is one of: {}.".format(", ".join(captions.PLACES)))
        try:
            fixes = {heard: right for heard, right in ((" ".join(h), r) for h, r in captions.check_fixes(body.get("fixes")))}
        except captions.CaptionError as error:
            raise HTTPException(400, str(error))
        settings.update(video=own(body.get("video"), ("video",), "the clip"),
                        transcript=own(body.get("transcript"), ("text",), "the transcription with its words' times"),
                        style=style, place=place, fixes=fixes)
        row = own.rows.get(settings["transcript"])
        try:   # Marathi (or a transcript in Urdu letters, or broken letters) is refused before anything is queued
            problem = captions.language_problem(sharing.item_file(state.outputs, row).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            problem = ""
        if problem:
            raise HTTPException(400, problem)
        facts = "{} · {}".format(style, place) + (" · {} fixed".format(len(fixes)) if fixes else "")
    elif op == "level":
        loudness = body.get("loudness", -14)
        if loudness not in sound.LOUDNESS_TARGETS:
            raise HTTPException(400, "loudness is one of {} (LUFS).".format(", ".join("{} for {}".format(k, v) for k, v in sound.LOUDNESS_TARGETS.items())))
        settings.update(item=own(body.get("item"), ("video", "audio"), "the clip or sound"), loudness=loudness)
        facts = "{} LUFS".format(loudness)
    elif op == "cut_pauses":
        longest = _number(body.get("longest", 0.7), 0.3, 5, "longest")
        keep = _number(body.get("keep", 0.15), 0, 1, "keep")
        if keep * 2 >= longest:
            raise HTTPException(400, "keep is less than half of longest: that much of each pause stays on each side.")
        settings.update(video=own(body.get("video"), ("video", "audio"), "the clip"),
                        transcript=own(body.get("transcript"), ("text",), "the transcription with its words' times"),
                        longest=longest, keep=keep)
        facts = "pauses over {:g} s".format(longest)
    elif op == "film":
        clips = [own(c, ("video",), "a trimmed clip") for c in _list(body.get("clips"), 1000, "the trimmed clips")]
        settings.update(clips=clips, audio=own(body.get("audio"), ("audio", "video"), "the master audio"))
        facts = "{} clips on the master".format(len(clips))
    elif op == "speech":
        settings["audio"] = own(body.get("audio"), ("audio", "video"), "the sound")
        if body.get("lines") is not None:
            settings["lines"] = []
            narrator = _text(body.get("narrator"), 60)   # the transcript's label for the narrator, when it is not "narrator"
            for l in _list(body.get("lines"), 10000, "the transcript's lines"):
                if isinstance(l, dict):
                    start, end = _span([l.get("start"), l.get("end")], "A line's start and end")
                    speaker = _text(l.get("speaker"), 60) or "narrator"
                    settings["lines"].append({"n": _number(l.get("n"), 0, 10 ** 6, "A line's number", whole=True), "start": start,
                                              "end": end, "speaker": "narrator" if narrator and speaker == narrator else speaker})
            facts = "{} lines".format(len(settings["lines"]))
            if body.get("save_to"):
                if not body.get("run") and not body.get("state_run"):
                    raise HTTPException(400, "save_to keeps the spans in a run: name the run.")
                try:
                    settings["save_to"] = runs.clean_path(body["save_to"])
                except runs.RunError as error:
                    raise HTTPException(400, str(error))
                if body.get("state_run"):   # an episode's shared state (core.py): only for someone who may write there
                    settings["state_user"], settings["state_run"] = _episode(request, user, body["state_run"])
        else:
            settings["windows"] = [_span(w, "A window") for w in _list(body.get("windows"), 400, "the windows to scan")]
            facts = "{} windows".format(len(settings["windows"]))
    elif op == "reframe":
        shape = body.get("shape")
        if shape not in reframe.SHAPES:
            raise HTTPException(400, "shape must be one of: {}.".format(", ".join(reframe.SHAPES)))
        settings.update(video=own(body.get("video"), ("video",), "the video"), shape=shape)
        settings.update(x=_number(body.get("x", 0.5), 0, 1, "x"), y=_number(body.get("y", 0.5), 0, 1, "y"))
        facts = "cropped to {}".format(shape)
    elif op == "logo":
        settings["logo"] = own(body.get("logo"), ("image", "text"), "the logo")
        settings["kind"] = kind_of(settings["logo"])
        facts = "cut out, its colours read"
    elif op in ("grade", "speed", "hide", "cutout"):
        facts = _looks(op, body, settings, own, folder)
    elif op == "export":
        facts = _export(body, settings, own)
    elif op == "capture":   # a public page: every address it reaches is checked again while it runs (capture.py)
        from .. import capture
        try:
            blocked = capture.configured_hosts(state.db, state.settings)
            settings["url"] = capture.check_url(body.get("url"), blocked, capture.own_ports(state.settings))
        except capture.CaptureError as error:
            raise HTTPException(400, str(error))
        if not target:
            raise HTTPException(400, "A capture is kept in a module: open a project first.")
        settings["host"] = capture.urlsplit(settings["url"]).hostname
        facts = settings["host"]
    elif op in ("html", "ffmpeg"):
        facts = _project(request, user, body, settings, own) if op == "html" and body.get("project") else _written(op, body, settings, own)
        if op == "html" and motion_check.clean(body.get("motion_check")):   # Task 62: the moments and fades its checks read
            settings["motion_check"] = motion_check.clean(body["motion_check"])
        if op == "ffmpeg" and placement.clean_board(body.get("board")):   # a finished cut, a deliverable: on the canvas
            settings["board"] = placement.clean_board(body["board"])
        if op == "ffmpeg" and settings.get("board") == placement.FINAL_VIDEO:
            _ffmpeg_ending(settings, own.rows)
    elif op in MONTAGE_OPS:
        facts = _montage(op, body, settings, own, size, kind_of)
        if body.get("save_to"):
            if op not in KEPT_OPS:
                raise HTTPException(400, "save_to keeps what {} finds or makes in the run; it is for {} only.".format(op, ", ".join(KEPT_OPS)))
            if not body.get("run"):
                raise HTTPException(400, "save_to keeps the result in a run: name the run.")
            try:
                settings["save_to"] = runs.clean_path(body["save_to"])
            except runs.RunError as error:
                raise HTTPException(400, str(error))
    run = str(body.get("run") or "")
    if run and not RUN.match(run):
        raise HTTPException(400, "A run is named with lower-case letters, digits and dashes.")
    settings["run"] = run
    if body.get("change_of") is not None:   # Task 52A: an edit made as a change of a shot is a take of it (jobs._number_take)
        settings["change_of"] = own(body.get("change_of"), ("video", "image"), "the shot it changes")
    project_id = target
    name = _text(body.get("name"), 80) or title
    cost, payer, seconds = 0, None, None
    if op == "capture":   # a price a capture, charged now like a motion graphic; the queue refunds it if it fails
        cost = state.credits.cost(credits_module.CAPTURE)
    elif op == "html" and video_render(settings):   # a motion film: a motion graphic of its length (as a batch's row)
        seconds = settings.get("duration") or film_length(settings["project_dir"])
        cost = state.credits.cost(credits_module.MOTION, seconds)
    if cost > 0:   # the module's organization pays: in an agent's turn, the turn's payer, fixed when it started
        from .. import claude
        turn_payer = claude.PAYER.get()   # (the console's replay sets a word there, not a Payer)
        same = isinstance(turn_payer, credits_module.Payer) and turn_payer.project_id == project_id
        payer = turn_payer if same else state.credits.payer_for(user, project_id)
        state.credits.check(payer, cost)
    job_id = state.jobs.add(user["id"], name, workflow, settings, facts, settings.get("expected_seconds"), cost, project_id,
                            seconds=seconds, payer=payer, note=({"capture": "Website capture", "html": "Motion graphics"}[op] if cost else ""))
    return {"job": job_id, "name": name, **({"expected": settings["expected_seconds"]} if settings.get("expected_seconds") else {})}


def _ffmpeg_ending(settings, rows):
    """Task 59: an ffmpeg final cut (Final video) that ends on a designed ending keeps it as an assemble cut does:
    "end_video", "routes" and the item's "details"; the job says where it is fully in (edits._ffmpeg). Best-effort:
    anything unreadable records nothing and never stops the job."""
    from .. import agent
    try:
        ending = agent.ffmpeg_ending(settings.get("inputs"), rows)
    except Exception:   # noqa: BLE001 (a row that cannot be read: no ending recorded)
        return
    if ending:
        settings.update(end_video=ending, routes={"title": "", "ending": ending["route"]}, details=[["Ending", ending["route"]]])


def film_length(project_dir):
    """A project film's length, read as its render reads it (motion.root_size): what it is charged by. A project whose
    root says no length is refused here (its render would be)."""
    try:
        return motion.root_size(project_dir)[2]
    except (OSError, ValueError):
        raise HTTPException(400, "index.html: its root needs data-width and data-height (16 to 3840 px) and data-duration "
                                 "(seconds, at most 180), so the film's length is known.")


def video_render(settings):
    """Whether a page or project render (op html) is a film, which is charged (an MP4, WebM or GIF), not stills: a
    page as a PNG or a project's frames are free, as its review sheets are (they come with the film)."""
    return not settings.get("frames") and settings.get("format", "mp4") in ("mp4", "webm", "gif")


def _export(body, settings, own):
    """A page or project film made again as another format, size or frame rate (exports.py). PNG frames are a ZIP to
    download from the video's menu, not a library item."""
    try:
        wanted = exports.choice(body)
    except exports.ExportError as error:
        raise HTTPException(400, str(error))
    if wanted["format"] == "frames":
        raise HTTPException(400, "PNG frames come as a ZIP to download: the video's menu, Export.")
    row = own.rows[own(body.get("video"), ("video", "image"), "the film")]
    why = exports.exportable(dict(row, settings=json.loads(row["settings"])))
    if why:
        raise HTTPException(400, why)
    settings.update(video=row["id"], **wanted)
    return "{} · {}{}".format(wanted["format"].upper(), wanted["size"], " · {} fps".format(wanted["fps"]) if wanted["fps"] else "")


def _media(body, own):
    """The library items a page or a project plays, by the names it gives them: [{"name", "item"}]."""
    given = body.get("media") or []
    if not isinstance(given, list) or len(given) > motion.MEDIA_MOST * 3:
        raise HTTPException(400, "media is a list of at most {} {{\"name\", \"item\"}}.".format(motion.MEDIA_MOST * 3))
    out = []
    for entry in given:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not motion.MEDIA_NAME.match(name):
            raise HTTPException(400, "Each media file needs a bare name like bg.mp4 (letters, digits, - and _, then its type).")
        item = own(entry.get("item"), edits.PROJECT_MEDIA, "the media file {}".format(name))
        if (own.rows[item]["kind"] == "model") != name.lower().endswith(".glb"):   # a 3D model is a .glb, and a .glb a 3D model
            raise HTTPException(400, "{} must be named <name>.glb, and only a 3D model may be.".format(
                "A 3D model" if own.rows[item]["kind"] == "model" else "The media file {}".format(name)))
        out.append({"name": name, "item": item})
    return out


def _project(request, user, body, settings, own):
    """Check a motion project the agent wrote file by file (pages.py) into `settings`: that it is there with its
    index.html, how it is to be made (fps, format, stills at "frames", review sheets) and the media it plays. What its
    files may reach is checked when it is staged for the render. Returns the facts shown with the job."""
    try:
        name, inner = pages.split(body.get("project"))
    except pages.PageError as error:
        raise HTTPException(400, str(error))
    module = _project_id(request, user, body.get("project_id")) or 0
    folder = pages.root(request.app.state.assets_dir.parent, user["id"], module) / name
    if inner or not (folder / "index.html").is_file():
        raise HTTPException(400, "There is no motion project \"{}\" with an index.html in this module: write it with page_build first.".format(name))
    fps = _number(body.get("fps", 30), min(motion.PAGE_FPS), max(motion.PAGE_FPS), "fps", whole=True)
    fmt = body.get("format", "mp4")
    if fps not in motion.PAGE_FPS or fmt not in ("mp4", "webm", "gif"):
        raise HTTPException(400, "fps is one of {} and format one of mp4, webm, gif (stills: \"frames\").".format(", ".join(map(str, motion.PAGE_FPS))))
    frames = body.get("frames") or []
    if not isinstance(frames, list) or len(frames) > motion.STILLS_MOST:
        raise HTTPException(400, "frames is a list of at most {} times in seconds.".format(motion.STILLS_MOST))
    frames = [_number(t, 0, 180, "a frame's time") for t in frames]
    settings.update(project_dir=str(folder), project=name, fps=fps, format=fmt, frames=frames, review=body.get("review", True) is not False,
                    media=_media(body, own))
    if body.get("update") is not None:   # the film again after a small change (retouch.py): only the changed scene, if it can
        if frames or fmt != "mp4":
            raise HTTPException(400, "update makes a film again as an MP4: give no frames or other format.")
        old = own.rows[own(body.get("update"), ("video",), "the film to update")]
        old_settings = json.loads(old["settings"])
        if old["workflow"] != "edit/html" or old_settings.get("project_dir") != str(folder) or old_settings.get("frames"):
            raise HTTPException(400, "update names a film made from the project {} (its library id).".format(name))
        settings["update"] = old["id"]
        return "{} · after a small change of item {}".format(name, old["id"])
    expected = None if frames else library.expected_render(folder, fps)   # Part 1's measurements: said before a heavy film starts
    if expected and expected["seconds"] >= library.HEAVY_SECONDS:
        settings["expected_seconds"] = expected["seconds"]
    return "{} · {}".format(name, "stills at {}".format(", ".join("{:g} s".format(t) for t in frames)) if frames else "{} fps {}".format(fps, fmt)) + (
        " · {} to render".format(library.said_time(settings["expected_seconds"])) if settings.get("expected_seconds") else "")


def _written(op, body, settings, own):
    """Check a page (html) or an ffmpeg command (ffmpeg) written whole into `settings`, as far as it can be before it
    runs: everything the page or the command names, and what it may reach. Returns the facts shown with the job."""
    named = lambda entry, what: own(entry.get("item") if isinstance(entry, dict) else None, edits.ANY, what)
    if op == "html":
        width = _number(body.get("width", 1080), *motion.PAGE_SIDE, "width", whole=True)
        height = _number(body.get("height", 1920), *motion.PAGE_SIDE, "height", whole=True)
        seconds = _number(body.get("duration"), *motion.PAGE_SECONDS, "duration")
        fps = _number(body.get("fps", 30), min(motion.PAGE_FPS), max(motion.PAGE_FPS), "fps", whole=True)
        fmt = body.get("format", "mp4")
        if fps not in motion.PAGE_FPS or fmt not in motion.PAGE_FORMATS:
            raise HTTPException(400, "fps is one of {} and format one of {}.".format(", ".join(map(str, motion.PAGE_FPS)), ", ".join(motion.PAGE_FORMATS)))
        if fmt in ("mp4", "webm") and (width % 2 or height % 2):
            raise HTTPException(400, "A video's width and height are even numbers.")
        given = body.get("media") or []
        if not isinstance(given, list) or len(given) > motion.MEDIA_MOST:
            raise HTTPException(400, "media is a list of at most {} {{\"name\", \"item\"}}.".format(motion.MEDIA_MOST))
        media_list = []
        for entry in given:
            name = entry.get("name") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not motion.MEDIA_NAME.match(name):
                raise HTTPException(400, "Each media file needs a bare name like bg.mp4 (letters, digits, - and _, then its type).")
            media_list.append({"name": name, "item": named(entry, "the media file {}".format(name))})
        page = body.get("html")
        try:
            motion.check_page(page, width, height, seconds, {m["name"] for m in media_list})
            if fmt != "png":
                motion.page_budget(page, width, height, seconds, fps)
        except motion.MotionError as error:
            raise HTTPException(400, str(error))
        settings.update(html=page, width=width, height=height, duration=seconds, fps=fps, format=fmt, media=media_list)
        return "{}x{} · {:g} s · {}".format(width, height, seconds, fmt)
    try:
        ffjob.check(body.get("argv"), body.get("inputs") or [], body.get("sidecars") or [], body.get("outputs") or [], body.get("timeout"))
    except ffjob.JobError as error:
        raise HTTPException(400, str(error))
    settings.update(argv=[str(a) for a in body["argv"]], sidecars=body.get("sidecars") or [], outputs=body.get("outputs") or [],
                    inputs=[{"name": i["name"], "item": named(i, "the input {}".format(i["name"]))} for i in body.get("inputs") or []],
                    timeout=body.get("timeout") or 300, reason=_text(body.get("reason"), 200))
    outputs = [o["name"] for o in settings["outputs"]]
    return "{} → {}".format(", ".join(i["name"] for i in settings["inputs"]) or "nothing", ", ".join(outputs) or "a measurement")


def _stretch(body, settings):
    """The stretch of a clip or song worked on: "from" (default its start) and "to" (default its end)."""
    settings["from"] = _number(body.get("from", 0), 0, MAX_FRAMES / FPS, "from")
    if body.get("to") is not None:
        settings["to"] = _number(body.get("to"), settings["from"], MAX_FRAMES / FPS, "to")
        if settings["to"] <= settings["from"]:
            raise HTTPException(400, "to must come after from.")


def _montage(op, body, settings, own, size, kind_of):
    """Check the fields of a finding or cutting op done without a model (detect.py, montage.py) into `settings`.
    Returns the facts shown with the job."""
    if op == "shots":
        settings.update(video=own(body.get("video"), ("video",), "the clip"),
                        threshold=_number(body.get("threshold", detect.CUT), 0.05, 0.95, "threshold"),
                        min_shot=_number(body.get("min_shot", detect.MIN_SHOT), 0.05, 10, "min_shot"))
        return "cuts over {:g}".format(settings["threshold"])
    if op == "keyframes":
        settings["video"] = own(body.get("video"), ("video",), "the clip")
        _stretch(body, settings)
        ways = [w for w in ("count", "every", "times", "shots") if body.get(w) is not None]
        if len(ways) != 1:
            raise HTTPException(400, "Ask for keyframes one way: \"count\", \"every\", \"times\" or \"shots\".")
        way = ways[0]
        if way == "count":
            settings["count"] = _number(body["count"], 1, montage.KEYFRAMES_MOST, "count", whole=True)
        elif way == "every":
            settings["every"] = _number(body["every"], 0.1, 600, "every")
        elif way == "times":
            settings["times"] = [_number(t, 0, MAX_FRAMES / FPS, "A keyframe's time") for t in _list(body["times"], montage.KEYFRAMES_MOST, "the times")]
        else:
            shots = []
            for n, shot in enumerate(_list(body["shots"], montage.KEYFRAMES_MOST, "the shots"), start=1):
                if isinstance(shot, dict):
                    start, end = _span([shot.get("start"), shot.get("end")], "A shot's start and end")
                    shots.append({"n": _number(shot.get("n", n), 0, 10 ** 6, "A shot's number", whole=True), "start": start, "end": end})
                else:
                    start, end = _span(shot, "A shot")
                    shots.append({"n": n, "start": start, "end": end})
            settings["shots"] = shots
        settings["pick"] = body.get("pick", "middle")
        if settings["pick"] not in PICKS:
            raise HTTPException(400, "pick is first, middle or last: which frame of each shot.")
        if body.get("labels") is not None:
            settings["labels"] = [_text(l, 80) for l in _list(body["labels"], montage.KEYFRAMES_MOST, "the labels")]
        key = str(body.get("key") or "keyframe")
        if not re.fullmatch(r"[a-z0-9_]{1,32}", key):
            raise HTTPException(400, "key is a short lower-case name, the last part of each keyframe's path.")
        settings["key"] = key
        return "{} {}".format(way, len(settings[way]) if isinstance(settings[way], list) else "{:g}".format(settings[way]))
    if op == "board":
        stills = []
        for still in _list(body.get("stills"), MAX_STILLS, "the stills"):
            if not isinstance(still, dict):
                raise HTTPException(400, "Each still is {\"video\", \"at\"} or {\"image\"}.")
            if still.get("video") is not None:
                stills.append({"video": own(still["video"], ("video",), "a still's clip"),
                               "at": _number(still.get("at"), 0, MAX_FRAMES / FPS, "A still's time")})
            else:
                stills.append({"image": own(still.get("image"), ("image",), "a still's picture")})
        panels = body.get("panels", 6)
        if panels not in montage.BOARD_PANELS:
            raise HTTPException(400, "panels is one of {}.".format(", ".join(str(n) for n in montage.BOARD_PANELS)))
        settings.update(stills=stills, panels=panels, numbered=body.get("numbered", True) is not False)
        if body.get("labels") is not None:
            settings["labels"] = [_text(l, 80) for l in _list(body["labels"], MAX_STILLS, "the labels")]
        return "{} stills · up to {} a board".format(len(stills), panels)
    if op == "beats":
        settings["audio"] = own(body.get("audio"), ("audio", "video"), "the music")
        _stretch(body, settings)
        return "tempo and beats"
    if op == "beat_cut":
        clips = [own(c, ("video",), "a clip") for c in _list(body.get("clips"), 200, "the clips")]
        settings.update(clips=clips, audio=own(body.get("audio"), ("audio", "video"), "the music"),
                        every=_number(body.get("every", 1), 1, 32, "every", whole=True),
                        first=_number(body.get("first", 0), 0, 10000, "first", whole=True))
        if body.get("beats") is not None:
            settings["beats"] = sorted(_number(b, 0, MAX_FRAMES / FPS, "A beat's time") for b in _list(body["beats"], 20000, "the beats"))
        if body.get("size") is not None:
            settings["size"] = size()
        return "{} clips, a cut every {} beat{}".format(len(clips), settings["every"], "" if settings["every"] == 1 else "s")
    if op == "multicam":
        settings["video"] = own(body.get("video"), ("video",), "the clip")
        cameras = {}
        for name, camera in (body.get("cameras") or {}).items() if isinstance(body.get("cameras"), dict) else []:
            if not re.fullmatch(r"[a-z0-9_-]{1,24}", str(name)) or not isinstance(camera, dict):
                raise HTTPException(400, "Each camera is a short name with {\"zoom\", \"x\", \"y\"}.")
            cameras[name] = {"zoom": _number(camera.get("zoom", 1), 1, montage.MAX_ZOOM, "A camera's zoom"),
                             "x": _number(camera.get("x", 0.5), 0, 1, "A camera's x"), "y": _number(camera.get("y", 0.5), 0, 1, "A camera's y")}
        known = set(montage.CAMERAS) | set(cameras)
        cuts = []
        for cut in _list(body.get("cuts"), 400, "the cuts"):
            if not isinstance(cut, dict) or cut.get("camera") not in known:
                raise HTTPException(400, "Each cut is {\"at\", \"camera\"} with a camera of: " + ", ".join(sorted(known)) + ".")
            cuts.append({"at": _number(cut.get("at"), 0, MAX_FRAMES / FPS, "A cut's time"), "camera": cut["camera"],
                         **({"push": _number(cut["push"], 0, montage.MAX_PUSH, "push")} if cut.get("push") is not None else {})})
        settings["cuts"] = cuts
        if cameras:
            settings["cameras"] = cameras
        return "{} cuts".format(len(cuts))
    if op == "gif":
        settings.update(video=own(body.get("video"), ("video",), "the clip"),
                        fps=_number(body.get("fps", 12), 1, 30, "fps", whole=True),
                        width=_number(body.get("width", 480), 64, 1080, "width", whole=True),
                        loop=_number(body.get("loop", 0), 0, 100, "loop", whole=True))
        _stretch(body, settings)
        return "{} px at {} fps".format(settings["width"], settings["fps"])
    if op == "composite":
        overlay = own(body.get("overlay"), ("video", "image"), "the overlay")
        settings.update(video=own(body.get("video"), ("video",), "the video"), overlay=overlay, overlay_kind=kind_of(overlay),
                        at=_number(body.get("at", 0), 0, MAX_FRAMES / FPS, "at"),
                        x=_number(body.get("x", 0.5), 0, 1, "x"), y=_number(body.get("y", 0.5), 0, 1, "y"),
                        scale=_number(body.get("scale", 1), 0.05, 1, "scale"))
        return "from {:g} s".format(settings["at"])
    settings["audio"] = own(body.get("audio"), ("audio", "video"), "the sound")   # audio_check
    return "length, loudness and silences"


GRADED_MORE = 5        # more clips one grade is laid on in one call (one grade for many clips)


def _clip_or_picture(body, own):
    """(id, kind) of the one clip ("video") or picture ("image") an op works on."""
    given = [k for k in ("video", "image") if body.get(k) is not None]
    if len(given) != 1:
        raise HTTPException(400, "Name one \"video\" or one \"image\" by its library id.")
    kind = given[0]
    return own(body[kind], (kind,), "the clip" if kind == "video" else "the picture"), kind


def _looks(op, body, settings, own, folder):
    """Check a look's fields (looks.py, matte.py) into `settings`, before anything is queued. Returns the job's facts."""
    try:
        if op == "grade":
            settings["source"], settings["kind"] = _clip_or_picture(body, own)
            if body.get("lut") is not None:   # a .cube file of the user's library, as the grade's LUT
                settings["lut"] = own(body.get("lut"), ("text",), "the LUT (.cube)")
                row = settings["lut"]
                looks.check_lut(sharing.item_file(own.outputs, own.rows[row]))
            if body.get("compare") is not None:
                given = body["compare"]
                mixed = [k for k in ("grade", "preset", "videos") if body.get(k) is not None]
                if mixed:   # compare makes one picture to choose from; the chosen grade is laid on afterwards
                    raise looks.LookError("compare makes one picture of 2 to 4 grades to choose from: it takes no {} (grade "
                                          "the clip with the chosen one afterwards).".format(" or ".join("\"{}\"".format(k) for k in mixed)))
                if not isinstance(given, list) or not looks.GRADE_CANDIDATES[0] <= len(given) <= looks.GRADE_CANDIDATES[1]:
                    raise looks.LookError("compare is a list of {} to {} {{\"label\", \"grade\"}}.".format(*looks.GRADE_CANDIDATES))
                settings["compare"] = [{"label": _text((g or {}).get("label") if isinstance(g, dict) else "", looks.LABEL_CHARS) or
                                                 "grade {}".format(n + 1),
                                        "grade": looks.check_grade((g or {}).get("grade") if isinstance(g, dict) else None,
                                                                   bool(settings.get("lut")))}
                                       for n, g in enumerate(given)]
                if body.get("at") is not None:
                    settings["at"] = _number(body["at"], 0, MAX_FRAMES / FPS, "at")
                return "{} grades compared".format(len(settings["compare"]))
            grading = body.get("grade")
            if grading is None and body.get("preset") is not None:
                grading = {"preset": body["preset"]}
            if isinstance(grading, dict) and body.get("intensity") is not None:
                grading = dict(grading, intensity=_number(body["intensity"], 0, 1, "intensity"))
            settings["grade"] = looks.check_grade(grading, bool(settings.get("lut")))
            if body.get("videos") is not None:   # one grade for many clips
                if settings["kind"] != "video":
                    raise looks.LookError("videos (more clips with the same grade) goes with a video.")
                settings["more"] = [own(v, ("video",), "a clip to grade") for v in _list(body["videos"], GRADED_MORE, "the other clips")]
            if settings["kind"] == "video":   # each clip fits one render, or it is refused now with what to do
                for clip in [settings["source"], *settings.get("more", [])]:
                    looks.queue_check("grade", sharing.item_file(own.outputs, own.rows[clip]), settings)
            return "{}{}".format(settings["grade"].get("preset") or "a grade of its own",
                                 " · {} clips".format(1 + len(settings["more"])) if settings.get("more") else "")
        if op == "cutout":
            settings["source"], settings["kind"] = _clip_or_picture(body, own)
            settings["plate"] = body.get("plate", True) is not False
            if not matte.ready():
                raise looks.LookError(matte.NOT_INSTALLED)
            return "the person cut out" + (", and the plate" if settings["plate"] and settings["kind"] == "video" else "")
        settings["video"] = own(body.get("video"), ("video",), "the clip")
        if op == "speed":
            ways = [w for w in ("rate", "preset", "points") if body.get(w) is not None]
            if len(ways) != 1:
                raise looks.LookError("Give the speed one way: \"rate\" (0.1 to 10), \"preset\" ({}) or \"points\" "
                                      "([{{\"at\": seconds of the result, \"rate\"}}]).".format(", ".join(looks.SPEED_PRESETS)))
            if ways[0] == "rate":
                settings["rate"] = _number(body["rate"], 0.1, 10, "rate")
            elif ways[0] == "preset":
                if body["preset"] not in looks.SPEED_PRESETS:
                    raise looks.LookError("preset is one of: {}.".format(", ".join(looks.SPEED_PRESETS)))
                settings["preset"] = body["preset"]
            else:
                points = [{"at": _number(p.get("at"), 0, looks.SPEED_SECONDS_MOST, "A point's at"),
                           "rate": _number(p.get("rate"), 0.1, 10, "A point's rate")}
                          for p in _list(body["points"], looks.SPEED_POINTS_MOST, "the points") if isinstance(p, dict)]
                if len(points) < 2 or len({p["at"] for p in points}) != len(points):
                    raise looks.LookError("points are 2 to {} {{\"at\", \"rate\"}}, each at its own time.".format(looks.SPEED_POINTS_MOST))
                settings["points"] = sorted(points, key=lambda p: p["at"])
            _stretch(body, settings)
            looks.queue_check("speed", sharing.item_file(own.outputs, own.rows[settings["video"]]), settings)   # its result fits one render
            way = settings.get("preset") or ("{:g}x".format(settings["rate"]) if "rate" in settings else "{} points".format(len(settings["points"])))
            return "speed {}".format(way)
        start, end = _span([body.get("from"), body.get("to")], "from and to")   # hide
        what, style = body.get("what", "faces"), body.get("style", "blur")
        if what not in ("faces", "face", "box"):
            raise looks.LookError("what is \"faces\" (every face the face finder finds), \"face\" (the biggest one: the person "
                                  "the clip is about) or \"box\" (a number plate, an email, a screen).")
        if style not in looks.HIDE_STYLES:
            raise looks.LookError("style is one of: {}.".format(", ".join(looks.HIDE_STYLES)))
        settings.update({"from": start, "to": end, "what": what, "style": style})
        if what != "box" and end - start > looks.FACE_SECONDS_MOST:   # looked at least once a second, or refused now
            raise looks.LookError(looks.FACES_TOO_LONG.format(looks.FACE_SECONDS_MOST))
        if what == "box":
            settings["box"] = looks._box(body.get("box"), "box")
            if body.get("box_to") is not None:
                settings["box_to"] = looks._box(body["box_to"], "box_to")
        return "{} {} from {:g} to {:g} s".format(style, {"faces": "the faces", "face": "the face"}.get(what, "a box"), start, end)
    except looks.LookError as error:
        raise HTTPException(400, str(error))


def _filename(own, item_id):
    """The file name of one of the user's items already checked by own()."""
    return own.rows[item_id]["filename"]


def _episode(request, user, state_run):
    """(whose rows, the run) of an episode's state the speech spans go to, when this user may write there."""
    found = re.fullmatch(r"ep-(\d{1,12})", str(state_run or ""))
    role, _, top = sharing.role_in(request.app.state.db, user["id"], int(found.group(1))) if found else (None, None, None)
    if role not in core.WRITE_ROLES:
        raise HTTPException(403, "The spans can't be kept in that episode's state.")
    return top["user_id"], found.group(0)

"""Premiere handoff from a saved Library edit, in legacy Final Cut XML (xmeml), as a ZIP: Sequence.xml, the media it
names (under names an editor reads: "Shot 01 - Fox.mp4", "Final mix.wav", "Finished film.mp4"), README.txt and
Edit-report.json.

What is separated: the cuts Studio saved (edit/timeline, edit/assemble, edit/film) and the layers put on top of them
(edit/subtitles, edit/sound, edit/composite); a film made as a page or a motion project (edit/html) is separated into its
shots, a clean film, its text and graphics and its sounds by layers.py. Anything else is one flat clip, said so.

The sequence runs at the film's own rate: a page's 24, 25, 30, 50 or 60, a flat clip's own when it is one of those, and
24 for cuts made on Studio's 24 fps timeline. A file that already fits is never encoded again. The whole export runs as
a job in the edit lane (jobs.py, edit/premiere), so no web request waits on it."""
import asyncio
import json
import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from . import film, media, montage
from .media import FPS

JOINS = {"edit/timeline", "edit/assemble", "edit/film"}
LAYERED = {"edit/subtitles", "edit/sound", "edit/composite"}
RATES = (24, 25, 30, 50, 60)   # a sequence's frame rates (motion.PAGE_FPS)
MAX_BYTES = 20 * 1024 ** 3
WORKFLOW = "edit/premiere"     # the job that prepares an export (jobs.py)

README = """HOW TO OPEN THIS IN PREMIERE

1. Extract the whole ZIP first (right-click > Extract All). Don't open the files from inside the ZIP.
2. In Premiere choose File > Import and pick Sequence.xml. Not the files in Media: Sequence.xml brings them all, in place.
3. Open the sequence it adds (double-click it in the Project panel).

If Link Media appears, point it at the matching file inside Media; the others are found by themselves.
Press play without changing anything: it looks and sounds like the finished film. The final mix is on; the separate
sounds start off, because the final mix was levelled and the parts were not.
"""


class ExportError(Exception):
    pass


def frame(seconds, fps=FPS):
    return round(float(seconds) * fps)


def timestamp(seconds):
    hours, rest = divmod(max(0, round(float(seconds) * 1000)), 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, ms = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def subtitles(cues):
    return "".join(f"{i}\n{timestamp(start)} --> {timestamp(end)}\n{text.strip()}\n\n"
                   for i, (start, end, text) in enumerate(cues, 1))


def tag(parent, key, value=None, **attrs):
    node = ET.SubElement(parent, key, attrs)
    if value is not None:
        node.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value))
    return node


def rate(node, fps=FPS):
    r = tag(node, "rate")
    tag(r, "timebase", fps)
    tag(r, "ntsc", "FALSE")


def picture(node, width, height, fps=FPS):
    info = tag(node, "samplecharacteristics")
    rate(info, fps)
    tag(info, "width", width)
    tag(info, "height", height)
    tag(info, "anamorphic", "FALSE")
    tag(info, "pixelaspectratio", "square")
    tag(info, "fielddominance", "none")


def sound(node):
    info = tag(node, "samplecharacteristics")
    tag(info, "depth", 16)
    tag(info, "samplerate", 48000)


def media_name(text, limit=60):
    """A file name an editor reads, safe on every system: the item's own name, without characters files can't have."""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", str(text or "")).strip(" .")
    name = re.sub(r"\s+", " ", name)[:limit].strip(" .") or "Untitled"
    # names Windows keeps for devices (CON, NUL, COM1...), alone or before a dot, get a word after them
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", name):
        name += " clip"
    return name


class Names:
    """The ZIP's names, never twice: a second "Shot 01 - Fox.mp4" becomes "Shot 01 - Fox (2).mp4"."""

    def __init__(self):
        self.used = set()

    def __call__(self, label):
        stem, dot, suffix = label.rpartition(".")
        found, n = label, 1
        while found.lower() in self.used:
            n += 1
            found = f"{stem} ({n}).{suffix}" if dot else f"{label} ({n})"
        self.used.add(found.lower())
        return found


def sequence_xml(name, width, height, duration, video_tracks, tracks, fps=FPS):
    """video_tracks: [(enabled, [part])], bottom first; tracks: [(enabled, [part])] of stereo sound."""
    root = ET.Element("xmeml", version="5")
    seq = tag(root, "sequence", id="sequence-1")
    tag(seq, "name", name)
    tag(seq, "duration", duration)
    rate(seq, fps)
    tc = tag(seq, "timecode")
    rate(tc, fps)
    tag(tc, "string", "00:00:00:00")
    tag(tc, "frame", 0)
    tag(tc, "displayformat", "NDF")
    streams = tag(seq, "media")
    video = tag(streams, "video")
    picture(tag(video, "format"), width, height, fps)
    files = {}
    count = 0

    def add(track, part, kind, channel=1):
        nonlocal count
        count += 1
        start, end, offset = part["start"], part["end"], part["in"]
        if start < 0 or end <= start or offset < 0 or offset + end - start > part["frames"]:
            raise ExportError("One clip falls outside the available source frames.")
        path = part["file"]
        clip = tag(track, "clipitem", id=f"clipitem-{count}")
        tag(clip, "name", part["name"])
        tag(clip, "enabled", "TRUE")
        tag(clip, "duration", part["frames"])
        rate(clip, fps)
        for key, value in (("start", start), ("end", end), ("in", offset), ("out", offset + end - start)):
            tag(clip, key, value)
        if part.get("alpha"):
            tag(clip, "alphatype", "straight")
            if path.endswith(".png"):
                tag(clip, "stillframe", "TRUE")
        if path in files:
            tag(clip, "file", id=files[path])
        else:
            files[path] = f"file-{len(files)+1}"
            source = tag(clip, "file", id=files[path])
            tag(source, "name", Path(path).name)
            tag(source, "pathurl", "file://localhost/" + path)
            rate(source, fps)
            tag(source, "duration", part["frames"])
            stream = tag(tag(source, "media"), kind)
            if kind == "video":
                picture(stream, part.get("width") or width, part.get("height") or height, fps)
            else:
                sound(stream)
                tag(stream, "channelcount", 2)
        origin = tag(clip, "sourcetrack")
        tag(origin, "mediatype", kind)
        tag(origin, "trackindex", channel)

    for enabled, parts in video_tracks:
        track = tag(video, "track")
        for part in parts:
            add(track, part, "video")
        tag(track, "enabled", "TRUE" if enabled else "FALSE")
        tag(track, "locked", "FALSE")
    if tracks:
        audio = tag(streams, "audio")
        tag(audio, "numOutputChannels", 2)
        sound(tag(audio, "format"))
        for enabled, parts in tracks:
            for channel in (1, 2):
                track = tag(audio, "track")
                for part in parts:
                    add(track, part, "audio", channel)
                tag(track, "enabled", "TRUE" if enabled else "FALSE")
                tag(track, "locked", "FALSE")
                tag(track, "outputchannelindex", channel)
    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="utf-8")


def part(name, file, frames, start, end, offset=0):
    return {"name": name, "file": file, "frames": frames, "start": start, "end": end, "in": offset}


def free_bytes(directory):
    return shutil.disk_usage(directory).free


def write_zip(directory, assets, texts):
    size = sum(p.stat().st_size for p in assets.values())
    if size > MAX_BYTES or size + 64 * 1024 ** 2 > free_bytes(directory):
        raise ExportError("This export exceeds 20 GB or there is insufficient temporary storage.")
    with zipfile.ZipFile(directory / "Premiere.zip", "w", allowZip64=True) as archive:
        for key, path in assets.items():
            archive.write(path, key)
        for key, text in texts.items():
            archive.writestr(key, text)


def reserve(directory, need=128 * 1024 ** 2):
    if free_bytes(directory) < need:
        raise ExportError("Insufficient temporary storage for Premiere media.")


async def wav(source, target, seconds, start=0.0, speed=1.0, volume=1.0, fade_in=0.0, fade_out=0.0, stream="0:a:0"):
    """A sound as PCM 48 kHz stereo WAV: from `start` of `source`, at `speed`, at `volume`, faded in and out, padded or
    cut to exactly `seconds` of the sequence."""
    filters = []
    if speed and abs(speed - 1) > 1e-3:
        left = speed
        while left > 2.0:   # atempo takes 0.5 to 2 at a time
            filters.append("atempo=2.0")
            left /= 2.0
        while left < 0.5:
            filters.append("atempo=0.5")
            left /= 0.5
        filters.append(f"atempo={left:.6f}")
    if abs(volume - 1) > 1e-3:
        filters.append(f"volume={max(0.0, volume):.4f}")
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if fade_out > 0:
        filters.append(f"afade=t=out:st={max(0.0, seconds - fade_out):.3f}:d={fade_out:.3f}")
    filters.append("apad")
    await media._ffmpeg("-loglevel", "error", *(["-ss", f"{start:.6f}"] if start > 0 else []), "-i", source,
                        "-map", stream, "-vn", "-af", ",".join(filters), "-t", f"{seconds:.9f}",
                        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", target)


async def overlay_parts(directory, layers, lookup, names, total, seq, w, h, assets, warnings):
    """The overlays put on top of a film (edit/composite), each a see-through clip on a sequence-size canvas: a ProRes
    4444 .mov for a clip, a PNG for a picture. Their originals go in Media/originals."""
    overlays = []
    for i, layer in enumerate(reversed(layers), 1):
        overlay = await lookup(layer["overlay"])
        path = overlay["path"]
        start = frame(layer["at"], seq)
        assets[names(f"Media/originals/Overlay {i} - {media_name(overlay['name'])}{path.suffix.lower()}")] = path
        if start >= total:
            warnings.append(f"Overlay {i} begins after the last frame and is included only as a source.")
            continue
        # Position on a transparent sequence-size canvas. Preserve the original for further editing.
        ow = max(2, int(w * layer["scale"]) // 2 * 2)
        x, y = round(w * layer["x"]), round(h * layer["y"])
        graph = (f"scale={ow}:-2:flags=lanczos,format=rgba,"
                 f"pad=iw+{w}:ih+{h}:{x}:{y}:color=black@0,"
                 f"crop={w}:{h}:(iw-{w})/2:(ih-{h})/2,setsar=1")
        still = overlay["kind"] == "image"
        filename = names(f"Media/Overlay {i} - {media_name(overlay['name'])}" + (".png" if still else ".mov"))
        output = directory / Path(filename).name
        reserve(directory)
        args = (["-frames:v", "1"] if still else
                ["-frames:v", total - start, "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le"])
        await media._ffmpeg("-loglevel", "error", *montage._alpha_decoder(path), "-i", path, "-an",
                            "-vf", graph if still else f"{graph},fps={seq}", *args, output)
        assets[filename] = output
        length = total - start if still else await film.frames_of(output)
        overlays.append(dict(part(overlay["name"], filename, length, start, start + length), alpha=True))
    return overlays


async def build(directory, item_id, lookup, mode="layers", progress=None, owner_folder=None, node="", cache=None):
    """lookup returns only the requesting user's rows and safe local paths. mode: "layers" (separate what can be
    separated) or "quick" (one clip of the finished film, its mix and the parts of a saved cut). progress(step, steps,
    words): told as it goes."""
    say = progress or (lambda *_: None)
    target = await lookup(item_id)
    from . import layers
    if mode == "layers" and target["workflow"] == "edit/motion":
        try:
            return await layers.export_plain(directory, target, lookup, say, node=node)
        except layers.Unseparable as why:   # its video is gone, or it isn't a title over a video: as it was rendered
            return await _cuts(directory, item_id, target, lookup, "quick", say, note=str(why))
    if mode == "layers" and layers.separable(await _bottom(target, lookup)):
        try:
            return await layers.export(directory, target, lookup, say, owner_folder=owner_folder, node=node, cache=cache)
        except layers.Mismatch:   # an older film whose page was changed since: exported as it was rendered, said so
            done = await _cuts(directory, item_id, target, lookup, "quick", say, note=(
                "The page was changed after this film was made, so its layers no longer match the film. It is exported "
                "as one clip."))
            return done
    return await _cuts(directory, item_id, target, lookup, mode, say)


async def _bottom(row, lookup):
    """The film under the layers added on top of it (subtitles, sound, an overlay)."""
    for _ in range(12):
        if row["workflow"] not in LAYERED:
            return row
        row = await lookup(row["settings"]["video"])
    return row


async def _below(row, lookup):
    """The workflow under the layers added on top of a film (subtitles, sound, an overlay)."""
    for _ in range(12):
        if row["workflow"] not in LAYERED:
            return row["workflow"]
        row = await lookup(row["settings"]["video"])
    return None


async def _cuts(directory, item_id, target, lookup, mode, say, note=None):
    """Studio's own cuts and the layers on top of them; anything else one flat clip."""
    names = Names()
    assets, sources, warnings, tracks = {}, {}, [note] if note else [], []
    say(1, 3, "Reading the edit")
    original = target["path"]
    assets[names("Media/Finished film" + original.suffix.lower())] = original
    base, cues, extras, layers = target, [], [], []
    while base["workflow"] in LAYERED:
        if len(extras) + len(layers) >= 12:
            raise ExportError("Too many nested edits.")
        settings = base["settings"]
        if base["workflow"] == "edit/subtitles":
            if cues:
                raise ExportError("Multiple caption passes found. Export the version with one caption pass.")
            cues = base["context"].get("cue_list") or film.subtitle_cues(settings["lines"], settings["narrator"])
            cues = [c[:3] for c in cues]
            extras.append(None)
        elif base["workflow"] == "edit/composite":
            layers.append(settings)
        else:
            extras.append(settings["audio"])
        base = await lookup(settings["video"])

    info = await media.probe(base["path"])
    w, h = info["width"], info["height"]
    if not w or not h:
        raise ExportError("The selected item has no readable video.")
    total = await film.frames_of(base["path"])
    fps = await media.frame_rate(base["path"])
    if fps <= 0:
        raise ExportError("The source frame rate is unavailable.")
    # The sequence's rate: Studio's 24 for its cuts; a flat clip keeps its own when it is a common one (never encoded
    # again for it), else it is fitted to 24.
    seq = FPS if base["workflow"] in JOINS else next((r for r in RATES if abs(fps - r) < 0.01), FPS)
    if abs(fps - seq) > 0.001:
        total = round(total * seq / fps)
    if not 0 < total <= 6 * 3600 * seq:
        raise ExportError("The sequence must be between one frame and six hours long.")

    sound_sources = {}
    shot_names = {}

    async def source(row):
        key, path = row["id"], row["path"]
        if key not in sources:
            if key == item_id:
                label = next(k for k, v in assets.items() if v == path)
            else:
                shot_names[key] = "Shot {:02} - {}".format(len(shot_names) + 1, media_name(row["name"]))
                label = names("Media/" + shot_names[key] + path.suffix.lower())
                assets[label] = path
            meta = await media.probe(path)
            if (meta["width"], meta["height"]) != (w, h) or abs(await media.frame_rate(path) - seq) > 0.001 or path.suffix.lower() not in (".mp4", ".mov"):
                reserve(directory)
                fitted = names("Media/{} (fitted).mp4".format(shot_names.get(key) or "Finished film"))
                assets[fitted] = directory / Path(fitted).name
                await media._ffmpeg("-loglevel", "error", "-i", path, "-an", "-vf",
                                    f"fps={seq},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1",
                                    "-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p", assets[fitted])
                warnings.append("{} was fitted to the sequence. The original is also in Media.".format(shot_names.get(key) or "The film"))
                label = fitted
            sources[key] = label, await film.frames_of(assets[label])
            if meta["audio"] and key != base["id"]:
                sound_sources[label] = row
        return sources[key]

    say(2, 3, "Preparing the media")
    settings = base["settings"]
    clips = []
    if base["workflow"] in JOINS:
        entries = [c if isinstance(c, dict) else {"id": c} for c in settings["clips"]]
        if settings.get("title"):
            entries.insert(0, {"card": "Title"})
        if settings.get("end"):
            entries.append({"card": "End card"})
        times = base["context"].get("parts", [])
        if len(times) != len(entries) or not 1 <= len(entries) <= 502:
            raise ExportError("This film lacks saved cut times. Re-export its timeline in Studio first.")
        starts = [frame(t["start"], seq) for t in times] + [total]
        if starts[0] != 0 or any(a >= b for a, b in zip(starts, starts[1:])):
            raise ExportError("Saved cuts are out of order. Check the timeline before exporting.")
        for i, entry in enumerate(entries):
            start, end = starts[i:i+2]
            if entry.get("card"):
                label, length = await source(base)
                clips.append(part(entry["card"], label, length, start, end, start))
                warnings.append(entry["card"] + " is a rendered clip.")
                continue
            row = await lookup(entry["id"])
            label, length = await source(row)
            offset = max(0, frame(entry.get("start", 0), seq))
            if base["workflow"] == "edit/assemble" and i and (entry.get("fade") or entries[i-1].get("card")):
                prev = entries[i-1]
                def span(e):
                    if e.get("card"):
                        return settings["title"]["seconds"]
                    return (e.get("end") or sources[e["id"]][1] / seq) - e.get("start", 0)
                if min(span(prev), span(entry)) >= media.FADE * 2:
                    blend = min(frame(media.FADE, seq), end - start)
                    ref, frames = await source(base)
                    clips.append(part("Dissolve", ref, frames, start, start + blend, start))
                    warnings.append(f"Dissolve at frame {start} is rendered.")
                    start += blend
                    offset += blend
            if start < end:
                if offset + end - start > length:
                    available = max(0, length - offset)
                    if available:
                        clips.append(part(row["name"], label, length, start, start + available, offset))
                    ref, frames = await source(base)
                    clips.append(part("Rendered tail", ref, frames, start + available, end, start + available))
                    warnings.append(f"{shot_names.get(row['id'], 'A shot')} ends with {end-start-available} frames from the finished cut.")
                else:
                    clips.append(part(row["name"], label, length, start, end, offset))
        extras.append(settings.get("music") or settings.get("audio"))
    else:
        label, length = await source(base)
        total = length
        clips.append(part(base["name"], label, length, 0, total))
        if base["workflow"] == "edit/html":
            if not note:
                warnings.append("Quick, one clip: the film as it was rendered. Choose Separate layers for its shots, text and sounds.")
        else:
            warnings.append("This is one flat video. Studio has no separate parts for it.")

    overlays = await overlay_parts(directory, layers, lookup, names, total, seq, w, h, assets, warnings)

    async def wav_file(row, filename, frames):
        reserve(directory)
        target_file = directory / Path(filename).name
        await wav(row["path"], target_file, frames / seq)
        assets[filename] = target_file
        return filename

    async def audio_track(row, filename, enabled):
        label = await wav_file(row, filename, total)
        tracks.append((enabled, [part(Path(filename).stem, label, total, 0, total)]))

    if (await media.probe(original))["audio"]:
        await audio_track(target, names("Media/Final mix.wav"), True)
    # Keep the mix intact. Also cut the original sound at each shot boundary for remixing.
    shot_audio, converted = [], {}
    for clip in clips:
        row = sound_sources.get(clip["file"])
        if row:
            key = row["id"]
            if key not in converted:
                converted[key] = await wav_file(row, names(f"Media/{shot_names.get(key, 'Shot')} sound.wav"), clip["frames"])
            shot_audio.append(dict(clip, file=converted[key]))
    if shot_audio:
        tracks.append((False, shot_audio))
    for key in dict.fromkeys(extras):
        if key:
            row = await lookup(key)
            assets[names(f"Media/originals/{media_name(row['name'])}{row['path'].suffix.lower()}")] = row["path"]
            await audio_track(row, names(f"Media/Music - {media_name(row['name'])}.wav"), False)
            warnings.append(f"{row['name']} is padded or trimmed to the sequence and starts off. Mixing and looping are in the final mix.")

    say(3, 3, "Writing the ZIP")
    video_tracks = [(True, clips)] + [(True, [o]) for o in overlays]
    xml = sequence_xml(target["name"], w, h, total, video_tracks, tracks, seq)
    if clips[0]["start"] or clips[-1]["end"] != total or any(a["end"] != b["start"] for a, b in zip(clips, clips[1:])):
        raise ExportError("The timeline contains a gap or overlap.")
    if not all(c["file"] in assets for c in clips + overlays + [item for _, parts in tracks for item in parts]):
        raise ExportError("A media reference is missing.")
    summary = {"name": target["name"], "fps": seq, "frames": total, "width": w, "height": h, "layers": False,
               "clips": clips, "overlays": overlays, "audio": [p for _, p in tracks], "captions": len(cues), "notes": warnings}
    texts = {"Sequence.xml": xml, "Edit-report.json": json.dumps(summary, ensure_ascii=False, indent=2),
             "README.txt": README + "\nImport Captions.srt if present and drag it to the sequence start. Style it in Premiere.\n"
             "Compare against Media/Finished film before delivery. Effects inside a shot stay rendered in it.\n\n"
             + "\n".join(warnings)}
    if cues:
        texts["Captions.srt"] = subtitles(cues)
    await asyncio.to_thread(write_zip, directory, assets, texts)
    for path in assets.values():
        if path.parent == directory:
            path.unlink(missing_ok=True)
    return {"clips": len(clips), "audio": len(tracks), "overlays": len(overlays), "captions": len(cues), "notes": warnings,
            "layers": False}

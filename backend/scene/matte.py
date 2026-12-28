"""Background removal (Task 21 Part 4): the person in a clip or a picture cut out, as a see-through clip (VP9 WebM with
alpha) and its plate (the same clip with a see-through hole where the person was), so a title can sit between the two:
the plate (or the clip itself) at the back, the title, the person in front.

The model is u2net_human_seg (U^2-Net's human segmentation, Apache-2.0, the one HyperFrames' own remove-background uses),
run by matte_worker.py in an environment of its own (<root>/.venv-matte, with the model in <root>/models/matte, put in
place by scripts/install_matte.py; SCENE_MATTE_PYTHON names another Python with the same packages). The studio's own
Python never loads it. It runs on the graphics card through DirectML when there is one (56 frames a second here on 27
Dec 2026) and on the processor otherwise (5.5 a second); the masks are the same either way. Nothing is fetched while it
runs. It is a job in the edit lane: its progress is shown, a cancel ends the worker and its ffmpegs at once, and a
stopped or failed job leaves no file behind."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from . import hfqueue, media
from .config import ROOT
from .ffjob import own_group, stop

WORKER = Path(__file__).with_name("matte_worker.py")
MODEL_NAME = "u2net_human_seg.onnx"
# Measured on this PC (27 Dec 2026, 1280x720 at 30 fps): the card 56 frames a second, the processor 5.5. The longest clip
# is a minute on the card (a 60 fps minute in about 70 s with its encoding) and 20 s on the processor (about two minutes).
SECONDS_MOST = {"gpu": 60.0, "cpu": 20.0}
FPS_MOST = 60
SIDE_MOST = 3840
LIMIT = 900            # seconds the worker may take for one clip (a stuck card or ffmpeg is ended)
# What a clip's cutout takes, for refusing one up front that would run past LIMIT (time_needed): the model's frames a
# second (measured, above) and the pixels a second VP9 with alpha encodes here (about: a 720p60 minute's two outputs
# in the measured 70 s). A 60 s 4K60 clip is about 25 minutes of encoding: refused before anything runs.
MODEL_FRAMES_A_SECOND = {"gpu": 56.0, "cpu": 5.5}
ENCODE_PIXELS_A_SECOND = 40_000_000
QUALITY_CRF = 18       # VP9's quality, as HyperFrames' "balanced": the cutout's colours stay those of the clip


class MatteError(Exception):
    pass


def _environment():
    return ROOT / ".venv-matte"


def python():
    said = os.environ.get("SCENE_MATTE_PYTHON")
    if said:
        return Path(said)
    return _environment() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def model():
    return ROOT / "models" / "matte" / MODEL_NAME


def ready():
    return python().is_file() and model().is_file()


NOT_INSTALLED = ("Cutting a person out isn't installed on this studio yet (its model is put in place once with "
                 "scripts/install_matte.py).")


_device = {"said": None}
DEVICE_LIMIT = 60     # seconds the worker's Python may take to say whether the card is there
DEVICE_PROBE = "import onnxruntime as o; print('Dml' in ''.join(o.get_available_providers()))"


async def device():
    """"gpu" when the worker's onnxruntime offers DirectML (the graphics card), else "cpu". Asked once."""
    if _device["said"] is None:
        try:
            process = await asyncio.create_subprocess_exec(
                str(python()), "-I", "-c", DEVICE_PROBE,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env=_env(), **own_group())
        except OSError:
            return "cpu"
        tied = hfqueue.bind(process.pid)   # ended with the studio if it dies while asking
        try:
            out, _ = await asyncio.wait_for(process.communicate(), DEVICE_LIMIT)
            _device["said"] = "gpu" if out.decode("utf-8", "replace").strip() == "True" else "cpu"
        except asyncio.TimeoutError:   # a stuck card driver: ended, and asked again next time
            await stop(process)
            return "cpu"
        except asyncio.CancelledError:
            await stop(process)
            raise
        finally:
            tied.close()
    return _device["said"]


def _env():
    """What the worker is given of the studio's environment: what Windows needs to start a program, nothing else (no
    keys, no database, no proxy)."""
    return {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH")}


async def check(source, kind):
    """(seconds, width, height, fps) of a clip or picture that can be cut out here, or MatteError with why not."""
    if not ready():
        raise MatteError(NOT_INSTALLED)
    found = await media.probe(source)
    width, height = found["display_width"] // 2 * 2, found["display_height"] // 2 * 2
    if not width or not height:
        raise MatteError("There is no picture in that file to cut a person out of.")
    if max(width, height) > SIDE_MOST:
        raise MatteError("That is {}x{}; a cutout is made of pictures up to {} px on a side.".format(width, height, SIDE_MOST))
    if kind == "image":
        return 0.0, width, height, 1.0
    fps = await media.frame_rate(source)
    most = SECONDS_MOST[await device()]
    if found["seconds"] > most:
        raise MatteError("Cutting a person out takes a clip of at most {:g} s here; this one is {:.0f} s. Cut it first "
                         "(the trim op), or cut out only the part the title is over.".format(most, found["seconds"]))
    if fps > FPS_MOST + 0.5:
        raise MatteError("That clip runs at {:g} frames a second; at most {}.".format(fps, FPS_MOST))
    took = time_needed(found["seconds"], width, height, fps, await device())
    if took > LIMIT:
        raise MatteError("That clip is {}x{} at {:g} frames a second for {:.0f} s: cutting the person out would take about {:.0f} "
                         "minutes here, and a cutout may take {:.0f}. Cut it first to the part the title is over (the trim op), "
                         "or make it smaller.".format(width, height, fps, found["seconds"], took / 60, LIMIT / 60))
    return found["seconds"], width, height, fps


def time_needed(seconds, width, height, fps, device_name, plate=True):
    """About how long a clip's cutout takes here, in seconds: the model's frames (its pace on the card or the
    processor, whatever the size: it reads 320x320) and the see-through VP9 encode of every pixel of every frame, once
    for the person and once for the plate."""
    frames = seconds * fps
    return frames / MODEL_FRAMES_A_SECOND[device_name] + frames * width * height * (2 if plate else 1) / ENCODE_PIXELS_A_SECOND


async def cut_out(source, kind, target, progress=None, work_dir=None, plate=True):
    """The person in `source` (a clip or a picture) cut out. A clip: `target` (.webm, VP9 with alpha: the person, the
    rest see-through) and, with plate, `<target stem>_plate.webm` (the rest, the person see-through). A picture:
    `<target stem>_cutout.png`. progress(done, of, words) is told as the frames are done.

    Returns what edits.run files: {"seconds", "width", "height", "files", "each", "device", "frames"}."""
    seconds, width, height, fps = await check(source, kind)
    target = Path(target)
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    frames_about = max(1, round(seconds * fps)) if kind != "image" else 1
    with tempfile.TemporaryDirectory(dir=work_dir, ignore_cleanup_errors=True) as tmp:
        mask = Path(tmp) / "mask.mkv"
        said = await _masks(source, mask, fps, frames_about, progress)
        if progress:
            progress(frames_about, frames_about, "Putting the cutout together")
        if kind == "image":
            out = target.with_name(target.stem + "_cutout.png")
            await media._ffmpeg("-loglevel", "error", "-i", source, "-i", mask, "-filter_complex",
                                "[0:v]scale={w}:{h}:flags=bicubic,setsar=1,format=rgb24[c];[1:v]scale={w}:{h}:flags=lanczos,format=gray[m];"
                                "[c][m]alphamerge,format=rgba[o]".format(w=width, h=height),
                                "-map", "[o]", "-frames:v", "1", "-update", "1", Path(tmp) / "cutout.png")
            shutil.move(str(Path(tmp) / "cutout.png"), str(out))
            return {"seconds": 0, "width": width, "height": height, "files": [out],
                    "each": [{"_kind": "image", "alpha": True, "_name": "Person cut out"}], "device": said["device"], "frames": 1}
        # Both made in one pass from the same frames, paired by their number (a clip's frames and its masks match one to one)
        rate = "{:.6f}".format(fps)
        vp9 = ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", str(QUALITY_CRF), "-b:v", "0", "-auto-alt-ref", "0",
               "-row-mt", "1", "-deadline", "good", "-cpu-used", "4", "-an"]
        if plate:
            graph = ("[0:v]setpts=N/({r}*TB),scale={w}:{h}:flags=bicubic,setsar=1,format=yuv420p,split=2[c1][c2];"
                     "[1:v]setpts=N/({r}*TB),scale={w}:{h}:flags=lanczos,format=gray,split=2[m1][m2];[m2]negate[mi];"
                     "[c1][m1]alphamerge,format=yuva420p[s];[c2][mi]alphamerge,format=yuva420p[p]")
        else:
            graph = ("[0:v]setpts=N/({r}*TB),scale={w}:{h}:flags=bicubic,setsar=1,format=yuv420p[c1];"
                     "[1:v]setpts=N/({r}*TB),scale={w}:{h}:flags=lanczos,format=gray[m1];[c1][m1]alphamerge,format=yuva420p[s]")
        made_subject, made_plate = Path(tmp) / "subject.webm", Path(tmp) / "plate.webm"
        await media._ffmpeg("-loglevel", "error", "-i", source, "-i", mask, "-filter_complex", graph.format(r=rate, w=width, h=height),
                            "-map", "[s]", *vp9, "-r", rate, made_subject,
                            *(["-map", "[p]", *vp9, "-r", rate, made_plate] if plate else []), limit=LIMIT)
        files, each = [target], [{"alpha": True, "_name": "Person cut out (see-through)"}]
        shutil.move(str(made_subject), str(target))
        if plate:
            plate_file = target.with_name(target.stem + "_plate.webm")
            shutil.move(str(made_plate), str(plate_file))
            files.append(plate_file)
            each.append({"alpha": True, "_name": "Plate, the person see-through"})
    made = await media.probe(target)
    return {"seconds": made["seconds"] or seconds, "width": width, "height": height, "files": files, "each": each,
            "device": said["device"], "frames": said["frames"]}


async def _masks(source, mask, fps, frames_about, progress):
    """Run the worker on `source`, writing its masks to `mask`. Returns {"frames", "device"}. A cancel ends the worker
    and the ffmpegs it started (stop() ends the tree; the Job Object ends them if the studio dies); its time is LIMIT."""
    job = json.dumps({"model": str(model()), "ffmpeg": media.ffmpeg_path(), "source": str(source), "mask": str(mask),
                      "fps": "{:.6f}".format(fps), "provider": "dml" if await device() == "gpu" else "cpu"}).encode()
    process = await asyncio.create_subprocess_exec(str(python()), "-I", str(WORKER), stdin=asyncio.subprocess.PIPE,
                                                   stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                   env=_env(), **own_group())
    tied = hfqueue.bind(process.pid)   # the worker and its ffmpegs end with this step, or with the studio if it dies
    said, err = {}, []

    async def follow():
        process.stdin.write(job)
        await process.stdin.drain()
        process.stdin.close()
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            try:
                found = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if "done" in found and progress:
                progress(min(int(found["done"]), frames_about), frames_about,
                         "Cutting the person out: frame {} of about {}".format(found["done"], frames_about))
            if "frames" in found:
                said.update(found)
        err.append((await process.stderr.read()).decode("utf-8", "replace"))
        await process.wait()

    try:
        await asyncio.wait_for(follow(), LIMIT)
    except asyncio.CancelledError:
        await stop(process)
        raise
    except asyncio.TimeoutError:
        await stop(process)
        raise MatteError("Cutting the person out took longer than {} minutes and was stopped.".format(LIMIT // 60))
    finally:
        tied.close()
    if process.returncode or not said.get("frames") or not mask.is_file():
        words = " ".join((err[0] if err else "").split())[-300:]
        raise MatteError("The person could not be cut out{}.".format(": " + words if words else ""))
    return {"frames": int(said["frames"]), "device": "gpu" if "Dml" in str(said.get("provider")) else "cpu"}


def self_test():
    """Cuts out a short made-up clip (a light figure on a dark ground): "ready (gpu|cpu)" or why not."""
    if not ready():
        return "not installed"
    with tempfile.TemporaryDirectory() as tmp:
        clip = Path(tmp) / "clip.mp4"

        async def go():
            await media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x223344:s=320x240:r=10:d=1", "-vf",
                                "drawbox=x=120:y=40:w=80:h=200:color=0xd8b090:t=fill", "-pix_fmt", "yuv420p", clip)
            return await cut_out(clip, "video", Path(tmp) / "out.webm", work_dir=tmp)
        try:
            made = asyncio.run(go())
        except (MatteError, media.MediaError) as error:
            return "it did not run: {}".format(error)
    return "ready ({}, {} frames)".format(made["device"], made["frames"])

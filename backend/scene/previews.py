"""Small preview videos (Task 48, Release B): a copy of a video at most 640 px on its long side, H.264, at most 30 frames
a second, about 1 Mbit/s, with its sound, ready to stream from the start (+faststart). The canvas plays it on hover and
pin instead of a 4K or long original sent through the tunnel for a frame some 240 px wide. Everything else (the viewer,
downloads, exports, edits, reviews, the agent, public links) always uses the original.

Where: beside the poster, `.posters/<name>.preview.mp4` (media.remove_result deletes it with its video; outputs'
_move_posters moves it with it). Made in a file of its own first (`<name>.preview.partial.mp4`) and put in place whole,
so a broken video or a stop leaves no half file.

Never in the way: a preview is not a job (no place in the queue, no credits). One at a time, ffmpeg at a low priority
with two threads, on this PC, and never while an edit or a render of the edit lane runs: it waits, and one that is
being made when an edit starts is stopped and made again later. A video already that small gets none.

When: after a video is filed (a job's result, an upload), and for older videos the first time someone plays one on the
canvas (POST /api/library/{id}/preview), never all at once. Asked twice, it is made once.

What it took: generations.preview_bytes (NULL: not looked at yet; 0: none; else its size) and preview_seconds (the
time it took), summed in the console's System storage (summary())."""

import asyncio
import collections
import contextlib
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from . import media
from .db import as_everyone, offload

log = logging.getLogger("scene.previews")

LONG = 640          # px on the long side, at most
FPS = 30            # frames a second, at most
RATE = "1M"         # about 1 Mbit/s for the picture
SOUND = "96k"       # the sound, AAC
LIMIT = 15 * 60     # seconds before an ffmpeg that does not end is stopped
EDIT_LOOK = 1.0     # seconds between looks at the edit lane, while waiting for it and while making one


def preview_path(video):
    """Where a video's preview is kept: beside its poster."""
    video = Path(video)
    return video.parent / ".posters" / (video.name + ".preview.mp4")


def partial_path(video):
    video = Path(video)
    return video.parent / ".posters" / (video.name + ".preview.partial.mp4")


def needs_one(info):
    """Whether a video gets a preview: its picture (as it plays) is larger than LONG on its long side."""
    width = info.get("display_width") or info.get("width") or 0
    height = info.get("display_height") or info.get("height") or 0
    return max(width, height) > LONG


def command(video, target):
    """ffmpeg's words for one preview. The picture is turned as it plays (ffmpeg turns it while decoding), scaled to
    LONG on its long side (sides even), at most FPS frames a second; the sound, when there is one, as AAC."""
    scale = "scale='if(gte(iw,ih),{n},-2)':'if(gte(iw,ih),-2,{n})',setsar=1".format(n=LONG)
    return [media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", str(video),
            "-map", "0:v:0", "-map", "0:a:0?", "-vf", scale, "-fpsmax", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "main", "-pix_fmt", "yuv420p",
            "-b:v", RATE, "-maxrate", "1.2M", "-bufsize", "2M", "-threads", "2",
            "-c:a", "aac", "-b:a", SOUND, "-ac", "2", "-movflags", "+faststart", "-f", "mp4", str(target)]


def _low():
    """How the ffmpeg process is started: below normal priority, so the studio and the renders come first."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS}
    return {"preexec_fn": lambda: os.nice(10)}


class Stopped(Exception):
    """An edit started while a preview was being made: it is made again later."""


class Previews:
    """The one maker of previews for this process (app.state.previews)."""

    def __init__(self, state):
        self.state = state
        self.waiting = collections.OrderedDict()   # item id -> True, in the order asked
        self.making = None   # the item id being made now
        self.loop = None
        self.wake = None
        self.task = None
        self.edit_busy = lambda: any((getattr(state, "jobs", None) and state.jobs.edit_slots or {}).values())

    def start(self):
        self.loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.task = self.loop.create_task(self.run_forever())
        return self.task

    async def stop(self):
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

    def ask(self, item_id):
        """Make this item's preview, after what was asked before it. From the event loop or a database thread."""
        if self.loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._ask(item_id)
        else:
            self.loop.call_soon_threadsafe(self._ask, item_id)

    def _ask(self, item_id):
        if item_id == self.making or item_id in self.waiting:
            return   # asked twice: made once
        self.waiting[item_id] = True
        self.wake.set()

    async def run_forever(self):
        while True:
            if not self.waiting:
                self.wake.clear()
                await self.wake.wait()
                continue
            while self.edit_busy():   # never beside an edit's render
                await asyncio.sleep(EDIT_LOOK)
            item_id, _ = self.waiting.popitem(last=False)
            self.making = item_id
            try:
                await self.make(item_id)
            except Stopped:
                self.waiting[item_id] = True
                self.waiting.move_to_end(item_id, last=False)   # first again, once the edit is done
            except Exception as error:   # one preview must never stop the others
                log.warning("Preview of item %s: %s", item_id, error)
            finally:
                self.making = None

    async def make(self, item_id):
        """Make one item's preview when it needs one and has none yet; returns its size in bytes (0: none)."""
        db = self.state.db
        with as_everyone():
            row = await db.aone("SELECT id, user_id, kind, filename, project_id, preview_bytes FROM generations WHERE id = ?",
                                (item_id,))
        if row is None or row["kind"] != "video" or row["preview_bytes"] is not None:
            return row["preview_bytes"] if row and row["preview_bytes"] else 0
        video = await offload(self.state.outputs.folder, row["user_id"]) / row["filename"]
        if not video.is_file():
            return 0
        target, partial = preview_path(video), partial_path(video)
        try:
            info = await media.probe(video)
        except media.MediaError:
            info = {}
        if not needs_one(info):
            await self._note(row, 0, 0.0)
            return 0
        started = time.monotonic()
        made = await self._ffmpeg(video, partial)
        seconds = round(time.monotonic() - started, 2)
        if not made:   # a video ffmpeg can't read: none, and no half file left
            partial.unlink(missing_ok=True)
            await self._note(row, 0, seconds)
            return 0
        await asyncio.to_thread(media._put_in_place, partial, target)
        # moved or deleted while it was made: the preview follows its video, or goes
        with as_everyone():
            now = await db.aone("SELECT filename FROM generations WHERE id = ?", (item_id,))
        if now is None:
            await asyncio.to_thread(media._gone, target)
            return 0
        if now["filename"] != row["filename"]:
            moved = preview_path(await offload(self.state.outputs.folder, row["user_id"]) / now["filename"])
            moved.parent.mkdir(exist_ok=True)
            await asyncio.to_thread(os.replace, target, moved)
            target = moved
        size = target.stat().st_size
        await self._note(row, size, seconds)
        log.info("Preview of item %s: %.1f MB in %.1f s", item_id, size / 1e6, seconds)
        return size

    async def _ffmpeg(self, video, partial):
        """Run ffmpeg for one preview at a low priority; stopped (Stopped) when an edit starts. True when it was made."""
        partial.parent.mkdir(exist_ok=True)
        partial.unlink(missing_ok=True)
        process = await asyncio.create_subprocess_exec(
            *command(video, partial), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE, **_low())
        said = asyncio.ensure_future(process.communicate())
        started = time.monotonic()
        try:
            while True:
                done, _ = await asyncio.wait({said}, timeout=EDIT_LOOK)
                if done:
                    break
                if self.edit_busy() or time.monotonic() - started > LIMIT:
                    edit = self.edit_busy()
                    process.kill()
                    with contextlib.suppress(Exception):
                        await said
                    partial.unlink(missing_ok=True)
                    if edit:
                        raise Stopped()
                    return False
        except asyncio.CancelledError:
            process.kill()
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(asyncio.shield(process.wait()), 10)
            partial.unlink(missing_ok=True)
            raise
        return process.returncode == 0 and partial.is_file() and partial.stat().st_size > 0

    async def _note(self, row, size, seconds):
        await self.state.db.arun("UPDATE generations SET preview_bytes = ?, preview_seconds = ? WHERE id = ?",
                                 (size, seconds, row["id"]))
        if size:   # the pages that list it learn it has one now
            from .api.library import tell_items
            await offload(tell_items, self.state, row["project_id"], {"what": "changed", "ids": [row["id"]]}, row["user_id"])


def summary(db):
    """What previews take, for the console's System storage: how many, their size, the time they took."""
    with as_everyone():
        row = db.one("SELECT COUNT(*) AS files, COALESCE(SUM(preview_bytes), 0) AS bytes, "
                     "COALESCE(SUM(preview_seconds), 0) AS seconds FROM generations WHERE preview_bytes > 0")
        videos = db.one("SELECT COUNT(*) AS n FROM generations WHERE kind = 'video' AND preview_bytes IS NULL")
    return {"files": row["files"], "bytes": int(row["bytes"]), "seconds": round(float(row["seconds"]), 1),
            "not_yet": videos["n"]}

"""Where the faces are in a few pictures: the boxes the face finder (faces_worker.py) gives, run in the vision
environment (<root>/.venv-vision, put in place by scripts/install_vision.py; SCENE_VISION_PYTHON names another Python
with the same packages). The studio's own Python never loads OpenCV. Nothing is fetched while it runs: the model is a
file of that environment, checked when it was installed.

find() gives None when the finder isn't installed or fails: the caller must then not trust that a place is free of faces
(captions.py falls back to the safe bottom band)."""

import asyncio
import json
import os
import sys
from pathlib import Path

from .config import ROOT

WORKER = Path(__file__).with_name("faces_worker.py")
MODEL_NAME = "face_detection_yunet_2023mar.onnx"
LIMIT = 90          # seconds the finder may take for a clip's frames


def _environment():
    return ROOT / ".venv-vision"


def python():
    said = os.environ.get("SCENE_VISION_PYTHON")
    if said:
        return Path(said)
    return _environment() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def model():
    return _environment() / "models" / MODEL_NAME


def ready():
    return python().is_file() and model().is_file()


async def find(images, why=None):
    """[[[x, y, w, h, score, kind], ...] or None for each image], or None when the finder can't run here. why: a dict
    told why it came back None ("why": "not installed", "timed out" or "failed"), for what the user is told."""
    if not ready() or not images:
        if why is not None and not ready():
            why["why"] = "not installed"
        return None
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH")}
    process = await asyncio.create_subprocess_exec(
        str(python()), "-I", str(WORKER), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, env=env)
    job = json.dumps({"model": str(model()), "images": [str(p) for p in images]}).encode()
    try:
        out, _ = await asyncio.wait_for(process.communicate(job), LIMIT)
    except asyncio.CancelledError:
        process.kill()
        raise
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        if why is not None:
            why["why"] = "timed out"
        return None
    if process.returncode != 0:
        if why is not None:
            why["why"] = "failed"
        return None
    try:
        found = json.loads(out.decode("utf-8"))["faces"]
    except (ValueError, KeyError, UnicodeDecodeError):
        return None
    return found if isinstance(found, list) and len(found) == len(images) else None


def self_test():
    """Runs the finder once on a plain picture (no face in it): "ready" or why not."""
    if not ready():
        return "not installed"
    import tempfile
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "plain.png"
        Image.new("RGB", (320, 180), (90, 110, 130)).save(path)
        found = asyncio.run(find([path]))
    return "ready" if found == [[]] else "it did not run: {}".format(found)

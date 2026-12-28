"""Put in place the face finder the captions use to keep off faces (Task 21 Part 2): a Python environment of its own,
.venv-vision/ in this copy (never the studio's .venv), with OpenCV and numpy at pinned versions checked by SHA-256, and
OpenCV's YuNet face model (MIT, 232 KB) from opencv_zoo at a pinned commit, checked by SHA-256. Run it once (the lead
or the user); nothing is downloaded during a render.

    .venv/Scripts/python scripts/install_vision.py [--check]

--check: checks what is there (versions, the model's SHA-256, a face found in a test picture) and fetches nothing.
The studio finds it at <root>/.venv-vision (config.json "vision_python" names another Python with the same packages).
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / ".venv-vision"
PYTHON = TARGET / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
# Wheels for 64-bit Windows and CPython 3.14 (the studio's Python). For another platform, add its wheels and hashes.
WHEELS = [
    ("numpy", "2.5.5", "numpy-2.5.5-cp314-cp314-win_amd64.whl",
     "20145b11776d2f7570cd61351b156a51d3a341822282095baa819d87272bc710"),
    # 4.x, not 5.x: OpenCV 5 moved the Haar cascades (faces in profile) out of the main package.
    ("opencv-python-headless", "4.14.0.94", "opencv_python_headless-4.14.0.94-cp37-abi3-win_amd64.whl",
     "cbed65415b8f6a9541c705afe3e64795840524d0ff3bc58f507826284a1dc64b"),
]
MODEL_COMMIT = "f12e12798e8314f7c074a6656816c048dcc95b7a"   # opencv/opencv_zoo, 2023-06-06
MODEL_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/{}/models/face_detection_yunet/"
             "face_detection_yunet_2023mar.onnx".format(MODEL_COMMIT))
MODEL_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
MODEL_LICENCE_URL = "https://raw.githubusercontent.com/opencv/opencv_zoo/{}/models/face_detection_yunet/LICENSE".format(MODEL_COMMIT)
MODEL = TARGET / "models" / "face_detection_yunet_2023mar.onnx"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url, target):
    request = urllib.request.Request(url, headers={"User-Agent": "scene-install-vision"})
    with urllib.request.urlopen(request, timeout=120) as response, open(target, "wb") as f:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)


def install():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 14):
        raise SystemExit("The pinned wheels are for 64-bit Windows and Python 3.14; this is {} and {}.".format(sys.platform, sys.version))
    if not PYTHON.is_file():
        venv.EnvBuilder(with_pip=True, clear=False).create(TARGET)
    with tempfile.TemporaryDirectory() as tmp:
        requirements = Path(tmp) / "requirements.txt"
        requirements.write_text("".join("{}=={} --hash=sha256:{}\n".format(name, version, digest) for name, version, _, digest in WHEELS),
                                encoding="utf-8")
        subprocess.run([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--require-hashes",
                        "--no-deps", "--only-binary=:all:", "-r", str(requirements)], check=True)
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    if not MODEL.is_file() or sha256(MODEL) != MODEL_SHA256:
        part = MODEL.with_suffix(".part")
        fetch(MODEL_URL, part)
        if sha256(part) != MODEL_SHA256:
            part.unlink()
            raise SystemExit("The face model's SHA-256 is not the pinned one: nothing was kept.")
        part.replace(MODEL)
    licence = MODEL.parent / "LICENSE-yunet.txt"
    if not licence.is_file():
        fetch(MODEL_LICENCE_URL, licence)


def check():
    problems = []
    if not PYTHON.is_file():
        raise SystemExit("not installed: {} is missing (run without --check)".format(PYTHON))
    said = subprocess.run([str(PYTHON), "-I", "-c", "import json, cv2, numpy; print(json.dumps([cv2.__version__, numpy.__version__]))"],
                          capture_output=True, text=True)
    versions = json.loads(said.stdout) if said.returncode == 0 else None
    if versions != [WHEELS[1][1].rsplit(".", 1)[0], WHEELS[0][1]]:
        problems.append("OpenCV and numpy are {} (want {} and {})".format(versions, WHEELS[1][1], WHEELS[0][1]))
    if not MODEL.is_file() or sha256(MODEL) != MODEL_SHA256:
        problems.append("the face model is missing or not the pinned one")
    if problems:
        raise SystemExit("; ".join(problems))
    sys.path.insert(0, str(ROOT / "backend"))
    from scene import faces   # noqa: E402
    print("vision ready: OpenCV {}, numpy {}, YuNet {}; a test picture: {}".format(versions[0], versions[1], MODEL_SHA256[:12],
                                                                                faces.self_test()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        install()
    check()


if __name__ == "__main__":
    main()

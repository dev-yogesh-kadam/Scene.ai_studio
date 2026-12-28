"""Put in place the background remover (Task 21 Part 4: a person cut out of a clip, titles behind a person): a Python
environment of its own, .venv-matte/ in this copy (never the studio's .venv), with onnxruntime (DirectML build) and numpy
at pinned versions checked by SHA-256, and the u2net_human_seg model (U^2-Net's human segmentation, Apache-2.0, as
exported to ONNX by rembg, MIT; 176 MB) checked by SHA-256 into models/matte/. Run it once (the lead or the user);
nothing is downloaded during a render.

    .venv/Scripts/python scripts/install_matte.py [--check]

--check: checks what is there (versions, the model's SHA-256, a test clip cut out) and fetches nothing.

DirectML runs the model on the graphics card through DirectX 12 (any card; the RTX 4060 Ti here): measured on 27 Dec
2026, 362 frames of 1280x720 in 6.4 s on the card against 65.4 s on the processor, and the same masks (no pixel more
than 1 of 255 apart). Without a card it runs on the processor by itself (matte.py then allows shorter clips).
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
TARGET = ROOT / ".venv-matte"
PYTHON = TARGET / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
# Wheels for 64-bit Windows and CPython 3.14 (the studio's Python). For another platform, add its wheels and hashes.
WHEELS = [
    ("numpy", "2.5.5", "numpy-2.5.5-cp314-cp314-win_amd64.whl",
     "20145b11776d2f7570cd61351b156a51d3a341822282095baa819d87272bc710"),
    # onnxruntime with DirectML (the card through DirectX 12) and the processor. Its other packages (flatbuffers,
    # packaging, protobuf, sympy) are for converting and quantising models: running one needs none of them.
    ("onnxruntime-directml", "1.24.4", "onnxruntime_directml-1.24.4-cp314-cp314-win_amd64.whl",
     "51d86bb949488e572b00422f344990a4a81d982416d73b6c0e4ced2bcd423d19"),
]
MODELS = ROOT / "models" / "matte"
MODEL = MODELS / "u2net_human_seg.onnx"
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"
MODEL_SHA256 = "01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c"   # (rembg's own MD5: c09ddc2e0104f800e3e1bb4652583d1f)
MODEL_BYTES = 175_997_641
LICENCES = {   # the model's (U^2-Net, Apache-2.0) and its ONNX export's (rembg, MIT), at pinned commits
    "LICENSE-U2Net.txt": ("https://raw.githubusercontent.com/xuebinqin/U-2-Net/ac7e1c817ecab7c7dff5ce6b1abba61cd213ff29/LICENSE",
                          "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"),
    "LICENSE-rembg.txt": ("https://raw.githubusercontent.com/danielgatis/rembg/03326059fbcbf2348bd475413cc66a4619477ec6/LICENSE.txt",
                          "90a3215072968fd304669c5389f04f1274a587abdd0507d99dead0f5511f8999"),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url, target):
    request = urllib.request.Request(url, headers={"User-Agent": "scene-install-matte"})
    with urllib.request.urlopen(request, timeout=300) as response, open(target, "wb") as f:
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
    MODELS.mkdir(parents=True, exist_ok=True)
    if not MODEL.is_file() or sha256(MODEL) != MODEL_SHA256:
        part = MODEL.with_suffix(".part")
        print("fetching the model (176 MB)...")
        fetch(MODEL_URL, part)
        if sha256(part) != MODEL_SHA256:
            part.unlink()
            raise SystemExit("The model's SHA-256 is not the pinned one: nothing was kept.")
        part.replace(MODEL)
    for name, (url, digest) in LICENCES.items():
        if not (MODELS / name).is_file():
            fetch(url, MODELS / name)
            if digest and sha256(MODELS / name) != digest:
                (MODELS / name).unlink()
                raise SystemExit("{} is not the pinned file.".format(name))


def check():
    problems = []
    if not PYTHON.is_file():
        raise SystemExit("not installed: {} is missing (run without --check)".format(PYTHON))
    said = subprocess.run([str(PYTHON), "-I", "-c", "import json, numpy, onnxruntime as o; "
                                                     "print(json.dumps([o.__version__, numpy.__version__, o.get_available_providers()]))"],
                          capture_output=True, text=True)
    found = json.loads(said.stdout) if said.returncode == 0 else None
    if not found or found[:2] != [WHEELS[1][1], WHEELS[0][1]]:
        problems.append("onnxruntime and numpy are {} (want {} and {})".format(found and found[:2], WHEELS[1][1], WHEELS[0][1]))
    if not MODEL.is_file() or MODEL.stat().st_size != MODEL_BYTES or sha256(MODEL) != MODEL_SHA256:
        problems.append("the model is missing or not the pinned one")
    if problems:
        raise SystemExit("; ".join(problems))
    sys.path.insert(0, str(ROOT / "backend"))
    from scene import matte   # noqa: E402
    print("matte ready: onnxruntime {}, numpy {}, providers {}, u2net_human_seg {}; a test clip: {}".format(
        found[0], found[1], ", ".join(found[2]), MODEL_SHA256[:12], matte.self_test()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        install()
    check()


if __name__ == "__main__":
    main()

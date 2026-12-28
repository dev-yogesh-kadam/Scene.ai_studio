"""Build the India map's boundary data (motion/library/items/india-map/india-states.js) from Survey of India's states.

Run once by hand; the output is kept in git, so no user's render ever downloads anything. Source, pinned by SHA-256:

    SOI_States.geojsonl.7z, release "states" of github.com/ramSeraph/indian_admin_boundaries
    Source: Survey of India (onlinemaps.surveyofindia.gov.in), the boundaries as the Government of India shows them.
    Licence: CC0 1.0, "but attribute datameet and the original government source where possible"
    (github.com/ramSeraph/indianopenmaps/blob/main/DATA_LICENSE.md).

Needs (outside the studio's .venv): py7zr in a Python of its own and mapshaper from npm, both pinned:

    python -m venv <tools>/venv && <tools>/venv/Scripts/python -m pip install py7zr==0.22.0
    cd <tools>/npm && npm install mapshaper@0.6.102
    <tools>/venv/Scripts/python scripts/build_india_map.py --tools <tools>
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

URL = "https://github.com/ramSeraph/indian_admin_boundaries/releases/download/states/SOI_States.geojsonl.7z"
SHA256 = "210bbb0d95d7e1b2a7ecd358d855c184521ef8f3cb2cdc566420b6384060f5ce"   # pinned 26 Dec 2026
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "motion" / "library" / "items" / "india-map" / "india-states.js"
KEEP = 0.012   # mapshaper's -simplify: the share of points kept (Visvalingam), enough for a 1080p frame


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tools", required=True, help="the folder with venv/ (py7zr) and npm/ (mapshaper)")
    parser.add_argument("--sha256", default=SHA256)
    args = parser.parse_args()
    import py7zr   # noqa: E402 (only in the tools' Python)
    tools = Path(args.tools)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        data = urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "scene-map-build"}), timeout=300).read()
        digest = hashlib.sha256(data).hexdigest()
        if args.sha256 != "PIN" and digest != args.sha256:
            raise SystemExit("refused: the download is {}, pinned {}".format(digest, args.sha256))
        print("SOI_States.geojsonl.7z: {} bytes, sha256 {}".format(len(data), digest))
        (tmp / "in.7z").write_bytes(data)
        with py7zr.SevenZipFile(tmp / "in.7z") as archive:
            archive.extractall(tmp / "x")
        lines = next((tmp / "x").rglob("*.geojsonl")).read_text(encoding="utf-8").splitlines()
        features = [json.loads(line) for line in lines if line.strip()]
        print("{} features; properties: {}".format(len(features), sorted(features[0]["properties"])))
        (tmp / "states.json").write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
        mapshaper = tools / "npm" / "node_modules" / "mapshaper" / "bin" / "mapshaper"
        subprocess.run(["node", str(mapshaper), "-i", str(tmp / "states.json"), "-simplify", "{:g}".format(KEEP), "keep-shapes",
                        "-clean", "-filter-fields", "STATE,State_LGD", "-o", "format=topojson", "quantization=20000", str(tmp / "states.topo.json")],
                       check=True)
        topo = json.loads((tmp / "states.topo.json").read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("/* India's states and union territories. Source: Survey of India, via github.com/ramSeraph/indian_admin_boundaries\n"
                   "   (release \"states\", SOI_States.geojsonl.7z, sha256 {}), CC0 1.0. Simplified with mapshaper {:g}. */\n"
                   "window.INDIA_STATES = {};\n".format(digest, KEEP, json.dumps(topo, separators=(",", ":"))), encoding="utf-8",
                   newline="\n")   # LF, as git keeps it (.gitattributes: -text): the lock pins these bytes
    print("wrote {} ({} bytes)".format(OUT, OUT.stat().st_size))


if __name__ == "__main__":
    sys.exit(main())

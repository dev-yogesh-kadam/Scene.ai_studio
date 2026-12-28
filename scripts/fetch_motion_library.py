"""Put HyperFrames' library of ready-made items, and the libraries, fonts and map data they need, in motion/.

Run once by the lead or the user (never during a user's render):

    python scripts/fetch_motion_library.py            # fetch and check every file against motion/library.lock.json
    python scripts/fetch_motion_library.py --check    # only check what is there, fetch nothing
    python scripts/fetch_motion_library.py --write-lock   # first time only: pin what was fetched (prints the totals)

What it fetches, all pinned:
- motion/registry/: the `registry/` folder of github.com/heygen-com/hyperframes at tag v0.9.22, commit PINNED_COMMIT
  (a partial git clone: only that folder and the repo's LICENSE), plus the pictures and fonts its items name on
  static.heygen.ai (each file's SHA-256 in the lock).
- motion/vendor/<package>@<version>/: the files the items load from a CDN (Three.js 0.128/0.147/0.170/0.181.2/0.184,
  d3, topojson-client, the atlases, d3-delaunay, clipper-lib, lottie 5.12.2, Inter, Roboto Flex) and the Devanagari
  fonts (Noto Sans Devanagari, Mukta, Baloo 2), from npm tarballs: version pinned, the tarball's SHA-256 in the lock
  (and npm's own sha512 checked when the lock is first written).
- motion/vendor/@fontsource/<family>@<version>/: the fonts a page may name (backend/scene/fonts.py FAMILIES: 57 families,
  OFL-1.1), their Latin, Latin Extended, "extra" and emoji files and their CSS, the same way. Nothing is fetched from
  Google Fonts while a film renders (fonts.py). First time: `--only fonts --write-lock` pins them (the other parts stay).

Every file it keeps has its SHA-256 in the lock; motion/library.py approves a library file only when its hash is the
one here. HyperFrames' 33 MB search model is NOT fetched (the studio searches by words itself).
"""

import argparse
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOTION = ROOT / "motion"
REGISTRY = MOTION / "registry"
VENDOR = MOTION / "vendor"
LOCK = MOTION / "library.lock.json"

REPO = "https://github.com/heygen-com/hyperframes.git"
TAG = "v0.9.22"
PINNED_COMMIT = "26956ea1f4c855e80cfdd1677c1e02e15fbf088d"
ASSET_HOSTS = ("https://static.heygen.ai/hyperframes-oss/",)
TYPE_DIRS = {"hyperframes:block": "blocks", "hyperframes:component": "components", "hyperframes:example": "examples"}

WEIGHTS = ("400", "500", "600", "700", "800")
# (npm package, version, [paths or folders in the package to keep], licence)
PACKAGES = [
    ("three", "0.128.0", ["build/three.min.js", "LICENSE"], "MIT"),
    ("three", "0.147.0", ["build/three.min.js", "examples/js/", "LICENSE"], "MIT"),
    ("three", "0.170.0", ["build/three.module.js", "examples/jsm/", "LICENSE"], "MIT"),
    ("three", "0.181.2", ["build/three.module.js", "build/three.core.js", "examples/jsm/", "LICENSE"], "MIT"),
    ("three", "0.184.0", ["build/three.module.js", "build/three.core.js", "examples/jsm/", "LICENSE"], "MIT"),
    ("d3", "7.9.0", ["dist/d3.min.js", "LICENSE"], "ISC"),
    ("topojson-client", "3.1.0", ["dist/topojson-client.min.js", "LICENSE"], "ISC"),
    ("us-atlas", "3.0.1", ["states-10m.json", "states-albers-10m.json", "nation-10m.json", "counties-10m.json", "LICENSE"], "ISC"),
    ("world-atlas", "2.0.2", ["countries-110m.json", "countries-50m.json", "land-110m.json", "LICENSE"], "ISC"),
    ("es-atlas", "0.6.0", ["es/", "LICENSE"], "MIT"),
    ("d3-delaunay", "6.0.4", ["dist/d3-delaunay.min.js", "LICENSE"], "ISC"),
    ("clipper-lib", "6.4.2", ["clipper.js", "LICENSE"], "BSL-1.0"),
    ("lottie-web", "5.12.2", ["build/player/lottie.min.js", "build/player/lottie_light.min.js", "LICENSE.md"], "MIT"),
    ("@fontsource/inter", "5.2.8", ["files/inter-latin-{}-normal.woff2".format(w) for w in ("300",) + WEIGHTS + ("900",)] + ["LICENSE"], "OFL-1.1"),
    ("@fontsource-variable/roboto-flex", "5.2.8", ["files/roboto-flex-latin-standard-normal.woff2", "LICENSE"], "OFL-1.1"),
    ("@fontsource/noto-sans-devanagari", "5.2.8",
     ["files/noto-sans-devanagari-{}-{}-normal.woff2".format(s, w) for s in ("devanagari", "latin") for w in WEIGHTS] + ["LICENSE"], "OFL-1.1"),
    ("@fontsource/mukta", "5.2.8",
     ["files/mukta-{}-{}-normal.woff2".format(s, w) for s in ("devanagari", "latin") for w in WEIGHTS] + ["LICENSE"], "OFL-1.1"),
    ("@fontsource/baloo-2", "5.2.7",
     ["files/baloo-2-{}-{}-normal.woff2".format(s, w) for s in ("devanagari", "latin") for w in WEIGHTS] + ["LICENSE"], "OFL-1.1"),
]
SKIP_SUFFIXES = (".map", ".d.ts", ".cjs")
MOST_BYTES = 60_000_000   # one download


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get(url):
    if not url.startswith("https://"):
        raise SystemExit("refused: {} is not https".format(url))
    request = urllib.request.Request(url, headers={"User-Agent": "scene-motion-fetch"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise SystemExit("refused: {} is larger than {} bytes".format(url, MOST_BYTES))
    return data


def safe_relative(path):
    parts = Path(path).parts
    if not parts or Path(path).is_absolute() or any(p in ("..", "") or ":" in p for p in parts):
        raise SystemExit("refused: unsafe path {}".format(path))
    return Path(*parts)


def tree_hashes(folder):
    return {p.relative_to(folder).as_posix(): file_hash(p) for p in sorted(folder.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------------------------------------ the registry

def fetch_registry(lock, write):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp) / "repo"
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", MSYS_NO_PATHCONV="1")
        # the files exactly as the tag holds them, whatever this machine's line-ending setting (the lock pins their bytes)
        git = lambda *a, **k: subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", *a], cwd=k.get("cwd", repo), env=env,
                                             check=True, capture_output=True, text=True)
        git("clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1", "--branch", TAG, REPO, str(repo), cwd=tmp)
        head = git("rev-parse", "HEAD").stdout.strip()
        if head != PINNED_COMMIT:
            raise SystemExit("refused: tag {} is now {}, pinned {}".format(TAG, head, PINNED_COMMIT))
        git("sparse-checkout", "set", "--no-cone", "/registry/", "/LICENSE")
        git("read-tree", "-mu", "HEAD")
        source = repo / "registry"
        shutil.copy(repo / "LICENSE", source / "LICENSE")
        # The pictures and fonts some items keep on HyperFrames' own server.
        remote = {}
        for item in sorted(source.glob("*/*/registry-item.json")):
            data = json.loads(item.read_text(encoding="utf-8"))
            for entry in data.get("files", []):
                url = entry.get("url")
                if not url:
                    continue
                if not url.startswith(ASSET_HOSTS):
                    raise SystemExit("refused: {} names {}".format(item.parent.name, url))
                remote[(item.parent.relative_to(source) / safe_relative(entry["path"])).as_posix()] = url
        pinned = lock.get("registry", {}).get("assets", {})
        for rel, url in sorted(remote.items()):
            data = get(url)
            if not write and pinned.get(rel, {}).get("sha256") != sha256(data):
                raise SystemExit("refused: {} does not match the lock".format(url))
            target = source / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        hashes = tree_hashes(source)
        if not write:
            check_hashes(hashes, lock["registry"]["files"], "registry")
        if REGISTRY.exists():
            shutil.rmtree(REGISTRY)
        shutil.copytree(source, REGISTRY)
    if write:
        lock["registry"] = {"repo": REPO, "tag": TAG, "commit": PINNED_COMMIT, "licence": "Apache-2.0 (items may name their own)",
                            "assets": {rel: {"url": url, "sha256": hashes[rel]} for rel, url in sorted(remote.items())},
                            "files": hashes}
    print("registry: {} files, {:.1f} MB, {} pictures and fonts from static.heygen.ai".format(
        len(hashes), sum(p.stat().st_size for p in REGISTRY.rglob("*") if p.is_file()) / 1e6, len(remote)))


def check_hashes(found, pinned, what):
    wrong = sorted(k for k in set(found) | set(pinned) if found.get(k) != pinned.get(k))
    if wrong:
        raise SystemExit("refused: {} differs from the lock in {} files, first {}".format(what, len(wrong), wrong[:5]))


# ------------------------------------------------------------------------------------------------ the libraries

def fetch_packages(lock, write):
    pinned = {"{}@{}".format(p["name"], p["version"]): p for p in lock.get("packages", [])}
    entries = []
    for name, version, keep, licence in PACKAGES:
        key = "{}@{}".format(name, version)
        bare = name.split("/")[-1]
        url = "https://registry.npmjs.org/{}/-/{}-{}.tgz".format(name, bare, version)
        data = get(url)
        digest = sha256(data)
        if write:
            meta = json.loads(get("https://registry.npmjs.org/{}/{}".format(name.replace("/", "%2F"), version)))
            integrity = meta["dist"].get("integrity", "")
            if not integrity.startswith("sha512-") or base64.b64decode(integrity[7:]) != hashlib.sha512(data).digest():
                raise SystemExit("refused: {} does not match npm's own sha512".format(key))
        elif pinned.get(key, {}).get("sha256") != digest:
            raise SystemExit("refused: {} does not match the lock".format(key))
        target = VENDOR / key
        if target.exists():
            shutil.rmtree(target)
        kept = 0
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                rel = member.name.split("/", 1)[1] if "/" in member.name else member.name
                licence_file = "/" not in rel and rel.upper().startswith(("LICENSE", "LICENCE", "README", "OFL"))
                if rel.endswith(SKIP_SUFFIXES) or not licence_file and not any(rel == k or (k.endswith("/") and rel.startswith(k)) for k in keep):
                    continue
                out = target / safe_relative(rel)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(tar.extractfile(member).read())
                kept += 1
        missing = [k for k in keep if not (target / k).exists() and not k.startswith("LICENSE")]
        if missing:
            raise SystemExit("refused: {} has no {}".format(key, missing))
        files = tree_hashes(target)
        if not write:
            check_hashes(files, pinned[key]["files"], key)
        entries.append({"name": name, "version": version, "tarball": url, "sha256": digest, "licence": licence, "files": files})
        print("{}: {} files, {:.1f} MB".format(key, kept, sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / 1e6))
    if write:
        lock["packages"] = entries


# ------------------------------------------------------------------------------------------------ the fonts

def font_packages():
    sys.path.insert(0, str(ROOT / "backend"))
    from scene import fonts   # noqa: E402 (the one list of families, shared with the studio)
    return fonts.FAMILIES, fonts.KEEP


def fetch_fonts(lock, write):
    """The font families pages may name (fonts.py), each from its npm tarball: only the kept subsets and the CSS."""
    families, keep = font_packages()
    pinned = {"{}@{}".format(p["name"], p["version"]): p for p in lock.get("fonts", [])}
    entries, total = [], 0
    for family, name, version in families:
        key = "{}@{}".format(name, version)
        bare = name.split("/")[-1]
        url = "https://registry.npmjs.org/{}/-/{}-{}.tgz".format(name, bare, version)
        data = get(url)
        digest = sha256(data)
        if write:
            meta = json.loads(get("https://registry.npmjs.org/{}/{}".format(name.replace("/", "%2F"), version)))
            integrity = meta["dist"].get("integrity", "")
            if not integrity.startswith("sha512-") or base64.b64decode(integrity[7:]) != hashlib.sha512(data).digest():
                raise SystemExit("refused: {} does not match npm's own sha512".format(key))
        elif pinned.get(key, {}).get("sha256") != digest:
            raise SystemExit("refused: {} does not match the lock".format(key))
        target = VENDOR / key
        if target.exists():
            shutil.rmtree(target)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in tar.getmembers():
                rel = member.name.split("/", 1)[1] if "/" in member.name else member.name
                if not member.isfile() or not (keep.match(rel) or rel.upper().startswith(("LICENSE", "OFL"))):
                    continue
                out = target / safe_relative(rel)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(tar.extractfile(member).read())
        if not any(target.glob("files/*.woff2")):
            raise SystemExit("refused: {} has no font files of the kept subsets".format(key))
        files = tree_hashes(target)
        if not write:
            check_hashes(files, pinned[key]["files"], key)
        size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
        total += size
        entries.append({"name": name, "version": version, "family": family, "tarball": url, "sha256": digest, "licence": "OFL-1.1",
                        "files": files})
    print("fonts: {} families, {:.1f} MB".format(len(entries), total / 1e6))
    if write:
        lock["fonts"] = entries


OWN = MOTION / "library" / "items"


def pin_own(lock, write):
    """The studio's own items (kept in git): their files' SHA-256, so the library approves them as it does the registry's."""
    hashes = tree_hashes(OWN) if OWN.is_dir() else {}
    if write:
        lock["own"] = hashes
    else:
        check_hashes(hashes, lock.get("own", {}), "own items")
    print("own items: {} files".format(len(hashes)))


def check_only(lock):
    check_hashes(tree_hashes(REGISTRY), lock["registry"]["files"], "registry")
    for p in lock["packages"] + lock.get("fonts", []):
        check_hashes(tree_hashes(VENDOR / "{}@{}".format(p["name"], p["version"])), p["files"], p["name"])
    families, _ = font_packages()
    if {"{}@{}".format(n, v) for _, n, v in families} != {"{}@{}".format(p["name"], p["version"]) for p in lock.get("fonts", [])}:
        raise SystemExit("refused: the fonts in the lock are not the families of backend/scene/fonts.py (run --only fonts)")
    pin_own(lock, False)
    print("everything matches the lock")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-lock", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only", choices=["registry", "packages", "fonts", "own"])
    args = parser.parse_args()
    lock = json.loads(LOCK.read_text(encoding="utf-8")) if LOCK.is_file() else {}
    if args.check:
        return check_only(lock)
    if not lock and not args.write_lock:
        raise SystemExit("no lock: run with --write-lock once")
    for part, step in (("registry", fetch_registry), ("packages", fetch_packages), ("fonts", fetch_fonts), ("own", pin_own)):
        if args.only in (None, part):
            step(lock, args.write_lock)
            if args.write_lock:   # each part pinned as soon as it is fetched
                LOCK.write_text(json.dumps(lock, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
                print("lock written:", LOCK)


if __name__ == "__main__":
    sys.exit(main())

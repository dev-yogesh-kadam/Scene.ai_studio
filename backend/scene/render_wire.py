"""The wire between the studio (LUFI) and its second render machine (Zoro's render service, zoro/render_service/),
shared by both sides so neither has a copy of the other's rules (docs/motion.md, "A second render machine").

- **Signed requests.** Every request carries the time, a fresh nonce and an HMAC-SHA256 of the method, the path, the
  time, the nonce and the body's SHA-256, made with the machine's token (`headers`, `verify`). A request older or newer
  than SKEW seconds, or a nonce seen before within the window (`Replay`), is refused. The result is signed back
  (`result_signature`), so the studio files only what the service made. The token is never in a URL, a log or a message.
- **Fields, never a command line.** A request names a render by fields (`clean_fields`: format, fps, size, span and a
  few switches, each one of a fixed list); the service builds the HyperFrames command from them itself (`command`). The
  studio turns its own render command into fields (`fields_from_command`); any option it doesn't know keeps the render
  on the studio's machine.
- **One ZIP.** The staged project's own files with each one's SHA-256 (`pack`); the files both machines have
  installed (GSAP, Three.js, the library, the fonts, the sound effects: the same scripts and lock on both) are named by
  their SHA-256 and not sent, and the service takes them from its own install (`installed_index`). Pages go unsealed
  (the policy taken out again, `motion.SEAL`) so the service checks them as the studio did, and seals them itself.
  `unpack` refuses a path out of the project, a file that isn't in the list or is twice in it, a link, a SHA-256 that
  doesn't match and more than the limits.
- **The result** is checked by the studio: its SHA-256 as signed, then probed: its size and length as asked
  (`expected`, `check_result`).
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import stat
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

VERSION = 1
SKEW = 60                       # seconds a signed request's time may differ from the receiver's clock
UPLOAD_MOST = 900               # seconds one request's body may take to arrive (its time is checked before, not after)
UPLOAD_RATE = 256 * 1024        # bytes a second an upload keeps up at least, past UPLOAD_GRACE seconds
UPLOAD_GRACE = 15
UPLOAD_IDLE = 20                # seconds without a byte that end an upload
RESULT_MOST = 4 * 1024 ** 3     # bytes of a result, whatever it is
RESULT_MARGIN = 64 * 1024 ** 2  # bytes past a result's own estimate (result_most)
RESULT_SECONDS = 900            # seconds a result may take to arrive
# Bytes a pixel a frame a result may hold at most, by format (generous: an encoded frame is far smaller than this).
RESULT_PER_PIXEL = {"mp4": 0.5, "webm": 0.5, "gif": 1.0, "mov": 1.5}
FORMATS = ("mp4", "webm", "mov", "gif")   # what goes over (PNG frames are a folder: they stay on the studio's machine)
FPS = (24, 25, 30, 50, 60)
FIELDS = {"format", "fps", "resolution", "start", "end", "keyframe_interval", "gif_loop", "variables", "strict_variables"}
FILES_MOST = 4000               # files in one project
BYTES_MOST = 3 * 1024 ** 3      # bytes of one project, unpacked
REQUEST_MOST = 4 * 1024 ** 2    # bytes of request.json
PATH_MOST = 160                 # characters of one path in the project (the service's work folder + this < 260, MAX_PATH)
SKIP_TOP = {".hyperframes", "renders"}    # the studio's own check artifacts and renders: never sent
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)   # Windows device names
NONCE = re.compile(r"^[0-9a-f]{32}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


class WireError(ValueError):
    """A request, a ZIP or a result that is refused, said in words that name no secret."""


# ---------------------------------------------------------------------------------------------- signing

def digest_bytes(data):
    return hashlib.sha256(data or b"").hexdigest()


def digest_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_token():
    """A per-machine token: 43 URL-safe characters (256 bits)."""
    return secrets.token_urlsafe(32)


def _mac(token, *parts):
    if not isinstance(token, str) or not TOKEN.match(token):
        raise WireError("The render machine's token is not set.")
    return hmac.new(token.encode("ascii"), "\n".join(str(p) for p in parts).encode("utf-8"), hashlib.sha256).hexdigest()


def signature(token, method, path, stamp, nonce, body_digest):
    return _mac(token, "scene-render/{}".format(VERSION), method.upper(), path, stamp, nonce, body_digest)


def headers(token, method, path, body_digest, now=None):
    """The headers that sign one request."""
    stamp, nonce = str(int(now if now is not None else time.time())), secrets.token_hex(16)
    return {"X-Scene-Time": stamp, "X-Scene-Nonce": nonce,
            "X-Scene-Signature": signature(token, method, path, stamp, nonce, body_digest)}


class Replay:
    """The nonces seen within the window: a request is taken once."""

    def __init__(self):
        self.seen = {}
        self.lock = threading.Lock()

    def take(self, nonce, now):
        with self.lock:
            for old, at in list(self.seen.items()):   # kept past any time a request may still arrive in
                if now - at > 2 * SKEW + UPLOAD_MOST + 60:
                    del self.seen[old]
            if nonce in self.seen:
                return False
            self.seen[nonce] = now
            return True


def fresh(given, now=None):
    """The request's time and nonce, before its body is read: (stamp, nonce). Raises WireError."""
    stamp, nonce = given.get("x-scene-time", ""), given.get("x-scene-nonce", "")
    if not str(stamp).isdigit() or not NONCE.match(str(nonce)) or not HEX64.match(str(given.get("x-scene-signature", ""))):
        raise WireError("unsigned")
    now = time.time() if now is None else now
    if abs(now - int(stamp)) > SKEW:
        raise WireError("too old or too new")
    return stamp, nonce


def verify(token, method, path, given, body_digest, replay, now=None, timed=True):
    """A request's signature, checked: its time within SKEW, its HMAC (in constant time), its nonce never seen before.
    `given`: its headers (lower-case names). timed=False after an upload whose time fresh() checked before its body was
    read (a long upload is not refused for the time it took; its nonce is kept longer than any upload may take).
    Raises WireError with a short reason."""
    if timed:
        stamp, nonce = fresh(given, now)
    else:
        stamp, nonce = str(given.get("x-scene-time", "")), str(given.get("x-scene-nonce", ""))
        if not stamp.isdigit() or not NONCE.match(nonce) or not HEX64.match(str(given.get("x-scene-signature", ""))):
            raise WireError("unsigned")
    if not hmac.compare_digest(signature(token, method, path, stamp, nonce, body_digest), str(given["x-scene-signature"])):
        raise WireError("bad signature")
    if not replay.take(nonce, time.time() if now is None else now):
        raise WireError("replayed")


def result_signature(token, render_id, body_digest):
    return _mac(token, "scene-render-result/{}".format(VERSION), render_id, body_digest)


# ---------------------------------------------------------------------------------------------- fields and the command

def resolutions():
    """HyperFrames' size presets an export may ask for: {name: (width, height)} (exports.SHAPES, the export's own list)."""
    from . import exports
    return {name: (w, h) for presets in exports.SHAPES.values() for name, w, h in presets}


def _number(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        raise WireError("{} must be a number".format(what))
    return float(value)


def clean_fields(raw):
    """The fields of one render, each checked against its own list. Raises WireError for anything else, a string that
    isn't one of a list's words above all (nothing written becomes an option, a path or a link)."""
    if not isinstance(raw, dict) or set(raw) - FIELDS:
        raise WireError("a render takes only the fields {}".format(", ".join(sorted(FIELDS))))
    fmt = raw.get("format", "mp4")
    if fmt not in FORMATS:
        raise WireError("format is one of {}".format(", ".join(FORMATS)))
    fps = raw.get("fps", 30)
    if isinstance(fps, bool) or fps not in FPS:
        raise WireError("fps is one of {}".format(", ".join(map(str, FPS))))
    resolution = raw.get("resolution")
    if resolution is not None and resolution not in resolutions():
        raise WireError("resolution is one of HyperFrames' presets")
    start, end = raw.get("start"), raw.get("end")
    if (start is None) != (end is None):
        raise WireError("a span takes both start and end")
    if start is not None:
        start, end = _number(start, "start"), _number(end, "end")
        if not (0 <= start < end <= 180) or fmt != "mp4":
            raise WireError("a span is 0 to 180 s, start before end, of an MP4")
    keyframes = raw.get("keyframe_interval")
    if keyframes is not None and (isinstance(keyframes, bool) or keyframes != 1 or fmt != "mp4" or start is not None):
        raise WireError("keyframe_interval is 1, for a whole MP4")
    flags = {k: raw.get(k, False) for k in ("gif_loop", "variables", "strict_variables")}
    if any(not isinstance(v, bool) for v in flags.values()):
        raise WireError("gif_loop, variables and strict_variables are true or false")
    if flags["gif_loop"] and fmt != "gif" or flags["strict_variables"] and not flags["variables"]:
        raise WireError("gif_loop is for a GIF, strict_variables for variables")
    return {"format": fmt, "fps": fps, "resolution": resolution, "start": start, "end": end, "keyframe_interval": keyframes,
            **flags}


# The options of the studio's render commands (motion.render_project, exports.export) a field stands for, and how many
# values each takes. Any other option keeps the render on the studio's machine.
_OPTIONS = {"--output": 1, "--fps": 1, "--format": 1, "--resolution": 1, "--gif-loop": 1, "--variables-file": 1,
            "--strict-variables": 0, "--start": 1, "--end": 1, "--keyframe-interval": 1, "--quiet": 0}


def fields_from_command(command):
    """(fields, output path, variables file or None) of a `hyperframes render <project> ...` command the studio built,
    or None when it has an option the wire doesn't carry (it then renders on the studio's machine)."""
    if len(command) < 4 or command[2] != "render":
        return None
    said, rest = {}, [str(part) for part in command[4:]]
    while rest:
        option = rest.pop(0)
        if option not in _OPTIONS or option in said or len(rest) < _OPTIONS[option]:
            return None
        said[option] = rest.pop(0) if _OPTIONS[option] else True
    if "--output" not in said or said.get("--gif-loop", "0") != "0":
        return None
    try:
        fields = clean_fields({
            "format": said.get("--format", "mp4"), "fps": int(said.get("--fps", "30")), "resolution": said.get("--resolution"),
            "start": float(said["--start"]) if "--start" in said else None,
            "end": float(said["--end"]) if "--end" in said else None,
            "keyframe_interval": int(said["--keyframe-interval"]) if "--keyframe-interval" in said else None,
            "gif_loop": "--gif-loop" in said, "variables": "--variables-file" in said,
            "strict_variables": "--strict-variables" in said})
    except (WireError, ValueError):
        return None
    return fields, Path(said["--output"]), Path(said["--variables-file"]) if "--variables-file" in said else None


def command(fields, node, cli, project, output, variables_file=None, workers=None):
    """The HyperFrames render command for checked fields: the same options, in the same order, as the studio's own
    (motion.render_project, exports.export), with the service's worker cap. Built only from the fixed words here."""
    fields = clean_fields(fields)
    if fields["variables"] and variables_file is None:
        raise WireError("variables were asked for and not sent")
    return [str(node), str(cli), "render", str(project), "--output", str(output), "--fps", str(fields["fps"]),
            "--format", fields["format"],
            *(["--resolution", fields["resolution"]] if fields["resolution"] else []),
            *(["--gif-loop", "0"] if fields["gif_loop"] else []),
            *(["--variables-file", str(variables_file)] if fields["variables"] else []),
            *(["--strict-variables"] if fields["strict_variables"] else []),
            *(["--start", "{:.6g}".format(fields["start"]), "--end", "{:.6g}".format(fields["end"])] if fields["start"] is not None else []),
            *(["--keyframe-interval", "1"] if fields["keyframe_interval"] else []),
            *(["--workers", str(int(workers))] if workers else []), "--quiet"]


# ---------------------------------------------------------------------------------------------- the files both have

def install_stamp():
    """What both machines must have the same of: HyperFrames' version and the library's lock (its SHA-256)."""
    from . import library, motion
    try:
        version = json.loads((motion.MOTION_DIR / "node_modules" / "hyperframes" / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        version = ""
    lock = digest_file(library.LOCK_FILE) if library.LOCK_FILE.is_file() else ""
    return {"hyperframes": str(version), "library_lock": lock}


_INDEX = {"key": None, "map": {}}
_INDEX_LOCK = threading.Lock()


def install_roots():
    """The folders whose files a staged project may hold copies of, put in place on both machines by the same scripts
    and lock: GSAP, Three.js, Lottie, the library's registry, vendor packages and fonts, its own items, the sound
    effects, the studio's fonts."""
    from . import fonts, library, motion
    return [motion.GSAP_DIST, motion.THREE_DIR, motion.LOTTIE_DIR, motion.SFX_DIR, library.VENDOR_DIR, library.REGISTRY_DIR,
            library.OWN_DIR, fonts.vendor_dir(), Path(fonts.__file__).with_name("fonts"), motion.FONT.parent]


def installed_index():
    """{SHA-256: a file of this machine's install with it}, read once and again when the install changes."""
    from . import library
    roots = [Path(r) for r in install_roots()]

    def mtime(path):
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0
    key = tuple((str(r), mtime(r)) for r in roots) + (mtime(library.LOCK_FILE),)
    with _INDEX_LOCK:
        if _INDEX["key"] == key:
            return _INDEX["map"]
        found = {}
        for root in roots:
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.is_file() and not path.is_symlink():
                    found.setdefault(digest_file(path), path)
        _INDEX.update(key=key, map=found)
        return found


# ---------------------------------------------------------------------------------------------- the ZIP

def safe_path(rel):
    """A relative path inside the project, as the ZIP and the list name it, or WireError."""
    if not isinstance(rel, str) or not rel or len(rel) > PATH_MOST or "\\" in rel or rel.startswith("/") or \
            any(ord(c) < 32 or c in ':*?"<>|' for c in rel):
        raise WireError("a path outside the project: {}".format(str(rel)[:80]))
    parts = PurePosixPath(rel).parts
    if any(p in ("", ".", "..") or RESERVED.match(p) or p.endswith((" ", ".")) for p in parts) or "/".join(parts) != rel:
        raise WireError("a path outside the project: {}".format(rel[:80]))
    return rel


def _unseal(text):
    from . import motion
    return text.replace(motion.SEAL, ""), text.count(motion.SEAL)


def pack(project, target, fields, approved=(), variables_file=None, expect=None):
    """The staged, checked and sealed project at `project` as one ZIP at `target` for the render machine. Returns the
    list it carries (request.json). Files the install has are named, not sent; pages go unsealed."""
    project = Path(project)
    fields = clean_fields(fields)
    index = installed_index()
    files, sent = [], []
    for path in sorted(project.rglob("*")):
        rel = path.relative_to(project).as_posix()
        if rel.split("/", 1)[0] in SKIP_TOP:
            continue
        if path.is_symlink():
            raise WireError("a link in the project: {}".format(rel[:80]))
        if not path.is_file():
            continue
        safe_path(rel)
        data, sealed = None, 0   # a page's text is read (to unseal it); any other file is hashed and sent as it is
        if path.suffix.lower() == ".html" and rel.split("/", 1)[0] != "lib":
            text, sealed = _unseal(path.read_bytes().decode("utf-8", errors="replace"))
            if sealed:
                data = text.encode("utf-8")
        h, size = (digest_bytes(data), len(data)) if data is not None else (digest_file(path), path.stat().st_size)
        entry = {"path": rel, "sha256": h, "size": size, **({"sealed": sealed} if sealed else {})}
        if h in index and not sealed:
            entry["installed"] = True
        else:
            sent.append((rel, path, data))
        files.append(entry)
    if len(files) > FILES_MOST or sum(f["size"] for f in files) > BYTES_MOST:
        raise WireError("the project is too big to send")
    request = {"version": VERSION, "fields": fields, "files": files,
               "approved": sorted(a for a in approved if a in {f["path"] for f in files}),
               "expect": expect or {}}
    if variables_file is not None:
        variables = Path(variables_file).read_bytes()
        request["variables"] = {"sha256": digest_bytes(variables), "size": len(variables)}
    with zipfile.ZipFile(target, "w", allowZip64=True) as z:
        z.writestr("request.json", json.dumps(request), compress_type=zipfile.ZIP_DEFLATED)
        if variables_file is not None:
            z.writestr("variables.json", variables, compress_type=zipfile.ZIP_DEFLATED)
        for rel, path, data in sent:
            text = PurePosixPath(rel).suffix.lower() in (".html", ".css", ".js", ".mjs", ".svg", ".json", ".txt", ".cube")
            how = zipfile.ZIP_DEFLATED if text else zipfile.ZIP_STORED   # media are sent as they are
            if data is not None:
                z.writestr("project/" + rel, data, compress_type=how)
            else:
                z.write(path, "project/" + rel, compress_type=how)
    return request


def _clean_request(raw):
    if not isinstance(raw, dict) or raw.get("version") != VERSION or set(raw) - {"version", "fields", "files", "approved",
                                                                                   "expect", "variables"}:
        raise WireError("not a render request of this version")
    fields = clean_fields(raw.get("fields"))
    files = raw.get("files")
    if not isinstance(files, list) or not files or len(files) > FILES_MOST:
        raise WireError("a render request lists its files")
    seen, total = set(), 0
    for f in files:
        if not isinstance(f, dict) or set(f) - {"path", "sha256", "size", "installed", "sealed"}:
            raise WireError("a file is listed with its path, SHA-256 and size")
        rel = safe_path(f.get("path"))
        if rel.lower() in seen:
            raise WireError("a file listed twice: {}".format(rel[:80]))
        seen.add(rel.lower())
        if rel.split("/", 1)[0] in SKIP_TOP:
            raise WireError("a file that isn't sent: {}".format(rel[:80]))
        if not HEX64.match(str(f.get("sha256", ""))) or isinstance(f.get("size"), bool) or not isinstance(f.get("size"), int) \
                or f["size"] < 0 or not isinstance(f.get("installed", False), bool) or \
                f.get("sealed", 0) not in (0, 1, 2, 3) or (f.get("sealed") and (f.get("installed") or not rel.endswith(".html"))):
            raise WireError("a file's SHA-256, size or marks are wrong: {}".format(rel[:80]))
        total += f["size"]
    if total > BYTES_MOST or "index.html" not in seen:
        raise WireError("the project is too big, or has no index.html")
    approved = raw.get("approved", [])
    if not isinstance(approved, list) or any(a not in {f["path"] for f in files} or a == "index.html" for a in approved):
        raise WireError("approved files are files of the project (never its index.html)")
    expect = raw.get("expect") or {}
    if not isinstance(expect, dict) or set(expect) - {"width", "height", "seconds"} or \
            any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in expect.values()):
        raise WireError("expect is width, height and seconds")
    variables = raw.get("variables")
    if (variables is not None) != fields["variables"] or variables is not None and (
            not isinstance(variables, dict) or not HEX64.match(str(variables.get("sha256", ""))) or
            not isinstance(variables.get("size"), int) or not 0 <= variables["size"] <= 1024 ** 2):
        raise WireError("variables are sent when asked for, with their SHA-256")
    return {"fields": fields, "files": files, "approved": approved, "expect": expect, "variables": variables}


def _copy_checked(source, target, sha256, size, limit):
    """Copy a stream to `target`, at most `limit` bytes, and check its SHA-256 and size."""
    h, n = hashlib.sha256(), 0
    with open(target, "xb") as out:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            n += len(chunk)
            if n > limit:
                raise WireError("a file is bigger than listed: {}".format(target.name[:80]))
            h.update(chunk)
            out.write(chunk)
    if n != size or h.hexdigest() != sha256:
        raise WireError("a file's SHA-256 doesn't match: {}".format(target.name[:80]))


def unpack(zip_path, folder, index=None):
    """A render request's ZIP unpacked into folder/project, every file checked against its SHA-256; the installed ones
    taken from this machine's install by theirs. Returns (request, project, variables file or None). Raises WireError."""
    folder = Path(folder)
    project = folder / "project"
    project.mkdir(parents=True, exist_ok=False)
    try:
        z = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise WireError("not a ZIP") from None
    with z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        if len(names) != len(set(names)) or "request.json" not in names:
            raise WireError("a ZIP with request.json once, and each file once")
        info = z.getinfo("request.json")
        if info.file_size > REQUEST_MOST:
            raise WireError("request.json is too big")
        try:
            request = _clean_request(json.loads(z.read(info).decode("utf-8")))
        except (ValueError, UnicodeDecodeError) as error:
            raise WireError(str(error) if isinstance(error, WireError) else "request.json is not JSON") from None
        wanted = {"project/" + f["path"]: f for f in request["files"] if not f.get("installed")}
        if request["variables"] is not None:
            wanted["variables.json"] = request["variables"]
        if set(names) - {"request.json"} != set(wanted):
            raise WireError("the ZIP's files are not the files listed (a path outside the project, or one not listed)")
        for i in infos:
            mode = i.external_attr >> 16
            if i.is_dir() or stat.S_ISLNK(mode) or i.flag_bits & 0x1:
                raise WireError("a folder, link or locked file in the ZIP: {}".format(i.filename[:80]))
            if i.filename == "request.json":
                continue
            entry = wanted[i.filename]
            if i.file_size != entry["size"]:
                raise WireError("a file is not the size listed: {}".format(i.filename[:80]))
            target = folder / "variables.json" if i.filename == "variables.json" else project / safe_path(i.filename[len("project/"):])
            if not target.resolve().is_relative_to(folder.resolve()):
                raise WireError("a path outside the project: {}".format(i.filename[:80]))
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as source:
                _copy_checked(source, target, entry["sha256"], entry["size"], entry["size"])
    index = installed_index() if index is None else index
    for f in request["files"]:
        if not f.get("installed"):
            continue
        found = index.get(f["sha256"])
        if found is None:
            raise WireError("a library file this machine doesn't have: {} (run fetch_motion_library.py --check)".format(f["path"][:80]))
        target = project / f["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(found, "rb") as source:
            _copy_checked(source, target, f["sha256"], f["size"], f["size"])
    return request, project, folder / "variables.json" if request["variables"] is not None else None


def seal_all(project):
    """After the service's own check: every page outside lib/ sealed with the studio's policy (motion.sealed), whatever
    the request said of it. A page that can't be read as UTF-8, or doesn't carry the policy first after sealing, is
    refused. Raises WireError."""
    from . import motion
    project = Path(project)
    for page in sorted(project.rglob("*")):
        if not page.is_file() or page.suffix.lower() not in (".html", ".htm") or page.relative_to(project).parts[0] == "lib":
            continue
        try:
            text = page.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            raise WireError("a page that can't be sealed: {}".format(page.relative_to(project).as_posix()[:80])) from None
        text = motion.sealed(text)
        head = motion.brands.HEAD.search(text)
        at = text.find(motion.SEAL)
        if at < 0 or (head is not None and at != head.end()) or (head is None and "<" in text[:at].replace("<!", "", 1)):
            raise WireError("a page that can't be sealed: {}".format(page.relative_to(project).as_posix()[:80]))
        page.write_text(text, encoding="utf-8", newline="")


def result_most(expect, fields):
    """The most bytes a result of these fields may be: its pixels at RESULT_PER_PIXEL, plus RESULT_MARGIN, at most
    RESULT_MOST."""
    frames = max(1.0, float(expect.get("seconds") or 0) * fields["fps"])
    estimate = expect.get("width", 0) * expect.get("height", 0) * frames * RESULT_PER_PIXEL[fields["format"]]
    return int(min(RESULT_MOST, estimate + RESULT_MARGIN))


# ---------------------------------------------------------------------------------------------- the result

def expected(fields, width, height, seconds):
    """{"width", "height", "seconds"} a render of these fields of a project of that root size makes."""
    if fields.get("resolution"):
        width, height = resolutions()[fields["resolution"]]
    if fields.get("start") is not None:
        seconds = fields["end"] - fields["start"]
    return {"width": int(width), "height": int(height), "seconds": round(float(seconds), 4)}


def check_result(probed, expect, fields):
    """A render's probe against what was asked: its size exactly, its length to two frames (and a tenth of a second
    for the encoder's rounding). Raises WireError."""
    if not probed or not probed.get("width") or not probed.get("height"):
        raise WireError("the result isn't a video")
    if (probed["width"], probed["height"]) != (expect["width"], expect["height"]):
        raise WireError("the result is {}x{}, not {}x{}".format(probed["width"], probed["height"], expect["width"], expect["height"]))
    seconds = float(probed.get("seconds") or 0)
    if abs(seconds - expect["seconds"]) > 2.0 / fields["fps"] + 0.1:
        raise WireError("the result is {:.2f} s long, not {:.2f} s".format(seconds, expect["seconds"]))


def remove(path):
    """A folder or file gone, best-effort (a cancelled render's)."""
    path = Path(path)
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            os.unlink(path)
        except OSError:
            pass

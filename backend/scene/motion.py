"""Motion graphics: titles and overlays made from HTML templates and rendered to video by HyperFrames.

HyperFrames (https://github.com/heygen-com/hyperframes) is a Node.js program that plays an HTML page in headless
Chrome frame by frame and encodes the frames with ffmpeg. It is installed into motion/ with `npm install`.
Each folder in motion/templates is one template: index.html (the composition) and template.json (its form).
"""

import asyncio
import contextlib
import json
import os
import platform
import re
import shutil
import tempfile
import time
from html import unescape as html_unescape
from pathlib import Path

from . import brand as brands, fonts, glb, hfqueue, library, looks, media, sequence, sound
from .ffjob import own_group, stop
from .config import ROOT

MOTION_DIR = ROOT / "motion"
TEMPLATES_DIR = MOTION_DIR / "templates"
CLI = MOTION_DIR / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"
FONT = ROOT / "apps" / "web" / "public" / "fonts" / "Archivo-latin.woff2"
SHAPES = {"landscape": (1920, 1080), "portrait": (1080, 1920), "square": (1080, 1080)}
CARD_FPS = 30
RENDER_TIMEOUT = 900            # seconds
# The studio's variables HyperFrames is not given: the studio's own (its database, keys, settings), and every key or
# token, among them those HyperFrames would use itself (GEMINI_API_KEY, OPENROUTER_API_KEY... for paid model calls).
PRIVATE_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|COOKIE|DATABASE|^SCENE|^AWS_|^AZURE|^ANTHROPIC|^CLAUDE|"
                         r"^GEMINI|^GOOGLE|^OPENROUTER|^OPENAI|^FIGMA|^HEYGEN|^LANGFUSE|^PG|^REDIS|^HYPERFRAMES_VERTEX",
                         re.IGNORECASE)
MAX_SOURCE_SECONDS = 120        # a longer video is better titled on the timeline
_one_at_a_time = asyncio.Lock()   # every render starts its own Chrome


def one_at_a_time():
    """The studio's own one-render-at-a-time lock, or none for a job the edit lane gave the second render machine
    (render_machines.MACHINE): its HyperFrames steps here still take their turn in the machine's queue (hfqueue), and
    its render goes to the other machine, so it never waits for this machine's render to end."""
    from . import render_machines
    return contextlib.nullcontext() if render_machines.MACHINE.get() is not None else _one_at_a_time


def remote_render(approved):
    """motion._run's `remote` for an ordinary render, only in a job the edit lane gave the second render machine
    (otherwise nothing: the render is called exactly as before)."""
    from . import render_machines
    return {"remote": {"approved": set(approved or ())}} if render_machines.MACHINE.get() is not None else {}


class MotionError(Exception):
    pass


def node_path(configured=""):
    """The Node.js program: the configured one, the one on the PATH, or where its installer puts it."""
    places = [configured, shutil.which("node"), r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/opt/homebrew/bin/node"]
    return next((str(p) for p in places if p and Path(p).is_file()), None)


def _ffprobe():
    system = {"Windows": "win32", "Darwin": "darwin"}.get(platform.system(), "linux")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") and system == "darwin" else "x64"
    path = MOTION_DIR / "node_modules" / "ffprobe-static" / "bin" / system / arch / ("ffprobe.exe" if system == "win32" else "ffprobe")
    return path if path.is_file() else None


def status(configured_node=""):
    """Whether motion graphics can be rendered here, and if not, what is missing."""
    if not node_path(configured_node):
        return {"ready": False, "detail": "Node.js 22 or newer is not installed on the machine that runs Scene.ai."}
    if not CLI.is_file() or not _ffprobe():
        return {"ready": False, "detail": "HyperFrames is not installed. Run `npm install` in the motion folder."}
    # Pages render without the library; its ready-made items need it (motion_find says so when it isn't there).
    return {"ready": True, "detail": "", "library": library.health()}


def templates():
    """Every template, as the web page needs it: {"id", "title", "description", "needs", "fields"}."""
    found = []
    # Templates that stand on their own come first, then the ones laid over a video.
    folders = sorted(TEMPLATES_DIR.iterdir(), key=lambda f: (f.name != "title_card", f.name)) if TEMPLATES_DIR.is_dir() else []
    for folder in folders:
        try:
            form = json.loads((folder / "template.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (folder / "index.html").is_file():
            found.append({"id": folder.name, "title": form.get("title", folder.name), "description": form.get("description", ""),
                          "needs": form.get("needs"), "fields": form.get("fields", [])})
    return found


def clean(template, values):
    """The values of a template's form, checked against its fields. Raises MotionError with what is wrong."""
    out = {}
    for field in template["fields"]:
        value = (values or {}).get(field["id"], field.get("default", ""))
        if field["type"] == "choice":
            match = next((c for c in field["choices"] if str(c) == str(value)), None)
            if match is None:
                raise MotionError("'{}' is not a choice for {}.".format(value, field["label"]))
            out[field["id"]] = match
        else:
            text = " ".join(str(value or "").split())[:field.get("max", 200)]
            if field.get("required") and not text:
                raise MotionError("Fill in \"{}\".".format(field["label"]))
            out[field["id"]] = text
    return out


async def render(template_id, values, target, source=None, node="", work_dir=None, alpha=False):
    """Render one template to the video file `target`. source: the video a template is laid over.
    alpha (or the template's "background" set to "clear"): only the words, on nothing, as a see-through WebM at the
    video's size and length, for laying over it (or another) later; see _produce.

    Returns {"seconds", "width", "height"} of the result, and "file" when it was written elsewhere than `target`."""
    template = next((t for t in templates() if t["id"] == template_id), None)
    if template is None:
        raise MotionError("There is no motion template called {}.".format(template_id))
    ready = status(node)
    if not ready["ready"]:
        raise MotionError(ready["detail"])
    values = clean(template, values)
    alpha = alpha or values.pop("background", "video") == "clear"

    sound = "muted"
    if template["needs"] == "video":
        if source is None:
            raise MotionError("Select a video on the canvas first: {} is laid over a video.".format(template["title"].lower()))
        found = await media.probe(source)
        if not found["seconds"] or not found["width"]:
            raise MotionError("That video can't be read.")
        if found["seconds"] > MAX_SOURCE_SECONDS:
            raise MotionError("The video is longer than {} s. Trim it first.".format(MAX_SOURCE_SECONDS))
        width, height, seconds, fps = found["width"] // 2 * 2, found["height"] // 2 * 2, round(found["seconds"], 3), media.FPS
        sound = 'data-has-audio="true"' if found["audio"] and not alpha else "muted"
    else:
        width, height = SHAPES[values.pop("shape", "landscape")]
        seconds, fps = float(values.pop("seconds", 5)), CARD_FPS

    def fill(project):
        shutil.copytree(TEMPLATES_DIR / template_id, project, dirs_exist_ok=True)
        page = (project / "index.html").read_text(encoding="utf-8")
        for mark, value in (("__WIDTH__", width), ("__HEIGHT__", height), ("__DURATION__", seconds), ("__SOUND__", sound)):
            page = page.replace(mark, str(value))
        if alpha:   # the words alone: no video under them, nothing behind the page
            page = re.sub(r'<video id="clip"[^>]*>\s*</video>', "", page)
            page = page.replace("</head>", "<style>html, body { background: transparent !important; }</style>\n  </head>", 1)
        (project / "index.html").write_text(page, encoding="utf-8")
        if source is not None and not alpha:
            shutil.copy(source, project / "clip.mp4")

    return await _produce(fill, values, target, fps, template["title"], node, work_dir, alpha)


async def render_sequence(scenes, look, shape, target, node="", work_dir=None, alpha=False):
    """Render a video made of scenes of words (see sequence.py) to the video file `target`. alpha: see-through (the
    "clear" look's words on nothing), see _produce.

    Returns {"seconds", "width", "height"} of the result, and "file" when it was written elsewhere than `target`."""
    ready = status(node)
    if not ready["ready"]:
        raise MotionError(ready["detail"])
    width, height = SHAPES.get(shape, SHAPES["landscape"])
    page, _ = sequence.page(scenes, look, width, height, alpha)
    return await _produce(lambda project: (project / "index.html").write_text(page, encoding="utf-8"), {}, target, CARD_FPS,
                          "Sequence", node, work_dir, alpha)


def _filled(project, fill, name, values):
    """_produce's project folder written: fill(project) (its index.html, fonts, brand ...), then its meta, variables,
    GSAP and the label font. Run in a thread: it is all file work."""
    project.mkdir()
    fill(project)
    (project / "meta.json").write_text(json.dumps({"id": "motion", "name": name}), encoding="utf-8")
    (project / "variables.json").write_text(json.dumps(values), encoding="utf-8")
    if not (project / "gsap.min.js").is_file():
        shutil.copy(GSAP_DIST / "gsap.min.js", project / "gsap.min.js")
    shutil.copy(FONT, project / "Archivo.woff2")


async def _produce(fill, values, target, fps, name, node, work_dir, alpha=False, fmt="mp4", still=None, lint=False, checks=None):
    """Build a HyperFrames project in a temporary folder (fill(project) writes its index.html) and render it.
    alpha: rendered see-through, as a WebM (VP9 with alpha: it plays see-through in a browser, and ffmpeg keeps the
    alpha when it decodes it with libvpx, see montage.composite) next to `target`, with the type .webm.
    fmt: "mp4", "webm" (see-through) or "gif"; the file made takes its type. still: a time in seconds: one PNG of that
    moment instead of a video. lint: check the page with HyperFrames first and refuse it with what it found wrong.

    Returns {"seconds", "width", "height"}, "file" when it was written elsewhere than `target`, and "notes": what the
    check found worth knowing that did not stop the render."""
    fmt = "webm" if alpha else fmt
    asked = Path(target)
    target = asked.with_suffix(".png" if still is not None else PAGE_FORMATS[fmt])
    target.parent.mkdir(parents=True, exist_ok=True)
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    notes = []
    with tempfile.TemporaryDirectory(dir=work_dir, ignore_cleanup_errors=True) as tmp, _kept_only_if_made([target]):
        async with _one_at_a_time:
            project = Path(tmp) / "motion"
            await asyncio.to_thread(_filled, project, fill, name, values)   # file work (and the brand) off the event loop
            if lint:
                notes = await _lint(project, node)
            if still is not None:
                shots = Path(tmp) / "still"
                await _run([node_path(node), str(CLI), "snapshot", str(project), "--at", "{:.3f}".format(still), "--no-end",
                            "--output", str(shots)], project, scratch=tmp)
                found = sorted(shots.glob("*.png"))
                if found:
                    shutil.move(str(found[0]), str(target))
            else:
                await _run([node_path(node), str(CLI), "render", str(project), "--output", str(target), "--fps", str(fps),
                            *(["--format", fmt] if fmt != "mp4" else []), *(["--gif-loop", "0"] if fmt == "gif" else []),
                            "--variables-file", str(project / "variables.json"), "--quiet"], project, scratch=tmp)
            if not target.is_file() or not target.stat().st_size:
                raise MotionError("HyperFrames finished without making a {}.".format("picture" if still is not None else "video"))
        found = strip = None
        if checks is not None and still is None and fmt != "gif":   # Task 62: after the lock: the page measured, the frames read
            try:
                info = await media.probe(target)
            except (media.MediaError, OSError):
                info = None
            if info:
                found, strip = await _checked_whole(project, target, info["width"], info["height"], info["seconds"], checks,
                                                    node, tmp, strip_to=target)
    made = await media.probe(target)
    return {"seconds": 0.0 if still is not None else made["seconds"], "width": made["width"], "height": made["height"],
            **({"file": target} if target != asked else {}), **({"alpha": True} if fmt == "webm" else {}),
            **({"notes": notes} if notes else {}), **({"checks": found} if found is not None else {}),
            **({"strip": strip} if strip else {})}


# Findings of HyperFrames' check that say nothing about the picture: ids for its own editor, and the like.
QUIET_FINDINGS = {"studio_missing_editable_id", "nested_structure_needs_subcomposition"}


async def _lint(project, node):
    """HyperFrames' check of a page: raises MotionError with its errors, so the page can be fixed; returns its warnings."""
    output = await _run([node_path(node), str(CLI), "lint", str(project), "--json"], project, check=False, scratch=project.parent)
    try:
        found = json.loads(output[output.index("{"):output.rindex("}") + 1])
    except ValueError:
        return []   # a check that could not be read is no reason to refuse the render
    said = lambda f: "{}{}".format(f.get("message", ""), " ({})".format(f["fixHint"]) if f.get("fixHint") else "")[:400]
    errors = [said(f) for f in found.get("findings", []) if f.get("severity") == "error"]
    if errors:
        raise MotionError("HyperFrames' check found {} problem{} in the page: {}".format(
            len(errors), "" if len(errors) == 1 else "s", " · ".join(errors[:8])))
    return [said(f) for f in found.get("findings", []) if f.get("severity") == "warning" and f.get("code") not in QUIET_FINDINGS][:8]


@contextlib.contextmanager
def _kept_only_if_made(*lists):
    """The files a render writes outside its temporary folder (lists of paths, which may grow as it goes) taken away
    again when it fails or is stopped part way: a half-written video is not left in the user's folder."""
    try:
        yield
    except BaseException:
        for path in {p for paths in lists for p in paths}:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
        raise


GPU_STEPS = ("render", "snapshot", "check")   # the HyperFrames steps that take --browser-gpu
HF_STEPS = ("render", "snapshot", "check", "lint", "timeline")   # the steps that read a project's pages
TIMELINE_EDITS = ("move", "trim", "split", "set")   # HyperFrames' timeline edits (retouch.py): no Chrome, no queue
GPU_MARKS = re.compile(r"data-requires-webgpu|navigator\.gpu\b")


_GPU = set()   # staged projects (their resolved folders) whose pinned library files use WebGPU (_stage)


_GPU_ITEM = {}   # (item name, its files' stamp) -> whether its own pinned files use WebGPU


def item_uses_gpu(item):
    """Whether a library item's own pinned files (in the library, never a staged copy) use WebGPU: data-requires-webgpu
    or navigator.gpu in its .html or .js. Read once per version of its files."""
    stamp = tuple((str(f["source"]), f["source"].stat().st_mtime_ns if f["source"].is_file() else 0) for f in item["files"])
    key = (item["name"], stamp)
    if key not in _GPU_ITEM:
        found = False
        for f in item["files"]:
            if Path(f["source"]).suffix.lower() in (".html", ".js", ".mjs") and Path(f["source"]).is_file():
                try:
                    if GPU_MARKS.search(Path(f["source"]).read_text(encoding="utf-8", errors="replace")):
                        found = True
                        break
                except OSError:
                    continue
        _GPU_ITEM[key] = found
    return _GPU_ITEM[key]


def gpu_items(project, approved, any_item=False):
    """Whether a staged project holds a library item's WebGPU file as the library pins it: an item it mounts whose own
    file uses WebGPU (data-requires-webgpu or navigator.gpu, read in the library: item_uses_gpu) and was copied into the
    project with its pinned SHA-256 (`approved`, from library.stage_items). Neither a staged copy's words (motion_use
    texts, the writer's pages) nor a name in library.json alone ever turns the graphics card on."""
    items = library.catalogue()
    for name in list(library.project_items(project)["items"])[:library.ITEMS_MOST]:
        item = items.get(name)
        if item is None or not (any_item or library.stageable(item)):
            continue
        for f in item["files"]:
            if f["target"] in approved and Path(f["source"]).suffix.lower() in (".html", ".js", ".mjs") and _file_gpu(f["source"]):
                return True
    return False


def _file_gpu(source):
    """Whether one of the library's own files uses WebGPU (read once per version of the file)."""
    path = Path(source)
    key = (str(path), path.stat().st_mtime_ns if path.is_file() else 0)
    if key not in _GPU_ITEM:
        try:
            _GPU_ITEM[key] = bool(GPU_MARKS.search(path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            _GPU_ITEM[key] = False
    return _GPU_ITEM[key]


GPU_PROBE = Path(__file__).with_name("gpu_probe.mjs")
GPU_PROBE_KEEP = 600          # seconds a probe's answer is kept
GPU_MISSING = ("This item draws with the graphics card (WebGPU), and Chrome found no WebGPU device on this machine just "
               "now ({}). Choose an item that doesn't need the graphics card, or try again later.")
_gpu_seen = {"at": 0.0, "ok": None, "said": ""}


def _headless_shell():
    """HyperFrames' own Chrome (chrome-headless-shell, put in place by `browser ensure`), or None."""
    said = os.environ.get("HYPERFRAMES_BROWSER_PATH")
    if said and Path(said).is_file():
        return Path(said)
    found = sorted(Path.home().glob(".cache/hyperframes/chrome/chrome-headless-shell/*/chrome-headless-shell-*/chrome-headless-shell*"))
    return next((p for p in reversed(found) if p.is_file() and p.suffix in ("", ".exe")), None)


async def _probe_gpu(node=""):
    """(ok, what was found): one Chrome, launched as for a WebGPU item, asked for a WebGPU adapter (gpu_probe.mjs). It
    takes its turn in the machine's queue like any HyperFrames step."""
    chrome = _headless_shell()
    if chrome is None:
        return False, "HyperFrames' Chrome isn't installed"
    node = node_path(node)
    if not node:
        return False, "Node.js isn't installed"
    async with hfqueue.turn("gpu probe"):
        process = await asyncio.create_subprocess_exec(node, str(GPU_PROBE), str(MOTION_DIR / "package.json"), str(chrome),
                                                       stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.STDOUT, **own_group())
        tied = hfqueue.bind(process.pid)
        try:
            output, _ = await asyncio.wait_for(process.communicate(), 90)
        except asyncio.TimeoutError:
            await stop(process)
            return False, "Chrome didn't answer"
        finally:
            tied.close()
    try:
        found = json.loads(output.decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, "the probe didn't answer"
    return bool(found.get("ok")), str(found.get("adapter") or found.get("said") or "")[:200]


async def gpu_ready(node=""):
    """(ok, what): whether a WebGPU item can render here now, asked at most every GPU_PROBE_KEEP seconds."""
    if _gpu_seen["ok"] is None or time.monotonic() - _gpu_seen["at"] > GPU_PROBE_KEEP:
        ok, said = await _probe_gpu(node)
        _gpu_seen.update(at=time.monotonic(), ok=ok, said=said)
    return _gpu_seen["ok"], _gpu_seen["said"]


BLANK_SPREAD = 0.5   # a frame whose pixels spread less than this (standard deviation, 0-255)...
BLANK_EDGE = 6       # ...and whose strongest edge is weaker than this is empty: one flat colour, nothing drawn


async def _blank_output(command):
    """Whether a whole GPU render (render, not a range, not stills) came out blank: frames near its start, middle and
    end, each one flat colour with no edge at all (a WebGPU item that found no device draws nothing). Sparse particles,
    a dark title card or a slow fade still have edges somewhere and pass. Cheap: small frames."""
    from PIL import Image, ImageFilter, ImageStat
    if len(command) < 3 or command[2] != "render" or "--output" not in command or "--end" in command:
        return False
    out = Path(command[command.index("--output") + 1])
    if not (out.is_file() and out.suffix.lower() in (".mp4", ".webm", ".mov")):
        return False
    length = (await media.probe(out))["seconds"]
    with tempfile.TemporaryDirectory() as tmp:
        frames = []
        for n, at in enumerate((0.05, 0.5, 0.95)):
            frame = Path(tmp) / "f{}.png".format(n)
            try:
                if await media.frame_at(out, length * at, frame, width=160):
                    frames.append(frame)
            except (media.MediaError, OSError):
                continue
        if len(frames) < 3:
            return False   # not sure: never call a film blank on less
        for path in frames:
            try:
                with Image.open(path) as im:
                    grey = im.convert("L")
                    if max(ImageStat.Stat(im.convert("RGB")).stddev) >= BLANK_SPREAD or \
                            grey.filter(ImageFilter.FIND_EDGES).getextrema()[1] >= BLANK_EDGE:
                        return False
            except OSError:
                return False
    return True


def wants_gpu(project):
    """Whether HyperFrames' steps on this staged project run Chrome on the graphics card (PRODUCER_BROWSER_GPU_MODE=
    hardware and --browser-gpu: ANGLE on D3D11, Chrome's own WebGPU): only a project _stage marked (gpu_items). Its
    page's rules are the same either way: its policy, its checks, no network."""
    try:
        return str(Path(str(project)).resolve()) in _GPU
    except OSError:
        return False


# HyperFrames' Node reaches nothing: its downloads (a Google Font, a CDN script) go to a port where nothing listens.
DEAD_PROXY = {"HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
              "http_proxy": "http://127.0.0.1:9", "NODE_USE_ENV_PROXY": "1", "NO_PROXY": "localhost,127.0.0.1,::1",
              "no_proxy": "localhost,127.0.0.1,::1"}


CAPTURE_ENV = ("HYPERFRAMES_CAPTURE_PROXY", "HYPERFRAMES_CAPTURE_DEADLINE_MS")   # the only variables a step may be given


async def _run(command, folder, check=True, timeout=RENDER_TIMEOUT, scratch=None, extra_env=None, queued=True, remote=None):
    """Run HyperFrames and return what it said. check: a failure raises MotionError with its last words. scratch: the
    render's own temporary folder, where Chrome's profile and HyperFrames' other temporary files go (TEMP), so they
    go with it; Chrome left them in the system's temporary folder, one profile for every render. extra_env: a capture's
    filtering proxy and deadline (capture.py), only the names in CAPTURE_ENV. queued: False only for HyperFrames'
    timeline edits (TIMELINE_EDITS: move, trim, split, set), which start no Chrome and take a fraction of a second, so a
    small change never waits for someone's whole render; everything else takes its turn in the machine's queue.
    A render stopped (its time up, its job cancelled) is stopped with everything it started: Chrome and ffmpeg too.
    remote: {"approved": the library files _stage approved} for an ordinary render (a project film, a scene of one, an
    export) that may go to the second render machine (render_machines.py) when the edit lane gave its job that
    machine; WebGPU never goes, and whatever goes wrong there, it renders here."""
    env = dict({k: v for k, v in os.environ.items() if not PRIVATE_ENV.search(k)},
               HYPERFRAMES_FFMPEG_PATH=media.ffmpeg_path(), HYPERFRAMES_FFPROBE_PATH=str(_ffprobe()),
               # Nothing is sent anywhere, installed or fetched while rendering: the fonts a page names are put in the
               # page from local copies (fonts.py), and every download of HyperFrames' Node goes to a dead proxy (DEAD_PROXY),
               # so a family that isn't here falls back to HyperFrames' bundled fonts instead of reaching Google.
               HYPERFRAMES_NO_TELEMETRY="1", DO_NOT_TRACK="1", HYPERFRAMES_NO_UPDATE_CHECK="1", HYPERFRAMES_NO_FEEDBACK="1",
               HYPERFRAMES_SKIP_SKILLS="1", HYPERFRAMES_NO_AUTO_INSTALL="1", HYPERFRAMES_FONT_CACHE_DIR=str(FONT_CACHE),
               **DEAD_PROXY)
    for key, value in (extra_env or {}).items():
        if key not in CAPTURE_ENV:
            raise MotionError("A HyperFrames step takes no setting called {}.".format(key))
        env[key] = str(value)
    if len(command) > 3 and command[2] in HF_STEPS and (Path(str(command[3])) / "index.html").is_file():
        offline_check(Path(str(command[3])))   # nothing is downloaded during a user's render
    gpu = len(command) > 3 and command[2] in GPU_STEPS and wants_gpu(command[3])
    if gpu:   # WebGPU: Chrome on the graphics card, when it has a WebGPU device now; never a blank render without one
        ok, said = await gpu_ready()
        if not ok:
            raise MotionError(GPU_MISSING.format(said or "no adapter"))
        env["PRODUCER_BROWSER_GPU_MODE"] = "hardware"
        command = [*command, "--browser-gpu"]   # (the option wins over its own auto-detect, which picks software here)
    if remote is not None and not gpu and len(command) > 3 and command[2] == "render":
        from . import render_machines
        said = await render_machines.offload(command, folder, timeout, scratch, remote.get("approved") or set())
        if said is not None:   # rendered on the other machine, its result checked and in place
            return said
        async with _one_at_a_time:   # rendered here after all: like any of this machine's renders, one at a time
            return await _run(command, folder, check, timeout, scratch, extra_env, queued)
    if scratch is not None:
        temp = Path(scratch) / "temp"
        temp.mkdir(parents=True, exist_ok=True)
        env.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    step = " ".join(str(part) for part in command[2:4]) or "hyperframes"   # "render C:\...\project"
    if not queued and not (len(command) > 3 and command[2] == "timeline" and command[3] in TIMELINE_EDITS):
        raise MotionError("Only a timeline edit runs outside the queue.")
    try:
        async with hfqueue.turn(step) if queued else contextlib.nullcontext():   # one HyperFrames step at a time on this machine, for every copy of the studio
            process = await asyncio.create_subprocess_exec(*command, cwd=str(folder), env=env, stdin=asyncio.subprocess.DEVNULL,
                                                           stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, **own_group())
            tied = hfqueue.bind(process.pid)   # node, Chrome and ffmpeg end with the turn, or with the studio if it dies
            try:
                output, _ = await asyncio.wait_for(process.communicate(), timeout)
            except asyncio.CancelledError:   # the job this was for was cancelled
                await stop(process)
                raise
            except asyncio.TimeoutError:
                await stop(process)
                raise MotionError("The render took longer than {} minutes and was stopped.".format(timeout // 60))
            finally:
                tied.close()
    except hfqueue.QueueBusy as error:
        raise MotionError(str(error))
    text = output.decode("utf-8", "replace")
    if gpu and process.returncode and re.search(r"WebGPU|No available adapters", text):
        raise MotionError(GPU_MISSING.format("its render found none"))
    if gpu and not process.returncode and await _blank_output(command):   # (the probe's own answer is kept)
        raise MotionError(GPU_MISSING.format("what it drew came out blank"))
    if check and process.returncode:
        lines = [line for line in text.splitlines() if line.strip()]
        raise MotionError("HyperFrames could not render this: {}".format(" ".join(lines[-3:])[-400:] or "no message"))
    return text


# ---------------------------------------------------------------- pages written whole (the agent's own compositions)

PAGE_MOST = 256_000                 # characters of one page
PAGE_SECONDS = (0.1, 90.0)
PAGE_FPS = (24, 25, 30, 50, 60)
PAGE_SIDE = (16, 3840)              # pixels, either side
PIXELS_MOST = 2_600_000_000         # frames x width x height in one render (about 41 s at 1080x1920 and 30 fps)...
VIDEO_SHARE = 3                     # ...and a third of that when the page plays a video: each of its frames is decoded too
PAGE_FORMATS = {"mp4": ".mp4", "webm": ".webm", "gif": ".gif", "png": ".png"}
MEDIA_MOST = 10
GSAP_DIST = MOTION_DIR / "node_modules" / "gsap" / "dist"
FONT_CACHE = MOTION_DIR / ".fonts"  # HyperFrames' own font cache (its compressions); it fetches nothing now (DEAD_PROXY)
FONT_SITES = ("fonts.googleapis.com", "fonts.gstatic.com")   # a link here is a font of fonts.py, put in locally, or refused
MEDIA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,60}\.[A-Za-z0-9]{2,5}$")
# GSAP and its plugins, as a page names them on a CDN: loaded from the copy installed here instead.
GSAP_LINK = re.compile(r"^(?:https?:)?//(?:cdn\.jsdelivr\.net/npm|unpkg\.com|cdnjs\.cloudflare\.com/ajax/libs)/gsap(?:@[\w.-]+)?/"
                       r"(?:[\w.-]+/)?(?:dist/)?(\w+?)(?:\.min)?\.js$", re.IGNORECASE)
SCRIPT_SRC = re.compile(r"""<script\b[^<>]*?\bsrc\s*=\s*(["'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
# (Not data-var-src and the like: HyperFrames' variable bindings name a variable, not a file. data-composition-src is a file.)
# Read in linear time: a quoted url() stops at its own quote, an unquoted one at its ")" or the next "url(", so a page of
# "url(url(url(..." with no ")" is read once, not once a "url(". (A link the patterns miss is still never fetched: the
# page's policy allows no site, and web_links reads the staged project again.)
LINKS = re.compile(r"""(?:(?<![\w-])(?:src|href|poster|srcset|data|action|background|xlink:href)|\bdata-composition-src)\s*=\s*(["'])(.*?)\1|"""
                   r"""url\(\s*(?:"([^"]*)"|'([^']*)'|((?:(?!url\()[^)])*?))\s*\)|@import\s+(["'])(.*?)\6""", re.IGNORECASE | re.DOTALL)


def link_value(found):
    """The link a LINKS match names, however it was written."""
    return next(v for v in (found.group(2), found.group(3), found.group(4), found.group(5), found.group(7)) if v is not None)


# What a page may not have: a frame of another page, a way to reach the web from its script, a path off its folder.
BARRED = [(re.compile(r"<\s*(iframe|frame|object|embed|base|portal)\b", re.IGNORECASE), "a <{}> element"),
          # (each read up to the next "<meta" or "import" at most: linear on a page of "<meta x <meta x ...")
          (re.compile(r"<meta\b(?:(?!<meta\b)[^>])*http-equiv", re.IGNORECASE), "a <meta http-equiv>"),
          (re.compile(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|Worker|SharedWorker|"
                      r"RTCPeerConnection)\("), "{}() (a page reaches nothing; give it its media instead)"),
          (re.compile(r"\bimport\s*\(|\bimport\s+[\w{*](?:(?!\bimport\b)[^;\n])*\bfrom\b"), "a script import (put the code inline)"),
          (re.compile(r"\bfile:/|\.\.[\\/]|(?<![\w])[A-Za-z]:[\\/]", re.IGNORECASE), "a path to a file off the page's folder")]


# What a page the agent wrote may load once it is checked, said to Chrome too (a Content-Security-Policy, put first in its
# head): its own folder (HyperFrames serves it from localhost), data: and blob:; nothing on the web, fonts neither
# (the fonts it names are local copies, fonts.py). The checks above
# read the page's words; a script that builds a link from pieces gets past them, not past this. (A top-level
# navigation is not something a policy stops: see docs/motion.md.)
POLICY = ("default-src 'self' data: blob: 'unsafe-inline' 'unsafe-eval'; "
          "style-src 'self' data: blob: 'unsafe-inline'; "
          "font-src 'self' data: blob:; "
          "form-action 'none'; base-uri 'self'; object-src 'none'")
HEAD = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
TAG_OPEN = re.compile(r"<")
ROOT_MAIN = re.compile(r"\bdata-composition-id\s*=\s*([\"'])main\1", re.IGNORECASE)
ROOT_ANY = re.compile(r"\bdata-composition-id\s*=\s*[\"'][^\"']+[\"']", re.IGNORECASE)


SEAL = '<meta http-equiv="Content-Security-Policy" content="{}">'.format(POLICY)


def sealed(page):
    """A checked page with POLICY first in its head (or first of all, when it has no head)."""
    return brands.first_in_head(page, SEAL)


def gsap_files():
    """The GSAP files a page may load by name (gsap.min.js, SplitText.min.js, DrawSVGPlugin.min.js...)."""
    return {p.name for p in GSAP_DIST.glob("*.min.js")} if GSAP_DIST.is_dir() else set()


def check_page(page, width, height, seconds, media_names=()):
    """A page the agent wrote, checked before it is rendered, as it will be rendered: GSAP named on a CDN is loaded from
    the copy here. Raises MotionError with everything wrong at once. media_names: the files given with it (bg.mp4)."""
    if not isinstance(page, str) or not page.strip():
        raise MotionError("The page is empty: write the whole HTML document.")
    if len(page) > PAGE_MOST:
        raise MotionError("The page is {:,} characters; it may have {:,}. Load pictures as media, not inlined.".format(len(page), PAGE_MOST))
    problems = []
    # the root's tag, found in linear time (sound.tags: "<a x <a x ..." with no ">" is read once, not once a "<")
    root = next((tag for _, tag in sound.tags(page, TAG_OPEN) if ROOT_MAIN.search(tag)), None)
    if not root:
        problems.append('no root element with data-composition-id="main"')
    else:
        said = {k.lower(): v for k, v in re.findall(r"\b(data-width|data-height|data-duration)\s*=\s*[\"']([^\"']*)[\"']", root, re.IGNORECASE)}
        for key, wanted in (("data-width", width), ("data-height", height), ("data-duration", seconds)):
            try:
                if abs(float(said.get(key, "nan")) - float(wanted)) > 0.001:
                    raise ValueError
            except ValueError:
                problems.append('the root\'s {} must be "{:g}"'.format(key, wanted))
    if not re.search(r"__timelines\s*\[\s*[\"']main[\"']\s*\]\s*=", page):
        problems.append('no timeline: drive all motion from one paused GSAP timeline set as window.__timelines["main"]')
    for pattern, what in BARRED:
        for found in dict.fromkeys(m.group(1) if m.groups() else m.group(0) for m in pattern.finditer(page)):
            problems.append(what.format(found))
    allowed = gsap_files() | set(media_names) | {"Archivo.woff2"}

    def local(src):
        linked = GSAP_LINK.match(src.strip())
        if linked:
            name = next((n for n in gsap_files() if n.lower() == linked.group(1).lower() + ".min.js"), None)
            if name:
                return name
            problems.append("{} is not one of GSAP's files".format(src[:120]))
        return src

    page = SCRIPT_SRC.sub(lambda m: m.group(0).replace(m.group(2), local(m.group(2))), page)
    for found in LINKS.finditer(fonts.without_hints(page)):   # a preconnect to a font host: stage() takes it out
        value = link_value(found).strip()
        value = value.split(",")[0].split()[0] if value and found.group(0).lower().startswith("srcset") else value
        if not value or value.startswith(("#", "data:", "blob:")) or value.lower().startswith("javascript:void"):
            continue
        site = re.match(r"^(?:https?:)?//([^/?#]+)", value, re.IGNORECASE)
        if value.startswith("\\\\"):   # a share on another machine
            problems.append("{} is a path to a file off the page's folder".format(value[:120]))
        elif site:
            if site.group(1).lower() not in FONT_SITES:
                problems.append("{} is on the web: give the file as media and name it by its file name".format(value[:120]))
            elif fonts.link_problem(value):   # a Google Fonts link stands for local copies of its families, or is refused
                problems.append(fonts.link_problem(value))
        elif re.match(r"^[a-z][\w+.-]*:", value, re.IGNORECASE) or value not in allowed:
            problems.append("{} is not one of the media given ({})".format(value[:120], ", ".join(sorted(media_names)) or "none"))
    problems += sound.check(page)   # a broken effects chain or lane makes the whole mix fail: said here, before the render
    problems += looks.check(page, luts=set(media_names))   # grades (a LUT only as a file given), rates, motion blur's tier
    if problems:
        raise MotionError("The page can't be rendered: {}.".format("; ".join(dict.fromkeys(problems))))
    return page


def page_budget(page, width, height, seconds, fps):
    """Raises MotionError when a page is more than one render can hold."""
    most = PIXELS_MOST // (VIDEO_SHARE if re.search(r"<\s*video\b", page, re.IGNORECASE) else 1)
    if width * height * seconds * fps > most:
        raise MotionError("That is too much for one render: {:.0f} s at {}x{} and {} fps{} holds at most {:.0f} s. Split it into "
                          "scenes and join them.".format(seconds, width, height, fps, " with a video in it" if most < PIXELS_MOST else "",
                                                        most / (width * height * fps)))


async def render_page(page, width, height, seconds, target, fps=30, fmt="mp4", media_files=None, node="", work_dir=None, brand=None,
                      checks=None):
    """Render a page the agent wrote whole to `target`: a video (mp4; webm, see-through; gif) or, with fmt "png", one
    picture of its last moment. media_files: {name: path} of the pictures, clips and sounds it plays, copied in beside it
    under those names. The page is checked first (check_page, then HyperFrames' own check).

    Returns {"seconds", "width", "height"}, "file" when it was written elsewhere than `target`, and "notes"."""
    ready = status(node)
    if not ready["ready"]:
        raise MotionError(ready["detail"])
    media_files = dict(media_files or {})
    page = await asyncio.to_thread(check_page, page, width, height, seconds, media_files)   # never on the event loop
    if fmt != "png":
        page_budget(page, width, height, seconds, fps)

    def fill(project):
        (project / "index.html").write_text(page, encoding="utf-8")
        library.stage_devanagari(project, page)   # Hindi and Marathi fonts by name, and hfSplit, from the local copies
        fonts.stage(project)   # every other font it names, from local copies (fonts.py)
        brands.stage(project, brand)   # the module's brand (brand.py)
        index = project / "index.html"
        index.write_text(sealed(index.read_text(encoding="utf-8")), encoding="utf-8")   # the policy first in its head
        for name in gsap_files():
            if re.search(r"[\"'/]" + re.escape(name) + r"[\"']", page):
                shutil.copy(GSAP_DIST / name, project / name)
        for name, path in media_files.items():
            shutil.copy(path, project / name)

    still = max(0.0, seconds - 1.0 / fps) if fmt == "png" else None
    return await _produce(fill, {}, target, fps, "Page", node, work_dir, fmt="mp4" if fmt == "png" else fmt, still=still, lint=True,
                          checks=checks)


# ---------------------------------------------------------------- projects written file by file (pages.py)

SPAN_FPS = (24, 25, 30, 60)            # frame rates HyperFrames renders part of a film at (--start/--end)
KEYFRAMES = 1                          # seconds: a film's keyframe at least this often, so one changed scene is re-rendered
                                       # with at most this much of its neighbours on each side (retouch.update)
PROJECT_PIXELS_MOST = 14_000_000_000   # frames x width x height in one project render: about 60 s of 1080x1920 at 60 fps
PROJECT_TIMEOUT = 2400                 # seconds a project's render may take
CHECK_TIMEOUT = 300
STILLS_MOST = 12
RUNTIME = MOTION_DIR / "node_modules" / "hyperframes" / "dist" / "hyperframe.runtime.iife.js"   # put in a page to measure it (Task 62)
SKILLS_DIR = MOTION_DIR / "node_modules" / "hyperframes" / "dist" / "skills"   # HyperFrames' own guides (Apache-2.0)
SFX_DIR = SKILLS_DIR / "media-use" / "audio" / "assets" / "sfx"               # its sound effects (Pixabay licence)
THREE_DIR = MOTION_DIR / "node_modules" / "three"
LOTTIE_DIR = MOTION_DIR / "node_modules" / "lottie-web" / "build" / "player"
CDN = r"(?:https?:)?//(?:cdn\.jsdelivr\.net/npm|unpkg\.com|cdnjs\.cloudflare\.com/ajax/libs)/"
# The libraries a project may name on a CDN, loaded from the copies here: (pattern, where its copy is in lib/).
LIBRARIES = [(re.compile(CDN + r"gsap(?:@[\w.-]+)?/(?:[\w.-]+/)?(?:dist/)?(\w+?)(?:\.min)?\.js", re.IGNORECASE),
              lambda m: "lib/gsap/{}.min.js".format(m.group(1))),
             (re.compile(CDN + r"three(?:@[\w.-]+)?/build/([\w.-]+\.js)", re.IGNORECASE), lambda m: "./lib/three/build/" + m.group(1)),
             (re.compile(CDN + r"three(?:@[\w.-]+)?/examples/jsm/([\w./-]+\.js)", re.IGNORECASE),
              lambda m: "./lib/three/examples/jsm/" + m.group(1)),
             (re.compile(CDN + r"lottie-web(?:@[\w.-]+)?/(?:build/player/)?(lottie[\w.]*\.js)", re.IGNORECASE),
              lambda m: "lib/lottie/" + m.group(1))]
BARE_GSAP = re.compile(r"""(\bsrc\s*=\s*["'])(?:\./)?(\w+\.min\.js)(["'])""")
IMPORT = re.compile(r"""\bimport\s*\(\s*["']([^"']+)["']|\bfrom\s*["']([^"']+)["']|\bimport\s+["']([^"']+)["']""")
IMPORT_MAP = ('<script type="importmap">{"imports": {"three": "./lib/three/build/three.module.js", '
              '"three/addons/": "./lib/three/examples/jsm/"}}</script>')
TEXT_FILES = {".html", ".css", ".js", ".mjs", ".svg", ".json"}


def sound_effects():
    """The sound effects a project may play by name (assets/sfx/whoosh.mp3)."""
    return sorted(p.name for p in SFX_DIR.glob("*.mp3")) if SFX_DIR.is_dir() else []


def _stage(project, media_files, place=shutil.copy, any_item=False, brand=None):
    """Make a copy of a project renderable here: its media in assets/, the sound effects in assets/sfx/, the libraries
    it names in lib/ (from the copies installed here), and its CDN links pointed at them. place(source, target) puts a
    medium in (a copy; a hard link for a look at a film that renders nothing, layers.plan). The library items it mounts
    (library.json) come in too, from the fetched library: the paths copied with their pinned SHA-256 are remembered as
    approved for check_project (they may fetch() their own files). Returns that set."""
    approved = library.stage_items(project, any_item=any_item)
    _APPROVED[str(project.resolve())] = approved
    if len(_GPU) > 500:   # staged copies are temporary folders: forget old ones
        _GPU.clear()
    if gpu_items(project, approved, any_item):
        _GPU.add(str(project.resolve()))
    else:
        _GPU.discard(str(project.resolve()))
    assets = project / "assets"
    assets.mkdir(exist_ok=True)
    for name, path in (media_files or {}).items():
        if Path(name).suffix.lower() == ".glb":   # a 3D model: checked again as it goes in (nothing it names outside itself)
            try:
                glb.check_file(path)
            except glb.GlbError as error:
                raise MotionError("The 3D model {} can't be used: {}.".format(name, error))
        place(path, assets / name)
    if SFX_DIR.is_dir():
        shutil.copytree(SFX_DIR, assets / "sfx", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.md", "*.json"))
    brands.stage(project, brand)   # the module's brand: its colours, own fonts and logo (brand.py)
    localise(project)
    return approved


def localise(project):
    """Every library link of a staged project (its pages, its scenes in compositions/, the library items' files) pointed
    at the copies installed here and those copies put in lib/: GSAP, Three.js and Lottie as named on a CDN, the pinned
    versions the library items name, the Devanagari fonts and hfSplit. Nothing is then fetched while it renders (and
    HyperFrames, which downloads a page's CDN scripts itself when it compiles it, finds none). Safe to run again."""
    vendored = set()
    words = ""
    for path in project.rglob("*"):
        if path.is_file() and _installed_copy(project, path):
            continue   # a copy localise put in lib/ itself: never rewritten
        if path.is_file() and path.suffix.lower() in TEXT_FILES:
            text = path.read_text(encoding="utf-8", errors="replace")
            text, used = library.rewrite_vendored(text)   # first: a pinned version is never swapped for ours
            vendored |= used
            for pattern, local in LIBRARIES:
                text = pattern.sub(local, text)
            text = BARE_GSAP.sub(lambda m: m.group(1) + "lib/gsap/" + m.group(2) + m.group(3)
                                 if (GSAP_DIST / m.group(2)).is_file() else m.group(0), text)
            path.write_text(text, encoding="utf-8")
            words += text
    if GSAP_DIST.is_dir():
        shutil.copytree(GSAP_DIST, project / "lib" / "gsap", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.map", "*.cjs"))
    library.stage_vendor(project, vendored)
    pinned_three = library.three_version(vendored)
    if pinned_three:   # "three" and "three/addons/..." resolve to the version the item named, not ours
        index = project / "index.html"
        page = index.read_text(encoding="utf-8") if index.is_file() else ""
        if "importmap" not in page:
            mapped = IMPORT_MAP.replace("./lib/three/", "./lib/{}/".format(pinned_three))
            index.write_text(re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + "\n" + mapped, page, count=1, flags=re.IGNORECASE),
                             encoding="utf-8")
    library.stage_devanagari(project, words)
    fonts.stage(project)   # the fonts the pages name, from local copies; Google Fonts links to them taken out
    if "three" in words and THREE_DIR.is_dir() and not pinned_three:
        shutil.copytree(THREE_DIR / "build", project / "lib" / "three" / "build", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.cjs"))
        if "addons" in words or "examples/jsm" in words:
            shutil.copytree(THREE_DIR / "examples" / "jsm", project / "lib" / "three" / "examples" / "jsm", dirs_exist_ok=True)
        index = project / "index.html"
        page = index.read_text(encoding="utf-8") if index.is_file() else ""
        if re.search(r"""from\s*["']three""", words) and "importmap" not in page:   # "three" and "three/addons/..." resolve here
            index.write_text(re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + "\n" + IMPORT_MAP, page, count=1, flags=re.IGNORECASE),
                             encoding="utf-8")
    if "lottie" in words and LOTTIE_DIR.is_dir():
        shutil.copytree(LOTTIE_DIR, project / "lib" / "lottie", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.d.ts", "cjs", "esm"))


def _installed_copy(project, path):
    """Whether a file is one of the copies localise puts in lib/ (GSAP, Three.js, Lottie, a pinned package, the
    Devanagari styles and hfSplit), not a file of the project or of a library item (an item may keep one in lib/)."""
    parts = path.relative_to(project).parts
    return len(parts) > 1 and parts[0] == "lib" and (parts[1] in ("gsap", "three", "lottie", "devanagari.css", "hf-split.js")
                                                     or "@" in parts[1])


# What a staged page may not name before HyperFrames sees it: a script, a style, a font, a picture, a clip or a module on
# the web. (A Google Fonts link to families of fonts.py is replaced by their local copies first, in localise.)
WEB_ATTR = re.compile(r"""<\s*([a-zA-Z][\w-]*)\b[^>]*?(?<![\w-])(src|href|xlink:href|poster|data|srcset)\s*=\s*(["'])\s*"""
                      r"""((?:https?:)?//[^"'\s>]+)""", re.IGNORECASE)
WEB_IMPORT = re.compile(r"""\bimport\s*(?:\(\s*|[\w{}*\s,]+\bfrom\s*)?["']((?:https?:)?//[^"']+)["']|"""
                        r"""@import\s+(?:url\()?\s*["']?((?:https?:)?//[^"')\s]+)|url\(\s*["']?((?:https?:)?//[^"')\s]+)""",
                        re.IGNORECASE)


def _host(url):
    found = re.match(r"^(?:https?:)?//([^/?#:]+)", url, re.IGNORECASE)
    return found.group(1).lower() if found else ""


def web_links(project):
    """[(file, link)] of what a staged project's own pages, scenes and styles still name on the web (lib/ is the
    copies installed here, and a library script's own strings are not links): a script, style, picture, clip, module,
    frame or font (a Google Fonts link fonts.stage could put in locally is gone by then)."""
    found = []
    for path in sorted(Path(project).rglob("*")):
        if not path.is_file() or _installed_copy(project, path) or path.suffix.lower() not in (".html", ".css", ".svg", ".mjs"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(project).as_posix()
        for m in WEB_ATTR.finditer(text):
            tag, url = m.group(1).lower(), m.group(4)
            if tag == "a" or tag == "meta":
                continue
            found.append((rel, url))
        for m in WEB_IMPORT.finditer(text):
            found.append((rel, next(u for u in m.groups() if u)))
    return list(dict.fromkeys(found))


def offline_check(project):
    """Before any HyperFrames step on a staged project: what it names on the web is pointed at the copies here
    (localise), and anything left is refused with what and where. Raises MotionError."""
    if not web_links(project):
        return
    localise(project)
    left = web_links(project)
    if left:
        said = [fonts.link_problem(url) or "{} in {}".format(url[:100], rel) if _host(url) in FONT_SITES else "{} in {}".format(url[:100], rel)
                for rel, url in left[:6]]
        raise MotionError("The film can't be rendered: it would load from the web while it renders, which the studio never "
                          "does: {}. Give the file as media, or use a library or a font the studio has.".format("; ".join(dict.fromkeys(said))))


_APPROVED = {}   # a staged project's folder -> the library files in it copied with their pinned SHA-256 (_stage)
VARIABLE_VALUES = re.compile(r"""\bdata-variable-values\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


def variable_links(text):
    """The values given to mounted items (data-variable-values) that are a link or a path (library.link_or_path): a 3D
    item's model_url or a picture variable reaches only assets/<name>. A second guard: the page's policy (POLICY, sealed)
    is what keeps every fetch on the project's own folder, and HyperFrames' file server serves nothing above the project
    (tested 27 Dec 2026: ../, %2e%2e/, /..%2f and ..%5c forms all refused, a file inside served)."""
    found = []
    for match in VARIABLE_VALUES.finditer(text):
        try:
            values = json.loads(html_unescape(match.group(1) if match.group(1) is not None else match.group(2)))
        except (ValueError, RecursionError):
            continue
        found += [v for v in (values.values() if isinstance(values, dict) else []) if isinstance(v, str) and library.link_or_path(v)]
    return found


def check_project(project, approved=None):
    """A staged project, checked before HyperFrames sees it: what its files may reach (nothing off its folder, nothing on
    the web but fonts), and its index.html's root. Returns (width, height, seconds). Raises MotionError with every problem.
    approved: the library files copied in by _stage with their pinned SHA-256 (by default, what _stage said of this
    folder): only these may call fetch() and the like, and a library script's own strings are not read as links. The
    page's policy still keeps them on its own folder. A file anyone changed is not among them."""
    approved = _APPROVED.pop(str(project.resolve()), set()) if approved is None else set(approved)
    index = project / "index.html"
    if not index.is_file():
        raise MotionError("The project has no index.html: write the root composition first.")
    have = {p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file()}
    problems = []
    for path in sorted(project.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_FILES or path.relative_to(project).parts[0] == "lib":
            continue
        name, text = path.relative_to(project).as_posix(), path.read_text(encoding="utf-8", errors="replace")
        pinned = name in approved
        if path.suffix.lower() == ".html":
            problems += sound.check(text, name)
            problems += looks.check(text, name, luts={h.removeprefix("assets/") for h in have if h.lower().endswith(".cube")} |
                                    {h for h in have if h.lower().endswith(".cube")})
            if not pinned:   # a mount's values: media of the project, never a link or a path (the policy is the main guard)
                problems += ["{}: the value {} is a link or a path; give the file as media and use assets/<its name>".format(name, v[:100])
                             for v in variable_links(text)]
        # A pinned library file may fetch() its own files, and its comments may show paths: the policy keeps it on its folder.
        for pattern, what in (BARRED[:2] if pinned else BARRED[:3] + BARRED[4:]):   # imports are checked below
            for found in dict.fromkeys(m.group(1) if m.groups() else m.group(0) for m in pattern.finditer(text)):
                problems.append("{}: {}".format(name, what.format(found)))
        for found in IMPORT.finditer(text):
            spec = next(s for s in found.groups() if s)
            if not (spec == "three" or spec.startswith("three/addons/") or
                    (not re.match(r"^[a-z][\w+.-]*:|^/", spec, re.IGNORECASE) and ".." not in spec)):
                problems.append("{}: an import of {} (import only the libraries here and the project's own files)".format(name, spec[:100]))
        for found in ([] if pinned and path.suffix.lower() in (".js", ".mjs") else LINKS.finditer(fonts.without_hints(text))):
            value = link_value(found).strip()
            if not value or value.startswith(("#", "data:", "blob:")) or "${" in value or value.lower().startswith("javascript:void"):
                continue
            site = re.match(r"^(?:https?:)?//([^/?#]+)", value, re.IGNORECASE)
            if site:
                if site.group(1).lower() not in FONT_SITES:
                    problems.append("{}: {} is on the web; give the file as media and use assets/<its name>".format(name, value[:100]))
                elif fonts.link_problem(value):
                    problems.append("{}: {}".format(name, fonts.link_problem(value)))
                continue
            local = re.split(r"[?#]", value)[0]
            local = local[2:] if local.startswith("./") else local
            if re.match(r"^[a-z][\w+.-]*:|^/|^\\", local, re.IGNORECASE) or ".." in local:
                problems.append("{}: {} is off the project's folder".format(name, value[:100]))
            elif local and not pinned and not any(at in have or any(h.startswith(at.rstrip("/") + "/") for h in have)   # from the root, or beside
                                   for at in (local, (Path(name).parent / local).as_posix())):        # the file (a sub-composition's)
                problems.append("{}: {} is not in the project (media are assets/<name>, sound effects assets/sfx/<name>)".format(name, value[:100]))
            # (a pinned library file may name files its own script fills in: only the web and paths off the folder are refused)
    try:
        width, height, seconds = root_size(project)
    except ValueError:
        problems.append("index.html: its root needs data-width and data-height (16 to 3840 px) and data-duration (seconds, at most 180)")
        width = height = seconds = 0
    if problems:
        raise MotionError("The project can't be rendered: {}.".format("; ".join(dict.fromkeys(problems[:20]))))
    return width, height, seconds


def root_size(project):
    """(width, height, seconds) of a project's root composition (index.html), as its check reads them. Raises ValueError."""
    page = (Path(project) / "index.html").read_text(encoding="utf-8", errors="replace")
    root = next((tag for _, tag in sound.tags(page, TAG_OPEN) if ROOT_ANY.search(tag)), None)   # linear, as check_page's
    said = {k.lower(): v for k, v in re.findall(r"\b(data-width|data-height|data-duration)\s*=\s*[\"']([^\"']*)[\"']",
                                                root, re.IGNORECASE)} if root else {}
    try:
        width, height, seconds = int(float(said["data-width"])), int(float(said["data-height"])), float(said["data-duration"])
    except (KeyError, ValueError):
        raise ValueError("no root size") from None
    if not (PAGE_SIDE[0] <= width <= PAGE_SIDE[1] and PAGE_SIDE[0] <= height <= PAGE_SIDE[1] and 0 < seconds <= 180):
        raise ValueError("a root size out of bounds")
    return width, height, seconds


MEDIA_NAMED = re.compile(r"""assets/([A-Za-z0-9][\w.-]{0,120}\.[A-Za-z0-9]{2,5})\b""")


def quick_check(source, brand=None):
    """check_project of a project as it is written, before it has media (no HyperFrames, a second or so): staged in a
    copy as a render stages it, with an empty stand-in for each assets/<name> it names. Returns (width, height,
    seconds, [the media names it needs at the render]). Raises MotionError with every problem."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        project = Path(tmp) / "project"
        shutil.copytree(source, project, ignore=shutil.ignore_patterns(".hyperframes", "renders"))
        _stage(project, {}, brand=brand)
        words = "".join(p.read_text(encoding="utf-8", errors="replace") for p in project.rglob("*")
                        if p.is_file() and p.suffix.lower() in TEXT_FILES and p.relative_to(project).parts[0] != "lib")
        needed = sorted(name for name in set(MEDIA_NAMED.findall(words)) if not (project / "assets" / name).exists())
        for name in needed:
            (project / "assets" / name).touch()
        width, height, seconds = check_project(project)
    return width, height, seconds, needed


# The parts of HyperFrames' check that judge the design, not whether it runs: in an approved library item's own file
# (staged unchanged) their errors are the item's look as it was made, and come back as warnings, not faults that stop it.
DESIGN_CHECKS = {"layout", "contrast", "motion", "craft"}


async def _check(project, node, approved=(), span=None):
    """HyperFrames' whole check of a project (lint, runtime, layout, contrast, motion, craft, audio): raises
    MotionError with its errors, so they can be fixed; returns its warnings. approved: the library files staged
    unchanged (_stage); a design finding in one of them is a warning. span: (start, end): its runtime samples taken in
    that part of the film only (--range), for a scene rendered alone; its static lint stays project-wide."""
    await _run([node_path(node), str(CLI), "check", str(project), "--json",
                *(["--range", "{:.6g},{:.6g}".format(*span)] if span else [])], project.parent, check=False,
               timeout=CHECK_TIMEOUT, scratch=project.parent)
    reports = sorted((project / ".hyperframes" / "artifacts" / "checks").glob("*.json"), key=lambda p: p.stat().st_mtime)
    try:
        found = json.loads(reports[-1].read_text(encoding="utf-8")) if reports else {}
    except ValueError:
        found = {}

    def said(f):
        at = " at {:g} s".format(f["time"]) if isinstance(f.get("time"), (int, float)) and f["time"] else ""
        where = str(f.get("sourceFile") or "").replace("\\", "/")
        where = where.split("/project/", 1)[-1] if "/project/" in where else where   # the file in the project, not where it was staged
        return "{}{}: {}{}".format(where, at, f.get("message", ""), " ({})".format(f["fixHint"]) if f.get("fixHint") else "")[:420]

    def where_of(f):
        where = str(f.get("sourceFile") or "").replace("\\", "/")
        return where.split("/project/", 1)[-1] if "/project/" in where else where

    findings = []
    for part_name, part in found.items():
        for f in (part.get("findings") or []) if isinstance(part, dict) else []:
            if not isinstance(f, dict):
                continue
            if f.get("severity") == "error" and part_name in DESIGN_CHECKS and where_of(f) in approved:
                f = dict(f, severity="warning", message="(library item) {}".format(f.get("message", "")))
            findings.append(f)
    errors = [said(f) for f in findings if f.get("severity") == "error"]
    if errors:
        raise MotionError("HyperFrames' check found {} problem{}: {}".format(len(errors), "" if len(errors) == 1 else "s", " · ".join(errors[:10])))
    warnings = dict.fromkeys(said(f) for f in findings if f.get("severity") == "warning" and f.get("code") not in QUIET_FINDINGS)
    return list(warnings)[:14]   # once each: one finding is often made at every sampled moment


def project_budget(width, height, seconds, fps, has_video):
    most = PROJECT_PIXELS_MOST // (VIDEO_SHARE if has_video else 1)
    if width * height * seconds * fps > most:
        raise MotionError("That is too much for one render: {:.0f} s at {}x{} and {} fps holds at most {:.0f} s. Render the scenes "
                          "as projects of their own and join them.".format(seconds, width, height, fps, most / (width * height * fps)))


async def render_project(source, target, fps=30, fmt="mp4", media_files=None, frames=None, review=True, node="", work_dir=None,
                         any_item=False, level=True, brand=None, prepare=None, span=None, checks=None):
    """Render a project the agent wrote (pages.py) to `target`: a video (mp4; webm, see-through; gif), or with `frames`
    (seconds) one picture of each of those moments (style frames to approve before the whole is made). Before the
    render the project is checked (check_project, then HyperFrames' own check, whose errors stop it); after it, the
    review sheets HyperFrames makes of a film (its beats, the seams between scenes, the phone view) are kept to look at,
    and a video's sound is levelled to the loudness the apps play at. any_item: library items that aren't offered may be
    staged too (the item test and the samples shown to the user before an item is offered; never a user's render).
    level: a video's sound levelled to the apps' loudness (a film); False keeps a clip's own loudness (the looks ops).
    brand: the module's brand (brand.of_module), staged in. prepare(project, folder): a template row's values put in the
    staged copy (film_templates.apply); it returns the variables file the render is given (--variables-file, strict).
    span: (start, end) in seconds: only that part of the film, as an MP4 that starts at 0 (HyperFrames' --start/--end,
    for re-rendering one changed scene, retouch.py); no review sheets, no levelling. A project that draws with the
    graphics card is refused (the range pipeline is always software, it would come out blank).
    checks: the motion check's settings (motion_check.clean), or None for no checks (Task 62): the staged page measured
    after its render (stills: at their moments), a video's frames read, and a video's review strip made.

    Returns {"seconds", "width", "height", "files": [path], "each": [{"_kind", "_name"?, ...}], "notes"?, "checks"?}."""
    ready = status(node)
    if not ready["ready"]:
        raise MotionError(ready["detail"])
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    files, each, found = [], [], None
    later = None   # Task 62: what the checks look at once the render lock is let go: (video or None, still times or None)
    with (tempfile.TemporaryDirectory(dir=work_dir, ignore_cleanup_errors=True) as tmp,
          _kept_only_if_made(files, [target.with_suffix(PAGE_FORMATS[fmt])])):
        async with one_at_a_time():
            project = Path(tmp) / "project"
            shutil.copytree(source, project, ignore=shutil.ignore_patterns(".hyperframes", "renders"))
            # off the event loop: copying the media and items, and checking each 3D model again (glb.check_file)
            approved = await asyncio.to_thread(_stage, project, media_files, any_item=any_item, brand=brand)
            variables = prepare(project, Path(tmp)) if prepare else None
            if prepare:   # a row's values may pick an item's font (fonts.stage: a <style data-font-options> family)
                await asyncio.to_thread(fonts.stage, project)
            width, height, seconds = await asyncio.to_thread(check_project, project)   # never on the event loop
            ducked = await sound.apply_ducks(project)   # data-duck-under: the bed's volume lane, from the voice's own file
            for page in project.rglob("*.html"):   # checked: now sealed, for Chrome
                if page.relative_to(project).parts[0] != "lib":
                    page.write_text(sealed(page.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            if span and (fmt != "mp4" or fps not in SPAN_FPS or frames or wants_gpu(project)):
                raise MotionError("A part of this film can be rendered alone only as an MP4 at 24, 25, 30 or 60 fps, drawn without "
                                  "the graphics card.")
            if not frames:
                page = "".join(p.read_text(encoding="utf-8", errors="replace") for p in project.rglob("*.html"))
                project_budget(width, height, seconds, fps, bool(re.search(r"<\s*video\b", page, re.IGNORECASE)))
            notes = ducked + await _check(project, node, approved, span)
            if frames:
                times = sorted({round(min(max(0.0, float(t)), max(0.0, seconds - 1.0 / fps)), 3) for t in frames})[:STILLS_MOST]
                shots = Path(tmp) / "stills"
                await _run([node_path(node), str(CLI), "snapshot", str(project), "--at", ",".join("{:g}".format(t) for t in times),
                            "--no-end", "--keep", "--output", str(shots)], project.parent, timeout=CHECK_TIMEOUT, scratch=tmp)
                for at in times:
                    found = shots / "at-{:g}s.png".format(at)
                    if not found.is_file():
                        continue
                    kept = target.with_name("{}_at{:g}s.png".format(target.stem, at))
                    shutil.move(str(found), str(kept))
                    files.append(kept)
                    each.append({"_kind": "image", "_name": "Style frame · {:g} s".format(at), "at": at})
                if not files:
                    raise MotionError("HyperFrames made no stills of the project.")
                if checks is not None:
                    later = (None, [e["at"] for e in each])
            else:
                video = target.with_suffix(PAGE_FORMATS[fmt])
                await _run([node_path(node), str(CLI), "render", str(project), "--output", str(video), "--fps", str(fps),
                            *(["--format", fmt] if fmt != "mp4" else []), *(["--gif-loop", "0"] if fmt == "gif" else []),
                            *(["--variables-file", str(variables), "--strict-variables"] if variables else []),
                            *(["--start", "{:.6g}".format(span[0]), "--end", "{:.6g}".format(span[1])] if span else
                              ["--keyframe-interval", str(KEYFRAMES)] if fmt == "mp4" else []), "--quiet"],
                           project.parent, timeout=PROJECT_TIMEOUT, scratch=tmp, **remote_render(approved))
                if not video.is_file() or not video.stat().st_size:
                    raise MotionError("HyperFrames finished without making a video.")
                files.append(video)
                each.append({"_kind": "image" if fmt == "gif" else "video"})
                if checks is not None and fmt != "gif" and not span:
                    later = (video, None)
                if review and fmt != "gif" and not span:
                    sheets = Path(tmp) / "review"
                    await _run([node_path(node), str(CLI), "snapshot", str(project), "--review", "--output", str(sheets)],
                               project.parent, check=False, timeout=CHECK_TIMEOUT, scratch=tmp)
                    for sheet in sorted(sheets.glob("review-*.jpg")):
                        kept = target.with_name("{}_{}.jpg".format(target.stem, sheet.stem))
                        shutil.move(str(sheet), str(kept))
                        files.append(kept)
                        each.append({"_kind": "image", "_name": "Review sheet · " + sheet.stem.replace("review-", "").replace("-", " ")})
        if later is not None:   # Task 62: free checks, after the lock (no one's render waits on them), under one time limit
            found, made_strip = await _checked_whole(project, later[0], width, height, seconds, checks, node, tmp, later[1],
                                                     strip_to=target if later[0] is not None and review else None)
            if made_strip:   # review off: no strip, so no motion review either
                files.append(made_strip)
                each.append({"_kind": "image", "_name": "Review strip · {:g} s".format(seconds)})
    if level and fmt == "mp4" and not frames and not span and (await media.probe(files[0]))["audio"]:   # one loudness for the whole film
        levelled = files[0].with_name(files[0].stem + "_level.mp4")
        await media.level(files[0], levelled)
        levelled.replace(files[0])
    made = await media.probe(files[0])
    return {"seconds": 0.0 if frames else made["seconds"], "width": made["width"], "height": made["height"],
            "files": files, "each": each, **({"notes": notes} if notes else {}),
            **({"checks": found} if checks is not None and found is not None else {})}


CHECKS_MOST_SECONDS = 90   # the whole of a render's free checks and its strip; past it they are left out


async def _checked_whole(project, video, width, height, seconds, checks, node, work, still_times=None, strip_to=None):
    """Task 62: (checks, strip or None) of a render, all within CHECKS_MOST_SECONDS (checks.get("limit") when less: the
    piece's time left). Never fails the render: past the limit the checks say they were left out."""
    from . import motion_check
    limit = max(10.0, min(CHECKS_MOST_SECONDS, float(checks.get("limit") or CHECKS_MOST_SECONDS)))
    found, strip = None, None
    try:
        async with asyncio.timeout(limit):
            found = await _checked(project, video, width, height, seconds, checks, node, work, still_times)
            if strip_to is not None and video is not None:
                strip = await _strip(video, checks, seconds, strip_to)
    except TimeoutError:
        found = found or {"faults": [], "skipped": "not checked: the checks took longer than {:.0f} s".format(limit)}
    return found, strip


async def _strip(video, checks, seconds, target):
    """Task 62: the review strip of a video beside `target`, or None; it never fails a render."""
    from . import motion_check
    try:
        return await motion_check.strip(video, motion_check.moments(checks.get("moments"), seconds),
                                        Path(target).with_name("{}_strip.jpg".format(Path(target).stem)))
    except Exception:   # (a cancel still goes through)
        return None


async def _checked(project, video, width, height, seconds, checks, node, work, still_times=None):
    """Task 62: the motion check of a staged project after its render ({"faults", "skipped"?}); never stops a render.
    A page drawn with the graphics card is not measured (its Chrome would draw nothing)."""
    from . import motion_check
    chrome = None if wants_gpu(project) else _headless_shell()
    try:
        faults, skipped = await motion_check.run(project, video, width, height, seconds, checks, node_path(node), chrome,
                                                 RUNTIME, work, still_times, alpha=bool(video) and Path(video).suffix.lower() == ".webm")
    except Exception as error:   # a free check never fails a render that worked (a cancel still goes through)
        return {"faults": [], "skipped": "not checked: {}".format(str(error)[:160] or type(error).__name__)}
    return {"faults": faults, **({"skipped": skipped} if skipped else {})}

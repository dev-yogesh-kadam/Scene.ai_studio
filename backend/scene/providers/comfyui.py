"""ComfyUI as a provider (kind "comfyui"): the workflows saved in a ComfyUI server, each offered as one of its models.

The workflows live in backend/comfy_workflows/<kind>/<name>.json (the graph ComfyUI runs, made from the server's saved
workflow by scripts/comfy_import.mjs) with <name>.studio.json beside it (its presets: comfy/workflows.describe reads
them). A workflow is offered only while the server can run it: every node installed and every model file it names
there (problems()); the console shows why one is not (whoami's alerts).

A model of this provider is its file's name (h3_all_in_one) and its workflow id <folder>/@<name> (video/@h3_all_in_one),
as any provider's (providers/workflows.py). Its job is not a ProviderJob node: the studio builds the graph itself
(comfy/workflows.build_prompt, with the job's settings, references and seed) and start() sends that graph as it is,
in `input["graph"]`, its reference files uploaded first (upload()).

ComfyUI has no keys: the provider has one key row with no secret (added with the provider), whose "most at once" (1)
the router counts like any key's. It has no prices either: its jobs cost what their kind costs (credits.py).

While a job runs, ComfyUI's websocket says which node runs and its step (heard()): status() passes it on as the job's
progress. A model whose presets give its time ("typical_seconds", or "timeout_seconds" outright) may render only so
long (time_limit()): counted from when it starts rendering, never while it waits in the queue, so one GPU's queue
behind other jobs never stops it."""

import asyncio
import json
import re
import time
import uuid
from pathlib import Path

import httpx

from .base import Adapter, ProviderProblem, RequestProblem

KIND = "comfyui"
NAME = "ComfyUI"
DEFAULT_URL = "http://192.168.1.38:8188"
FOLDER = Path(__file__).resolve().parents[2] / "comfy_workflows"
INFO_FRESH = 300          # seconds a server's node list (/object_info) is kept
# One per studio process: ComfyUI sends a job's progress to the websocket of the client id it was sent with, and a
# second socket with the same id takes the first one's place.
CLIENT_ID = "scene-studio-" + uuid.uuid4().hex[:8]
TIMEOUT = httpx.Timeout(60, connect=8)
# A model's render time limit (time_limit): LIMIT_TIMES its typical time, at least LIMIT_FLOOR seconds, and
# SWITCH_SECONDS more, as the first job after a switch of models loads 20-40 GB before it starts.
LIMIT_TIMES, LIMIT_FLOOR, SWITCH_SECONDS = 3, 300, 600
LISTEN_RETRY = 5          # seconds before the websocket is opened again after it dropped
MOST_STEPS = 1000         # a node's "progress" above this many steps counts tokens (a prompt rewrite), not steps
MODEL_FILE = re.compile(r"\.(?:safetensors|gguf|ckpt|pt|pth|bin)$", re.I)
# The model files ComfyUI reads from its input folder: a default left in a loader is replaced by the job's file, so a
# name the server lacks there is not a problem.
LOADERS = re.compile(r"(?:Load|Optional)(?:Image|Video|Audio)")
# Values a node may take beyond its listed choices (its list is filled by the page as it runs).
FREE_CHOICES = ("CustomCombo",)
# "transcripts": SceneTranscribe's .json and .srt (filed as text)
FILE_KEYS = ("images", "gifs", "videos", "video", "audio", "audios", "files", "transcripts")
VIDEO, IMAGE, AUDIO = (".mp4", ".webm", ".mov", ".mkv", ".gif"), (".png", ".jpg", ".jpeg", ".webp"), (".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a")

# A workflow's capability when its presets don't say ("capability"): (folder, words in its name, capability).
CAPABILITY = (
    ("upscaler", "", "upscale_video"),
    ("audio", "transcribe", "transcribe"),
    ("audio", "separate", "separate_voice"),
    ("audio", "music", "music"),
    ("video", "lipsync", "lip_sync"),
    ("video", "v2v", "video_to_video"),
    ("video", "animate", "animate"),
    ("video", "talking_head", "talking_head"),
    ("video", "", "text_to_video"),
    ("image", "", "image"),
)

_library = {"seen": None, "found": {}}
_object_info = {}         # base url -> (when, its /object_info)
_started = {}             # idempotency key -> ComfyUI's prompt id (a retry of one send never runs twice)
_wanted = {}              # prompt id -> the nodes whose files are the job's (the presets' "outputs"), when it says
_watching = {}            # prompt id -> the server's base url, for each job sent and not yet over
_titles = {}              # prompt id -> {node id: its title}, to name the node that runs
_progress = {}            # prompt id -> {"node", "value", "max"}: what the websocket said last
_limits = {}              # prompt id -> seconds it may render (time_limit)
_running_since = {}       # prompt id -> when it was first seen rendering
_listeners = {}           # base url -> the task reading its websocket
_hidden = {}              # base url -> {model id: [problems]} as last logged


def time_limit(profile):
    """Seconds a job of this model may render, or None (only jobs.RENDER_MOST then): the presets' "timeout_seconds",
    else from their "typical_seconds" (LIMIT_TIMES, LIMIT_FLOOR, SWITCH_SECONDS)."""
    def number(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None
    if number(profile.get("timeout_seconds")):
        return int(profile["timeout_seconds"])
    typical = number(profile.get("typical_seconds"))
    return int(max(LIMIT_FLOOR, LIMIT_TIMES * typical) + SWITCH_SECONDS) if typical else None


def heard(text):
    """One message of ComfyUI's websocket: a job's node starting ("executing") or its step ("progress"), kept in
    _progress for status(). Messages about jobs the studio is not watching, and previews (bytes), are passed over."""
    try:
        message = json.loads(text)
    except (TypeError, ValueError):
        return
    if not isinstance(message, dict) or not isinstance(message.get("data"), dict):
        return
    data, kind = message["data"], message.get("type")
    pid = str(data.get("prompt_id") or "")
    if pid not in _watching:
        return
    if kind == "progress":
        _progress[pid] = {"node": str(data.get("node") or ""), "value": data.get("value"), "max": data.get("max")}
    elif kind == "executing" and data.get("node"):
        _progress[pid] = {"node": str(data["node"]), "value": None, "max": None}


def _forget(pid):
    for kept in (_watching, _titles, _progress, _limits, _running_since):
        kept.pop(pid, None)


async def _listen(base_url):
    """Read the server's websocket while the studio watches a job of it; opened again when it drops."""
    import websockets
    url = re.sub(r"^http", "ws", base_url) + "/ws?clientId=" + CLIENT_ID
    while base_url in _watching.values():
        try:
            async with websockets.connect(url, max_size=None, open_timeout=8, ping_interval=20) as socket:
                async for text in socket:
                    if isinstance(text, str):
                        heard(text)
                    if base_url not in _watching.values():
                        return
        except (OSError, asyncio.TimeoutError, websockets.WebSocketException):
            await asyncio.sleep(LISTEN_RETRY)


def rule_problems(wf, object_info):
    """The model files the presets' rules put into the graph (RelayVSR's 4x pair) that the server does not have."""
    found = []
    for rule in wf["profile"].get("rules") or []:
        for key, value in (rule.get("set") or {}).items():
            nid, _, name = str(key).partition(".")
            node = wf["nodes"].get(nid)
            if not node or not isinstance(value, str) or not MODEL_FILE.search(value):
                continue
            spec = (object_info.get(node.get("class_type")) or {}).get("input") or {}
            choices = _choices((spec.get("required") or {}).get(name) or (spec.get("optional") or {}).get(name))
            if choices and value not in choices:
                found.append("{} is not on the server".format(value))
    return found


def capability_of(folder, name, profile):
    said = str(profile.get("capability") or "")
    if said:
        return said
    for want, words, capability in CAPABILITY:
        if folder == want and words in name:
            return capability
    return ""


def library():
    """Every workflow in comfy_workflows/: {model id: {"folder", "name", "nodes", "info", "profile", "source"}}. Read
    again only when a file changed."""
    paths = sorted(p for p in FOLDER.glob("*/*.json") if not p.name.endswith(".studio.json")) if FOLDER.is_dir() else []
    sidecars = [p.with_name(p.stem + ".studio.json") for p in paths]
    seen = tuple((str(p), p.stat().st_mtime_ns, s.stat().st_mtime_ns if s.is_file() else 0) for p, s in zip(paths, sidecars))
    if seen == _library["seen"]:
        return _library["found"]
    found = {}
    for path, sidecar in zip(paths, sidecars):
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            profile = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.is_file() else {}
        except (OSError, ValueError) as error:
            print("ComfyUI workflow {} can't be read ({}).".format(path.name, error))
            continue
        nodes = dict(saved.get("nodes") or {})
        for nid, node in (profile.get("patch_nodes") or {}).items():   # a node the studio runs in another form
            nodes[str(nid)] = node
        found[path.stem] = {"folder": path.parent.name, "name": path.stem, "nodes": nodes, "info": saved.get("info") or {},
                            "profile": profile, "source": saved.get("source") or ""}
    _library.update(seen=seen, found=found)
    return found


def load(model_id):
    """One workflow of the library by its model id, or None."""
    return library().get(str(model_id or ""))


def _choices(spec):
    if not isinstance(spec, list) or not spec:
        return None
    if isinstance(spec[0], list):
        return spec[0]
    if spec[0] == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        return spec[1].get("options")
    return None


def problems(nodes, object_info):
    """Why the server can't run this graph, in words ([] when it can): a node not installed, a required input missing,
    a model file it does not have."""
    found = []
    for nid, node in nodes.items():
        cls = node.get("class_type")
        known = object_info.get(cls) if cls else None
        if known is None:
            found.append("the node {} is not installed".format(cls or nid))
            continue
        spec = known.get("input") or {}
        required, optional = spec.get("required") or {}, spec.get("optional") or {}
        inputs = node.get("inputs") or {}
        for name, want in required.items():
            grows = isinstance(want, list) and isinstance(want[0], str) and want[0].startswith("COMFY_AUTOGROW")
            if name in inputs or any(k.startswith(name + ".") for k in inputs):
                continue
            if grows and ((want[1] if len(want) > 1 else {}).get("template") or {}).get("min", 1) == 0:
                continue
            if not LOADERS.search(cls):
                found.append("{} ({}) has no {}".format(node.get("_meta", {}).get("title") or cls, nid, name))
        for name, value in inputs.items():   # a link joins an output to an input of its type ("*" takes any)
            if not (isinstance(value, list) and len(value) == 2 and str(value[0]) in nodes):
                continue
            want = (required.get(name) or optional.get(name) or [None])[0]
            source = object_info.get(nodes[str(value[0])].get("class_type")) or {}
            outs = source.get("output") or []
            have = outs[value[1]] if isinstance(value[1], int) and value[1] < len(outs) else None
            loose = ("*" in (want, have) or str(want).startswith("COMFY_") or str(have).startswith("COMFY_"))   # any type
            if isinstance(want, str) and isinstance(have, str) and not loose \
                    and not set(have.split(",")) & set(want.split(",")):
                found.append("{} ({}).{} gets {}, not {}".format(node.get("_meta", {}).get("title") or cls, nid, name, have, want))
        if LOADERS.search(cls) or cls in FREE_CHOICES:
            continue
        for name, value in inputs.items():
            if isinstance(value, list):
                continue
            choices = _choices(required.get(name) or optional.get(name))
            if choices and value not in choices:
                found.append("{} is not on the server".format(value))
    return sorted(set(found))


# ---------------------------------------------------------------- the graph checked before it is sent (prepare)

MEDIA = ("IMAGE", "AUDIO", "VIDEO")   # the types of a reference slot (character_1, prop, voice_sample...)
EMPTY = ("", "none")                  # a loader with no file chosen (H3OptionalImage "none")
SIZE_INPUTS = ("width", "height")
FRAME_INPUTS = ("length", "frames", "num_frames", "frame_count")
VIDEO_SIZE = (256, 1920, 16)          # a video's width and height: at least, at most, a multiple of
MATH = "ComfyMathExpression"
PROMPT_LOG_KEEP = 50                  # prompts kept in the log folder (prepare's caller writes them)


def _spec(object_info, cls, name):
    spec = (object_info.get(cls) or {}).get("input") or {}
    return (spec.get("required") or {}).get(name) or (spec.get("optional") or {}).get(name)


def _optional(object_info, cls, name):
    return name in (((object_info.get(cls) or {}).get("input") or {}).get("optional") or {})


def _empty_loader(node):
    """A loader node (LoadImage, H3OptionalImage...) with no file chosen."""
    if not LOADERS.search(node.get("class_type") or ""):
        return False
    files = [v for k, v in (node.get("inputs") or {}).items() if k in ("image", "video", "audio", "file")]
    return bool(files) and all(isinstance(v, str) and v.strip().lower() in EMPTY for v in files)


def _calc(expression, values):
    """A ComfyMathExpression worked out here (+ - * / // % **, comparisons, min max round abs int float), or None."""
    import ast
    import operator
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
           ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
           ast.GtE: operator.ge, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Not: operator.not_}
    calls = {"min": min, "max": max, "round": round, "abs": abs, "int": int, "float": float}

    def run(n):
        if isinstance(n, ast.Expression):
            return run(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float, bool)):
            return n.value
        if isinstance(n, ast.Name):
            return values[n.id]
        if isinstance(n, ast.BinOp):
            return ops[type(n.op)](run(n.left), run(n.right))
        if isinstance(n, ast.UnaryOp):
            return ops[type(n.op)](run(n.operand))
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            return ops[type(n.ops[0])](run(n.left), run(n.comparators[0]))
        if isinstance(n, ast.IfExp):
            return run(n.body) if run(n.test) else run(n.orelse)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in calls and not n.keywords:
            return calls[n.func.id](*[run(a) for a in n.args])
        raise ValueError("not worked out here")
    try:
        return run(ast.parse(str(expression), mode="eval"))
    except Exception:
        return None


def number_of(graph, value, depth=0):
    """The number an input gets, followed through number, switch and math nodes; None when it can't be worked out here
    (it comes from a node that runs on the server)."""
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    if not (isinstance(value, list) and len(value) == 2) or depth > 40:
        return None
    node = graph.get(str(value[0])) or {}
    cls, inputs, out = node.get("class_type"), node.get("inputs") or {}, value[1]
    if cls in ("PrimitiveInt", "PrimitiveFloat", "PrimitiveBoolean", "PrimitiveNumber") and out == 0:
        return number_of(graph, inputs.get("value"), depth + 1)
    if cls == "ComfySwitchNode" and out == 0:
        switch = number_of(graph, inputs.get("switch"), depth + 1)
        return None if switch is None else number_of(graph, inputs.get("on_true" if switch else "on_false"), depth + 1)
    if cls == MATH:
        values = {}
        for name, given in inputs.items():
            if name.startswith("values."):
                got = number_of(graph, given, depth + 1)
                if got is None:
                    return None
                values[name.split(".", 1)[1]] = got
        result = _calc(inputs.get("expression"), values)
        if result is None:
            return None
        return float(result) if out == 0 else int(result) if out == 1 else bool(result)
    return None


def _seed_input(node, name):
    title = ((node.get("_meta") or {}).get("title") or "")
    return name.rsplit(".", 1)[-1] in ("seed", "noise_seed") or (
        node.get("class_type") == "PrimitiveInt" and name == "value" and re.search(r"\bseed\b", title, re.IGNORECASE))


def prepare(graph, object_info, video=False):
    """The graph as it is sent: a reference slot with no file left out (never linked to an empty loader), and nodes
    nothing uses any more taken away. Then every link, size and seed checked: RequestProblem says what is wrong before
    the server (and the credits) are used. Returns (graph, [what was left out, in words])."""
    import copy
    graph = copy.deepcopy(graph)
    left_out = []
    for nid, node in graph.items():
        cls, inputs = node.get("class_type"), node.get("inputs") or {}
        for name, value in list(inputs.items()):
            if not (isinstance(value, list) and len(value) == 2 and str(value[0]) in graph):
                continue
            want = (_spec(object_info, cls, name) or [None])[0]
            if want in MEDIA and _optional(object_info, cls, name) and _empty_loader(graph[str(value[0])]):
                del inputs[name]
                left_out.append("{}.{}".format(nid, name))
    outputs = {c for c, spec in object_info.items() if spec.get("output_node")}
    while True:   # a node whose outputs nothing takes, and that saves nothing, never runs: it goes
        used = {str(v[0]) for n in graph.values() for v in (n.get("inputs") or {}).values()
                if isinstance(v, list) and len(v) == 2}
        gone = [nid for nid, n in graph.items() if nid not in used and n.get("class_type") not in outputs]
        if not gone:
            break
        for nid in gone:
            del graph[nid]

    found = problems(graph, object_info)
    seeds = set()
    for nid, node in graph.items():
        for name, value in (node.get("inputs") or {}).items():
            if _seed_input(node, name) and isinstance(value, int) and not isinstance(value, bool):
                seeds.add(value)
    for nid, node in graph.items():
        cls, inputs = node.get("class_type"), node.get("inputs") or {}
        title = (node.get("_meta") or {}).get("title") or cls
        for name, value in inputs.items():
            if _seed_input(node, name):
                continue
            if isinstance(value, int) and not isinstance(value, bool) and value in seeds and value > 65535:
                found.append("{} ({}).{} was given the seed ({})".format(title, nid, name, value))
            last = name.rsplit(".", 1)[-1]
            if last not in SIZE_INPUTS + FRAME_INPUTS:
                continue
            got = number_of(graph, value)
            if got is None:
                continue
            spec = _spec(object_info, cls, name) or [None, {}]
            limits = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            if "min" in limits and got < limits["min"] or "max" in limits and got > limits["max"]:
                found.append("{} ({}).{} is {}, outside {}-{}".format(title, nid, name, got, limits.get("min"), limits.get("max")))
            elif video and last in SIZE_INPUTS and any(k.rsplit(".", 1)[-1] in FRAME_INPUTS for k in inputs):
                # Where a video is made (a node that takes frames too): a size typed in is put on the 16 grid within
                # 256-1920; one worked out by the graph must be within 256-1920 (a model's own rounding, as LTX's
                # half-size first pass at 360, is its own).
                low, high, step = VIDEO_SIZE
                if isinstance(value, (int, float)):
                    inputs[name] = max(low, min(high, int(got) // step * step))
                elif not low <= got <= high:
                    found.append("{} ({}).{} is {}: a video's {} is {}-{}".format(title, nid, name, got, last, low, high))
    if found:
        raise RequestProblem("The studio did not send this job (nothing was charged): " + "; ".join(sorted(set(found))[:6]))
    return graph, left_out


def log_prompt(folder, model, body, prompt_id=""):
    """The prompt as sent (or refused), kept in `folder` (the last PROMPT_LOG_KEEP), to see what a job really asked."""
    if not folder:
        return None
    try:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "{}_{}_{}.json".format(time.strftime("%Y%m%d_%H%M%S"), _slug(model), prompt_id or "not_sent")
        path.write_text(json.dumps(body, indent=1), encoding="utf-8")
        for old in sorted(folder.glob("*.json"))[:-PROMPT_LOG_KEEP]:
            old.unlink()
        return path
    except OSError:
        return None


def _kind_of(name):
    suffix = Path(name).suffix.lower()
    return "video" if suffix in VIDEO else "image" if suffix in IMAGE else "audio" if suffix in AUDIO else "text"


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:40]


def outputs_of(entry, wanted=()):
    """The files a finished prompt saved (its history entry), in the order of its nodes: [{"name", "type", "filename",
    "subfolder", "folder_type", "node"}]. `wanted`: only these nodes' (the presets' "outputs"). Previews (type "temp")
    are left out. "name" is the node's title with the file's ending, which names each of several files in the library."""
    graph = (entry.get("prompt") or [None, None, {}])[2] if isinstance(entry.get("prompt"), list) else {}
    found, wanted = [], [str(w) for w in wanted]
    for nid, ui in (entry.get("outputs") or {}).items():
        if wanted and str(nid) not in wanted:
            continue
        title = ((graph or {}).get(nid) or {}).get("_meta", {}).get("title") or ""
        for key in FILE_KEYS:
            for item in ui.get(key) or []:
                if not isinstance(item, dict) or not item.get("filename") or item.get("type", "output") != "output":
                    continue
                filename = str(item["filename"])
                name = (_slug(title) or Path(filename).stem) + Path(filename).suffix.lower()
                found.append({"name": name, "type": _kind_of(filename), "filename": filename,
                              "subfolder": str(item.get("subfolder") or ""), "folder_type": "output", "node": str(nid)})
    if wanted:
        found.sort(key=lambda o: wanted.index(o["node"]))
    return found


def error_of(entry):
    """Why a prompt failed, from its history entry's messages: {"code", "message"}."""
    for kind, body in reversed((entry.get("status") or {}).get("messages") or []):
        if kind == "execution_error":
            node = body.get("node_type") or body.get("node_id") or ""
            said = str(body.get("exception_message") or "").strip().splitlines()
            return {"code": "failed", "message": "ComfyUI stopped at {}: {}".format(node, said[0] if said else "an error")[:500]}
        if kind == "execution_interrupted":
            return {"code": "interrupted", "message": "The job was stopped on the ComfyUI server."}
    return {"code": "failed", "message": "ComfyUI could not make it."}


def refused(body):
    """ComfyUI's refusal of a graph (/prompt's 400) in a few words."""
    error = body.get("error") if isinstance(body.get("error"), dict) else {}
    words = [str(error.get("message") or "The graph was refused")]
    for nid, problem in list((body.get("node_errors") or {}).items())[:3]:
        for e in (problem.get("errors") or [])[:2]:
            words.append("{} ({}): {}".format(problem.get("class_type") or "node", nid, e.get("details") or e.get("message") or ""))
    return "ComfyUI refused the job: " + "; ".join(w for w in words if w)[:600]


class ComfyUI(Adapter):
    kind = KIND
    POLL_FIRST, POLL_MOST, POLL_GROWTH = 2, 5, 1.5

    def __init__(self, base_url="", log_dir=None):
        super().__init__(base_url)
        self.log_dir = log_dir   # where each prompt sent is kept (log_prompt); None: not kept

    async def _call(self, method, path, timeout=TIMEOUT, **kwargs):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                return await client.request(method, self.base_url + path, **kwargs)
        except httpx.HTTPError as error:
            raise ProviderProblem("The ComfyUI server at {} did not answer ({}).".format(self.base_url, type(error).__name__))

    async def _json(self, method, path, **kwargs):
        response = await self._call(method, path, **kwargs)
        if response.status_code >= 500:
            raise ProviderProblem("The ComfyUI server answered {} to {}.".format(response.status_code, path))
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, {}

    async def object_info(self, fresh=False):
        kept = _object_info.get(self.base_url)
        if kept and not fresh and time.time() - kept[0] < INFO_FRESH:
            return kept[1]
        status, body = await self._json("GET", "/object_info", timeout=httpx.Timeout(120, connect=8))
        if status != 200 or not isinstance(body, dict):
            raise ProviderProblem("The ComfyUI server did not send its node list.")
        _object_info[self.base_url] = (time.time(), body)
        return body

    async def checked(self):
        """Every workflow with what stops it running on this server: [(model id, workflow, [problems])]."""
        info = await self.object_info()
        return [(mid, wf, sorted(set(problems(wf["nodes"], info) + rule_problems(wf, info))))
                for mid, wf in sorted(library().items())]

    async def whoami(self, key):
        status, stats = await self._json("GET", "/system_stats", timeout=httpx.Timeout(10, connect=5))
        if status != 200:
            raise ProviderProblem("The ComfyUI server did not answer /system_stats.")
        devices = stats.get("devices") or [{}]
        alerts = ["{}: {}".format(wf["profile"].get("title") or mid, "; ".join(found[:3]))
                  for mid, wf, found in await self.checked() if found]
        return {"key": {"label": NAME, "mode": "live", "max_concurrent": 1, "scopes": ["*"]},
                "provider": {"name": NAME, "version": str((stats.get("system") or {}).get("comfyui_version") or ""),
                             "device": str(devices[0].get("name") or "")},
                "credits": {}, "alerts": alerts}

    async def models(self, key):
        found, hidden = [], {}
        for mid, wf, trouble in await self.checked():
            capability = capability_of(wf["folder"], mid, wf["profile"])
            if trouble:
                hidden[mid] = trouble
            if trouble or not capability:
                continue
            profile = wf["profile"]
            seconds = profile.get("seconds") if isinstance(profile.get("seconds"), dict) else None
            # Its presets' "limits" (RelayVSR's max_source_seconds) are checked when a job is queued (limits_problem).
            limits = dict(profile["limits"]) if isinstance(profile.get("limits"), dict) else {}
            if seconds:
                limits["seconds"] = seconds
            found.append({"id": mid, "name": profile.get("title") or mid.replace("_", " "), "capability": capability,
                          "best_for": profile.get("pick_when") or profile.get("description") or "",
                          "input_schema": {"type": "object", "x-comfy": mid},
                          "limits": limits, "pricing": {},
                          "typical_seconds": profile.get("typical_seconds"), "can_cancel": True})
        if hidden != _hidden.get(self.base_url):   # said once, and again when it changes
            _hidden[self.base_url] = hidden
            for mid, trouble in sorted(hidden.items()):
                title = library().get(mid, {}).get("profile", {}).get("title") or mid
                print("ComfyUI: {} ({}) is not offered: {}.".format(title, mid, "; ".join(trouble[:4])))
        return found

    def _watch(self, pid):
        """Follow this job's progress on the server's websocket (one reader per server, started when needed)."""
        _watching[str(pid)] = self.base_url
        task = _listeners.get(self.base_url)
        if task is None or task.done():
            _listeners[self.base_url] = asyncio.create_task(_listen(self.base_url))

    async def start(self, key, model, input, metadata, idempotency_key):
        if idempotency_key in _started:
            return {"id": _started[idempotency_key], "status": "queued", "quote": None, "request_id": ""}
        graph = input.get("graph") if isinstance(input, dict) else None
        if not isinstance(graph, dict) or not graph:
            raise RequestProblem("A ComfyUI job needs its graph.")
        wf = load(model)
        try:
            graph, _ = prepare(graph, await self.object_info(), video=bool(wf and wf["folder"] == "video"))
        except RequestProblem:
            log_prompt(self.log_dir, model, {"prompt": graph, "refused_by": "studio"})
            raise
        body = {"prompt": graph, "client_id": CLIENT_ID}
        if metadata:
            body["extra_data"] = metadata
        status, said = await self._json("POST", "/prompt", json=body)
        if status != 200 or not said.get("prompt_id"):
            log_prompt(self.log_dir, model, dict(body, refused_by="comfyui", said=said))
            raise RequestProblem(refused(said) if isinstance(said, dict) else "ComfyUI refused the job.")
        log_prompt(self.log_dir, model, body, said["prompt_id"])
        _started[idempotency_key] = said["prompt_id"]
        pid = str(said["prompt_id"])
        if wf and wf["profile"].get("outputs"):   # the files to keep, of several the graph saves
            _wanted[pid] = list(wf["profile"]["outputs"])
        _titles[pid] = {nid: (n.get("_meta") or {}).get("title") or n.get("class_type") or nid for nid, n in graph.items()}
        limit = time_limit(wf["profile"]) if wf else None
        if limit:
            _limits[pid] = limit
        self._watch(pid)
        return {"id": said["prompt_id"], "status": "queued", "quote": None, "request_id": ""}

    async def _entry(self, job_ref):
        status, body = await self._json("GET", "/history/" + str(job_ref))
        return (body or {}).get(str(job_ref)) if status == 200 and isinstance(body, dict) else None

    async def status(self, key, job_ref):
        entry = await self._entry(job_ref)
        if entry is None:
            _, queue = await self._json("GET", "/queue")
            running = [str(q[1]) for q in queue.get("queue_running") or [] if len(q) > 1]
            pending = [str(q[1]) for q in queue.get("queue_pending") or [] if len(q) > 1]
            if str(job_ref) in running:
                return await self._running(key, str(job_ref))
            if str(job_ref) in pending:
                order = [str(q[1]) for q in sorted((q for q in queue.get("queue_pending") or [] if len(q) > 1), key=lambda q: q[0])]
                ahead = len(running) + order.index(str(job_ref))
                return {"status": "queued", "message": "Waiting in ComfyUI's queue ({} ahead)".format(ahead)}
            entry = await self._entry(job_ref)   # it may have finished between the two looks
            if entry is None:
                return {"status": "failed", "error": {"code": "provider_error",
                                                      "message": "The ComfyUI server no longer has this job (was it restarted?)."}}
        _forget(str(job_ref))
        state = entry.get("status") or {}
        if state.get("status_str") == "success" or (state.get("completed") and state.get("status_str") != "error"):
            return {"status": "succeeded", "progress": 1.0, "outputs": outputs_of(entry, _wanted.get(str(job_ref), ()))}
        error = error_of(entry)
        if error["code"] == "interrupted":
            return {"status": "cancelled", "message": error["message"]}
        return {"status": "failed", "error": error}

    async def _running(self, key, pid):
        """A job that renders now: the node at work and its step (from the websocket), or, past its model's time limit,
        stopped and failed (its credits come back as for any failed job)."""
        if pid not in _watching:   # sent before the studio restarted: its progress is followed from now
            self._watch(pid)
        now = time.time()
        since = _running_since.setdefault(pid, now)
        most = _limits.get(pid)
        if most and now - since > most:
            await self.cancel(key, pid)
            _forget(pid)
            return {"status": "failed", "error": {"code": "failed", "message":
                    "It rendered for more than {} minutes, far longer than this model takes, and was stopped.".format(round(most / 60))}}
        seen = _progress.get(pid) or {}
        title = (_titles.get(pid) or {}).get(seen.get("node"), "")
        answer = {"status": "running", "message": "Rendering on ComfyUI" + (": " + str(title)[:60] if title else "")}
        value, top = seen.get("value"), seen.get("max")
        # A text model counts tokens against its most (8192): no step to show, as it stops long before the end.
        if isinstance(value, (int, float)) and isinstance(top, (int, float)) and 0 < top <= MOST_STEPS:
            answer["progress"] = max(0.0, min(1.0, value / top))
            answer["message"] += " (step {} of {})".format(int(value), int(top))
        return answer

    async def cancel(self, key, job_ref):
        try:
            await self._call("POST", "/queue", json={"delete": [str(job_ref)]})
            await self._call("POST", "/interrupt", json={"prompt_id": str(job_ref)})
        except ProviderProblem:
            pass
        return {"status": "cancelled", "charged": False}

    async def fetch_output(self, key, job_ref, n, target, outputs=None):
        if outputs is None:
            outputs = (await self.status(key, job_ref)).get("outputs") or []
        out = outputs[n]
        params = {"filename": out["filename"], "subfolder": out.get("subfolder") or "", "type": out.get("folder_type") or "output"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=8)) as client:
                async with client.stream("GET", self.base_url + "/view", params=params) as response:
                    if response.status_code != 200:
                        raise ProviderProblem("ComfyUI did not send {} ({}).".format(out["filename"], response.status_code))
                    Path(target).parent.mkdir(parents=True, exist_ok=True)
                    with open(target, "wb") as file:
                        async for chunk in response.aiter_bytes():
                            file.write(chunk)
        except httpx.HTTPError as error:
            raise ProviderProblem("ComfyUI did not send {} ({}).".format(out["filename"], type(error).__name__))
        return out

    async def upload(self, key, path=None, name=None, data=None):
        if data is None:
            data = Path(path).read_bytes()
        name = Path(str(name or (path and Path(path).name) or "upload")).name
        response = await self._call("POST", "/upload/image", data={"overwrite": "true", "subfolder": "scene", "type": "input"},
                                    files={"image": (name, data, "application/octet-stream")})
        if response.status_code >= 400:
            raise ProviderProblem("ComfyUI refused the upload of {} ({}).".format(name, response.status_code))
        said = response.json()
        return (said["subfolder"] + "/" if said.get("subfolder") else "") + said["name"]

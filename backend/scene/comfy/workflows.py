"""The studio's workflow format: a graph of nodes and a profile of presets, which every model is offered in (a provider's
model is made one by providers/workflows.build). From it: the controls and reference slots the studio can show
(describe), the settings presets and estimates look at (context), and the input of one job (build_prompt).

The format began as ComfyUI's, whose workflow files the studio once read and ran; those files are archived
(workflows/archive/) and the code that read them went with ComfyUI.
"""

import copy
import random
import re

# Short edge -> long edge for 16:9 / 9:16. All sizes are multiples of 32, as H3 needs.
LONG_EDGE = {480: 864, 720: 1280, 768: 1344, 1080: 1920}
SHORT_EDGE = {480: 480, 720: 736, 768: 768, 1080: 1088}

PRIMITIVES = {
    "PrimitiveStringMultiline": "text",
    "PrimitiveString": "string",
    "PrimitiveInt": "int",
    "PrimitiveFloat": "float",
    "PrimitiveBoolean": "bool",
}
# Settings typed straight into a node (no primitive node in front): input name -> (type, role)
KNOWN_INPUTS = {
    "prompt": ("text", "prompt"),
    "text": ("text", "prompt"),
    "width": ("int", "width"),
    "height": ("int", "height"),
    "steps": ("int", None),
    "cfg": ("float", None),
    "seed": ("int", "seed"),
    "noise_seed": ("int", "seed"),
}
# The inputs a seed is typed into ("sampling_mode.seed" in a dynamic combo counts by its last part).
SEED_INPUTS = {"seed", "noise_seed"}
# A title names a seed only by the whole word: "SEED", "end keyframe seed", never "SeedVR2" (h3_all_in_one's RESOLUTION
# says "1080 = 720 render + SeedVR2 upscale", and was sent the job's seed as its resolution).
SEED_WORD = re.compile(r"\bseed\b", re.IGNORECASE)
REF_CLASS = re.compile(r"(?:Load|Optional)(Image|Video|Audio)")
# Reference slots the app treats specially, found by the loader node's title.
EXTRA_LOADERS = {"image": ("LoadImage", "image"), "audio": ("LoadAudio", "audio")}
SLOT_WORDS = {"first_frame": "first frame", "last_frame": "last frame", "voice_track": "voice track"}
MAX_CLIPS = 8


class WorkflowError(Exception):
    def __init__(self, message, needs_info=False):
        super().__init__(message)
        self.needs_info = needs_info


def video_size(resolution, orientation, multiple=32):
    """Width and height; a workflow whose model needs a coarser grid (an IC-LoRA guide halves the latent: 64) rounds
    both down to its "size_multiple"."""
    short, long_ = SHORT_EDGE[resolution] // multiple * multiple, LONG_EDGE[resolution] // multiple * multiple
    if orientation == "landscape":
        return long_, short
    if orientation == "portrait":
        return short, long_
    return short, short


def _is_link(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], (str, int)) \
        and isinstance(value[1], int) and not isinstance(value[1], bool)


# ---------------------------------------------------------------- loading

GENERATION_NODES = ("ProviderJob",)   # a provider's model offered as a workflow (providers/workflows.py): a model


def finalize(nodes, info, enabled=(), disabled=()):
    """Drop muted and bypassed nodes the way ComfyUI does, passing links through bypassed ones.

    Nodes in `enabled` run even if they were saved bypassed (a reference slot that now has a file).
    Nodes in `disabled` are left out (an optional reference slot with no file).
    """
    enabled = {n for n in enabled if info.get(n, {}).get("mode") == 4}
    changed = True
    while changed:  # a bypassed node fed by a switched-on one is switched on too (e.g. a video splitter)
        changed = False
        for nid, node in nodes.items():
            meta = info.get(nid, {})
            if meta.get("mode") == 4 and not meta.get("virtual") and nid not in enabled \
                    and any(_is_link(v) and str(v[0]) in enabled for v in node["inputs"].values()):
                enabled.add(nid)
                changed = True

    def mode(nid):
        if nid in disabled:
            return 2
        return 0 if nid in enabled else info.get(nid, {}).get("mode", 0)

    def passthrough(nid):
        return info.get(nid, {}).get("virtual") or mode(nid) == 4

    def resolve(link, depth=0):
        src, slot = str(link[0]), link[1]
        meta = info.get(src, {})
        if "literal" in meta:
            return meta["literal"]
        if src not in nodes or mode(src) == 2 or depth > 50:
            return None
        if not passthrough(src):
            return [src, slot]
        outs, ins = meta.get("outs", []), meta.get("ins", [])
        want = outs[slot] if slot < len(outs) else "*"
        for name, typ in ([ins[slot]] if slot < len(ins) else []) + ins:
            upstream = nodes[src]["inputs"].get(name)
            if _is_link(upstream) and (typ == want or "*" in (typ, want)):
                return resolve(upstream, depth + 1)
        return None

    out = {}
    for nid, node in nodes.items():
        if mode(nid) == 2 or passthrough(nid):
            continue
        inputs = {}
        for name, value in node["inputs"].items():
            if _is_link(value):
                value = resolve(value)
                if value is None:
                    continue
            inputs[name] = value
        out[nid] = dict(node, inputs=inputs)
    return out


# ---------------------------------------------------------------- what the studio shows

def _role_from_title(title, ctype):
    t = title.lower()
    if ctype in ("text", "string"):
        if ctype == "string" and t in ("voice", "voice id"):   # a voiceover's voice: picked from the provider's list
            return "voice"
        return "prompt" if ctype == "text" and "prompt" in t else None
    if ctype == "bool":
        return None
    if SEED_WORD.search(t):
        return "seed"
    if t.startswith("width"):
        return "width"
    if t.startswith("height"):
        return "height"
    if "resolution" in t:
        return "resolution"
    if "duration" in t or "seconds" in t:
        return "duration"
    return None


def own_resolutions(profile, roles):
    """The resolutions a ComfyUI workflow's Resolution control takes: its presets file's "resolutions", else the studio's
    sizes its label names (h3_all_in_one: "RESOLUTION (480 / 720 / 1080; ...)"), else all of them."""
    given = [r for r in profile.get("resolutions") or [] if r in SHORT_EDGE]
    if given:
        return sorted(given)
    said = sorted({int(n) for n in re.findall(r"\b(\d{3,4})\b", roles["resolution"].get("label") or "") if int(n) in SHORT_EDGE})
    return said or sorted(SHORT_EDGE)


def _type_ok(ctype, value):
    if ctype in ("text", "string", "choice"):
        return isinstance(value, str)
    if ctype == "bool":
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False
    return isinstance(value, int) if ctype == "int" else isinstance(value, (int, float))


def final_first(option):
    """An option that offers "final" (a workflow's quality: draft or final) starts on it, whatever its presets file
    says: the studio's results are the finished ones unless a draft is asked for."""
    if any(isinstance(c, dict) and c.get("id") == "final" for c in option.get("choices") or []):
        return dict(option, default="final")
    return option


def describe(wf):
    """List the controls, reference slots and presets of a workflow for the web page."""
    nodes, info, profile = wf["nodes"], wf["info"], wf["profile"]
    hide = {str(h) for h in profile.get("hide", [])}
    labels = profile.get("labels", {})
    controls, refs, plain, taken = [], [], [], set()

    def add_control(nid, name, ctype, label, role, extra=None):
        cid = "{}:{}".format(nid, name)
        if nid in hide or cid in hide or any(c["id"] == cid for c in controls):
            return
        if role in taken:
            role = None
        if role:
            taken.add(role)
        control = {"id": cid, "node": nid, "input": name, "type": ctype, "role": role,
                   "label": labels.get(cid, label), "default": nodes[nid]["inputs"].get(name)}
        control.update(extra or {})
        controls.append(control)

    for nid, node in nodes.items():
        meta = info.get(nid, {})
        mode = meta.get("mode", 0)
        if meta.get("virtual") or mode == 2:
            continue
        cls = node["class_type"]
        title = node.get("_meta", {}).get("title") or cls
        ref = REF_CLASS.search(cls)
        if ref:
            kind = ref.group(1).lower()
            name = next((k for k in (kind, "file") if isinstance(node["inputs"].get(k), str)), None)
            if name and nid not in hide:
                rid = "{}:{}".format(nid, name)
                optional_class = "Optional" in cls
                refs.append({
                    "id": rid, "node": nid, "input": name, "kind": kind,
                    "label": labels.get(rid, re.sub(r"\s*-\s*optional$", "", title, flags=re.I)),
                    "optional": optional_class or mode == 4,
                    "empty": "none" if optional_class else None,
                    "default": None if optional_class or mode == 4 else node["inputs"][name],
                })
                continue
        if mode == 4:
            continue
        if cls in PRIMITIVES:
            ctype = PRIMITIVES[cls]
            if _type_ok(ctype, node["inputs"].get("value")):
                add_control(nid, "value", ctype, title, _role_from_title(title, ctype))
        else:
            plain.append((nid, node, cls, title))

    # Settings typed straight into a node come second, so a labelled SEED or PROMPT node wins the role.
    for nid, node, cls, title in plain:
        for name, (ctype, role) in KNOWN_INPUTS.items():
            if name in node["inputs"] and _type_ok(ctype, node["inputs"][name]):
                label = "{} ({})".format(name, cls) if title == cls else "{}: {}".format(title, name)
                add_control(nid, name, ctype, label, role)
    # A job's one seed is written into every seed of the workflow: a second seed is not a setting of its own.
    targets = set(seed_targets(wf))
    controls[:] = [c for c in controls if c["role"] == "seed" or (c["node"], c["input"]) not in targets]

    for extra in profile.get("controls", []):
        nid, name = str(extra["node"]), extra["input"]
        if nid in nodes:
            # "primary" keeps the field in view instead of under "More settings".
            add_control(nid, name, extra.get("type", "string"), extra.get("label", name), extra.get("role"),
                        {k: extra[k] for k in ("choices", "primary") if k in extra})

    # Per-workflow adjustments from the presets file.
    for control in controls:
        if control["id"] in profile.get("defaults", {}):
            control["default"] = profile["defaults"][control["id"]]
    for ref_slot in refs:
        if ref_slot["id"] in profile.get("optional_refs", []):   # left out of the job when empty
            ref_slot.update(optional=True, default=None, drop=True)
        elif ref_slot["id"] in profile.get("required_refs", []):  # the job needs a file here
            ref_slot.update(optional=False, default=None, required=True)
    for group in profile.get("refs_when", []):   # slots the workflow only reads under some choices, such as one of two modes
        for ref_slot in refs:
            if ref_slot["id"] in group.get("refs", []):
                ref_slot["when"] = group.get("when", {})
    for extra in profile.get("extra_refs", []):  # a slot with no loader node in the workflow: one is added when it is filled
        if str(extra["node"]) in nodes and extra.get("kind") in EXTRA_LOADERS:
            rid = "extra:" + extra["id"]
            refs.append({"id": rid, "node": None, "input": None, "kind": extra["kind"], "label": labels.get(rid, extra["label"]),
                         "optional": True, "empty": None, "default": None, "connect": [str(extra["node"]), extra["input"]]})
    refs.extend(dynamic_refs(profile, nodes))

    roles = {c["role"]: c for c in controls if c["role"]}
    if ("width" in roles) != ("height" in roles):
        for c in controls:
            if c["role"] in ("width", "height"):
                c["role"] = None
    size = None
    if "width" in roles and "height" in roles:
        w, h = roles["width"]["default"], roles["height"]["default"]
        size = {
            "orientation": "landscape" if w > h else "portrait" if h > w else "square",
            "resolution": min(SHORT_EDGE, key=lambda r: abs(SHORT_EDGE[r] - min(w, h))),
            "multiple": int(profile.get("size_multiple") or 32),
        }

    confirm = profile.get("confirm") or []
    provider = profile.get("provider") or {}
    resolution_option = None
    if provider:   # its Resolution option, by the resolution each choice is: {"id", "by": {720: "720p"}}
        option = next((o for o in profile.get("options", []) if o["id"] == "resolution"), None)
        by = {int(found.group(1)): c["id"] for c in (option or {}).get("choices", [])
              for found in [re.match(r"^(\d{3,4})p$", str(c["id"]))] if found}
        resolution_option = {"id": option["id"], "by": by} if by else None
    slots = {}
    for slot, words in SLOT_WORDS.items():
        match = next((r["id"] for r in refs if words in r["label"].lower()), None)
        if match:
            slots[slot] = match
    slots.update(profile.get("slots", {}))
    return {
        "id": wf["id"],
        "title": profile.get("title") or wf["id"].rsplit("/", 1)[-1].replace("_", " "),
        "description": profile.get("description", ""),
        # When to pick this workflow over the others of its kind (the presets file's "pick_when"), for the agent.
        "pick_when": str(profile.get("pick_when") or ""),
        # Where it is made: "generation" for a provider's model (its one ProviderJob node, providers/workflows.py).
        "source": "generation" if any(str(n.get("class_type") or "") in GENERATION_NODES for n in nodes.values()) else "comfy",
        # The lengths its model makes ({"min", "max"} seconds, as its provider says), or {} when it does not say.
        "seconds": dict(((profile.get("provider") or {}).get("limits") or {}).get("seconds") or {}),
        "controls": controls,
        "refs": refs,
        "options": [final_first(o) for o in profile.get("options", [])],
        "hints": profile.get("hints", []),
        "confirm": confirm,
        "size": size,
        "slots": slots,
        # A long video is made as several clips, each starting on the last frame of the one before.
        # (A provider's model is chained clip by clip by the queue: jobs._run_provider_chain.)
        "chain": "duration" in roles and "first_frame" in slots and "prompt" in roles and not profile.get("no_chain"),
        # It takes a seed: a new random one on every job, unless one is given (a fixed seed, "Reuse seed").
        "seeded": bool(targets) or "seed" in roles,
        "max_clips": MAX_CLIPS,
        "resolutions": sorted(resolution_option["by"]) if resolution_option else own_resolutions(profile, roles)
        if provider.get("comfy") and "resolution" in roles else [] if provider else sorted(SHORT_EDGE),
        # A provider's model whose Resolution is an option ("480p", "720p", "1080p"): which choice each resolution is.
        "resolution_option": resolution_option,
        "capability": str(provider.get("capability") or ""),   # a provider's model's kind of work (text_to_video, music …)
        # The most characters its prompt takes, as its provider says (Seedance: 10,000); 0 when not said.
        "prompt_chars": int(provider.get("prompt_chars") or 0),
        # It takes a first/last frame or reference pictures in one job, never both (Seedance on OpenRouter).
        "frames_or_refs": bool((provider.get("limits") or {}).get("frames_or_refs")),
        "approximate": wf["approximate"],
        # The presets file says the prompt may be left empty: the workflow has its own instruction, the prompt only adds notes.
        "prompt_optional": bool(profile.get("prompt_optional")),
        # How the prompt names each reference picture (REF 1, REF 2 ...), read from the presets file's hints.
        "ref_naming": ref_naming(profile, [r for r in refs if r["kind"] == "image"]),
    }


def dynamic_refs(profile, nodes):
    """The slots of a presets file's "refs": {"mode": "dynamic", ...} block: a list of references, none to "max", with no
    loader node in the workflow. Slot n (1, 2 ...) is "node_id" with {n} filled in (ref_1, ref_2 ...); when it has a file,
    a "node_class" node with the file in "node_input" is added under that id and linked to "target_input" of
    "target_node", with {i} = first_index + n - 1 (FLUX: images.image0, image1 ...; Qwen: images.image_1, image_2 ...).
    "prompt_tag" is how the prompt names it ("image {n}", "<ref_image_{i}>"). The first "min" are required."""
    spec = profile.get("refs")
    if not isinstance(spec, dict) or spec.get("mode") != "dynamic" or str(spec.get("target_node")) not in nodes:
        return []
    loader = str(spec.get("node_class") or "LoadImage")
    found = REF_CLASS.search(loader)
    kind = found.group(1).lower() if found else "image"
    first, low = int(spec.get("first_index", 0)), int(spec.get("min", 0))
    out = []
    for n in range(1, int(spec.get("max", 0)) + 1):
        def fill(text, n=n):
            return str(text).replace("{n}", str(n)).replace("{i}", str(first + n - 1))
        out.append({"id": fill(spec.get("node_id") or "ref_{n}"), "node": None, "input": None, "kind": kind,
                    "label": fill(spec.get("label") or "REFERENCE {n}"), "optional": n > low, "empty": None, "default": None,
                    "connect": [str(spec["target_node"]), fill(spec.get("target_input") or "image{i}")],
                    "loader": [loader, str(spec.get("node_input") or kind)], "order": n, "tag": fill(spec.get("prompt_tag") or "")})
        if n <= low:
            out[-1]["required"] = True
    return out


# The ways a model's hints say references are named in a prompt, tried in order: (what the hint says, REF n's token).
REF_TOKENS = (
    (re.compile(r"<ref_image_0>"), lambda n: "<ref_image_{}>".format(n - 1)),
    (re.compile(r"<image1>"), lambda n: "<image{}>".format(n)),
    (re.compile(r"Picture 1\b.*Picture 2", re.S), lambda n: "Picture 1" if n == 1 else "Picture 2"),
    (re.compile(r"\bimage 1\b", re.I), lambda n: "image {}".format(n)),
    (re.compile(r"style (?:image|reference)|in the style of the reference", re.I), lambda n: "the reference"),
)
REF_HINT = re.compile(r"\breferences?\b", re.I)
NOT_FOR_MONEY = re.compile(r"not for monetized|no monetized", re.I)


def ref_naming(profile, image_refs):
    """{"tokens": [REF 1's token, REF 2's ...], "hint": the hint about references, "unique": whether each REF has a token
    of its own (so tokens can be renumbered when one is removed), "license": a note on a license that limits use}.
    tokens is [] when the model names no references (a location rebuild)."""
    hints = [str(h) for h in profile.get("hints", [])]
    said = " ".join(hints)
    make = next((make for pattern, make in REF_TOKENS if pattern.search(said)), None) if image_refs else None
    tokens = [make(n) for n in range(1, len(image_refs) + 1)] if make else []
    listed = [r for r in image_refs if r.get("order")]   # a list of references (a provider's: its first and last frame aside)
    if listed and all(r.get("tag") for r in listed):   # ...says how each is named
        tokens = [r["tag"] for r in listed]
    money = NOT_FOR_MONEY.search(" ".join(hints + [str(profile.get("description", ""))]))
    return {"tokens": tokens, "unique": len(set(tokens)) == len(tokens),
            "hint": next((h for h in hints if REF_HINT.search(h)), "") if image_refs else "",
            "license": "Research license: not for monetized content" if money else ""}


def context(schema, settings):
    """The settings that presets, warnings and estimates look at."""
    values = settings.get("values") or {}
    chosen = settings.get("options") or {}
    ctx = {o["id"]: chosen.get(o["id"], o.get("default")) for o in schema["options"]}
    for o in schema["options"]:   # a choice no rule knows would leave the workflow on whatever it was saved with
        if ctx[o["id"]] not in [c["id"] for c in o["choices"]]:
            raise WorkflowError("'{}' is not a choice for {}.".format(ctx[o["id"]], o["label"]))
    for o in schema["options"]:   # an option the other choices do not offer stays on its default, whatever was sent
        if not shown(o, ctx):
            ctx[o["id"]] = o.get("default")
    roles = {c["role"]: c for c in schema["controls"] if c["role"]}
    if "duration" in roles:
        ctx["duration"] = _cast("float", values.get(roles["duration"]["id"], roles["duration"]["default"]))
    if schema["size"]:
        resolution = int(settings.get("resolution") or schema["size"]["resolution"])
        if resolution not in SHORT_EDGE:
            raise WorkflowError("Unknown resolution: {}".format(resolution))
        ctx["resolution"] = resolution
        ctx["orientation"] = settings.get("orientation") or schema["size"]["orientation"]
        ctx["width"], ctx["height"] = video_size(resolution, ctx["orientation"], schema["size"].get("multiple", 32))
    elif "resolution" in roles:
        ctx["resolution"] = _cast("int", values.get(roles["resolution"]["id"], roles["resolution"]["default"]))
    if "resolution" not in ctx:   # a Resolution option, one per group of models (the generation workflows): the one shown
        option = next((o for o in schema["options"] if RESOLUTION_OPTION.match(o["id"]) and shown(o, ctx)), None)
        if option is not None:
            ctx["resolution"] = ctx[option["id"]]
    clips = clip_count(schema, settings)
    if clips > 1:
        ctx["clips"] = clips
    return ctx


def pin_options(schema, settings, fresh=False):
    """Write every option's value into the settings (settings["options"]), so a later change of a default never changes
    saved work: what was priced is what is made (Task 9: MiniMax H3's quality default became medium). `fresh`: new work
    (a page's request, a step the agent proposes now): an option not named takes today's default. Otherwise the
    settings are saved work (a queued job, a plan's step, the item a retake redoes) that may be from before a default
    changed: an option not named takes the default it was priced at, the option's "saved_default" when it has one."""
    chosen = dict(settings["options"]) if isinstance(settings.get("options"), dict) else {}
    for o in schema["options"]:
        chosen.setdefault(o["id"], o.get("default") if fresh else o.get("saved_default", o.get("default")))
    settings["options"] = chosen
    ctx = context(schema, settings)
    settings["options"] = dict(chosen, **{o["id"]: ctx[o["id"]] for o in schema["options"]})
    return settings


RESOLUTION_OPTION = re.compile(r"^resolution(_\d+)?$")   # "resolution", or "resolution_2" of a group of models


def clip_count(schema, settings):
    clips = _cast("int", settings.get("clips") or 1)
    if clips < 1 or clips > MAX_CLIPS:
        raise WorkflowError("A long video can have 2 to {} clips.".format(MAX_CLIPS))
    if clips > 1 and not schema["chain"]:
        raise WorkflowError("This model can't make chained long videos. It needs a prompt, a duration and a first-frame slot.")
    return clips


def summary(schema, ctx):
    """The job in a few words: the options shown for its choices (a model's by their labels: "MiniMax H3 Max · 480p ·
    16:9"), the size and the length. An option its choices hide is left out."""
    parts = []
    for o in schema["options"]:
        if not shown(o, ctx):
            continue
        value = ctx.get(o["id"], o.get("default"))
        if o["id"] == "model" or o.get("when") or schema.get("source") == "generation":   # read by their labels
            value = next((c.get("label") or c["id"] for c in o["choices"] if c["id"] == value), value)
        parts.append(str(value))
    if "resolution" in ctx and not any(RESOLUTION_OPTION.match(o["id"]) for o in schema["options"]):   # an option says its own
        parts.append("{}p{}".format(ctx["resolution"], " " + ctx["orientation"] if "orientation" in ctx else ""))
    if "duration" in ctx:
        clips = "{} × ".format(ctx["clips"]) if ctx.get("clips", 1) > 1 else ""
        parts.append("{}{:g} s".format(clips, ctx["duration"]))
    return " · ".join(parts)


# A note on where a model runs, which people don't need in its name: "Seedance 2.5 (generation server)".
PLACE_NOTE = re.compile(r"\s*\((?:generation server|generation|server|openrouter|comfyui|comfy|zoro|elevenlabs|on this pc|"
                        r"studio automation|provider|local|cloud)\)\s*$", re.I)


def plain_model_name(title):
    """A model's name as people know it ("Seedance 2.5"), without a note on where it runs."""
    return PLACE_NOTE.sub("", title).strip() if isinstance(title, str) else ""


# What an older job's summary may begin with when its model is not first: a resolution, a ratio or a length.
NOT_A_NAME = re.compile(r"^\d+p\b|^\d+:\d+|^\d+k$|\d+(\.\d+)? s$", re.I)


def model_name(settings, summary="", current=""):
    """The name of the model a job used ("Seedance 2.5"), or "": never a workflow's name, never one made from an id.
    In a workflow of several models (an option "model"): the name saved with the job (`job_facts`), else, for an older
    job, the chosen model's label, which begins its summary; never the workflow's title there (it names the workflow,
    not the model chosen in it). A model of its own: `current` (its name today, after a rename) or the title saved with
    the job. Mirrors `modelOf` in apps/web/src/common/media/item.ts."""
    settings = settings if isinstance(settings, dict) else {}
    options = settings.get("options") if isinstance(settings.get("options"), dict) else {}
    if options.get("model"):
        saved = plain_model_name(settings.get("model_name"))
        if saved:
            return saved
        first = str(summary or "").split(" · ")[0].strip()
        return plain_model_name(first) if first and not NOT_A_NAME.search(first) else ""
    return plain_model_name(current) or plain_model_name(settings.get("workflow_title")) or plain_model_name(settings.get("model_name"))


def chosen_options(schema, ctx):
    """The options that applied to a job, as people read them: [[label, choice label], ...]. An option that its choices
    hide (`shown`: the switches of the other models of a workflow of several) is left out."""
    found = []
    for o in schema["options"]:
        if not shown(o, ctx):
            continue
        value = ctx.get(o["id"], o.get("default"))
        label = next((c.get("label") or c["id"] for c in o["choices"] if c["id"] == value), value)
        if label not in (None, ""):
            found.append([str(o.get("label") or o["id"]), str(label)])
    return found


def job_facts(schema, settings, ctx):
    """What the info panel shows later, saved with every job where jobs are made (Create, the agent, a re-run, an
    automatic retake, the console's test): each named setting as it was used (`details`), the options that applied
    (`chosen`), the workflow's title and the model's plain name."""
    values = settings.get("values") or {}
    settings["details"] = [[c["label"].split(" (")[0], values.get(c["id"], c["default"])] for c in schema["controls"] if not c["role"]]
    settings["chosen"] = chosen_options(schema, ctx)
    settings["workflow_title"] = schema["title"]
    settings["model_name"] = schema_model_name(schema, ctx)
    return settings


def schema_model_name(schema, ctx):
    """The plain name of the model a job of this workflow uses with these choices: in a workflow of several models the
    chosen one's label, else the workflow's own title, without a note on where it runs."""
    model = next((o for o in schema["options"] if o["id"] == "model" and shown(o, ctx)), None)
    picked = next((c.get("label") or c["id"] for c in (model or {}).get("choices", []) if c["id"] == ctx.get("model")), "")
    return plain_model_name(str(picked)) or plain_model_name(schema["title"])


def _cast(ctype, value):
    try:
        if ctype == "int":
            return int(float(value))
        if ctype == "float":
            return float(value)
    except (TypeError, ValueError):
        raise WorkflowError("'{}' is not a number.".format(value))
    if ctype == "bool":
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "on", "yes")
    return "" if value is None else str(value)


def _matches(when, ctx):
    return all(ctx.get(k) in (v if isinstance(v, list) else [v]) for k, v in when.items())


def shown(option, ctx):
    """Whether an option is offered with these choices. Its "when" is one set of choices ({"upscale": "on"}) or a list of
    them, any one of which will do ([{"upscale": "on"}, {"sharpen": "on"}]); with none it is always offered."""
    when = option.get("when")
    if not when:
        return True
    return any(_matches(w, ctx) for w in (when if isinstance(when, list) else [when]))


def _is_on(nodes, key):
    nid, _, name = str(key).partition(".")
    return bool(nodes.get(nid, {}).get("inputs", {}).get(name))


def check(profile, nodes, filled):
    """The presets file's "checks": a switch that fails the job on ComfyUI when what it works on is missing.
    {"if": "407.value", "needs": ["209:image", "403.value"], "message": ...}: when node 407's value is on, at least one
    of "needs" must be there, a reference box with a file ("209:image") or another switch that is on ("403.value")."""
    for rule in profile.get("checks", []):
        if _is_on(nodes, rule["if"]) and not any(n in filled or _is_on(nodes, n) for n in rule["needs"]):
            raise WorkflowError(rule["message"])


def refs_in_use(schema, settings):
    """The ids of the reference slots the workflow reads with these settings. A slot that belongs to a choice
    which is not made (see "refs_when") is not one of them: a file given for it is not sent and not used."""
    ctx = context(schema, settings)
    return {r["id"] for r in schema["refs"] if _matches(r.get("when") or {}, ctx)}


# ---------------------------------------------------------------- building a job

# Seeds are kept below 2**32: some nodes take no larger one (SeedVR2's upscaler refuses it, failing the job), and every
# node takes one this size.
SEED_RANGE = 2 ** 32


def new_seed(low=0, high=SEED_RANGE - 1):
    return random.SystemRandom().randint(low, high)


def fit_seed(seed):
    """A seed every node takes: one too large (from before seeds were kept small, or stepped per clip) wraps round."""
    return int(seed) % SEED_RANGE


def seed_targets(wf):
    """Every [node, input] a job's seed is written into: those the presets file lists under "seed": {"targets": ...},
    and every seed typed into a node (a sampler's seed or noise_seed, a number node titled SEED), so that no seed of a
    workflow is sent as it was saved."""
    nodes, spec = wf["nodes"], wf["profile"].get("seed")
    found = [(str(nid), name) for nid, name in (spec.get("targets") or [] if isinstance(spec, dict) else []) if str(nid) in nodes]
    for nid, node in nodes.items():
        title = ((node.get("_meta") or {}).get("title") or "").lower()
        for name, value in node["inputs"].items():
            if not isinstance(value, int) or isinstance(value, bool) or (nid, name) in found:
                continue
            if name.rsplit(".", 1)[-1] in SEED_INPUTS or (node["class_type"] == "PrimitiveInt" and name == "value" and SEED_WORD.search(title)):
                found.append((nid, name))
    return found


def job_seed(wf, settings, schema=None):
    """The seed of one job. A new random one (within the presets file's "seed" min and max, never above 2**32 - 1)
    unless the settings fix one: "seed_mode": "fixed" with "seed" (or, from before, the value of the seed control)."""
    spec = wf["profile"].get("seed") if isinstance(wf["profile"].get("seed"), dict) else {}
    if settings.get("seed_mode") == "fixed":
        given = settings.get("seed")
        if given in (None, ""):
            role = next((c for c in (schema or describe(wf))["controls"] if c["role"] == "seed"), None)
            given = (settings.get("values") or {}).get(role["id"], role["default"]) if role else None
        if given not in (None, ""):
            return fit_seed(_cast("int", given))
    low = min(max(0, int(spec.get("min", 0))), SEED_RANGE - 1)
    return new_seed(low, max(low, min(SEED_RANGE - 1, int(spec.get("max", SEED_RANGE - 1)))))


def check_start(schema, settings):
    """A shot the agent planned to start on a picture (settings "starts_on", agent.settings_for) goes out with that
    picture in its first-frame slot and in its first-frame mode, or not at all: WorkflowError, raised when the job is
    queued, before anything is charged."""
    planned = settings.get("starts_on")
    if not planned:
        return
    first = (schema.get("slots") or {}).get("first_frame")
    given = (settings.get("refs") or {}).get(first) if first else None
    if not given or not (given.get("comfy_name") or given.get("asset") or given.get("existing") or given.get("item")):
        raise WorkflowError("This shot was planned to start on a picture (item {}), but the job has no first frame: it was "
                            "not sent and nothing was charged. Attach the picture and make it again.".format(planned))
    for option in schema.get("options") or []:
        if any(c["id"] == "first_frame" for c in option.get("choices") or []) \
                and (settings.get("options") or {}).get(option["id"], option.get("default")) != "first_frame":
            raise WorkflowError("This shot was planned in first-frame mode, but the job is set to “{}”: it was not sent "
                                "and nothing was charged.".format((settings.get("options") or {}).get(option["id"], option.get("default"))))


def build_prompt(wf, settings):
    """Return (graph to send to ComfyUI, context incl. the seed that was used)."""
    schema = describe(wf)
    check_start(schema, settings)
    ctx = context(schema, settings)
    nodes = copy.deepcopy(wf["nodes"])
    values = settings.get("values") or {}
    seed = job_seed(wf, settings, schema) if schema["seeded"] else None
    if seed is not None:
        ctx["seed"] = seed
        for nid, name in seed_targets(wf):
            nodes[nid]["inputs"][name] = seed

    for c in schema["controls"]:
        value = values.get(c["id"], c["default"])
        if c["role"] in ("width", "height"):
            value = ctx[c["role"]]
        elif c["role"] == "seed":
            value = seed
        value = _cast(c["type"], value)
        if c["role"] == "prompt" and not value.strip() and not schema["prompt_optional"]:
            raise WorkflowError("The prompt is empty.")
        if "choices" in c and value not in c["choices"]:
            raise WorkflowError("'{}' is not a choice for {}.".format(value, c["label"]))
        nodes[c["node"]]["inputs"][c["input"]] = value

    enabled, disabled = set(), set()
    given = dict(settings.get("refs") or {})
    # A list of references is filled from the first with no gaps: the files given move up past an empty one.
    listed = [r["id"] for r in schema["refs"] if r.get("order")]
    files = [given.pop(rid) for rid in listed if given.get(rid)]
    given.update(zip(listed, files))
    for r in schema["refs"]:
        in_use = _matches(r.get("when") or {}, ctx)
        ref = given.get(r["id"]) if in_use else None
        if r.get("connect"):
            if ref:
                loader, loader_input = r.get("loader") or EXTRA_LOADERS[r["kind"]]
                loader_id = r["id"] if r.get("order") else "ref_" + re.sub(r"\W+", "_", r["id"])
                nodes[loader_id] = {"class_type": loader, "inputs": {loader_input: ref["comfy_name"]}}
                nodes[r["connect"][0]]["inputs"][r["connect"][1]] = [loader_id, 0]
            elif r.get("required") and in_use:
                raise WorkflowError("Add a file for \"{}\".".format(r["label"]))
        elif ref:
            nodes[r["node"]]["inputs"][r["input"]] = ref["comfy_name"]
            enabled.add(r["node"])
        elif r.get("required") and in_use:
            raise WorkflowError("Add a file for \"{}\".".format(r["label"]))
        elif r.get("drop") or r.get("required"):   # a required slot of another mode is left out, like an empty optional one
            disabled.add(r["node"])
        elif r["empty"] is not None:
            nodes[r["node"]]["inputs"][r["input"]] = r["empty"]

    for rule in wf["profile"].get("rules", []):
        if not _matches(rule.get("when", {}), ctx):
            continue
        for nid, node in rule.get("add", {}).items():
            nodes[nid] = copy.deepcopy(node)
        for key, value in rule.get("set", {}).items():
            nid, name = key.split(".", 1)  # input names can contain dots, node ids can't
            if nid not in nodes:
                raise WorkflowError("{}.studio.json sets node {}, which is not in the workflow.".format(wf["id"], nid))
            nodes[nid]["inputs"][name] = value
    check(wf["profile"], nodes, {r["id"] for r in schema["refs"] if given.get(r["id"]) and _matches(r.get("when") or {}, ctx)})

    # The Save node files the result on the render server under the job's name, in a folder named after its kind.
    named, name = wf["profile"].get("output_name"), re.sub(r"[^\w.-]+", "_", str(settings.get("name") or "")).strip("._")
    if named and name:
        nid, key = named.split(".", 1)
        if nid not in nodes:
            raise WorkflowError("{}.studio.json names node {} for the output, which is not in the workflow.".format(wf["id"], nid))
        nodes[nid]["inputs"][key] = "{}/{}".format(wf["id"].split("/", 1)[0], name)
    return finalize(nodes, wf["info"], enabled, disabled), ctx


# ---------------------------------------------------------------- time estimates

def format_estimate(minutes, measured):
    text = "{:.0f} min".format(minutes) if minutes >= 10 else "{:.1f} min".format(minutes)
    if minutes >= 90:
        text = "{:.1f} h".format(minutes / 60)
    return ("about " if measured else "~") + text + ("" if measured else " (est.)")


# What a result's context says that was read from its file, not asked for: the frame rate, and the frame size of a
# workflow whose settings do not set one.
FROM_THE_FILE = {"seed", "fps"}


def _asked(recorded, ctx):
    return {k: v for k, v in recorded.items()
            if k not in FROM_THE_FILE and not (k in ("width", "height") and k not in ctx)}


def _by_duration(row, duration):
    """(minutes, measured) from a row of {seconds: [minutes, measured]}: the nearest length, scaled when not the same."""
    nearest = min(row, key=lambda d: abs(float(d) - duration))
    minutes, measured = row[nearest]
    if float(nearest) != duration:
        return minutes * duration / float(nearest), False
    return minutes, measured


def estimate(wf, settings, history=()):
    """Expected minutes for one job: from earlier runs with the same settings, else the profile's table."""
    schema = describe(wf)
    ctx = context(schema, settings)
    same = [h["seconds"] for h in history if h.get("workflow") == wf["id"] and h.get("seconds")
            and _asked(h.get("context") or {}, ctx) == ctx]
    if same:
        minutes = sum(same[:3]) / len(same[:3]) / 60
        return {"minutes": minutes, "measured": True, "text": format_estimate(minutes, True) + ", from your earlier runs"}

    table = wf["profile"].get("estimate")
    row = table and table["table"].get("/".join(str(ctx.get(k)) for k in table.get("key", [])))
    duration = ctx.get("duration")
    if not row or not duration:
        return {"minutes": None, "measured": False, "text": "no estimate yet (it appears after the first run)"}
    minutes, measured = _by_duration(row, duration)
    if "width" in ctx and table.get("base_pixels"):
        ratio = ctx["width"] * ctx["height"] / float(table["base_pixels"])
        if abs(ratio - 1.0) > 0.02:
            minutes, measured = minutes * ratio ** 1.5, False
    # A step some choices add after the render, timed on its own (an upscale): {"when": {...}, "table": {"5": [m, measured]}}.
    # The sum was never timed as one run, so it is an estimate.
    for extra in table.get("add", []):
        if _matches(extra.get("when", {}), ctx):
            minutes, measured = minutes + _by_duration(extra["table"], duration)[0], False
    minutes *= ctx.get("clips", 1)
    return {"minutes": minutes, "measured": measured, "text": format_estimate(minutes, measured)}

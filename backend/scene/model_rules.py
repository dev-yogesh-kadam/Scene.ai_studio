"""Which generation models an organization may use (Task 31, 28-organization-page-models.md).

An organization's `model_source` (migration 0048) is one of:
- "both" (the default): every model, as before;
- "comfyui": only models that run through ComfyUI;
- "paid": only models at a paid provider (OpenRouter, ElevenLabs and any other paid API).
The choice only narrows: a model off for the whole Studio (credits.enabled) stays off.

The one rule, used by every place that lists, prices, plans, queues or sends a model:
- source_of(wf) says whether a model is "comfyui" or "paid" (None: it fits neither, or can't be told);
- allows(choice, source) says whether an organization with that choice may use it. For a narrowed organization a model
  that fits neither is refused.
The organization is the project's (the one that pays), never the person's: someone in two organizations gets each one's
own models, and a Studio admin working in an organization follows its choice too. Only the console's own test run of a
workflow (no project) is left out.

Not covered: the agent's own thinking on Claude, and edits that use no generation model (edit/*: cutting, captions,
motion, export), which never reach a model provider."""

from .db import as_everyone

CHOICES = ("both", "comfyui", "paid")
WORDS = {"both": "Both", "comfyui": "ComfyUI models only", "paid": "Paid API models only"}
SOURCE_WORDS = {"comfyui": "ComfyUI", "paid": "Paid API", None: "Neither (refused when narrowed)"}

# Each model provider kind (providers/base.MODEL_KINDS) and what it counts as. A kind not here fits neither: a narrowed
# organization may not use its models. (A dict, so a kind added later, or a test's, can say what it is.)
KIND_SOURCE = {"comfyui": "comfyui", "openrouter": "paid", "elevenlabs": "paid"}

# The groups the console lists a choice's models in, and the words when a choice leaves one empty. A model's group is
# its folder, but audio is split by what it makes, so "no voice model" is said by name.
GROUPS = (
    ("video", "Video", "video"),
    ("image", "Image", "image"),
    ("voice", "Voice", "voice"),
    ("music", "Music", "music"),
    ("sound", "Sound effects", "sound effect"),
    ("audio", "Other audio", "audio"),
    ("upscale", "Upscale", "upscale"),
)
GROUP_WORDS = {key: words for key, _, words in GROUPS}

# ---- Task 34: paid models shown locked, and where new organizations start

# Every organization starts on "ComfyUI models only" (migration 0049, orgs.create): a Studio admin changes it to Both
# when it buys a plan (the console's Add credits, "From a plan", can do it in the same step).
NEW_ORG_CHOICE = "comfyui"
NEW_ORG_WORDS = "New organizations start on ComfyUI models only."
# For an organization on "ComfyUI models only", a paid model on for everyone stays in the lists, after the others,
# flagged `locked: LOCKED`: gray, with a lock, never chosen. The page never works this out by itself.
LOCKED = "purchase"
PURCHASE_TITLE = "Purchase credits to use this model"
NEED_CREDITS = "These need purchased credits."
OWNER_LINE = "Pick a plan and contact the Scene.ai team to open paid models."


def locked(choice, source):
    """LOCKED when a model of this source is shown locked to an organization with this choice (a paid model on
    "ComfyUI models only"), else None. A locked model is still refused everywhere, as Task 31 refuses it."""
    return LOCKED if choice == "comfyui" and source == "paid" else None


def purchase_text(model, org_name):
    return "{} is a paid model. {} can use ComfyUI models now.".format(model or "This model", org_name or "This organization")


def ask_line(org_name, owner):
    return OWNER_LINE if owner else "Ask the Owner of {} to purchase credits.".format(org_name or "the organization")


def purchase_words(org_name, owner):
    """The pop-up's words for a locked model, `{model}` left for the page to fill: {"title", "text", "ask"}."""
    return {"title": PURCHASE_TITLE, "text": purchase_text("{model}", org_name), "ask": ask_line(org_name, owner)}


def kind_source(kind):
    """What a provider kind counts as: "comfyui", "paid" or None."""
    return KIND_SOURCE.get(kind)


def source_of(wf):
    """Whether a model (a workflow, catalog.load's shape) is a ComfyUI model ("comfyui") or a paid API model ("paid").
    None when it is neither, its providers disagree, or it can't be told. Edits (no provider) are None too: callers ask
    is_model first."""
    provider = ((wf or {}).get("profile") or {}).get("provider")
    if not isinstance(provider, dict):
        return None
    kinds = provider.get("kinds")
    if not kinds:
        return None
    found = {kind_source(k) for k in kinds}
    if len(found) != 1:
        return None
    source = found.pop()
    if source == "paid" and provider.get("comfy"):   # a ComfyUI graph never counts as paid
        return None
    return source


def is_model(workflow_id):
    """Whether a workflow id is a generation model (a provider's), the only things this choice is about."""
    from .providers.workflows import is_provider_id
    return bool(workflow_id) and is_provider_id(str(workflow_id))


def allows(choice, source):
    """Whether an organization with this choice may use a model of this source."""
    if choice in (None, "", "both"):
        return True
    return source is not None and source == choice


def group_of(wf, workflow_id=None):
    """The console's group of a model: video, image, voice, music, sound, audio or upscale."""
    wid = str(workflow_id or (wf or {}).get("id") or "")
    folder = wid.split("/", 1)[0]
    capability = (((wf or {}).get("profile") or {}).get("provider") or {}).get("capability")
    if folder == "upscaler" or capability in ("upscale_video", "upscale_image"):
        return "upscale"
    if folder == "audio":
        return {"speech": "voice", "music": "music", "sound_effect": "sound"}.get(capability, "audio")
    return folder if folder in ("video", "image") else "audio"


# ---- the organization of a project

def org_of_project(db, project_id):
    """{"id", "ref", "name", "model_source"} of the organization a project (or module) is in, or None."""
    if not project_id:
        return None
    with as_everyone():
        return db.one("SELECT o.id, o.ref, o.name, o.model_source FROM projects q "
                      "JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) "
                      "JOIN organizations o ON o.id = t.org_id WHERE q.id = ?", (project_id,))


def org_by_id(db, org_id):
    if not org_id:
        return None
    with as_everyone():
        return db.one("SELECT id, ref, name, model_source FROM organizations WHERE id = ?", (org_id,))


def choice_of_project(db, project_id):
    org = org_of_project(db, project_id)
    return (org or {}).get("model_source") or "both"


# ---- words

def not_here(org_name):
    return "This model isn't available in {}. Choose another one.".format(org_name or "this organization")


def none_left(org_name, group):
    return "{} has no {} model available. Ask the Studio admin.".format(org_name or "This organization",
                                                                        GROUP_WORDS.get(group, group))


def empty_words(group):
    return "With this choice there is no {} model.".format(GROUP_WORDS.get(group, group))


# ---- the checks

def problem(org, workflow_id, wf):
    """Why an organization may not use this model (the words for its people), or None. `org` as org_of_project's."""
    if not org or (org.get("model_source") or "both") == "both" or not is_model(workflow_id):
        return None
    if allows(org["model_source"], source_of(wf)):
        return None
    return not_here(org.get("name"))


def problem_for_project(db, project_id, workflow_id, wf):
    return problem(org_of_project(db, project_id), workflow_id, wf)


def send_problem(org, provider_kind):
    """The last check, just before a send: whether this organization may use the provider actually chosen (a failover
    to another provider of the same model may not cross to a type that isn't allowed)."""
    if not org or (org.get("model_source") or "both") == "both":
        return None
    if allows(org["model_source"], kind_source(provider_kind)):
        return None
    return not_here(org.get("name"))


def keep(choice, workflows):
    """Of {workflow id: wf} (or [(id, wf)]), the ids an organization with this choice may use. Edits always stay."""
    pairs = workflows.items() if isinstance(workflows, dict) else workflows
    return {wid for wid, wf in pairs if not is_model(wid) or allows(choice, source_of(wf))}


def choice_for(db, project_id=None, org_id=None):
    """(choice, org) for a project, or an organization when there is no project."""
    org = org_of_project(db, project_id) if project_id else org_by_id(db, org_id)
    return ((org or {}).get("model_source") or "both"), org

"""The library of ready-made motion items: HyperFrames' registry at tag v0.9.22 (blocks and components), fetched by
scripts/fetch_motion_library.py into motion/registry/, and the studio's own items in motion/library/items/.

The agent finds items by words (find), and puts one in a motion project (use): the project gets a line in its
library.json and the agent gets back a mount (one <div> for index.html) with the user's values in it. The item's files
are never written into the project and never enter the conversation: they are copied in when the project is staged for a
render (stage), from the fetched copy, and only a file whose SHA-256 is the one pinned in motion/library.lock.json is
"approved" (it may call fetch(), which BARRED refuses in pages the model writes; the page's policy still keeps it on its
own folder). A file the page writer wrote at the same path wins, and is a normal page with every check.

What each item does in a render here (works, needs the graphics card, slow, fails and why) is in motion/library/index.json,
written by scripts/test_motion_library.py; only items that work are offered. Items that imitate another company's look
(YouTube, Instagram, ChatGPT, Apple devices...) are marked and offered only when the user names that service.
"""

import hashlib
import html
import json
import os
import re
import shutil
import threading
import unicodedata
from pathlib import Path

from .config import ROOT

MOTION_DIR = ROOT / "motion"
REGISTRY_DIR = MOTION_DIR / "registry"
VENDOR_DIR = MOTION_DIR / "vendor"
OWN_DIR = MOTION_DIR / "library" / "items"
INDEX_FILE = MOTION_DIR / "library" / "index.json"
STILLS_DIR = MOTION_DIR / "library" / "stills"
LOCK_FILE = MOTION_DIR / "library.lock.json"
PROJECT_FILE = "library.json"          # in a motion project: the items it mounts
TYPE_DIRS = {"hyperframes:block": "blocks", "hyperframes:component": "components", "hyperframes:example": "examples"}
KINDS = {"hyperframes:block": "block", "hyperframes:component": "component", "hyperframes:example": "example"}
FIND_MOST = 8
ITEMS_MOST = 12                         # items mounted in one project
TEXT_MOST = 2000                        # characters of one text value
MEDIA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,60}\.[A-Za-z0-9]{2,5}$")
PICTURE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
CLIP_TYPES = {".mp4", ".webm", ".mov", ".m4v"}
MODEL_TYPES = {".glb"}                  # a 3D model: a binary glTF the user brought in (glb.py checks it)
MODEL_VARIABLE = re.compile(r"\.glb\b", re.IGNORECASE)   # a words variable that takes a model (its label says .glb)
COLOUR = re.compile(r"^(#[0-9a-fA-F]{3,8}|(?:rgb|rgba|hsl|hsla)\(\s*[0-9.%,\s/+-]{1,60}\)|transparent|[a-z]{3,20})$")
SKIP_FILES = {"TEMPLATE.md", "README.md"}
OFFERED = ("works", "slow")


class LibraryError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- other companies' looks
# Items that imitate a service or a company's product: used only when the user names that service. (name, words that
# mark an item as that look, in its name, title, tags or description)
BRANDS = [("YouTube", ("youtube",)), ("Instagram", ("instagram", "insta-", "ig-")), ("TikTok", ("tiktok",)),
          ("X (Twitter)", ("twitter", "tweet", "x-post", "x-thread", "x.com")), ("Reddit", ("reddit",)), ("Slack", ("slack",)),
          ("Spotify", ("spotify",)), ("ChatGPT", ("chatgpt", "openai")), ("Claude", ("claude", "anthropic")),
          ("Apple", ("apple", "iphone", "ipad", "macos", "ios26", "ios-", "macbook", "airpods", "liquid-glass", "dynamic-island")),
          ("Google", ("google", "gemini")), ("Netflix", ("netflix",)), ("LinkedIn", ("linkedin",)), ("Discord", ("discord",)),
          ("WhatsApp", ("whatsapp",)), ("Facebook", ("facebook", "meta-")), ("Notion", ("notion",)), ("Figma", ("figma",)),
          ("GitHub", ("github",)), ("Stripe", ("stripe",)), ("HeyGen", ("heygen",)), ("Perplexity", ("perplexity",)),
          ("Microsoft", ("microsoft", "windows-", "teams-")), ("Amazon", ("amazon", "alexa")), ("Uber", ("uber",)),
          ("Snapchat", ("snapchat",)), ("Threads", ("threads-",)), ("Shopify", ("shopify",)), ("VS Code", ("vscode", "vs-code", "vs code"))]


def brand_of(item):
    """The company whose look an item imitates, or "" (item: a registry-item.json): the company named in its name or
    title, or its product named in its description ("VS Code workbench", "the macOS arrow"). Not a genre tag
    ("youtube" for an explainer) and not "TikTok-style" captions, which only say how they move."""
    def named(text, mark):
        end = "" if mark.endswith("-") else r"(?![a-z])"
        return re.search(r"(?<![a-z])" + re.escape(mark) + end, text)

    head = " ".join([item.get("name", ""), item.get("title", "")]).lower()
    about = re.sub(r"\b[\w.]+[- ]style\b", " ", str(item.get("description", "")).lower())
    for brand, marks in BRANDS:
        if any(named(head, m) or named(about, m) for m in marks):
            return brand
    return ""


def names_brand(words, brand):
    """Whether the user's words name that service."""
    said = " " + " ".join(str(words or "").lower().split()) + " "
    return any(re.search(r"(?<![a-z])" + re.escape(m.rstrip("-")) + r"(?![a-z])", said)
               for b, marks in BRANDS if b == brand for m in (*marks, brand.lower().split(" (")[0]))


# ---------------------------------------------------------------------------------------------- the catalogue

_lock = threading.Lock()
_cache = {"key": None, "items": {}, "approved": set()}


def _stamp():
    """What the catalogue was read from: when to read it again."""
    def mtime(p):
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return 0
    return (mtime(REGISTRY_DIR / "registry.json"), mtime(LOCK_FILE), mtime(INDEX_FILE), mtime(OWN_DIR))


def _file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe(rel):
    parts = Path(str(rel).replace("\\", "/")).parts
    if not parts or any(p in ("..", "") or ":" in p or p.startswith("/") for p in parts):
        raise LibraryError("an unsafe path in the library: {}".format(rel))
    return Path(*parts).as_posix()


def _read_item(manifest, own):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    folder = manifest.parent
    files = []
    for entry in data.get("files") or []:
        source = folder / _safe(entry["path"])
        if Path(entry["path"]).name in SKIP_FILES or not source.is_file():
            continue
        files.append({"source": source, "target": _safe(entry.get("target") or entry["path"]), "type": entry.get("type", "")})
    if own:   # the studio's own items name their own files' hashes (pinned in its manifest)
        data.setdefault("studio", {})
    primary = next((f for f in files if f["type"] == "hyperframes:snippet"), None) or \
        next((f for f in files if f["type"] == "hyperframes:composition"), None) or (files[0] if files else None)
    dims = data.get("dimensions") or {}
    variables = data.get("variables") or (_page_variables(primary["source"]) if primary else [])
    item = {"name": data["name"], "kind": KINDS.get(data.get("type"), "block"), "title": data.get("title", data["name"]),
            "description": " ".join(str(data.get("description") or "").split()), "tags": list(data.get("tags") or []),
            "width": dims.get("width"), "height": dims.get("height"), "duration": data.get("duration"),
            "variables": [v for v in variables if isinstance(v, dict) and v.get("id")],
            "files": files, "primary": primary, "folder": folder, "own": own, "brand": brand_of(data),
            "hidden": bool((data.get("studio") or {}).get("hidden")), "licence": data.get("license") or data.get("licence") or "",
            "jobs": data.get("jobs") or [], "family": data.get("family") or "", "profile": data.get("profile") or ""}
    # What an item is for (Task 61): an own item says it in its manifest; a registry item gets what its tags say by rule.
    ruled = by_rule(item) if not own else {}
    for key in FIELDS:
        said = data.get(key) if own else None
        item[key] = [v if key == "seconds" else str(v) for v in said] if isinstance(said, list) else ruled.get(key, [])
    return item


def _page_variables(source):
    """The variables an item declares only in its page (data-composition-variables on <html> or its root), when its
    registry-item.json lists none: the 3D, glass and other items of HyperFrames that read them with getVariables."""
    try:
        text = Path(source).read_text(encoding="utf-8", errors="replace")[:60000]
    except OSError:
        return []
    found = re.search(r"\bdata-composition-variables\s*=\s*(?:'([^']*)'|\"([^\"]*)\")", text)
    if not found:
        return []
    try:
        declared = json.loads(html.unescape(found.group(1) if found.group(1) is not None else found.group(2)))
    except ValueError:
        return []
    return declared if isinstance(declared, list) else []


def catalogue():
    """{name: item} of every item there is (offered or not), read again when the files change."""
    key = _stamp()
    with _lock:
        if _cache["key"] == key:
            return _cache["items"]
        items, approved = {}, set()
        try:
            lock = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lock = {}
        approved |= set((lock.get("registry") or {}).get("files", {}).values())
        approved |= set((lock.get("own") or {}).values())
        for manifest in sorted(REGISTRY_DIR.glob("*/*/registry-item.json")):
            try:
                item = _read_item(manifest, own=False)
                items[item["name"]] = item
            except (OSError, ValueError, KeyError, LibraryError):
                continue
        for manifest in sorted(OWN_DIR.glob("*/registry-item.json")):
            try:
                item = _read_item(manifest, own=True)
                items[item["name"]] = item
            except (OSError, ValueError, KeyError, LibraryError):
                continue
        try:
            tested = json.loads(INDEX_FILE.read_text(encoding="utf-8")).get("items", {})
        except (OSError, ValueError):
            tested = {}
        for name, item in items.items():
            item["test"] = tested.get(name) or {}
        _cache.update(key=key, items=items, approved=approved)
        return items


def health():
    """Whether the library is in place here, quickly (no file of the registry is hashed: fetch_motion_library.py --check
    does that): {"ready", "detail"}. The registry, the lock, every pinned package's folder (the Devanagari fonts among
    them), the index of what works, and the studio's own items as the lock pins them."""
    problems = []
    if not (REGISTRY_DIR / "registry.json").is_file():
        problems.append("HyperFrames' registry is not fetched")
    try:
        lock = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lock = None
        problems.append("motion/library.lock.json is missing")
    if lock:
        missing = [p["name"] for p in lock.get("packages") or [] if not (VENDOR_DIR / "{}@{}".format(p["name"], p["version"])).is_dir()]
        if missing:
            problems.append("{} of its libraries and fonts are missing ({})".format(len(missing), ", ".join(missing[:3])))
        changed = [rel for rel, digest in (lock.get("own") or {}).items()
                   if not (OWN_DIR / rel).is_file() or _file_hash(OWN_DIR / rel) != digest]
        if changed:
            problems.append("the studio's own items differ from the lock ({})".format(", ".join(changed[:3])))
    if not INDEX_FILE.is_file():
        problems.append("its index of tested items is missing")
    if not problems:
        return {"ready": True, "detail": ""}
    return {"ready": False, "detail": "The library of ready-made items isn't in place: {}. Run python scripts/fetch_motion_library.py "
                                      "(--check to see).".format("; ".join(problems))}


def approved_hashes():
    catalogue()
    return _cache["approved"]


def offered(item, words=""):
    """Whether the agent may use an item: it worked in the test here, it is not held back, it is not a whole example,
    and another company's look only when the user's words name that company."""
    if item["hidden"] or item["kind"] == "example" or item["test"].get("status") not in OFFERED:
        return False
    return not item["brand"] or names_brand(words, item["brand"])


def previewable(item):
    """Whether an item's still may be shown to anyone in the chat: offered, and not another company's look."""
    return not item["brand"] and offered(item)


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower())


# A few words people use for what the tags call otherwise.
SAME = {"race": "bar chart race ranking", "lower": "lower third lower-third", "subtitles": "captions", "subtitle": "captions",
        "graph": "chart data", "pan": "whip pan transition", "whip": "whip pan transition", "wipe": "transition wipe",
        "phone": "device mock ui iphone", "laptop": "device browser", "logo": "logo reveal", "count": "count up number",
        "counter": "count up number", "numbers": "data chart count", "background": "background texture shader gradient",
        "bg": "background", "intro": "title intro reveal", "title": "title typography", "karaoke": "captions word highlight",
        "map": "map geography", "india": "india map", "bharat": "india map", "carousel": "carousel gallery",
        "transition": "transition", "cut": "transition cut", "3d": "3d three-js 3d-object", "turntable": "product turntable 3d-object",
        "product": "product turntable", "spin": "turntable", "rotate": "turntable", "glb": "glb turntable 3d-object",
        "extruded": "extruded 3d", "exploded": "exploded 3d-object", "glass": "glass refraction", "lottie": "lottie character",
        "shader": "shader transition", "dissolve": "dissolve transition shader", "morph": "morph transition shader"}
KIND_WORDS = {"chart": ("chart", "data", "statistics", "graph"), "map": ("map", "geography"),
              "transition": ("transition", "transition-primitive", "wipe"), "lower-third": ("lower-third", "lower third"),
              "caption": ("captions", "caption-style", "caption"), "carousel": ("carousel", "gallery"),
              "device": ("device", "mock-ui", "ui-props", "phone", "browser", "laptop"),
              "background": ("background", "texture", "gradient", "shader", "webgpu-shader"),
              "title": ("title-card", "typography", "title", "text-effects", "kinetic"), "logo": ("logo",),
              "3d": ("3d", "three-js", "3d-motion", "3d-object"), "overlay": ("overlay",), "counter": ("count", "number", "stat"),
              "glass": ("glass", "refraction"), "lottie": ("lottie",)}


# ---------------------------------------------------------------------------------------------- families and subjects
# Task 61: what an item is for, besides its kind. families: product reveal, logo, lockup, type, transition. fits: the
# subjects it suits (drinks, food...; "any" for every subject). needs: what it takes from the user. seconds: [shortest,
# longest]. shapes: the frames it works in. The studio's own items say these in registry-item.json; a registry item
# gets them by rule from its tags, name and variables (by_rule), and stays empty where the rule can't tell.
FIELDS = ("families", "fits", "needs", "seconds", "shapes")
SHAPE_NAMES = {"16:9": "landscape", "9:16": "portrait", "1:1": "square", "4:5": "portrait"}
FAMILIES = ("product reveal", "logo", "lockup", "type", "transition")
ENDING = ("lockup", "product reveal", "logo", "transition")
FAMILY_WORDS = {   # words for a family, or a motion plan's purpose (Task 60), -> the families it means
    "product reveal": ("product reveal",), "reveal": ("product reveal",), "product": ("product reveal",),
    "packshot": ("product reveal", "lockup"), "logo": ("logo",), "mark": ("logo",), "wordmark": ("logo",),
    "lockup": ("lockup",), "end card": ("lockup",), "endcard": ("lockup",), "cta": ("lockup",), "call to action": ("lockup",),
    "call to act": ("lockup",), "offer": ("lockup",), "price": ("lockup",), "type": ("type",), "title": ("type",),
    "headline": ("type",), "text": ("type",), "words": ("type",), "statement": ("type",), "transition": ("transition",),
    "wipe": ("transition",), "ending": ENDING, "end": ENDING, "outro": ENDING,
}
ENDING_WORDS = ("ending", "end card", "endcard", "outro", "lockup", "packshot")   # in a query: an ad's ending is asked for
AD_WORDS = ("ad", "ads", "advert", "advertisement", "commercial", "tvc", "brand", "promo")   # ...with one of these or a subject
SUBJECTS = {   # a subject as the user says it -> the word in fits
    "drinks": ("drink", "beverage", "beverages", "juice", "soda", "cola", "coffee", "tea", "chai", "beer", "wine", "whisky",
               "whiskey", "spirits", "water", "energy drink", "lassi", "milk", "smoothie"),
    "food": ("snack", "snacks", "restaurant", "chocolate", "biscuit", "biscuits", "pizza", "burger", "bakery", "sweets",
             "mithai", "spice", "spices", "cafe", "meal", "kitchen"),
    "beauty": ("cosmetic", "cosmetics", "skincare", "skin care", "perfume", "fragrance", "makeup", "lipstick", "serum",
               "haircare", "salon", "soap"),
    "tech": ("technology", "phone", "smartphone", "app", "gadget", "laptop", "software", "saas", "headphones", "earbuds",
             "electronics"),
    "fashion": ("apparel", "clothing", "clothes", "shoes", "sneakers", "saree", "kurta", "streetwear", "bag", "bags", "eyewear"),
    "jewellery": ("jewelry", "gold", "diamond", "ring", "watch", "watches"),
    "finance": ("bank", "banking", "insurance", "loan", "fintech", "investment", "investing", "credit card", "payments",
                "mutual fund"),
    "events": ("event", "concert", "festival", "launch", "wedding", "conference", "sale", "diwali", "holi", "new year", "premiere"),
    "automotive": ("car", "cars", "bike", "motorcycle", "scooter", "ev"),
    "retail": ("store", "shop", "shopping", "supermarket", "ecommerce", "delivery"),
    "travel": ("hotel", "resort", "airline", "tourism", "holiday", "trip"),
    "home": ("furniture", "decor", "real estate", "property", "appliance", "appliances"),
    "health": ("fitness", "gym", "pharma", "medicine", "wellness", "hospital", "clinic"),
}
RULE_SUBJECTS = {"drinks": ("drinks", "drink", "beverage", "beverages", "coffee", "beer", "wine", "juice"),
                 "food": ("food", "restaurant", "recipe", "cooking"), "beauty": ("beauty", "cosmetics", "skincare", "fashion-beauty"),
                 "tech": ("tech", "technology", "saas", "software", "gadget"), "fashion": ("fashion", "apparel"),
                 "finance": ("finance", "fintech", "banking", "money"), "events": ("events", "event", "concert", "festival"),
                 "travel": ("travel", "flight", "tourism"), "retail": ("retail", "ecommerce", "e-commerce", "shopping")}
RULE_FAMILIES = (("transition", ("transition", "transition-primitive", "wipe")), ("logo", ("logo",)),
                 ("lockup", ("lockup", "cta", "end-card", "endcard", "outro", "store-badge")),
                 ("product reveal", ("product", "turntable", "packshot")),
                 ("type", ("title-card", "titlecard", "typography", "kinetic", "text-effects", "headline", "tracking")))


def by_rule(item):
    """The Task 61 fields of a registry item, from its tags, name and variables only ({field: [...]}; [] where the
    rule can't tell): families from tag words, fits from subject words in its tags, needs from its variables and
    slots, seconds from its own length, shapes from its size."""
    tags = {str(t).strip().lower() for t in item.get("tags") or []}   # whole tags: "product-demo" is not "product"
    name = str(item.get("name", "")).lower().split("-")
    families = [f for f, marks in RULE_FAMILIES if any(m in tags or m in name for m in marks)]
    fits = [s for s, words in RULE_SUBJECTS.items() if tags & set(words)]
    variables = item.get("variables") or []
    needs = []
    if any(v.get("type") == "image" and "logo" in str(v.get("id", "")).lower() for v in variables):
        needs.append("a logo")
    if any(v.get("type") == "image" and "logo" not in str(v.get("id", "")).lower() for v in variables):
        needs.append("a picture")
    if "slots" in tags:
        needs.append("a video plate")
    if any(v.get("type", "string") == "string" for v in variables):
        needs.append("words")
    seconds = [item["duration"], item["duration"]] if isinstance(item.get("duration"), (int, float)) and item["duration"] > 0 else []
    shapes = []
    if item.get("width") and item.get("height"):
        ratio = item["width"] / item["height"]
        shapes = [s for s, r in (("16:9", 16 / 9), ("9:16", 9 / 16), ("1:1", 1.0)) if abs(ratio - r) < 0.02]
    return {"families": families, "fits": fits, "needs": needs, "seconds": seconds, "shapes": shapes}


def fields_of(item):
    """An item's Task 61 fields as the index keeps them, with its cost (render seconds a second of film, its test's)."""
    out = {k: list(item.get(k) or []) for k in FIELDS}
    out["cost"] = (item.get("test") or {}).get("render_per_second")
    return out


def families_asked(text):
    """The families a family field (or a motion plan's purpose) asks for: "lockup, product reveal" -> {...}."""
    said = " " + _norm(text) + " "
    return {f for word, families in FAMILY_WORDS.items() if " {} ".format(_norm(word).strip()) in said for f in families}


def subjects_asked(text):
    """The fits a subject names ("a cola" -> {"drinks"})."""
    said = " " + _norm(text) + " "
    return {s for s, words in SUBJECTS.items() if any(" {} ".format(_norm(w).strip()) in said for w in (s,) + words)}


def shape_asked(text):
    """landscape, portrait or square from "9:16", "16:9", "1:1", "vertical"... in some words, or ""."""
    said = " " + " ".join(str(text or "").lower().split()) + " "
    for mark, shape in (("9:16", "portrait"), ("16:9", "landscape"), ("1:1", "square"), ("4:5", "portrait"),
                        (" vertical ", "portrait"), (" portrait ", "portrait"), (" landscape ", "landscape"),
                        (" horizontal ", "landscape"), (" square ", "square")):
        if mark in said:
            return shape
    return ""


def kind_of(item):
    """The kind of an item as motion_find names kinds (KIND_WORDS: chart, map, transition...), from its tags, name and
    title, or "" when none fits; the first in KIND_WORDS' order when several do."""
    text = _words(item)
    seen = " {} {} {} ".format(text["tags"], text["name"], text["title"])
    return next((k for k, marks in KIND_WORDS.items() if any(_norm(m) in seen for m in marks)), "")


def _words(item):
    return {"name": _norm(item["name"]), "title": _norm(item["title"]), "tags": _norm(" ".join(item["tags"] + item["jobs"] +
                                                                                                [item["family"], item["profile"]] +
                                                                                                # Task 61's fields are words of the studio's
                                                                                                # own items only (a registry item's come from
                                                                                                # its tags): plain searches rank as before
                                                                                                ((item.get("families", []) + item.get("fits", []))
                                                                                                 if item["own"] else []))),
            "about": _norm(item["description"])}


def _shape_fits(item, shape):
    if shape and item.get("shapes") and item["own"]:   # an own item says the frames it was made and tested for
        return any(SHAPE_NAMES.get(s) == shape for s in item["shapes"])
    if not shape or not item["width"] or not item["height"]:
        return True
    ratio = item["width"] / item["height"]
    return {"landscape": ratio > 1.15, "portrait": ratio < 0.87, "square": 0.87 <= ratio <= 1.15}.get(shape, True)


def summary(item):
    """One item as the agent is shown it: a line, its size and length, its variables (and slots)."""
    def var(v):
        if is_model(v):
            return "{} (model: a .glb media name)".format(v["id"])
        said = "{} ({}{})".format(v["id"], v.get("type", "string"),
                                  ": " + "|".join(str(o.get("value") if isinstance(o, dict) else o) for o in v.get("options") or [])
                                  if v.get("type") == "enum" else "")
        return said
    size = "{}x{}".format(item["width"], item["height"]) if item["width"] else \
        "fits its mount ({})".format(", ".join(item["shapes"])) if item.get("shapes") else "fits its mount"
    out = {"name": item["name"], "line": "{}: {}".format(item["title"], item["description"][:160]), "size": size,
           "seconds": item["duration"] or _component_seconds(item), "variables": [var(v) for v in item["variables"]][:16]}
    if item.get("families"):
        out["family"] = ", ".join(item["families"])
    slots = _slots(item)
    if slots:
        out["slots"] = slots
    if is_paste(item):
        out["paste"] = "markup the page writer puts in a scene (no mount)"
    elif texts_of(item) and not any(v.get("type") == "string" for v in item["variables"]):   # words with an element of their own, changed with motion_use "texts"
        out["texts"] = ["{}: {}".format(i, w) for i, w in texts_of(item)][:8]
    speed = item["test"].get("render_per_second")
    if speed and item["test"].get("status") == "slow":
        out["slow"] = "about {:.0f} s of render a second of film".format(speed)
    elif speed and speed >= HEAVY_RATE:
        out["renders"] = "about {:.0f} s a second of film".format(speed)
    if item["brand"]:
        out["look_of"] = item["brand"]
    return out


# What motion_find shows when it is asked for options and no subject ("what can you do", "show me options"): a varied
# few whose stills read well small (a chart, 3D, a background, a title, a number, captions, a lower third), so the
# agent's two or three previews show the range, not three charts.
SHOWCASE = ("bar-chart-race", "product-turntable", "aurora", "extruded-logo", "count-up", "caption-pill-karaoke", "lt-soft-pill",
            "animated-bar-chart")
GENERAL = {"what", "can", "you", "do", "make", "options", "option", "show", "anything", "everything", "examples", "example",
           "ideas", "idea", "all", "motion", "graphics", "graphic", "something", "kinds", "styles", "style", "ready", "made",
           "items", "item", "effects", "effect", "showcase", "best", "popular", "few", "some", "things", "thing"}


def find(words, kind="", shape="", user_words=None, limit=FIND_MOST, family="", fits=""):
    """At most `limit` offered items that fit the words (and a kind: chart, map, transition, lower-third, caption,
    carousel, device, background, title, logo, 3d, overlay, counter; and a shape: landscape, portrait, square), best
    first. user_words: what the user said (another company's look only when they name it; the words by default).
    family: product reveal, logo, lockup, type, transition (several, comma separated), or a motion plan's purpose
    (ending, title...); fits: the subject (drinks, a cola, skincare...). With either, or when the words ask for an ad's
    ending ("drink ad ending 9:16"), only items of those families come, the studio's own first, those that fit the
    subject before those for any subject; an item made for other subjects only is left out."""
    families = families_asked(family) if family else set()
    said = " {} ".format(_norm(words))
    if not families and any(" {} ".format(w) in said for w in ENDING_WORDS) and \
            (any(" {} ".format(w) in said for w in AD_WORDS) or subjects_asked(words)):
        families = set(ENDING)   # an ad's ending in the words ("drink ad ending 9:16"); not "ending credits roll"
    subjects = subjects_asked(fits) or ({_norm(fits).strip()} if _norm(fits).strip() else set())
    if not subjects and families:
        subjects = subjects_asked(words)
    if families:   # only for an ad's pieces: in a plain search "vertical bar chart" is a kind of chart, not a frame
        shape = shape or shape_asked(words)
    asked = _norm(words).split()
    wanted = set(asked)
    for w in asked:
        wanted |= set(_norm(SAME.get(w, "")).split())
    stop = {"a", "an", "the", "of", "and", "with", "for", "these", "this", "my", "to", "in", "on", "between", "two", "make",
            "me", "some", "five", "lit", "please", "video", "clip", "clips"}
    wanted -= stop
    kind_marks = KIND_WORDS.get(str(kind or "").strip().lower(), ())
    if families:
        return _find_for(wanted - {"9", "16", "1"} - set(AD_WORDS), kind_marks, shape, families, subjects,
                         words if user_words is None else user_words, limit)
    if not kind_marks and wanted <= GENERAL and not subjects:   # options, no subject: the showcase
        everything = catalogue()
        shown = [everything[n] for n in SHOWCASE if n in everything and previewable(everything[n]) and _shape_fits(everything[n], shape)]
        if shown:
            return [summary(i) for i in shown[:max(1, min(limit, FIND_MOST))]]
    found = []
    for item in catalogue().values():
        if not offered(item, words if user_words is None else user_words) or not _shape_fits(item, shape):
            continue
        text = _words(item)
        if kind_marks and not any(_norm(m) in " {} {} {} ".format(text["tags"], text["name"], text["title"]) for m in kind_marks):
            continue
        fit = set(item.get("fits") or [])
        if subjects and fit and "any" not in fit and not subjects & fit:
            continue   # fits without a family: an item made for other subjects only is left out, the rest ranked as ever
        score = 0.0
        for w in wanted:
            pattern = re.compile(r"\b" + re.escape(w))
            score += 4 * bool(pattern.search(text["name"])) + 3 * bool(pattern.search(text["title"])) + \
                2 * bool(pattern.search(text["tags"])) + 1 * bool(pattern.search(text["about"]))
        if asked and " ".join(asked) and _norm(" ".join(asked)).strip() in text["title"]:
            score += 6
        if item["own"]:
            score += 0.5
        if score > 0 or not wanted:
            score += 2 * bool(subjects & fit)   # made for the subject asked: a little ahead
            found.append((-score, item["test"].get("render_per_second") or 99, item["name"], item))
    found.sort(key=lambda f: f[:3])
    return [summary(f[3]) for f in found[:max(1, min(limit, FIND_MOST))]]


def _find_for(wanted, kind_marks, shape, families, subjects, user_words, limit):
    """find for an ad's pieces: items of the families asked (every one of them when none is), that suit the subject;
    the studio's own first, then the best fit to the subject, then the words, then the cheapest to render."""
    found = []
    for item in catalogue().values():
        if not offered(item, user_words) or not _shape_fits(item, shape):
            continue
        if families and not families & set(item.get("families") or []):
            continue
        text = _words(item)
        if kind_marks and not any(_norm(m) in " {} {} {} ".format(text["tags"], text["name"], text["title"]) for m in kind_marks):
            continue
        fits = set(item.get("fits") or [])
        if subjects and fits and "any" not in fits and not subjects & fits:
            continue   # made for other subjects only
        suited = 2 if subjects & fits else 1 if (not fits or "any" in fits) else 0
        score = 0.0
        for w in wanted:
            pattern = re.compile(r"\b" + re.escape(w))
            score += 4 * bool(pattern.search(text["name"])) + 3 * bool(pattern.search(text["title"])) + \
                2 * bool(pattern.search(text["tags"])) + 1 * bool(pattern.search(text["about"]))
        # one of each family before a second of any (a lockup, a reveal, a transition...), within the same rank
        found.append((not item["own"], -suited, -score, item["test"].get("render_per_second") or 99, item["name"], item))
    found.sort(key=lambda f: f[:5])
    most = max(1, min(limit, FIND_MOST))
    if len(families) > 1:   # several families: the best of each first, so an ending gets a lockup, a reveal and a way in
        firsts, rest, seen = [], [], set()
        for f in found:
            fam = next((x for x in f[5].get("families") or [] if x in families), "")
            (rest if fam in seen else firsts).append(f)
            seen.add(fam)
        found = sorted(firsts, key=lambda f: f[:5]) + rest
    return [summary(f[5]) for f in found[:most]]


# ---------------------------------------------------------------------------------------------- putting one in a project

def _root_id(text):
    found = re.search(r"\bdata-composition-id\s*=\s*([\"'])([^\"']+)\1", text)
    return found.group(2) if found else None


def _component_seconds(item):
    if not item["primary"]:
        return None
    try:
        text = item["primary"]["source"].read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError:
        return None
    found = re.search(r"\bdata-composition-duration\s*=\s*[\"']([0-9.]+)", text) or re.search(r"\bdata-duration\s*=\s*[\"']([0-9.]+)", text)
    return float(found.group(1)) if found else None


def is_paste(item):
    """A component that is markup to put in a scene (no composition of its own to mount): the page writer puts it in."""
    if item["kind"] != "component" or not item["primary"]:
        return False
    try:
        page = re.sub(r"<!--.*?-->", "", item["primary"]["source"].read_text(encoding="utf-8", errors="replace"), flags=re.S)
        return not re.search(r"data-composition-id\s*=", page)
    except OSError:
        return False


def _slots(item):
    if not item["primary"]:
        return []
    try:
        text = item["primary"]["source"].read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return list(dict.fromkeys(re.findall(r"\bdata-slot\s*=\s*[\"']([\w-]+)[\"']", text)))[:6]


def check_values(item, values):
    """The user's values for an item, checked against its own list of variables. Returns (values, media names needed).
    Raises LibraryError: an unknown variable, HTML in a text value, a path in a media value, a number out of range."""
    if values in (None, ""):
        values = {}
    if not isinstance(values, dict):
        raise LibraryError("values is an object of variable: value.")
    known = {v["id"]: v for v in item["variables"]}
    out, media = {}, []
    for key, value in values.items():
        spec = known.get(str(key))
        if spec is None:
            raise LibraryError("{} has no variable \"{}\"; its variables: {}.".format(item["name"], str(key)[:60], ", ".join(known) or "none"))
        kind = spec.get("type", "string")
        if is_model(spec):   # a 3D model: one of the render's media, a .glb the user brought in ("" keeps the item's own)
            if value not in ("", None):
                value = _media(key, value, MODEL_TYPES)
                media.append(value)
                value = "assets/" + value
            else:
                value = ""
        elif kind == "string":
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                raise LibraryError("{} is words.".format(key))
            value = str(value)
            if len(value) > TEXT_MOST:
                raise LibraryError("{} is at most {} characters.".format(key, TEXT_MOST))
            if re.search(r"[<>]|&#?\w+;|javascript:|\x00", value, re.IGNORECASE):
                raise LibraryError("{} is plain words: no HTML, no < or >.".format(key))
            if link_or_path(value):   # a page with a link or a path as a value is refused at the render (motion.variable_links)
                raise LibraryError("{} is plain words, not a link or a path (a file goes in as media).".format(key))
            most = spec.get("maxLength")
            if isinstance(most, int) and not isinstance(most, bool) and most > 0 and len(value) > most:
                raise LibraryError("{} is at most {} characters here.".format(key, most))
        elif kind == "number":
            try:
                value = float(value) if not isinstance(value, bool) else None
            except (TypeError, ValueError):
                value = None
            if value is None or value != value:
                raise LibraryError("{} is a number.".format(key))
            low, high = spec.get("min"), spec.get("max")
            if (low is not None and value < float(low)) or (high is not None and value > float(high)):
                raise LibraryError("{} is from {} to {}.".format(key, low, high))
            value = int(value) if value == int(value) else value
        elif kind == "color":
            if not isinstance(value, str) or not COLOUR.match(value.strip()):
                raise LibraryError("{} is a colour: #rrggbb.".format(key))
            value = value.strip()
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise LibraryError("{} is true or false.".format(key))
        elif kind == "enum":
            options = [str(o.get("value") if isinstance(o, dict) else o) for o in spec.get("options") or []]
            if str(value) not in options:
                raise LibraryError("{} is one of: {}.".format(key, ", ".join(options)))
            value = str(value)
        elif kind == "image":
            value = _media(key, value, PICTURE_TYPES if spec.get("accept") == "picture" else PICTURE_TYPES | CLIP_TYPES)
            media.append(value)
            value = "assets/" + value
        else:
            raise LibraryError("{} is a {} variable, which the studio does not fill.".format(key, kind))
        out[str(key)] = value
    return out, media


# A value that is a link or a path, not words: a scheme (https:, file:, data:, javascript:, C:...) followed by more than
# a space, a start at "/" or "\" (also "//"), or a ".." step, once percent-escapes are read ("%2e%2e/"). Words with a
# colon and a space ("Pune: 1, 2"), an ellipsis ("soon...") and a site named in a sentence ("Order at brand.com") stay
# words. The page's policy (motion.POLICY) is the main guard; this refuses such values before a render.
LINK_OR_PATH = re.compile(r"^\s*(?:[A-Za-z][A-Za-z0-9+.-]*:(?=\S)|[\\/])|(?:^|[\\/])\.\.(?:[\\/]|$)")


def link_or_path(value):
    """Whether a text value is a link or a path (LINK_OR_PATH), percent-escapes read up to three times."""
    from urllib.parse import unquote
    text = str(value or "")
    for _ in range(3):
        if LINK_OR_PATH.search(text):
            return True
        decoded = unquote(text)
        if decoded == text:
            return False
        text = decoded
    return bool(LINK_OR_PATH.search(text))


def is_model(spec):
    """Whether a variable takes a 3D model (.glb): a words variable whose label or description names .glb."""
    return spec.get("type", "string") == "string" and bool(MODEL_VARIABLE.search(" ".join(
        str(spec.get(k) or "") for k in ("label", "description"))))


def _media(key, value, types):
    value = str(value or "").strip()
    if not MEDIA_NAME.match(value) or Path(value).suffix.lower() not in types:
        raise LibraryError("{} is the bare file name of one of the render's media ({}), never a path or a link.".format(
            key, "\"product.glb\"" if types == MODEL_TYPES else "\"logo.png\""))
    return value


def _fill_slots(text, slots):
    """The item's page with each named slot's children replaced by a picture or a clip of the render's media."""
    for slot, name in slots.items():
        opening = re.search(r"<(\w+)\b[^>]*\bdata-slot\s*=\s*[\"']" + re.escape(slot) + r"[\"'][^>]*>", text)
        if not opening:
            raise LibraryError("there is no slot \"{}\".".format(slot))
        tag, depth, at = opening.group(1).lower(), 1, opening.end()
        for found in re.finditer(r"<(/?)" + tag + r"\b[^>]*>", text[at:], re.IGNORECASE):
            depth += -1 if found.group(1) else (0 if found.group(0).endswith("/>") else 1)
            if depth == 0:
                end = at + found.start()
                break
        else:
            raise LibraryError("the slot \"{}\" could not be read.".format(slot))
        src = "assets/" + name
        inner = ('<video class="clip" src="{}" data-start="0" muted playsinline></video>'.format(src) if Path(name).suffix.lower() in CLIP_TYPES
                 else '<img src="{}" alt="" />'.format(src))
        text = text[:at] + inner + text[end:]
    return text


def project_items(folder):
    """{"items": {name: {"slots": {...}}}} of a project's library.json, or an empty one."""
    try:
        data = json.loads((Path(folder) / PROJECT_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data.get("items"), dict) else {"items": {}}
    except (OSError, ValueError, AttributeError):
        return {"items": {}}


TEXT_ID = r"<(div|span|p|h[1-6]|strong|em|b|small|li|figcaption|text|tspan)\b([^>]*(?<![\w-])id\s*=\s*[\"']{}[\"'][^>]*)>([^<]{{0,200}})</\1>"


def texts_of(item):
    """The words an item shows that have an element of their own (no variable for them): [(id, its words)], at most 12."""
    if not item["primary"]:
        return []
    try:
        page = item["primary"]["source"].read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    page = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", "", page, flags=re.S | re.I)
    out = []
    for tag, attrs, words in re.findall(r"<(div|span|p|h[1-6]|strong|em|b|small|li|figcaption|text|tspan)\b([^>]*)>([^<]{1,200})</\1>", page):
        ident = re.search(r"(?<![\w-])id\s*=\s*[\"']([\w-]+)[\"']", attrs)
        if ident and words.strip():
            out.append((ident.group(1), " ".join(words.split())[:40]))
    return list(dict(out).items())[:12]


def _check_texts(item, texts):
    texts = texts or {}
    if not isinstance(texts, dict):
        raise LibraryError("texts is an object of element id: words.")
    have = dict(texts_of(item))
    out = {}
    for ident, words in texts.items():
        if ident not in have:
            raise LibraryError("{} has no words with the id \"{}\"; its words: {}.".format(item["name"], str(ident)[:40], ", ".join(have) or "none"))
        words = str(words if isinstance(words, (str, int, float)) and not isinstance(words, bool) else "")
        if not words.strip() or len(words) > 300 or re.search(r"[<>]|&#?\w+;|javascript:|\x00", words, re.IGNORECASE):
            raise LibraryError("{} is plain words of at most 300 characters: no HTML, no < or >.".format(ident))
        out[ident] = words
    return out


def _fill_texts(text, texts):
    for ident, words in texts.items():
        pattern = re.compile(TEXT_ID.format(re.escape(ident)))
        text = pattern.sub(lambda m: "<{}{}>{}</{}>".format(m.group(1), m.group(2), html.escape(words, quote=False), m.group(1)), text, count=1)
    return text


def variant_page(item, variant):
    """The page of an item with the user's words in its own elements and media in its slots, made from the pinned file
    every time it is staged (never kept in the project): (target path, text). Raises LibraryError for a bad value.
    A caption item's variant {"captions": {"style", "words", "seconds", "size"}} gets a transcript's words and times
    (captions.item_page), checked there."""
    if "captions" in variant:
        from . import captions   # captions builds on this module
        made = variant["captions"] if isinstance(variant["captions"], dict) else {}
        try:
            style, words = str(made.get("style") or ""), made.get("words") or []
            seconds, (width, height) = float(made.get("seconds")), [int(v) for v in made.get("size")]
            if captions.STYLES.get(style, ("",))[0] != item["name"] or not isinstance(words, list) or not 0 < seconds <= captions.SECONDS_MOST:
                raise ValueError
            words = [{"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"])} for w in words][:captions.WORDS_MOST]
            text = captions.item_page(style, item["primary"]["source"].read_text(encoding="utf-8", errors="replace"), words, seconds,
                                      width, height)
        except captions.CaptionError as error:
            raise LibraryError(str(error))
        except (TypeError, ValueError, KeyError):
            raise LibraryError("The captions of {} can't be read.".format(item["name"]))
        digest = hashlib.sha256(json.dumps(made, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]
        return re.sub(r"\.html$", "", item["primary"]["target"]) + "-captions-" + digest + ".html", text
    texts = _check_texts(item, variant.get("texts"))
    slots = {k: _media(k, v, PICTURE_TYPES | CLIP_TYPES) for k, v in (variant.get("slots") or {}).items() if k in _slots(item)}
    text = item["primary"]["source"].read_text(encoding="utf-8", errors="replace")
    text = _fill_texts(_fill_slots(text, slots), texts)
    made = {"texts": texts, "slots": slots}
    if variant.get("seconds") is not None:   # a time-driven item (endless) played longer than its own length
        try:
            seconds = round(float(variant["seconds"]), 2)
        except (TypeError, ValueError):
            raise LibraryError("seconds is a number.")
        if not endless(item) or not 0 < seconds <= ENDLESS_MOST:
            raise LibraryError("{} plays at most its own length.".format(item["name"]))
        text, changed = ROOT_DURATION.subn(lambda m: m.group(1) + "{:g}".format(seconds) + m.group(2), text, count=1)
        if not changed:   # its root's length could not be found: refused, never left at its own length unsaid
            raise LibraryError("{}'s length can't be changed here; mount it again for longer.".format(item["name"]))
        made["seconds"] = seconds
    digest = hashlib.sha256(json.dumps(made, sort_keys=True).encode()).hexdigest()[:8]
    return re.sub(r"\.html$", "", item["primary"]["target"]) + "-" + digest + ".html", text


ENDLESS_MOST = 180   # seconds a time-driven item may play
ROOT_DURATION = re.compile(r"(<[^<>]*\bdata-no-timeline\b[^<>]*?\bdata-duration\s*=\s*[\"']|<[^<>]*?\bdata-duration\s*=\s*[\"'](?=[0-9.]+[\"'][^<>]*\bdata-no-timeline\b))[0-9.]+([\"'])")


def endless(item):
    """Whether an item is drawn by the time alone (a WebGPU shader background: data-no-timeline on its root), so it may
    play longer than its own length: its root's length is changed, nothing else."""
    if not item.get("primary") or item["kind"] == "example":
        return False
    try:
        page = item["primary"]["source"].read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError:
        return False
    return bool(re.search(r"<[^<>]*\bdata-composition-id\b[^<>]*\bdata-no-timeline\b", page))


def use(folder, name, values=None, slots=None, start=0.0, duration=None, track=1, width=None, height=None, words="", write=None,
        offered_only=True, texts=None):
    """Put item `name` in the motion project at `folder`: its line in library.json. Its files, and its page with the
    user's words in its own elements (texts) and media in its slots, are made from the pinned files when the project
    is staged for a render (stage_items), never written in the project.
    write(relative path, text): how a project file is written (pages.write's checks); a plain write by default.
    offered_only: False only for the library's own test (scripts/test_motion_library.py), which tries every item.
    Returns {"mount", "item", "media", "note"}."""
    item = catalogue().get(str(name or "").strip())
    if item is None or (offered_only and not offered(item, words or name)):
        hint = " (it imitates {}: only when the user names it)".format(item["brand"]) if item and item["brand"] and \
            item["test"].get("status") in OFFERED and not item["hidden"] else ""
        raise LibraryError("There is no item \"{}\" to use{}. Find one with motion_find.".format(str(name)[:60], hint))
    if not item["primary"]:
        raise LibraryError("{} has no page to mount.".format(item["name"]))
    checked, media = check_values(item, values)
    slots = slots or {}
    if not isinstance(slots, dict):
        raise LibraryError("slots is an object of slot: media name.")
    have = _slots(item)
    filled = {}
    for slot, value in slots.items():
        if slot not in have:
            raise LibraryError("{} has no slot \"{}\"; its slots: {}.".format(item["name"], str(slot)[:40], ", ".join(have) or "none"))
        filled[slot] = _media(slot, value, PICTURE_TYPES | CLIP_TYPES)
        media.append(filled[slot])
    words_in = _check_texts(item, texts)
    write = write or (lambda rel, text: (Path(folder) / rel).parent.mkdir(parents=True, exist_ok=True) or
                      (Path(folder) / rel).write_text(text, encoding="utf-8", newline="\n"))
    listed = project_items(folder)
    if item["name"] not in listed["items"] and len(listed["items"]) >= ITEMS_MOST:
        raise LibraryError("A project mounts at most {} library items.".format(ITEMS_MOST))
    entry = dict(listed["items"].get(item["name"]) or {}, title=item["title"])
    page, text = item["primary"]["target"], item["primary"]["source"].read_text(encoding="utf-8", errors="replace")
    own = float(item["duration"] or _component_seconds(item) or 4)
    stretched = bool(duration) and float(duration) > own + 0.01 and endless(item)   # a shader background, as long as asked
    if stretched and float(duration) > ENDLESS_MOST:
        raise LibraryError("{} plays at most {} s.".format(item["name"], ENDLESS_MOST))
    if filled or words_in or stretched:   # the item's page with the user's words and media: made at the render, from the pinned file
        variant = {"texts": words_in, "slots": filled, **({"seconds": round(float(duration), 2)} if stretched else {})}
        page, _ = variant_page(item, variant)
        variants = [v for v in entry.get("variants", []) if v != variant]
        entry["variants"] = (variants + [variant])[-4:]
    if is_paste(item):   # markup for a scene: the page writer gets it (page_build), with these values, and puts it in
        entry.update(paste=True, values=checked)
        listed["items"][item["name"]] = entry
        write(PROJECT_FILE, json.dumps(listed, indent=1, ensure_ascii=False))
        return {"mount": None, "item": item["name"], "media": sorted(set(media)),
                "note": "Markup for a scene, not a mount: name it in page_build's brief (the scene and its time); the page "
                        "writer is given it and puts it in. Its text never comes here."}
    seconds = round(float(duration), 2) if stretched else min(float(duration), own) if duration else own   # longer than its own length, an item goes blank at its end
    longer = bool(duration) and float(duration) > own + 0.01 and not stretched
    w, h = int(width or item["width"] or 1920), int(height or item["height"] or 1080)
    mount_id = "lib-{}-{}".format(item["name"], hashlib.sha256(json.dumps([checked, filled, words_in, start]).encode()).hexdigest()[:6])
    attrs = [("id", mount_id), ("class", "clip"), ("data-composition-id", _root_id(text) or item["name"]),
             ("data-composition-src", page), ("data-start", "{:g}".format(float(start or 0))), ("data-duration", "{:g}".format(seconds)),
             ("data-track-index", str(int(track or 1))), ("data-width", str(w)), ("data-height", str(h))]
    if checked:
        attrs.append(("data-variable-values", json.dumps(checked, ensure_ascii=False)))
    mount = "<div {}></div>".format(" ".join('{}="{}"'.format(k, html.escape(str(v), quote=True)) for k, v in attrs))
    # Kept with the project too: page_build gives the writer these mounts to put in, as they are.
    entry["mounts"] = ([m for m in entry.get("mounts", []) if 'id="{}"'.format(mount_id) not in m] + [mount])[-4:]
    listed["items"][item["name"]] = entry
    write(PROJECT_FILE, json.dumps(listed, indent=1, ensure_ascii=False))
    speed = float(item["test"].get("render_per_second") or 0)
    return {"mount": mount, "item": item["name"], "media": sorted(set(media)),
            "note": "Put the mount in index.html as it is (inside the root, at its time). Its files come in at the render." +
                    (" It plays {:g} s, its own length: for longer, hold the next scene's start or mount it again.".format(own)
                     if longer else "") +
                    (" It is heavy to draw (about {:.0f} s of render a second of film): keep it short; the render says its "
                     "expected time before it starts.".format(speed) if speed >= HEAVY_RATE else "")}


# ---------------------------------------------------------------------------------------------- expected render time

# From Part 1's measurements (index.json, scripts/test_motion_library.py): a render of a plain page takes
# base_render_seconds (Chrome's start and the encoder, for 2 s of film), and each item adds its render_per_second: the
# extra time of its 2 s test render over a plain page's, per second. Most of that extra is the item's start (WebGL,
# a model, its shaders), paid once: measured on 27 Dec 2026, a film of the product turntable took 23 s for 6 s and
# 45.5 s for 18 s (check, render and review sheets), about 1.9 s a second where the test said 8.1 + 1. So an item costs
# ITEM_ONCE of its test extra once and ITEM_EACH of it each second it plays; a WebGPU item adds the card's start.
# Checked against the Part 6 samples: shader transition 4 s, 20 s said, 17 s taken; aurora (WebGPU) 5 s, 28 s, 30 s.
PLAIN_RATE = 1.0          # seconds of render a second of a plain page, 1920x1080 at 30 fps
CHECK_SECONDS = 5         # HyperFrames' check before the render and the review sheets after it, past base_render_seconds
ITEM_ONCE, ITEM_EACH = 0.5, 0.125
GPU_START = 10            # seconds: the graphics card's probe and start for a WebGPU item
HEAVY_RATE = 5.0          # an item whose test said this much a second is named in motion_find as heavy
HEAVY_SECONDS = 60        # a film expected to take longer says its time before the render starts


def said_time(seconds):
    """"about 40 s", "about 3 min"."""
    seconds = max(1, int(round(seconds)))
    if seconds < 30:
        return "under half a minute"
    return "about {} s".format(int(round(seconds, -1))) if seconds < 90 else "about {} min".format(int(round(seconds / 60)))


def expected_render(folder, fps=30):
    """How long a project's whole render is expected to take here: {"seconds", "items": [the heavy items it mounts]}, or
    None when its index.html can't be read. From Part 1's measurements, scaled by the film's frames (size and fps)."""
    folder = Path(folder)
    try:
        page = (folder / "index.html").read_text(encoding="utf-8", errors="replace")[:PAGE_READ]
    except OSError:
        return None
    root = next(iter(re.findall(r"<[^<>]*\bdata-composition-id\s*=[^<>]*>", page)), "")
    said = {k.lower(): v for k, v in re.findall(r"\b(data-width|data-height|data-duration)\s*=\s*[\"']([^\"']*)[\"']", root, re.I)}
    try:
        width, height, seconds = float(said["data-width"]), float(said["data-height"]), float(said["data-duration"])
    except (KeyError, ValueError):
        return None
    if not (0 < seconds <= 600 and 0 < width <= 8000 and 0 < height <= 8000):
        return None
    frames = (width * height) / (1920 * 1080) * (max(1, int(fps)) / 30)
    try:
        base = float(json.loads(INDEX_FILE.read_text(encoding="utf-8")).get("base_render_seconds") or 7.3)
    except (OSError, ValueError):
        base = 7.3
    extra, fixed, heavy, items = 0.0, 0.0, [], catalogue()
    for name, entry in list(project_items(folder)["items"].items())[:ITEMS_MOST]:
        item = items.get(name)
        rate = float((item or {}).get("test", {}).get("render_per_second") or 0) if item else 0.0
        if not rate or not isinstance(entry, dict):
            continue
        # only the mounts that are in index.html now (the writer may have left one out or the project moved on)
        spans = [float(m.group(1)) for mount in entry.get("mounts") or []
                 for ident in [re.search(r'\bid="([^"]+)"', mount)] if ident and 'id="{}"'.format(ident.group(1)) in page
                 for m in [re.search(r'data-duration="([0-9.]+)"', mount)] if m]
        if not spans:
            continue
        extra += rate * (ITEM_ONCE + ITEM_EACH * min(seconds, sum(spans)))
        if any("webgpu" in str(t).lower() for t in item["tags"]):
            fixed = GPU_START
        if rate >= HEAVY_RATE:
            heavy.append(name)
    return {"seconds": round(base + CHECK_SECONDS + fixed + frames * (PLAIN_RATE * seconds + extra)), "items": heavy}


PAGE_READ = 400_000   # characters of index.html read for its root


# ---------------------------------------------------------------------------------------------- staging for a render

def _place(source, target):
    """A library file put in a staged project: a hard link for a picture, font or binary (fast, and nothing writes to
    them), always a copy of a text file, which staging rewrites and seals (a link would change the library itself)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if Path(source).suffix.lower() in TEXT_TYPES | {".txt", ".md", ".mjs", ".ts"}:
        shutil.copyfile(source, target)
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def stageable(item):
    """Whether an item may be staged for a user's render: tested here (works or slow), not held back, not a whole
    example. (Another company's look is checked when motion_use puts it in, with the user's words.)"""
    return not item["hidden"] and item["kind"] != "example" and item["test"].get("status") in OFFERED


def stage_items(project, any_item=False):
    """The files of the items a staged project mounts, copied in where the project has no file of its own at that
    path. Returns the project paths that are approved: copied from the library with the pinned SHA-256. An item that
    may not be staged (stageable) is left out, and the check then says its mount names a file that isn't there.
    any_item: every item (the item test, and samples made for the user before an item is offered)."""
    approved, pinned = set(), approved_hashes()
    items = catalogue()
    for name, entry in list(project_items(project)["items"].items())[:ITEMS_MOST]:
        item = items.get(name)
        if item is None or not (any_item or stageable(item)):
            continue
        for variant in (entry.get("variants") or [])[:4] if isinstance(entry, dict) else []:
            try:   # made from the pinned page with checked words and media names: approved as the page itself is
                target, text = variant_page(item, variant if isinstance(variant, dict) else {})
            except (LibraryError, OSError, AttributeError):
                continue
            if not (project / target).exists() and _file_hash(item["primary"]["source"]) in pinned:
                (project / target).parent.mkdir(parents=True, exist_ok=True)
                (project / target).write_text(text, encoding="utf-8")
                approved.add(target)
        for entry in item["files"]:
            target = project / entry["target"]
            if target.exists():
                if target.is_file() and _file_hash(target) in pinned and _file_hash(target) == _file_hash(entry["source"]):
                    approved.add(entry["target"])
                continue
            _place(entry["source"], target)
            if _file_hash(target) in pinned:
                approved.add(entry["target"])
    return approved


# The libraries the items name on a CDN, loaded from the pinned copies in motion/vendor/ (staged in lib/). Never a
# version swapped for another: an item that names three@0.147.0 gets 0.147.0.
CDN = r"(?:https?:)?//(?:cdn\.jsdelivr\.net/npm|unpkg\.com)/"
VENDORED = [
    (re.compile(CDN + r"three@(0\.128\.0|0\.147\.0|0\.170\.0|0\.181\.2|0\.184\.0)/\+esm", re.I),
     lambda m: ("three@" + m.group(1), "build/three.module.js")),
    (re.compile(CDN + r"three@(0\.128\.0|0\.147\.0|0\.170\.0|0\.181\.2|0\.184\.0)/((?:build|examples/jsm|examples/js)/[\w./-]*?)(?:/\+esm)?(?=[\"'`\s)]|$)", re.I),
     lambda m: ("three@" + m.group(1), m.group(2))),
    (re.compile(r"(?:https?:)?//cdnjs\.cloudflare\.com/ajax/libs/three\.js/r128/three(\.min)?\.js", re.I),
     lambda m: ("three@0.128.0", "build/three.min.js")),
    (re.compile(CDN + r"d3@7(?:\.\d+\.\d+)?/dist/(d3(?:\.min)?\.js)", re.I), lambda m: ("d3@7.9.0", "dist/d3.min.js")),
    (re.compile(CDN + r"topojson-client@3(?:\.1\.0)?/dist/(topojson-client(?:\.min)?\.js)", re.I),
     lambda m: ("topojson-client@3.1.0", "dist/topojson-client.min.js")),
    (re.compile(CDN + r"d3-delaunay@6\.0\.4/dist/(d3-delaunay(?:\.min)?\.js)", re.I), lambda m: ("d3-delaunay@6.0.4", "dist/d3-delaunay.min.js")),
    (re.compile(CDN + r"clipper-lib@6\.4\.2/clipper\.js", re.I), lambda m: ("clipper-lib@6.4.2", "clipper.js")),
    (re.compile(CDN + r"lottie-web@5\.12\.2/build/player/(lottie(?:_light)?(?:\.min)?\.js)", re.I),
     lambda m: ("lottie-web@5.12.2", "build/player/" + m.group(1).replace(".min.js", ".js").replace(".js", ".min.js"))),
    (re.compile(CDN + r"us-atlas@3(?:\.0\.1)?/([\w-]+\.json)", re.I), lambda m: ("us-atlas@3.0.1", m.group(1))),
    (re.compile(CDN + r"world-atlas@2(?:\.0\.2)?/([\w-]+\.json)", re.I), lambda m: ("world-atlas@2.0.2", m.group(1))),
    (re.compile(CDN + r"es-atlas@0\.6\.0/(es/[\w-]+\.json)", re.I), lambda m: ("es-atlas@0.6.0", m.group(1))),
    (re.compile(r"(?:https?:)?//cdn\.jsdelivr\.net/fontsource/fonts/inter@latest/latin-(\d{3})-normal\.woff2", re.I),
     lambda m: ("@fontsource/inter@5.2.8", "files/inter-latin-{}-normal.woff2".format(m.group(1)))),
    (re.compile(CDN + r"@fontsource-variable/roboto-flex@5\.2\.8/files/([\w-]+\.woff2)", re.I),
     lambda m: ("@fontsource-variable/roboto-flex@5.2.8", "files/" + m.group(1))),
]
TEXT_TYPES = {".html", ".css", ".js", ".mjs", ".svg", ".json"}


def vendor_link(found):
    """(package, path in it) of a CDN link the items use, or None."""
    for pattern, local in VENDORED:
        m = pattern.fullmatch(found) or pattern.match(found)
        if m:
            return local(m)
    return None


def rewrite_vendored(text):
    """A file's text with the CDN links of VENDORED pointed at ./lib/<package>/<path>. Returns (text, {package})."""
    used = set()

    def local(m, make):
        package, path = make(m)
        if not (VENDOR_DIR / package / path).exists() and not path.endswith("/"):
            return m.group(0)   # not here: left as it is, and the check refuses it as a link to the web
        used.add(package)
        return "./lib/{}/{}".format(package, path)

    for pattern, make in VENDORED:
        text = pattern.sub(lambda m, make=make: local(m, make), text)
    return text, used


def stage_vendor(project, packages):
    """The packages a staged project names, put in lib/ from motion/vendor/ (hard links where the disk allows)."""
    for package in sorted(packages):
        source = VENDOR_DIR / package
        if not source.is_dir():
            continue
        for path in source.rglob("*"):
            if path.is_file():
                target = project / "lib" / package / path.relative_to(source)
                if not target.exists():
                    _place(path, target)


def three_version(packages):
    found = sorted(p for p in packages if p.startswith("three@") and (VENDOR_DIR / p / "build" / "three.module.js").is_file())
    return found[-1] if found else None


# ---------------------------------------------------------------------------------------------- Devanagari

DEVANAGARI_FONTS = {"Noto Sans Devanagari": ("@fontsource/noto-sans-devanagari@5.2.8", "noto-sans-devanagari"),
                    "Mukta": ("@fontsource/mukta@5.2.8", "mukta"), "Baloo 2": ("@fontsource/baloo-2@5.2.7", "baloo-2")}
FONT_WEIGHTS = ("400", "500", "600", "700", "800")
DEVANAGARI_RANGE = "U+0900-097F, U+1CD0-1CF9, U+200C-200D, U+20A8, U+20B9, U+20F0, U+25CC, U+A830-A839, U+A8E0-A8FF, U+11B00-11B09"
SPLIT_JS = """/* hfSplit: split an element's words into spans for letter or word effects without breaking Hindi or Marathi:
   "graphemes" keeps each akshara (a consonant with its vowel signs and virama joins) whole, by Intl.Segmenter. */
(function () {
  function split(el, by) {
    var text = el.textContent || "", parts = [];
    if (by === "words") { parts = text.split(/(\\s+)/); }
    else if (typeof Intl !== "undefined" && Intl.Segmenter) {
      var seg = new Intl.Segmenter(document.documentElement.lang || "hi", { granularity: "grapheme" });
      for (var s of seg.segment(text)) parts.push(s.segment);
      /* join a cluster that ends with a virama (U+094D) to the next, so a conjunct (क्ष, त्र, श्र) stays one */
      var joined = [];
      for (var i = 0; i < parts.length; i++) {
        if (joined.length && /\\u094D$/.test(joined[joined.length - 1])) joined[joined.length - 1] += parts[i];
        else joined.push(parts[i]);
      }
      parts = joined;
    } else { parts = Array.from(text); }
    el.textContent = "";
    var spans = [];
    parts.forEach(function (p) {
      if (/^\\s+$/.test(p)) { el.appendChild(document.createTextNode(p)); return; }
      var span = document.createElement("span");
      span.style.display = "inline-block";
      span.textContent = p;
      el.appendChild(span);
      spans.push(span);
    });
    return spans;
  }
  window.hfSplit = split;
})();
"""


FAMILY = re.compile(r"font-family\s*:\s*([^;{}<>]+)", re.IGNORECASE)
GENERIC = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-sans-serif", "ui-serif", "ui-monospace",
           "inherit", "initial", "unset", "emoji", "math", "-apple-system", "blinkmacsystemfont"}


def devanagari_css(families=()):
    """@font-face rules of the three Devanagari fonts; and for each other family a page names, Noto Sans Devanagari
    for the Devanagari letters only (unicode-range), so Hindi or Marathi words in an item set in Inter come out whole."""
    rules = []
    for family, (package, stem) in DEVANAGARI_FONTS.items():
        for weight in FONT_WEIGHTS:
            for subset in ("devanagari", "latin"):
                path = "./{}/files/{}-{}-{}-normal.woff2".format(package, stem, subset, weight)
                rules.append("@font-face{{font-family:\"{}\";font-style:normal;font-weight:{};font-display:block;"
                             "src:url(\"{}\") format(\"woff2\");{}}}".format(
                                 family, weight, path, "unicode-range:" + DEVANAGARI_RANGE + ";" if subset == "devanagari" else ""))
    package, stem = DEVANAGARI_FONTS["Noto Sans Devanagari"]
    for family in families:
        for weight in FONT_WEIGHTS:
            rules.append("@font-face{{font-family:\"{}\";font-style:normal;font-weight:{};font-display:block;src:url(\"./{}/files/"
                         "{}-devanagari-{}-normal.woff2\") format(\"woff2\");unicode-range:{};}}".format(
                             family, weight, package, stem, weight, DEVANAGARI_RANGE))
    # Tracking pulls a word's letters apart and cuts its headline bar: none in a page (or part) said to be Hindi or Marathi.
    rules.append(":lang(hi) *, :lang(mr) *, :lang(ne) *, :lang(sa) * { letter-spacing: 0 !important; }")
    return "\n".join(rules) + "\n"


def families_in(words):
    """The font families named in a project's styles (not the generic ones, not ours), at most 24."""
    found = []
    for value in FAMILY.findall(words):
        for name in value.split(","):
            name = name.strip().strip("\"'").strip()
            if name and re.match(r"^[A-Za-z][A-Za-z0-9 _-]{0,40}$", name) and name.lower() not in GENERIC and \
                    name not in DEVANAGARI_FONTS and name not in found:
                found.append(name)
    return found[:24]


def stage_devanagari(project, words):
    """The Devanagari fonts (named, or any Devanagari letter in its words) and hfSplit, when a staged project needs
    them: lib/devanagari.css and lib/hf-split.js, both linked from index.html."""
    wants_fonts = any(f in words for f in DEVANAGARI_FONTS) or bool(re.search("[ऀ-ॿ]", words))
    wants_split = "hfSplit" in words
    if not (wants_fonts or wants_split):
        return
    lib = project / "lib"
    lib.mkdir(exist_ok=True)
    links = ""
    if wants_fonts:
        stage_vendor(project, {p for p, _ in DEVANAGARI_FONTS.values()})
        (lib / "devanagari.css").write_text(devanagari_css(families_in(words)), encoding="utf-8")
        links += '<link rel="stylesheet" href="lib/devanagari.css">'
    if wants_split:
        (lib / "hf-split.js").write_text(SPLIT_JS, encoding="utf-8")
        links += '<script src="lib/hf-split.js"></script>'
    index = project / "index.html"
    if index.is_file():
        page = index.read_text(encoding="utf-8", errors="replace")
        if links in page:   # staged before (localise runs again when a page still named the web)
            return
        page = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + links, page, count=1, flags=re.IGNORECASE) \
            if re.search(r"<head[^>]*>", page, re.IGNORECASE) else links + page
        index.write_text(page, encoding="utf-8")


def still_of(name):
    """The still of an item made by the test (a JPEG), or None."""
    item = catalogue().get(str(name or ""))
    if item is None:
        return None
    path = STILLS_DIR / "{}.jpg".format(item["name"])
    return path if path.is_file() else None


WRITER_PASTE_CHARS = 40_000   # characters of paste markup given to the page writer in one call


def writer_part(folder):
    """What the page writer is told of the library items a project uses (page_build): each mount to put in index.html
    as it is, with its variables; and the markup of a paste item, with the values to give it. "" when there are none."""
    listed = project_items(folder)["items"]
    if not listed:
        return ""
    items, lines, room = catalogue(), [], WRITER_PASTE_CHARS
    written = None   # the project's own pages, flattened, read once: a paste item already in them is not sent again

    def flat(text):
        return " ".join(re.sub(r"<!--.*?-->", " ", text, flags=re.S).split())

    for name, entry in list(listed.items())[:ITEMS_MOST]:
        item = items.get(name)
        if item is None:
            continue
        variables = ", ".join("{} ({})".format(v["id"], v.get("type", "string")) for v in item["variables"]) or "none"
        if entry.get("paste"):
            try:
                text = item["primary"]["source"].read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if written is None:
                written = " ".join(flat(p.read_text(encoding="utf-8", errors="replace")) for p in Path(folder).rglob("*.html")
                                   if p.relative_to(folder).parts[0] != "lib")
            mark = flat(text)[:400]
            if len(mark) >= 80 and mark in written:
                lines.append("- {}: its markup is already in the project's pages (not repeated here); its values: {}.".format(
                    name, json.dumps(entry.get("values") or {}, ensure_ascii=False)))
                continue
            if len(text) > room:
                lines.append("- {} (markup too long to give here: leave it out and say so in your notes)".format(name))
                continue
            room -= len(text)
            lines.append("- {}: markup to put in the scene the brief names, as it is (its script reads these values: {}; "
                         "set them in that scene's own variables). Its variables: {}.\n```html\n{}\n```".format(
                             name, json.dumps(entry.get("values") or {}, ensure_ascii=False), variables, text))
        else:
            for mount in entry.get("mounts") or []:
                lines.append("- {}: `{}` (variables: {})".format(name, mount, variables))
    if not lines:
        return ""
    return ("Library items in this project (ready-made, tested here). Put each mount in index.html inside the root as it "
            "is, at the time the brief gives (change only data-start, data-duration and data-track-index); never write "
            "the files it names: the studio copies them in at the render, and a file you write at that path replaces the "
            "item. Change a value only in data-variable-values, as plain words.\n" + "\n".join(lines))

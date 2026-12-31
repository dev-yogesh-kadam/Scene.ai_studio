"""Shared memory: everything the studio keeps for a project, which the user browses on the canvas and the agent plans with.

The Shared memory tab shows two parts:
- assets: what the user saved for reuse on purpose (the Assets page), of this module;
- uploads: every reference file dropped into a job, kept as an asset of the project it was used in.
The agent also knows what was made in the project (the library, on the canvas).

What a picture shows is written once by the agent's model looking at it, and kept with it (assets.about,
generations.about), so the agent knows what is in a picture and not only its name. The agent gets all of it as its
"NeuralCore": the saved assets and uploads in full, the latest items in full, older items by name.
"""

import asyncio
import base64
import json
import re
import shutil
import time

from . import kit, media, review, sharing
from .references import safe_name
from .db import as_everyone, offload

BOOK_ASSETS = 40        # saved assets in the agent's book
BOOK_UPLOADS = 20       # uploads of the project in the book
BOOK_FULL_ITEMS = 12    # the project's latest items, in full
BOOK_ITEMS = 60         # the project's items in the book, the older ones by name only
PANEL_ITEMS = 200       # what the Shared memory tab lists of each part
DESCRIBE_AT_ONCE = 4    # pictures described at once, while the user waits
DESCRIBE_SECONDS = 25   # how long a plan waits for descriptions before it goes on without the rest

# What each tag of an asset is called in the book.
TYPES = kit.TYPES
# The tag an uploaded file gets from the reference slot it was dropped into.
ROLE_TAGS = {"character_1": "character", "character_2": "character", "character_3": "character", "outfit": "outfit",
             "background": "background", "prop": "prop", "voice": "voice"}


def _prompt(settings):
    try:
        return str(json.loads(settings or "{}").get("prompt") or "")
    except ValueError:
        return ""



# ---------------------------------------------------------------- uploads

def tag_for_slot(label):
    """The type of a kit entry made from a file dropped into a reference slot with this label."""
    return next((tag for tag, words in kit.SLOT_WORDS if re.search(words, label or "", re.IGNORECASE)), "other")


def keep_upload(db, folder, user_id, project, filename, data, kind, label):
    """Keep a reference file the user dropped into a job in the project's kit, typed by the slot it went into, once
    per file. folder: the user's assets folder. Returns the entry's id (the one it already was, for a file kept before)."""
    name = re.sub(r"[_\-]+", " ", filename.rsplit(".", 1)[0]).strip()[:60] or "Upload"
    return kit.add(db, folder, user_id, project, data, filename, kind, name, tag_for_slot(label), origin="upload")


# ---------------------------------------------------------------- what the agent makes for reuse

# What the agent may say a step's result is kept as, and the tag that gets. Only a voice is a sound; the rest are pictures.
KEEP_AS = {"character": "character", "outfit": "outfit", "location": "background", "prop": "prop", "voice": "voice", "style": "style"}


def clean_keep(keep, kind=None):
    """{"tag", "name"} of a step's result to keep in shared memory, or None. kind: what the step makes, when known."""
    if not isinstance(keep, dict):
        return None
    tag = KEEP_AS.get(str(keep.get("as") or "").strip().lower()) or (keep.get("tag") if keep.get("tag") in KEEP_AS.values() else None)
    name = " ".join(str(keep.get("name") or "").split())[:60]
    if not tag or not name or (kind and kind != ("audio" if tag == "voice" else "image")):
        return None
    return {"tag": tag, "name": name}


def clean_shot(shot):
    """{"id", "take"} naming the shot a job belongs to and which try at it this is, or None."""
    if not isinstance(shot, dict):
        return None
    ident = re.sub(r"[^a-z0-9-]", "", str(shot.get("id") or "").lower())[:24]
    take = shot.get("take")
    return {"id": ident, "take": take if isinstance(take, int) and 1 <= take <= 9 else 1} if ident else None


def keep_made(db, folder, user_id, item_id, source, kind, keep, maker=None, checked=False, any_entry=False):
    """Keep what a step made in its project's kit under the name it was planned with ("Maya", a character), so every
    agent tab and the user's pickers know it. The file is copied, so deleting either leaves the other. A retake under
    the same name and type replaces the entry the agent made before (in a project's Assets, a newer version of it).
    Returns the entry's id. maker: who made the item, when the kit is kept under someone else (a project's Assets, under
    its maker: project_assets.keep_result); checked: `keep` is a {"tag", "name"} already checked; any_entry: the entry
    of that name and type is replaced whoever made it (an uploaded asset too: a project's Assets, where a made asset with
    an asset's name is its newer version, never a second one)."""
    from . import project_assets
    keep = keep if checked else clean_keep(keep, kind)
    if not keep:
        return None
    made = db.one("SELECT project_id FROM generations WHERE id = ? AND user_id = ?", (item_id, maker or user_id))
    project = made["project_id"] if made else None
    if not project:
        return None   # made outside a project: there is no kit to keep it in
    where, params = ("project_id = ?", (project,))
    before = db.one("SELECT id, filename FROM assets WHERE user_id = ? AND tag = ? AND lower(name) = lower(?) AND "
                    + ("" if any_entry else "made_from IS NOT NULL AND ") + where + " ORDER BY look_of NULLS FIRST, id LIMIT 1",
                    (user_id, keep["tag"], keep["name"], *params))
    if before:
        stored = "made_{}_{}".format(item_id, safe_name(source.name))
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / stored)
        # a new picture: what the old one showed, and the facts noted of it, go with it
        db.run("UPDATE assets SET kind = ?, filename = ?, size = ?, made_from = ?, about = '', facts = NULL, created = ? WHERE id = ?",
               (kind, stored, (folder / stored).stat().st_size, item_id, time.time(), before["id"]))
        if before["filename"] != stored and not db.one("SELECT 1 FROM assets WHERE user_id = ? AND filename = ?", (user_id, before["filename"])):
            (folder / before["filename"]).unlink(missing_ok=True)
        project_assets.bump(db, before["id"])   # a project's asset with a new file: its modules are offered Update
        return before["id"]
    return kit.add(db, folder, user_id, project, source.read_bytes(), source.name, kind, keep["name"], keep["tag"], made_from=item_id)


# ---------------------------------------------------------------- what the user names in a message

# The words that start a part of a message about one type of file ("characters-", "props:"), or one line of it
# ("location - Bonfire Clearing - @10").
NAMED_TYPES = (("location", r"locations?|backgrounds?|places?|sets?|settings?"), ("prop", r"props?|objects?"),
               ("outfit", r"outfits?|costumes?|wardrobe"), ("character", r"characters?|cast|people|persons?"))
HEADER = re.compile(r"^\s*({})\s*[-:–—=]\s*".format("|".join(w for _, w in NAMED_TYPES)), re.IGNORECASE)
TAG = re.compile(r"@(\d+)\b")
SEPARATORS = " \t-:–—=,.;"
# A picture named like an object, or described without a person in it, is not a character, whatever part of the
# message it was named in (unless its own line says so).
OBJECT = re.compile(r"\b(camera|phone|mic|microphone|bag|car|bike|motorbike|sword|gun|cup|mug|book|laptop|guitar|ball|hat|"
                    r"glasses|bottle|watch|ring|necklace|drone|tripod|lamp|chair|table|box|key|umbrella|knife|torch|letter)s?\b", re.IGNORECASE)
PERSON = re.compile(r"\b(woman|man|girl|boy|person|people|lady|guy|child|kid|teen|she|he|her|his|face|hair|wearing|character)\b", re.IGNORECASE)


def _named_type(word):
    return next(t for t, words in NAMED_TYPES if re.fullmatch(words, word, re.IGNORECASE))


def named_in(instruction, selection):
    """The attached pictures the user names in a message, as [{"item", "name", "type", "said"}]: "Maya - @3",
    "@3 = Maya", "location - Bonfire Clearing - @10", or a name under a "characters-" / "props:" line. selection: the
    message's attachments, each with its "tag" (@1, @2, …), "id", "kind" and maybe "shows". "said": whether its own
    line said the type; a part of the message ("characters-") only suggests it, as an object can be listed there too."""
    tags = {s["tag"]: s for s in selection if s.get("kind") == "image"}
    found, section, seen = [], None, set()
    for segment in re.split(r"[\n,]", str(instruction or "")):
        header = HEADER.match(segment)
        kind = _named_type(header.group(1)) if header else None
        rest = segment[header.end():] if header else segment
        marks = TAG.findall(rest)
        if header and not marks and not rest.strip(SEPARATORS):
            section = kind   # "characters-": the lines after it are characters
            continue
        if len(marks) != 1:
            continue
        before, _, after = rest.partition("@" + marks[0])
        name = " ".join(before.strip(SEPARATORS).split()) or " ".join(after.strip(SEPARATORS).split())
        item = tags.get("@" + marks[0])
        if not item or item["id"] in seen or not re.search(r"[^\W\d_]", name) or len(name.split()) > 6:
            continue
        seen.add(item["id"])
        found.append({"item": item["id"], "name": name[:60], "type": kind or section or "character", "said": bool(kind)})
    return found


def keep_named(db, folder, outputs, user_id, named, project=None):
    """Keep the pictures the user named (named_in) in the project's kit under those names, so every agent tab knows
    them and the panel shows them. A picture named like an object, or with no person in what was seen of it, is a prop
    unless its own line said otherwise. Returns [{"asset", "name", "type"}] of the ones kept now (not those kept already
    under the same name and type)."""
    kept = []
    if not project:
        return kept
    for entry in named:
        row = sharing.module_item(db, user_id, entry["item"], ("image",), module=project)   # anyone's in the module (31 Dec)
        source = kit._maker_file(outputs, row, user_id) if row else None
        if not source or not source.is_file():
            continue
        kind = entry["type"]
        if not entry["said"] and kind == "character" and (OBJECT.search(entry["name"]) or (row["about"] and not PERSON.search(row["about"]))):
            kind = "prop"
        tag = KEEP_AS[kind]
        where, params = ("project_id = ?", (project,))
        if db.one("SELECT 1 FROM assets WHERE user_id = ? AND made_from = ? AND tag = ? AND lower(name) = lower(?) AND " + where,
                  (user_id, row["id"], tag, entry["name"], *params)):
            continue   # kept already, as it is
        asset = kit.add_item(db, folder, outputs, user_id, project, row["id"], entry["name"], tag)
        if asset:
            kept.append({"asset": asset, "name": entry["name"], "type": kind})
    return kept


def keep_unnamed(db, folder, outputs, user_id, project, items):
    """Keep attached pictures nobody named in the project's kit, as entries without a name: the agent asks the user who
    or what they are. Returns the ids of the ones new to the kit."""
    made = []
    if not project:
        return made
    for item_id in items:
        if db.one("SELECT 1 FROM assets WHERE user_id = ? AND made_from = ? AND project_id = ?", (user_id, item_id, project)):
            continue
        asset = kit.add_item(db, folder, outputs, user_id, project, item_id, named=False)
        if asset:
            made.append(asset)
    return made


# ---------------------------------------------------------------- the book and the panel

def _asset_entry(row):
    entry = {"asset": row["id"], "name": row["name"], "type": TYPES.get(row["tag"], "other"), "kind": row["kind"],
             "shows": row["about"] or "", "_file": ("asset", row["filename"]), "_table": "assets"}
    if row.get("made_from"):   # its library item too: a long run names files by their library id
        entry["item"] = row["made_from"]
    if row.get("always"):      # attached to every shot of the project
        entry["always"] = True
    if row.get("named") == 0:  # attached without a name: ask the user who or what it is
        entry["unnamed"] = True
    if row["use_note"]:
        entry["use"] = row["use_note"]
    made = review.load({"review": row.get("made_review")})
    if made and not made.get("passed"):   # a sheet that failed its review: made again before shots lean on it
        entry["review"] = review.summary(made)
    _add_facts(entry, row)
    if row.get("source_asset_id"):   # a copy of a project asset: its description comes only from its asset
        entry["_copy"] = row["source_asset_id"]
    return entry


def _item_entry(row, in_cast):
    entry = {"item": row["id"], "name": row["name"], "type": "made in this project", "kind": row["kind"],
             "shows": row["about"] or "", "_file": ("item", row["filename"]), "_table": "generations"}
    if row.get("user_id"):   # whose folder its file is in: anyone of the module may have made it (path_of)
        entry["_owner"] = row["user_id"]
    made = _prompt(row["settings"])
    if not entry["shows"] and made:
        entry["made_from"] = made[:240]
    if row["id"] in in_cast:
        entry["in_cast"] = True
    checked = review.summary(review.load(row))
    if checked:   # what the agent found when it looked at it: a later plan does not repeat a failed shot
        entry["review"] = checked
    if row.get("rating"):   # the user's thumbs: reuse what they liked, never what they did not
        entry["liked" if row["rating"] > 0 else "disliked"] = True
    _add_facts(entry, row)
    return entry


def _add_facts(entry, row):
    """What the agent noted of it in the catalogue (core.py): /assets/<id>/facts, so find_assets finds it by them too."""
    try:
        facts = json.loads(row.get("facts") or "{}")
    except ValueError:
        facts = {}
    facts = {k: v for k, v in facts.items() if not str(k).startswith("_")} if isinstance(facts, dict) else {}
    if facts:   # never the studio's own keys ("_taken": project_assets.py)
        entry["facts"] = facts


def _project_items(db, user_id, project, limit, kinds=("image", "video")):
    """The project's newest pictures and clips, whoever made them (31 Dec, the user's rule: inside a module nothing is
    personal; the caller is in the module). Outside a project, the user's own. A long run's working files (its slices,
    trims, references) are left out: there are hundreds of them, and the run's own state names them."""
    marks = ", ".join("?" for _ in kinds)
    columns = "SELECT id, user_id, name, kind, filename, about, settings, workflow, created, review, rating, facts FROM generations WHERE "
    if project:
        from . import sharing
        if sharing.role_in(db, user_id, project)[0] is None:
            return []
        with as_everyone():
            return db.all(columns + "project_id = ? AND run = '' AND kind IN (" + marks + ") ORDER BY created DESC LIMIT ?",
                          (project, *kinds, limit))
    return db.all(columns + "user_id = ? AND project_id IS NULL AND run = '' AND kind IN (" + marks + ") ORDER BY created DESC LIMIT ?",
                  (user_id, *kinds, limit))


def _uploads(db, user_id, project, limit):
    """The project's kit (kept for the callers of before: every entry of it, not only uploads)."""
    return kit.entries(db, user_id, project)[:limit]


def book(db, user_id, project, pinned=None):
    """The agent's NeuralCore for a project: [entry], the project's kit first (its always-on entries first), then the
    project's items. pinned: unused (the always-on entries of the kit are the cast now).

    Each entry: {"asset" or "item": id, "name", "type", "kind", "shows", "use"?, "always"?, "unnamed"?}; a kit entry kept
    from a library item has its "item" too. Items past the latest few have only their id, name and kind, and "brief":
    True. The private keys "_file" and "_table" say where the file is and where its description is kept;
    book_for_model() drops them."""
    rows = kit.entries(db, user_id, project)[:BOOK_ASSETS + BOOK_UPLOADS]
    entries = [_asset_entry(row) for row in rows]
    names = {row["id"]: row["name"] for row in rows}
    for entry, row in zip(entries, rows):   # a look says whose look it is, and the scene it starts in
        if row.get("look_of") in names:
            entry.update({"look_of": names[row["look_of"]], "look": row.get("variant") or "",
                          **({"from_scene": row["from_scene"]} if row.get("from_scene") else {})})
    named = {e["item"] for e in entries if e.get("item")}   # a picture in the kit is in the book once, by its name there
    rows = [row for row in _project_items(db, user_id, project, BOOK_ITEMS) if row["id"] not in named]
    for number, row in enumerate(rows):
        entry = _item_entry(row, set())
        if number >= BOOK_FULL_ITEMS:
            entry = {"item": entry["item"], "name": entry["name"], "kind": entry["kind"], "brief": True,
                     "shows": entry["shows"][:90], "_file": entry["_file"], "_table": entry["_table"],
                     **({"_owner": entry["_owner"]} if entry.get("_owner") else {})}
        entries.append(entry)
    return entries


def book_for_model(entries):
    """The book as the model is shown it: without the private keys, and without empty fields."""
    return [{k: v for k, v in entry.items() if not k.startswith("_") and k != "brief" and v not in ("", None)} for entry in entries]


def lookup(entries):
    """({item id: {"name", "kind"}}, {asset id: {"name", "kind"}}) of the book, for agent.uses_for."""
    items = {e["item"]: {"name": e["name"], "kind": e["kind"]} for e in entries if "item" in e}
    assets = {e["asset"]: {"name": e["name"], "kind": e["kind"]} for e in entries if "asset" in e}
    return items, assets


def panel(db, user_id, project, pinned=None):
    """What the panel shows for a project: {"assets": its kit, "uploads": []} (the panel of before had two parts)."""
    return {"assets": [kit_row(row) for row in kit.entries(db, user_id, project)], "uploads": []}


def kit_row(row):
    """A kit entry as the panel and the API give it."""
    return {"id": row["id"], "name": row["name"], "tag": row["tag"], "type": TYPES.get(row["tag"], "other"), "kind": row["kind"],
            "about": row["about"], "use_note": row["use_note"], "origin": row["origin"], "created": row["created"],
            "always": bool(row["always"]), "named": bool(row["named"]), "position": row["position"], "item": row["made_from"],
            "url": "/api/kit/{}/file".format(row["id"]),
            # how it hangs together with the other entries (kit.py): a look or time of day, a palette, relatives as stored
            "look_of": row.get("look_of"), "variant": row.get("variant") or "", "from_scene": row.get("from_scene"),
            "palette": row.get("palette") or "", "relations": kit.relations_of(row),
            # a module's copy of one of the project's Assets (project_assets.py): the asset it came from, and its version
            "source": row.get("source_asset_id"), "version": row.get("version") or 1}


# ---------------------------------------------------------------- looking at pictures

def item_entry(row):
    """A book entry of one library item the book did not hold (one made in this very message: book() was read when it
    began), from its row of generations as kit.item_in_module gives it. "_owner": whose folder its file is in (the
    owner of a shared project may have made it)."""
    return dict(_item_entry(row, set()), _owner=row["user_id"])


def path_of(state, user_id, entry):
    """Where an entry's file is: in its owner's folder (item_entry), else in the user's."""
    return _path(state, entry.get("_owner") or user_id, entry["_file"])


def _path(state, user_id, where):
    table, filename = where
    return (state.assets_dir / str(user_id) if table == "asset" else state.outputs.folder(user_id)) / filename


async def _picture(path):
    """A small JPEG of a picture or of a video's first moments, base64, for the model to look at."""
    still = await media.poster(path)   # reads an image as well as a video, and keeps the result next to the file
    return base64.b64encode(still.read_bytes()).decode("ascii")


async def analyse(state, user_id, entry, model=None):
    """A close study of one picture or clip of the book (agent.analyse), its facts kept in the catalogue (core.py):
    photoreal, has_person, scene, and what must be preserved and avoided. Raises AgentError or OSError."""
    path = await offload(path_of, state, user_id, entry)
    if not path.is_file():
        raise OSError("its file is gone")
    found = await state.agent.analyse(await _picture(path), entry["name"], entry["kind"], **({"model": model} if model else {}))
    key = entry.get("asset") if entry["_table"] == "assets" else entry.get("item")
    row = await state.db.aone("SELECT facts FROM {} WHERE id = ? AND user_id = ?".format(entry["_table"]), (key, user_id))
    if row is not None:
        try:
            facts = json.loads(row["facts"] or "{}")
        except ValueError:
            facts = {}
        facts.update(photoreal=found["photoreal"], has_person=found["has_person"], scene=found["scene"][:200],
                     preserve=found["preserve"][:10], avoid=found["avoid"][:10])
        await state.db.arun("UPDATE {} SET facts = ? WHERE id = ? AND user_id = ?".format(entry["_table"]),
                     (json.dumps(facts, ensure_ascii=False)[:4000], key, user_id))
    return found


def _keep_about(db, table, shows, key, owner):
    """A description kept on its row: of anyone's item in the module, under its maker (the caller may read it)."""
    with as_everyone():
        db.run("UPDATE {} SET about = ? WHERE id = ? AND user_id = ?".format(table), (shows, key, owner))


async def describe_missing(state, user_id, entries, limit=DESCRIBE_AT_ONCE, seconds=DESCRIBE_SECONDS, model=None):
    """Have the agent's model look at the pictures and videos of the book that have no description yet, up to
    `limit` of them, the ones given in full first, and keep what it writes. The entries are updated in place. A model
    that cannot see, a missing file or a slow answer leaves an entry as it is; it is not tried again until a restart.
    model: the one that looks; the agent's usual one when not given."""
    tried = getattr(state, "described_tried", None)
    if tried is None:
        tried = state.described_tried = set()
    # a module's copy of a project asset is never read by a model: what it shows comes from its asset (copied, or
    # shown from the asset until an Update copies it: kit.entries)
    waiting = sorted((e for e in entries if not e["shows"] and e["kind"] in ("image", "video") and not e.get("_copy")
                      and (e["_table"], e.get("asset") or e.get("item")) not in tried), key=lambda e: bool(e.get("brief")))[:limit]
    if not waiting:
        return 0

    async def one(entry):
        key = (entry["_table"], entry.get("asset") or entry.get("item"))
        tried.add(key)
        try:
            path = await offload(path_of, state, user_id, entry)
            if not path.is_file():
                return False
            shows = await state.agent.describe(await _picture(path), entry["name"], entry["kind"], **({"model": model} if model else {}))
        except Exception:   # noqa: BLE001 - a description is a help, never a reason for the plan to fail
            return False
        entry["shows"] = shows if not entry.get("brief") else shows[:90]
        entry.pop("made_from", None)
        await offload(_keep_about, state.db, entry["_table"], shows, key[1], entry.get("_owner") or user_id)
        return True

    tasks = [asyncio.ensure_future(one(entry)) for entry in waiting]
    done, pending = await asyncio.wait(tasks, timeout=seconds)
    for task in pending:   # it goes on in the background and keeps its description for the next message
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
    return sum(1 for task in done if not task.exception() and task.result())

"""The kit of a project: every character, location, prop, outfit, voice, style and script it is made from, by name.

One store for what the cast and the shared memory were. Each entry is a row of `assets` with the project's id: a copy
of its file, a name, a type (the tag), what it shows (written by the agent's model looking at it, or by the user), a
note on how to use it, its place in the kit, and whether it is always on.

- An always-on entry goes into every shot of the project that has a slot meant for it (what the cast did): the
  characters in their order into the character slots, the location into the background slot, and so on.
- Every entry is known to the agent by name and id, which uses it where a shot needs it, and to the user's pickers.
- An entry attached without a name (named = 0) is one the agent asks the user about.

Entries come in from everywhere work is done: named in an agent message ("Maya - @3"), kept from what a step made
(keep_made), saved by the agent (its book_save tool), dropped into a job's reference slot (keep_upload), and added by
the user in the panel or from a result on the canvas.

A kit belongs to one module (a project's main canvas counts as one): nothing is kept outside a project, and nothing is
shared between modules or projects. The assets saved before kits existed, with no project, are not used at all.
A project's Assets (project_assets.py) is a place with a kit of its own; a module takes a copy of an asset into its
own kit, linked to it (source_asset_id), never the asset itself.
"""

import contextlib
import hashlib
import re
import time
from .db import as_everyone
from pathlib import Path

from .references import safe_name

# The types of entry, as tags (as stored) and as the user and the agent read them.
TYPES = {"character": "character", "background": "location", "outfit": "outfit", "prop": "prop", "voice": "voice",
         "style": "style", "script": "script", "other": "other"}
TAG_OF = {said: tag for tag, said in TYPES.items()}   # "location" -> "background"
NOTE_CHARS = 600
NAME_CHARS = 60
VARIANT_CHARS = 40
PALETTE_CHARS = 200
RELATION_CHARS = 30
MOST_RELATIVES = 12
# A look of an entry is named after it: "Maya - torn sleeve", "Kitchen – night" (the base, a dash, the look's words).
LOOK_NAME = re.compile(r"^(.+?)\s+[-–—]\s+(.+)$")
HAS_LOOKS = ("character", "background", "prop")   # the types whose entries have looks (a location's are its times of day)
# The other side of a relation: "Ira is Maya's mother" says that Maya is Ira's child. A relation not here is said as it is.
INVERSE = {"mother": "child", "father": "child", "parent": "child", "son": "parent", "daughter": "parent", "child": "parent",
           "brother": "sibling", "sister": "sibling", "sibling": "sibling", "twin": "twin", "cousin": "cousin",
           "grandmother": "grandchild", "grandfather": "grandchild", "grandparent": "grandchild", "grandson": "grandparent",
           "granddaughter": "grandparent", "grandchild": "grandparent", "aunt": "niece or nephew", "uncle": "niece or nephew",
           "niece": "aunt or uncle", "nephew": "aunt or uncle", "wife": "spouse", "husband": "spouse", "spouse": "spouse",
           "stepmother": "stepchild", "stepfather": "stepchild", "stepson": "step-parent", "stepdaughter": "step-parent",
           "mother-in-law": "child-in-law", "father-in-law": "child-in-law", "son-in-law": "parent-in-law",
           "daughter-in-law": "parent-in-law", "brother-in-law": "sibling-in-law", "sister-in-law": "sibling-in-law"}
IN_LAW = re.compile(r"in-law|^step|^(wife|husband|spouse)$")   # never blood, whatever is said

# What a slot of each type is called in a workflow's labels; the kind of file it takes; and what each kind of slot can be
# filled with (a video gives a picture slot its last frame, and a voice slot its sound).
SLOT_WORDS = (("character", r"character|main character|second person|\bperson\b"),
              ("background", r"background|location"),
              ("outfit", r"outfit|costume|clothing"),
              ("prop", r"\bprop\b|product"),
              ("voice", r"voice sample"),
              ("style", r"\bstyle\b"))
OTHER_ANGLE = re.compile(r"same person|another angle|other angle", re.IGNORECASE)   # a second picture of the first character
SLOT_KIND = {"voice": "audio"}
FITS = {"image": ("image", "video"), "video": ("video",), "audio": ("audio", "video")}
# How a prompt names each always-on entry, so the model ties the words to the reference instead of inventing a look.
PEOPLE = ("the main character", "the second person", "the third person", "the fourth person")
SAID_AS = {"background": "the background", "outfit": "the outfit", "prop": "the prop", "voice": "the voice", "style": "the style"}


def tag_of(said):
    """The stored tag of a type as anyone says it ("location", "Character", "background"), or "other"."""
    said = str(said or "").strip().lower()
    return said if said in TYPES else TAG_OF.get(said, "other")


def clean_name(name):
    return " ".join(str(name or "").split())[:NAME_CHARS]


def clean_note(text):
    return " ".join(str(text or "").split())[:NOTE_CHARS]


def relations_of(row):
    """An entry's relatives as stored: [{"to", "relation", "blood"}]."""
    import json
    try:
        found = json.loads(row.get("relations") or "[]")
    except ValueError:
        return []
    return [r for r in found if isinstance(r, dict) and isinstance(r.get("to"), int)] if isinstance(found, list) else []


def family(rows, asset_id):
    """The relatives of one entry among `rows` (a kit), both ways: those it names and those that name it, the latter in
    the other side's words ("Ira is Maya's mother": Maya is Ira's child). [{"entry", "name", "relation", "blood"}]."""
    by_id = {r["id"]: r for r in rows}
    me = by_id.get(asset_id)
    if me is None:
        return []
    out, seen = [], set()
    for rel in relations_of(me):
        other = by_id.get(rel["to"])
        if other and other["id"] not in seen:
            seen.add(other["id"])
            out.append({"entry": other["id"], "name": other["name"], "relation": rel["relation"], "blood": rel["blood"]})
    for other in rows:
        if other["id"] in seen or other["id"] == asset_id:
            continue
        rel = next((r for r in relations_of(other) if r["to"] == asset_id), None)
        if rel:
            seen.add(other["id"])
            out.append({"entry": other["id"], "name": other["name"], "relation": INVERSE.get(rel["relation"], "related ({} of them)".format(rel["relation"])),
                        "blood": rel["blood"]})
    return out


def looks(rows, asset_id):
    """The looks of one entry (a character's changed looks, a location's times of day), by the scene they start in."""
    return sorted((r for r in rows if r.get("look_of") == asset_id), key=lambda r: (r.get("from_scene") or 0, r["variant"]))


def _links(db, user_id, row, changes):
    """The checked link fields of `changes` for entry `row`: look_of, variant, from_scene, palette, relations.
    Raises ValueError with the reason when one is wrong."""
    import json
    fields = {}
    kit = {r["id"]: r for r in entries(db, user_id, row["project_id"])} if row.get("project_id") else {}
    if "look_of" in changes:
        base = changes["look_of"] or None
        if base is not None:
            other = kit.get(base) if isinstance(base, int) and not isinstance(base, bool) else None
            if other is None or other["id"] == row["id"]:
                raise ValueError("look_of is another entry of this project's NeuralCore.")
            if other.get("look_of"):
                raise ValueError("“{}” is itself a look; give the entry it is a look of.".format(other["name"]))
            if other["tag"] not in HAS_LOOKS:
                raise ValueError("Only a character, a location or a prop has looks.")
        fields["look_of"] = base
    if "variant" in changes:
        fields["variant"] = " ".join(str(changes["variant"] or "").split())[:VARIANT_CHARS]
    if "from_scene" in changes:
        scene = changes["from_scene"]
        if scene not in (None, 0) and (isinstance(scene, bool) or not isinstance(scene, int) or not 1 <= scene <= 10000):
            raise ValueError("from_scene is the number of the scene the look starts in (1, 2, 3...), or 0.")
        fields["from_scene"] = scene or None
    if "palette" in changes:
        fields["palette"] = " ".join(str(changes["palette"] or "").split())[:PALETTE_CHARS]
    if "relations" in changes:
        given = changes["relations"] or []
        if not isinstance(given, list) or len(given) > MOST_RELATIVES:
            raise ValueError("relations is a list of up to {} relatives: {{\"to\", \"relation\", \"blood\"}}.".format(MOST_RELATIVES))
        out = []
        for rel in given:
            other = kit.get(rel.get("to")) if isinstance(rel, dict) else None
            words = " ".join(str((rel or {}).get("relation") or "").lower().split())[:RELATION_CHARS] if isinstance(rel, dict) else ""
            if other is None or other["id"] == row["id"] or other["tag"] != "character" or other.get("look_of"):
                raise ValueError("Each relative is another character of this project's NeuralCore (its base entry, not a look).")
            if not words:
                raise ValueError("Say how they are related: \"mother\", \"brother\", \"mother-in-law\"...")
            if any(o["to"] == other["id"] for o in out):
                continue
            out.append({"to": other["id"], "relation": words, "blood": bool(rel.get("blood", True)) and not IN_LAW.search(words)})
        fields["relations"] = json.dumps(out) if out else ""
    return fields


def _own_look(db, user_id, asset_id):
    """An entry named as a look of another ("Maya - torn sleeve") is linked to it when that entry is in the same kit
    and the link was not set otherwise. A name with a dash that names no entry stays as it is."""
    row = entry(db, user_id, asset_id)
    found = LOOK_NAME.match(row["name"]) if row and not row.get("look_of") and row["tag"] in HAS_LOOKS else None
    if not found or not row.get("project_id"):
        return
    base = next((e for e in entries(db, user_id, row["project_id"]) if e["id"] != row["id"] and not e.get("look_of")
                 and e["tag"] == row["tag"] and e["name"].lower() == found.group(1).strip().lower()), None)
    if base:
        db.run("UPDATE assets SET look_of = ?, variant = ? WHERE id = ?", (base["id"], found.group(2).strip()[:VARIANT_CHARS], asset_id))
        from . import project_assets
        project_assets.bump(db, base["id"])   # a look added to a project's asset: a newer version of it


def _where(project):
    return ("project_id = ?", (project,))


def entries(db, user_id, project):
    """The kit of a module, in order: the always-on entries first, then the rest. Each a row of assets with "type".
    Outside a project there is none. In a project shared with the user it is the owner's kit (sharing.py)."""
    if not project:
        return []
    keeper = keeper_of(db, user_id, project)
    where, params = _where(project)
    with as_everyone() if keeper != user_id else contextlib.nullcontext():
        # made_review: the review of the picture an entry was made from (a sheet the agent made), so a failed one shows
        # about: a copy of a project asset with none of its own shows its asset's (never read again by a model)
        rows = db.all("SELECT id, name, tag, kind, filename, size, CASE WHEN about = '' AND source_asset_id IS NOT NULL THEN "
                      "COALESCE((SELECT s.about FROM assets s WHERE s.id = assets.source_asset_id), '') ELSE about END AS about, "
                      "use_note, origin, made_from, always, position, named, created, facts, public_id, "
                      "project_id, look_of, variant, from_scene, palette, relations, source_asset_id, source_version, version, "
                      "(SELECT review FROM generations WHERE generations.id = assets.made_from) AS made_review "
                      "FROM assets WHERE user_id = ? AND " + where + " ORDER BY always DESC, position, created", (keeper, *params))
    return [dict(row, type=TYPES.get(row["tag"], "other")) for row in rows]


def keeper_of(db, user_id, project):
    """Whose kit a project's is for this user: the id of the person who made the project, under which its kit is kept,
    for everyone let in (also an organization's Owner who didn't make it); their own id when they are not let in."""
    from . import sharing
    role, _, top = sharing.role_in(db, user_id, project)
    return top["user_id"] if role else user_id


ELSEWHERE = "That item is in another module; attach it here first."


def _shut_out(db, user_id, module):
    """Whether this person is not let into an organization's module (they left, or were removed): what they made there,
    and its NeuralCore, is not theirs to use. An older project keeps its old rule."""
    from . import sharing
    role, _, top = sharing.role_in(db, user_id, module)
    return bool(top and top.get("org_id")) and role is None


def item_in_module(db, user_id, module, item_id, kind=None):
    """A library item the agent may read or use in this module (a row of generations), or None. In a module: any made
    there, whoever made it, when this person's project role lets them in (31 Dec 2026, the user's rule: inside a module
    nothing is personal; sharing.module_item); outside any project: the user's own that is in none. An item of another
    module or project is never one, whoever made it."""
    if isinstance(item_id, bool) or not isinstance(item_id, int) or not item_id:
        return None
    kinds = ([kind] if isinstance(kind, str) else list(kind)) if kind else []
    which = " AND kind IN ({})".format(", ".join("?" * len(kinds))) if kinds else ""
    if not module:
        return db.one("SELECT * FROM generations WHERE id = ? AND user_id = ? AND project_id IS NULL" + which, (item_id, user_id, *kinds))
    if _shut_out(db, user_id, module):
        return None
    from . import sharing
    return sharing.module_item(db, user_id, item_id, kinds, module=module, need="viewer")


def entry_in_module(db, user_id, module, asset_id, kind=None):
    """A NeuralCore entry of this module (a row of assets, kept under keeper_of), or None. There is none outside a project."""
    if isinstance(asset_id, bool) or not isinstance(asset_id, int) or not asset_id or not module:
        return None
    if _shut_out(db, user_id, module):
        return None
    keeper = keeper_of(db, user_id, module)
    with as_everyone() if keeper != user_id else contextlib.nullcontext():
        return db.one("SELECT * FROM assets WHERE id = ? AND user_id = ? AND project_id = ?" + (" AND kind = ?" if kind else ""),
                      (asset_id, keeper, module, *([kind] if kind else [])))


def refusal(db, user_id, item_id, otherwise):
    """What the agent is told of an item id item_in_module did not give: ELSEWHERE when it is one this person may open
    in another module or project (theirs, or a teammate's: 31 Dec, nothing is personal in a module), else `otherwise`."""
    from . import sharing
    if isinstance(item_id, int) and not isinstance(item_id, bool) and sharing.module_item(db, user_id, item_id, need="viewer"):
        return ELSEWHERE
    return otherwise


def entry(db, user_id, asset_id):
    row = db.one("SELECT * FROM assets WHERE id = ? AND user_id = ?", (asset_id, user_id))
    return dict(row, type=TYPES.get(row["tag"], "other")) if row else None


def _next_position(db, user_id, project):
    where, params = _where(project)
    found = db.one("SELECT MAX(position) AS last FROM assets WHERE user_id = ? AND " + where, (user_id, *params))
    return (found["last"] or 0) + 1 if found else 1


def add(db, folder, user_id, project, data, filename, kind, name, tag="other", always=False, named=True, about="",
        use_note="", made_from=None, origin="kit"):
    """Add a file to a module's kit and return its id. The same file added again to the same module is the entry it
    already is: a name, a type and always-on given now fill in what it lacked (an entry without a name gets one).
    None outside a project: a kit belongs to a module and is never kept for all work."""
    if not project:
        return None
    return _add(db, folder, user_id, project, hashlib.sha1(data).hexdigest()[:10], len(data), lambda target: target.write_bytes(data),
                filename, kind, name, tag, always, named, about, use_note, made_from, origin)


def add_file(db, folder, user_id, project, path, filename, kind, name, tag="other", always=False, named=True, about="",
             use_note="", made_from=None, origin="kit"):
    """add() for a file on disk (a library item's), read in pieces and copied by its path: never whole in memory."""
    import shutil
    if not project:
        return None
    sha = hashlib.sha1()
    with open(path, "rb") as f:
        for piece in iter(lambda: f.read(1 << 20), b""):
            sha.update(piece)
    return _add(db, folder, user_id, project, sha.hexdigest()[:10], Path(path).stat().st_size,
                lambda target: shutil.copyfile(path, target), filename, kind, name, tag, always, named, about, use_note, made_from, origin)


def _add(db, folder, user_id, project, digest, size, write, filename, kind, name, tag, always, named, about, use_note, made_from, origin):
    stored = "{}_{}".format(digest, safe_name(filename))
    where, params = _where(project)
    # the same content, whatever the file was called (its stored name starts with the content's digest)
    before = next((r for r in db.all("SELECT id, named, tag, always, filename FROM assets WHERE user_id = ? AND " + where, (user_id, *params))
                   if r["filename"].startswith(digest + "_")), None)
    name, tag = clean_name(name) or "Untitled", tag_of(tag)
    if before:
        changes = {}
        if named and not before["named"]:
            changes.update(name=name, named=1)
        if tag != "other" and before["tag"] == "other":
            changes["tag"] = tag
        if always and not before["always"]:
            changes["always"] = 1
        if changes:
            db.run("UPDATE assets SET {} WHERE id = ?".format(", ".join(k + " = ?" for k in changes)), (*changes.values(), before["id"]))
        return before["id"]
    folder.mkdir(parents=True, exist_ok=True)
    write(folder / stored)
    asset = db.run("INSERT INTO assets (user_id, name, tag, kind, filename, size, created, origin, project_id, about, use_note, "
                   "made_from, always, position, named) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (user_id, name, tag, kind, stored, size, time.time(), origin, project or None, clean_note(about),
                    clean_note(use_note), made_from, 1 if always else 0, _next_position(db, user_id, project), 1 if named else 0))
    if named:
        _own_look(db, user_id, asset)
    return asset


def _maker_file(outputs, row, user_id):
    """An item's file: in its maker's folder (`outputs` the studio's folders), or, given only the person's own folder,
    their own item's; None for another person's then."""
    if hasattr(outputs, "folder"):
        return outputs.folder(row["user_id"]) / row["filename"]
    return Path(outputs) / row["filename"] if row["user_id"] == user_id else None


def add_item(db, folder, outputs, user_id, project, item_id, name="", tag="other", always=False, named=True, about=""):
    """Add a library item (a result on the canvas, an attached file) to a project's kit. None if there is no such item.
    Any of the module's, whoever made it, when this person's role lets them make things (31 Dec, the user's rule: inside
    a module nothing is personal; sharing.module_item); out of any project their own. `outputs`: the studio's folders of
    results (its file is in its maker's), or the person's own folder."""
    from . import sharing
    if project:
        row = sharing.module_item(db, user_id, item_id, module=project)
    else:
        row = db.one("SELECT * FROM generations WHERE id = ? AND user_id = ?", (item_id, user_id))
    source = _maker_file(outputs, row, user_id) if row else None
    if not source or not source.is_file():
        return None
    return add(db, folder, user_id, project, source.read_bytes(), Path(row["filename"]).name, row["kind"], name or row["name"], tag, always,
               named, about or row["about"] or "", made_from=row["id"])


def update(db, user_id, asset_id, changes):
    """Change an entry: name, type, about, use_note, always, position, and how it hangs together with the others:
    look_of (the entry it is a look or a time of day of, or 0), variant ("torn sleeve", "night"), from_scene (the scene
    a changed look starts in), palette (a location's) and relations ([{"to", "relation", "blood"}], a character's).
    Returns the entry, or None if it is not the user's. Raises ValueError, with the reason, for a link that is wrong."""
    row = entry(db, user_id, asset_id)
    if row is None:
        return None
    fields = _links(db, user_id, row, changes)
    if "name" in changes and clean_name(changes["name"]):
        fields.update(name=clean_name(changes["name"]), named=1)
    if "type" in changes or "tag" in changes:
        fields["tag"] = tag_of(changes.get("type", changes.get("tag")))
    for key in ("about", "use_note"):
        if key in changes:
            fields[key] = clean_note(changes[key])
    if "always" in changes:
        fields["always"] = 1 if changes["always"] else 0
    if isinstance(changes.get("position"), (int, float)) and not isinstance(changes.get("position"), bool):
        fields["position"] = float(changes["position"])
    if fields:
        db.run("UPDATE assets SET {} WHERE id = ?".format(", ".join(k + " = ?" for k in fields)), (*fields.values(), asset_id))
    # A project's asset whose words of what it shows changed, or that became a look of another: a newer version (of the
    # asset it is a look of), which the modules with a copy are offered (project_assets.bump). Its name, type or order is not.
    from . import project_assets
    if "about" in fields and fields["about"] != (row.get("about") or ""):
        project_assets.bump(db, asset_id)
    if fields.get("look_of") and fields["look_of"] != row.get("look_of"):
        project_assets.bump(db, fields["look_of"])
    if "name" in fields and "look_of" not in changes:
        _own_look(db, user_id, asset_id)
    return entry(db, user_id, asset_id)


def reorder(db, user_id, project, ids):
    """Put a module's entries in the order given (ids); the ones not named keep their place after them."""
    mine = {row["id"] for row in entries(db, user_id, project)}
    for position, asset_id in enumerate([i for i in ids if i in mine], start=1):
        db.run("UPDATE assets SET position = ? WHERE id = ?", (position, asset_id))


def remove(db, folder, user_id, asset_id):
    row = entry(db, user_id, asset_id)
    if row is None:
        return False
    db.run("DELETE FROM assets WHERE id = ?", (asset_id,))
    if row.get("project_id"):   # its looks become entries of their own; relatives that named it forget it
        import json
        db.run("UPDATE assets SET look_of = NULL WHERE user_id = ? AND look_of = ?", (user_id, asset_id))
        for other in entries(db, user_id, row["project_id"]):
            kept = [r for r in relations_of(other) if r["to"] != asset_id]
            if len(kept) != len(relations_of(other)):
                db.run("UPDATE assets SET relations = ? WHERE id = ?", (json.dumps(kept) if kept else "", other["id"]))
    if not db.one("SELECT 1 FROM assets WHERE user_id = ? AND filename = ?", (user_id, row["filename"])):
        try:
            (folder / row["filename"]).unlink(missing_ok=True)   # another project may have the same file: then it stays
        except OSError:
            pass   # held open for the moment (a download of it): the entry is gone, the file goes with the next cleanup
    return True


# ---------------------------------------------------------------- always on: what goes into every shot

def always(db, user_id, project):
    """The always-on entries of a module, in order. A look ("Maya - torn sleeve") is never always on: a shot that
    needs it names it, and its base entry stands for the person or place in every other shot."""
    return [e for e in entries(db, user_id, project) if e["always"] and not e.get("look_of")]


def fills(schema, on, taken=(), used=(), left_out=(), used_items=()):
    """The reference slots of a workflow that the always-on entries fill:
    [{"id": 0, "asset", "name", "slot", "label", "kind", "role", "item_kind", "said_as"}].

    on: always(), in order. taken: slot ids that have a file already; used: asset ids already in the job; left_out:
    asset ids a shot leaves out (a close-up on white has no location); used_items: library ids already in the job (an
    entry kept from one of them is in it already). The characters go into the character slots in
    their order (a slot for the same person from another angle takes a second picture under the first one's name), the
    rest into the slot for their type. First frame, last frame and voice track are never filled from the kit."""
    special = set((schema.get("slots") or {}).values())
    taken, used, left_out, used_items = set(taken), set(used), set(left_out), set(used_items)
    slots = [r for r in schema["refs"] if r["id"] not in special and r["id"] not in taken]
    out = []

    def put(slot, e, said_as):
        taken.add(slot["id"])
        used.add(e["id"])
        out.append({"id": 0, "asset": e["id"], "name": e["name"], "slot": slot["id"], "label": slot["label"].split(" (")[0],
                    "kind": slot["kind"], "role": e["tag"], "item_kind": e["kind"], "said_as": said_as})

    def fit(e, slot):
        return (e["kind"] in FITS.get(slot["kind"], ()) and e["id"] not in used and e["id"] not in left_out
                and not (e.get("made_from") and e["made_from"] in used_items))

    people = [e for e in on if e["tag"] == "character"]
    first_name = people[0]["name"].lower() if people else None
    names_seen, distinct = set(), []
    for e in people:   # the characters, one picture each, in order; more pictures of the same one are its other angles
        if e["name"].lower() not in names_seen:
            names_seen.add(e["name"].lower())
            distinct.append(e)
    angles = [e for e in people if e["name"].lower() == first_name and e not in distinct[:1]]
    order = 0
    for slot in slots:
        if slot["id"] in taken:
            continue
        label = slot["label"]
        if OTHER_ANGLE.search(label):
            e = next((a for a in angles if fit(a, slot)), None)
            if e:
                put(slot, e, PEOPLE[0])
            continue
        tag = next((t for t, words in SLOT_WORDS if SLOT_KIND.get(t, "image") == slot["kind"] and re.search(words, label, re.IGNORECASE)), None)
        if tag == "character":
            while order < len(distinct) and not fit(distinct[order], slot):
                order += 1
            if order < len(distinct):
                put(slot, distinct[order], PEOPLE[min(order, len(PEOPLE) - 1)])
                order += 1
        elif tag:
            e = next((e for e in on if e["tag"] == tag and fit(e, slot)), None)
            if e:
                put(slot, e, SAID_AS.get(tag, "the " + TYPES[tag]))
    # A model's list of reference pictures ("REFERENCE 1", "REFERENCE 2" …: a provider's, slots with an "order") is for
    # any of them: what is still left goes in, in order, the characters first, then the rest in the kit's order.
    listed = sorted((r for r in slots if r.get("order") and r["id"] not in taken), key=lambda r: r["order"])
    rest = [e for e in distinct if e["id"] not in used] + [e for e in on if e["tag"] != "character" and e["id"] not in used]
    for slot in listed:
        e = next((e for e in rest if fit(e, slot)), None)
        if e is None:
            break
        rest.remove(e)
        if e["tag"] == "character":
            n = distinct.index(e)
            put(slot, e, PEOPLE[min(n, len(PEOPLE) - 1)])
        else:
            put(slot, e, SAID_AS.get(e["tag"], "the " + TYPES.get(e["tag"], e["tag"])))
    return out


def described(on):
    """The always-on entries in words for the agent's model, or "" when there are none."""
    if not on:
        return ""
    people = []
    lines = []
    for e in on:
        if e["tag"] == "character":
            if e["name"].lower() in people:
                continue   # another angle of a character already said
            people.append(e["name"].lower())
            said = PEOPLE[min(len(people) - 1, len(PEOPLE) - 1)]
        else:
            said = SAID_AS.get(e["tag"], "the " + TYPES.get(e["tag"], "reference"))
        lines.append('- {} "{}" (asset {}): in prompts call it "{}".'.format(TYPES.get(e["tag"], "other"), e["name"], e["id"], said))
    return ("Always on: these entries of NeuralCore are attached to every shot automatically, in the slots meant for them "
            "(the characters in this order). Do not describe how they look and do not list them in \"uses\"; name them in "
            "the prompt with the words given. A shot they do not belong in leaves them out: list their asset ids in "
            "\"leave_out\".\n" + "\n".join(lines))


IN_WORDS = ("character", "background", "outfit", "prop")   # the entries a prompt describes when a model takes no pictures
IN_WORDS_CHARS = 220


def in_words(on, left_out=()):
    """The always-on entries in words, for a workflow that takes no reference pictures (text to image, text to video):
    what each shows, so the model keeps them the same from the words alone. "" when there is nothing to say."""
    left_out, seen, people, parts = set(left_out), set(), 0, []
    for e in on:
        if e["tag"] not in IN_WORDS or e["id"] in left_out or not e.get("about"):
            continue
        if e["tag"] == "character":
            if e["name"].lower() in seen or people >= 2:
                continue   # one description a person, and no more than two people: a prompt is not a cast list
            seen.add(e["name"].lower())
            said = PEOPLE[people]
            people += 1
        else:
            said = SAID_AS[e["tag"]]
        words = e["about"][:IN_WORDS_CHARS].rstrip(".")
        if e["tag"] == "background" and e.get("palette"):
            words += ", graded to " + e["palette"].rstrip(".")
        parts.append("{}: {}".format(said[0].upper() + said[1:], words))
    return ". ".join(parts) + "." if parts else ""


def mentions(schema, text, all_entries, taken=(), usable=None):
    """@names in a prompt the user wrote ("@Violet walks into @Bonfire Clearing"): each entry of the kit named so goes
    into a free reference slot that fits it, and its name in the prompt becomes the words the model ties to that slot
    ("the main character", "the background"). An entry with no slot for it (a model that takes no pictures) is said by
    what it shows. Returns (the prompt, {slot id: asset id}). taken: slots that have a file; usable: the slots the
    chosen mode reads (all when None)."""
    named = sorted((e for e in all_entries if e["name"]), key=lambda e: -len(e["name"]))
    if "@" not in str(text or "") or not named:
        return text, {}
    special = set((schema.get("slots") or {}).values())
    taken = set(taken)
    slots = [r for r in schema["refs"] if r["id"] not in special and (usable is None or r["id"] in usable)]
    people = [r for r in slots if r["kind"] == "image" and re.search(SLOT_WORDS[0][1], r["label"], re.IGNORECASE) and not OTHER_ANGLE.search(r["label"])]
    placed, words = {}, {}

    listed = sorted((r for r in slots if r.get("order")), key=lambda r: r["order"])   # a model's list of reference pictures

    def slot_for(e):
        fits = [r for r in slots if r["id"] not in taken and e["kind"] in FITS.get(r["kind"], ())]
        if e["tag"] == "character":
            found = next((r for r in people if r in fits), None)
        else:
            words_for_type = dict(SLOT_WORDS).get(e["tag"])
            found = next((r for r in fits if words_for_type and re.search(words_for_type, r["label"], re.IGNORECASE)), None)
        # No slot says it is for this one: the next free picture of the model's list takes it (a provider's model)
        return found or next((r for r in listed if r in fits), None)

    def said(e):
        if e["id"] in words:
            return words[e["id"]]
        slot = slot_for(e)
        if slot is None:   # nowhere to put it: the model is told what it shows instead
            words[e["id"]] = (e.get("about") or e["name"])[:IN_WORDS_CHARS].rstrip(".")
            return words[e["id"]]
        taken.add(slot["id"])
        placed[slot["id"]] = e["id"]
        if e["tag"] == "character":
            n = people.index(slot) if slot in people else sum(1 for d in placed.values() if by_id[d]["tag"] == "character") - 1
            words[e["id"]] = PEOPLE[min(n, len(PEOPLE) - 1)]
        else:
            words[e["id"]] = SAID_AS.get(e["tag"], "the " + TYPES.get(e["tag"], "reference"))
        if slot in listed and slot.get("tag"):   # in a list of pictures: which one it is, as the prompt names them
            words[e["id"]] += " ({})".format(slot["tag"])
        return words[e["id"]]

    pattern = re.compile(r"@(" + "|".join(re.escape(e["name"]) for e in named) + r")(?![\w])", re.IGNORECASE)
    by_name = {e["name"].lower(): e for e in named}
    by_id = {e["id"]: e for e in named}
    out = pattern.sub(lambda m: said(by_name[m.group(1).lower()]), str(text))
    return out, placed


def copy_entry(db, assets_dir, row, user_id, project, origin="copied"):
    """An entry of another project's kit (a row of assets) copied into `project`'s kit for `user_id` (its keeper), file
    and all, with what it shows and its facts. Returns the new entry's id, or None when its file is gone."""
    try:
        data = (Path(assets_dir) / str(row["user_id"]) / row["filename"]).read_bytes()
    except OSError:
        return None
    asset = add(db, Path(assets_dir) / str(user_id), user_id, project, data, row["filename"].split("_", 1)[-1], row["kind"],
                row["name"], row["tag"], False, True, row["about"], row["use_note"], None, origin)
    if asset and row.get("facts"):
        db.run("UPDATE assets SET facts = ? WHERE id = ? AND facts IS NULL", (row["facts"], asset))
    return asset


def copy_entries(db, user_id, source, target):
    """The kit of project `source` again in project `target` (a duplicate of the project): the same entries, sharing
    their files, which stay until no entry uses them (remove). Returns {the source's entry id: its copy's}."""
    import json
    fields = "name, tag, kind, filename, size, about, use_note, origin, made_from, always, position, named, variant, from_scene, palette, version"
    new_id, links = {}, []
    for row in db.all("SELECT id, look_of, relations, " + fields + " FROM assets WHERE user_id = ? AND project_id = ? ORDER BY position, id",
                      (user_id, source)):
        row = dict(row)
        old, look_of, relations = row.pop("id"), row.pop("look_of"), row.pop("relations")
        new_id[old] = db.run("INSERT INTO assets (user_id, " + fields + ", project_id, created) VALUES (?, " + ", ".join("?" * len(fields.split(", "))) + ", ?, ?)",
                             (user_id, *row.values(), target, time.time()))
        links.append((new_id[old], look_of, relations))
    for asset, look_of, relations in links:   # the copies point at each other, never back at the source project's entries
        kept = [dict(r, to=new_id[r["to"]]) for r in relations_of({"relations": relations}) if r["to"] in new_id]
        db.run("UPDATE assets SET look_of = ?, relations = ? WHERE id = ?",
               (new_id.get(look_of), json.dumps(kept) if kept else "", asset))
    return new_id

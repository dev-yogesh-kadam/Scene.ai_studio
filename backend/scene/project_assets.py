"""A project's Assets (Task 30, 27-project-assets.md): one place under each project, apart from its modules, for the
characters, locations, props, outfits, styles, voices and scripts every module of the project can use.

The place is a row of `projects` under the project with kind 'assets' (migration 0046), so its NeuralCore entries,
rights, conversations and credits work as a module's do: an asset is an entry of the place's NeuralCore (kit.py), kept
under the project's maker (keeper), like every module's. It is made when the project's Assets is first opened or added
to (`ensure`), one per project whatever happens at once (a unique index).

It is never a module. Every place that lists, counts, numbers, bills or picks modules leaves it out with MODULES_ONLY
(or treats it on purpose: a project's delete takes it along, a duplicate copies it as Assets, analytics shows its use
as "Assets"). Video work is refused there by the server (`job_problem`, `step_problem`): Assets makes assets only.

A module takes an asset as a copy into its own NeuralCore (`use_in_module`), linked to where it came from
(assets.source_asset_id): the module's own work never changes by itself, deleting the asset leaves the copies, and the
same asset taken twice is the copy the module has (a unique index). Copying costs nothing: what the asset shows and its
facts are copied, so no paid model reads its picture again.
"""

import re
import time

from fastapi import HTTPException

from . import kit, refs
from .db import as_everyone

KIND = "assets"
NAME = "Assets"
# the rows of `projects` that are modules (a project's own canvas, Module 1, too), not one in Recently deleted (trash.py)
MODULES_ONLY = "(kind = 'module' AND deleted IS NULL)"

VIDEO_HERE = ("Videos are made in a module. Assets keeps characters, places, props, voices and scripts: "
              "open a module of this project to make a video.")
NOT_A_MODULE = "Assets is not a module: it is renamed, deleted and moved with its project."

# What may be made in Assets: work whose result is a picture, a voice or sound, or words. A workflow's lane says its
# result (image/*, audio/*: a voice, its separation, a transcript; text/*); an edit's result is its kind in edits.FILM
# (a reference picture, proof sheets, speech spans, a site's stills and words...), but never a GIF (a moving picture)
# or a free ffmpeg command (any output). An upscale is allowed on a picture, never on a clip.
MAKES = ("image", "audio", "text")
NOT_ASSETS_EDITS = ("edit/gif", "edit/ffmpeg")
# The agent's tools that make or cut videos, films and motion: not offered in Assets (api/workspace.py).
VIDEO_TOOLS = ("film", "render_html", "ffmpeg", "motion_find", "motion_use", "motion_template", "motion_batch",
               "page_build", "page_write", "page_change", "check_shots")

# The groups of the Assets page, by the type of each entry (kit.TYPES's tags).
GROUPS = (("character", "Characters"), ("background", "Locations"), ("prop", "Props"), ("outfit", "Outfits"),
          ("style", "Styles"), ("voice", "Voices and sound"), ("script", "Scripts and documents"), ("other", "Other"))


def modules_only(alias=""):
    """MODULES_ONLY for a table named `alias` in a query ("m" -> "m.kind = 'module'")."""
    a = alias + "." if alias else ""
    return "({0}kind = 'module' AND {0}deleted IS NULL)".format(a)


def kind_of(db, project_id):
    """'module' or 'assets' for a row of projects, None for no such row."""
    if not project_id or isinstance(project_id, bool) or not isinstance(project_id, int):
        return None
    with as_everyone():
        row = db.one("SELECT kind FROM projects WHERE id = ?", (project_id,))
    return row["kind"] if row else None


def is_assets(db, project_id):
    return kind_of(db, project_id) == KIND


def place_of(db, top_id):
    """The Assets place of a project (its row of projects), or None while it has none."""
    with as_everyone():
        return db.one("SELECT * FROM projects WHERE parent_id = ? AND kind = 'assets'", (top_id,))


def ensure(db, top_id):
    """The project's Assets place, made now if it has none: one per project, also with two requests at once (the unique
    index projects_one_assets; the second finds the first's). It is kept under the project's maker, as a module is,
    with a module's id (MOD...), and no credit limit of its own to start (never the limit of new modules)."""
    with as_everyone():
        top = db.one("SELECT id, user_id, parent_id FROM projects WHERE id = ?", (top_id,))
        if top is None or top["parent_id"]:
            raise HTTPException(404, "No such project.")
        db.run("INSERT INTO projects (user_id, name, created, parent_id, ref, kind) VALUES (?, ?, ?, ?, ?, 'assets') "
               "ON CONFLICT (parent_id) WHERE kind = 'assets' DO NOTHING",
               (top["user_id"], NAME, time.time(), top["id"], refs.new(refs.MODULE)))
        return db.one("SELECT * FROM projects WHERE parent_id = ? AND kind = 'assets'", (top["id"],))


def modules(db, top_id):
    """The modules of a project, numbered as its page numbers them (by when they were made; the project's own canvas
    first, as Module 1): [{"id", "ref", "name", "number"}]. Never its Assets."""
    from .outputs import MAIN_CANVAS
    with as_everyone():
        top = db.one("SELECT id, ref, name, canvas_name, created FROM projects WHERE id = ?", (top_id,))
        rows = db.all("SELECT id, ref, name FROM projects WHERE parent_id = ? AND " + MODULES_ONLY + " ORDER BY created, id", (top_id,))
    if top is None:
        return []
    first = {"id": top["id"], "ref": top["ref"], "name": top["canvas_name"] or MAIN_CANVAS}
    return [dict(m, number=n) for n, m in enumerate([first] + [dict(r) for r in rows], start=1)]


# ---------------------------------------------------------------- refusals: Assets makes assets only

def result_kind(db, workflow_id, settings=None):
    """The kind of what a job makes (image, audio, text, video), as far as the workflow tells: its lane, an edit's
    result in edits.FILM, an upscale by the kind of what it upscales (its parent item). None when unknown."""
    workflow = str(workflow_id or "")
    lane = workflow.split("/", 1)[0]
    if lane in MAKES or lane in ("video", "motion"):
        return lane
    if lane == "edit":
        from .edits import FILM
        return next((kind for wf, _, _, kind in FILM.values() if wf == workflow), None)
    if lane == "upscaler":
        parent = (settings or {}).get("parent") if isinstance(settings, dict) else None
        if isinstance(parent, int) and not isinstance(parent, bool):
            with as_everyone():
                row = db.one("SELECT kind FROM generations WHERE id = ?", (parent,))
            return "image" if row and row["kind"] == "image" else "video"
        return "video"
    return None


def job_problem(db, project_id, workflow_id, settings=None):
    """Why a job may not be made in this place (VIDEO_HERE), or None: in Assets only work whose result is a picture,
    a voice or sound, or words (Jobs.add asks, whoever queues it). Everything that makes or edits a video is refused."""
    if not project_id or not is_assets(db, project_id):
        return None
    if str(workflow_id or "") in NOT_ASSETS_EDITS:
        return VIDEO_HERE
    return None if result_kind(db, workflow_id, settings) in MAKES else VIDEO_HERE


def step_problem(step):
    """Why a step of the agent's plan may not be made in Assets, or None: no shots, clips, cuts, motion or films."""
    if not isinstance(step, dict):
        return VIDEO_HERE
    if any(step.get(key) for key in ("assemble", "motion", "edit", "sound", "shot", "film", "page")):
        return VIDEO_HERE
    if str(step.get("kind") or "") in ("video", "motion", "upscaler", "edit"):
        return VIDEO_HERE
    settings = step.get("settings") if isinstance(step.get("settings"), dict) else {}
    workflow = str(step.get("workflow") or settings.get("workflow") or "")
    if workflow and (workflow in NOT_ASSETS_EDITS or (workflow.split("/", 1)[0] not in ("upscaler",) and _lane_kind(workflow) not in MAKES)):
        return VIDEO_HERE
    return None   # an upscale is judged by what it upscales when it is queued (job_problem)


def _lane_kind(workflow):
    lane = workflow.split("/", 1)[0]
    if lane == "edit":
        from .edits import FILM
        return next((kind for wf, _, _, kind in FILM.values() if wf == workflow), None)
    return lane


# The agent's planned tools that make or cut a video (agent.py: EDIT_TOOLS, MOTION_TOOLS, ASSEMBLE_TOOL, SOUND_TOOL).
VIDEO_PLAN_TOOLS = ("trim", "split", "join", "motion", "overlay", "assemble", "sound", "page")   # "page": Task 59


def tool_problem(proposed):
    """Why a step the agent's model proposed may not be planned in Assets (VIDEO_HERE), or None: a cut, a join, motion,
    a sound put on a video, or a workflow that makes no picture, sound or words."""
    if not isinstance(proposed, dict):
        return VIDEO_HERE
    if str(proposed.get("tool") or "generate") in VIDEO_PLAN_TOOLS:
        return VIDEO_HERE
    return step_problem({k: v for k, v in proposed.items() if k not in ("edit", "sound", "motion")})


def refuse_here(db, project_id, words=VIDEO_HERE):
    """409 with `words` when this place is a project's Assets."""
    if project_id and is_assets(db, project_id):
        raise HTTPException(409, words)


# ---------------------------------------------------------------- what Assets holds

def _rows(db, keeper_id, place_id):
    with as_everyone():
        return [dict(r) for r in db.all("SELECT * FROM assets WHERE user_id = ? AND project_id = ? ORDER BY position, created, id",
                                        (keeper_id, place_id))]


def copies_of(db, asset_ids, versions=None):
    """{asset id: [(module id, copy's entry id)]}: where each asset has been copied. versions: a dict filled with
    {copy's entry id: (the asset's version it has, the newest it was offered and kept or took)}."""
    if not asset_ids:
        return {}
    with as_everyone():
        rows = db.all("SELECT id, project_id, source_asset_id, source_version, version FROM assets WHERE source_asset_id = ANY(?)",
                      (list(asset_ids),))
    found = {}
    for r in rows:
        found.setdefault(r["source_asset_id"], []).append((r["project_id"], r["id"]))
        if versions is not None:
            versions[r["id"]] = (r["source_version"] or 1, r["version"] or 1)
    return found


def listing(db, keeper_id, place, top_id, module_id=None):
    """The assets of a project's place, as the Assets page and the pickers show them: each base entry (not a look)
    with its looks ("looks", newest last), the modules it is used in ("used_in": module ids), and for `module_id` the
    entry of that module that is its copy ("in_module", or None). Plus the counts by type and the groups."""
    from .memory import kit_row
    rows = _rows(db, keeper_id, place["id"]) if place else []
    bases = [r for r in rows if not r.get("look_of")]
    versions = {}
    copies = copies_of(db, [r["id"] for r in rows], versions)
    out = []
    for base in bases:
        looks = sorted((r for r in rows if r.get("look_of") == base["id"]), key=lambda r: (r["created"], r["id"]))
        used = sorted({m for m, _ in copies.get(base["id"], [])})
        mine = next((e for m, e in copies.get(base["id"], []) if m == module_id), None) if module_id else None
        newest = base.get("version") or 1
        # where each copy is used, with the version it has (Release B: "Module 1 · has v2, Update offered")
        where = [{"module": m, "entry": e, "version": versions[e][0], "newer": newest > versions[e][0],
                  "offered": newest > max(versions[e])} for m, e in sorted(copies.get(base["id"], []))]
        out.append(dict(kit_row(dict(base, type=kit.TYPES.get(base["tag"], "other"))), version=newest,
                        looks=[dict(kit_row(dict(r, type=kit.TYPES.get(r["tag"], "other"))), version=r.get("version") or 1) for r in looks],
                        used_in=used, in_module=mine, copies=where))
    counts = {}
    for e in out:
        counts[e["tag"]] = counts.get(e["tag"], 0) + 1
    return {"entries": out, "counts": counts,
            "groups": [{"tag": tag, "label": label, "count": counts.get(tag, 0)} for tag, label in GROUPS]}


# ---------------------------------------------------------------- copies, linked to where they came from

def _link_looks(db, mapping, group):
    """The looks of a copied entry hang on its copy, as they hang on the asset (never on another module's entries)."""
    base = group[0]
    if base["id"] not in mapping:
        return
    db.run("UPDATE assets SET variant = ?, from_scene = ?, palette = ? WHERE id = ? AND variant = '' AND palette = ''",
           (base.get("variant") or "", base.get("from_scene"), base.get("palette") or "", mapping[base["id"]]))
    for look in group[1:]:
        if look["id"] in mapping and mapping[look["id"]] != mapping[base["id"]]:
            db.run("UPDATE assets SET look_of = ?, variant = ?, from_scene = ?, palette = ? WHERE id = ? AND look_of IS NULL",
                   (mapping[base["id"]], look.get("variant") or "", look.get("from_scene"), look.get("palette") or "", mapping[look["id"]]))


def _copy(db, assets_dir, row, keeper_id, target, origin):
    """Copy one entry into `target`'s NeuralCore (Assets: the same file is the entry it already is, kit.add) and return
    the copy's id, or None when its file is gone."""
    return kit.copy_entry(db, assets_dir, row, keeper_id, target, origin=origin)


# A module's copy of an asset: a row of its own that shares the asset's file (kept under the same keeper; kit.remove
# deletes a file only when no entry uses it), named as the asset, with what it shows and its facts. Made once a module
# and asset (assets_one_copy): a second request at once finds the first one's.
COPY = ("INSERT INTO assets (user_id, name, tag, kind, filename, size, created, origin, project_id, about, use_note, facts, always, "
        "position, named, variant, from_scene, palette, source_asset_id, source_version) "
        "SELECT user_id, name, tag, kind, filename, size, now(), 'assets', ?, about, use_note, facts, 0, "
        "(SELECT COALESCE(MAX(position), 0) + 1 FROM assets m WHERE m.user_id = a.user_id AND m.project_id = ?), 1, variant, from_scene, "
        "palette, id, version FROM assets a WHERE a.id = ? "
        "ON CONFLICT (project_id, source_asset_id) WHERE source_asset_id IS NOT NULL DO NOTHING RETURNING id")


def _linked_copy(db, row, module_id):
    """(the module's copy of asset `row`, whether it was made now)."""
    made = db.all(COPY, (module_id, module_id, row["id"]))
    if made:
        return made[0]["id"], True
    found = db.one("SELECT id FROM assets WHERE project_id = ? AND source_asset_id = ?", (module_id, row["id"]))
    return (found["id"] if found else None), False


def use_in_module(db, assets_dir, keeper_id, place, module_id, asset_ids):
    """Copy assets (base entries of the place; a look given stands for its asset) into a module's NeuralCore, with their
    looks, what they show and their facts. Each copy is a row of its own linked to its asset, sharing its file: no file
    is copied, nothing is read again by a model, and the module's own entries are never changed (one of the same file
    stays as it is, beside the copy). The same asset taken twice, also at once, is the copy the module has (the unique
    index). Returns {"added": [module entry ids of the assets copied now], "already": [module entry ids it had]}."""
    added, already = [], []
    with as_everyone():
        rows = _rows(db, keeper_id, place["id"])
    by_id = {r["id"]: r for r in rows}
    wanted = []
    for asset_id in asset_ids:
        row = by_id.get(asset_id)
        if row is None:
            raise HTTPException(404, "That asset is not in this project's Assets.")
        base = by_id.get(row.get("look_of")) or row
        if base["id"] not in wanted:
            wanted.append(base["id"])
    for base_id in wanted:
        group = [by_id[base_id]] + [r for r in rows if r.get("look_of") == base_id]
        with db.transaction(), as_everyone():   # one asset and its looks at a time: short, and no lock held over files
            mapping, fresh = {}, {}
            for row in group:
                mapping[row["id"]], fresh[row["id"]] = _linked_copy(db, row, module_id)
            for look in group[1:]:   # the looks hang on the module's copy, as they hang on the asset
                if mapping.get(look["id"]) and mapping.get(base_id) and fresh[look["id"]]:
                    db.run("UPDATE assets SET look_of = ? WHERE id = ?", (mapping[base_id], mapping[look["id"]]))
        if mapping.get(base_id):
            if fresh[base_id]:
                stamp(db, mapping[base_id])   # as it is when taken: a change in the module shows against this
            (added if fresh[base_id] else already).append(mapping[base_id])
    return {"added": added, "already": already}


def save_from_module(db, assets_dir, keeper_id, place, entry):
    """A module's NeuralCore entry (with its looks) kept in the project's Assets ("Save to project assets"): copied
    there, and the module's entry linked to the asset it now is, so the module doesn't take it again. Returns the
    asset's id. The same file saved twice is the asset it already is (kit.add)."""
    with db.transaction(), as_everyone():
        db.one("SELECT id FROM projects WHERE id = ? FOR NO KEY UPDATE", (place["id"],))   # one saver at a time in Assets
        base = entry
        if entry.get("look_of"):
            base = db.one("SELECT * FROM assets WHERE id = ?", (entry["look_of"],)) or entry
        looks = [dict(r) for r in db.all("SELECT * FROM assets WHERE look_of = ? AND project_id = ?", (base["id"], base["project_id"]))]
        group = [dict(base)] + looks
        mapping = {}
        for row in group:
            copied = _copy(db, assets_dir, row, keeper_id, place["id"], "module")
            if copied:
                mapping[row["id"]] = copied
                db.run("UPDATE assets SET source_asset_id = ?, source_version = 1 WHERE id = ? AND source_asset_id IS NULL "
                       "AND NOT EXISTS (SELECT 1 FROM assets o WHERE o.project_id = ? AND o.source_asset_id = ?)",
                       (copied, row["id"], row["project_id"], copied))
        _link_looks(db, mapping, group)
        stamp(db, base["id"])   # the module's entry, now linked to the asset, as it is now
    if base["id"] not in mapping:
        raise HTTPException(404, "The file of this entry is missing from storage.")
    return mapping[base["id"]]


def duplicate(db, user_id, source_top, copy_top, new_ids):
    """A duplicated project's Assets: the source's place again under the copy, its entries copied (kit.copy_entries),
    and the copies in the duplicate's modules linked to the duplicate's assets (new_ids: {old entry id: new}). None
    when the source had no Assets."""
    place = place_of(db, source_top)
    if place is None:
        return None
    with as_everyone():
        made = db.run("INSERT INTO projects (user_id, name, created, parent_id, ref, kind, credit_limit) VALUES (?, ?, ?, ?, ?, 'assets', ?)",
                      (user_id, NAME, time.time(), copy_top, refs.new(refs.MODULE), place["credit_limit"]))
    new_ids.update(kit.copy_entries(db, user_id, place["id"], made) or {})
    return made


def relink(db, new_ids):
    """After a duplicate: each copied entry that was a module's copy of an asset names the duplicate's asset."""
    with as_everyone():
        for old, new in new_ids.items():
            row = db.one("SELECT source_asset_id FROM assets WHERE id = ?", (old,))
            if row and row["source_asset_id"] in new_ids:
                db.run("UPDATE assets SET source_asset_id = ?, source_version = (SELECT version FROM assets WHERE id = ?) WHERE id = ?",
                       (new_ids[row["source_asset_id"]], new_ids[row["source_asset_id"]], new))


# ---------------------------------------------------------------- newer versions (Release B)
#
# An asset's `version` (its base entry's: a look counts for the asset it is a look of) goes up by one when its file or
# what it shows ("about") is changed on purpose, or a look is added to it (`bump`). The model's first description of a
# new picture is no change. A module's copy keeps the asset's version it was copied or last updated at
# (`source_version`); its own `version` is the newest version of the asset it was offered, and took or kept ("Keep this
# one"). So the module says "Newer version in project assets" while the asset's version is above both, and nothing in
# the module changes until someone presses Update (`update_copy`): the file and fields copied again, free, with no model
# reading anything again.

def bump(db, entry_id):
    """A newer version of a project's asset: its base entry's version up by one. Nothing for a module's own entry."""
    if not entry_id:
        return
    with as_everyone():
        row = db.one("SELECT a.id, a.look_of FROM assets a JOIN projects p ON p.id = a.project_id WHERE a.id = ? AND p.kind = 'assets'",
                     (entry_id,))
        if row:
            db.run("UPDATE assets SET version = version + 1 WHERE id = ?", (row["look_of"] or row["id"],))


# ---- whether a copy was changed in its module since it was taken or updated
#
# When a copy is made or updated, a fingerprint of what a person can change in it (its name, type, words, file, look)
# is kept in its facts as "_taken" (a key of the studio's own: never shown to the agent or in the catalogue, core.py).
# A copy whose fields no longer match it was changed in the module: Update would replace those changes, so the notice
# says so and Update asks first (update_copy's `confirm`). A copy with no fingerprint (taken before Release B) counts as
# unchanged. (No column of its own: Release B adds no migration.)
EDITABLE = ("name", "tag", "about", "use_note", "filename", "variant", "palette", "from_scene")


def fingerprint(row):
    import hashlib
    import json
    return hashlib.md5(json.dumps([str(row.get(k) if row.get(k) is not None else "") for k in EDITABLE]).encode("utf-8")).hexdigest()


def _facts_of(row):
    import json
    try:
        found = json.loads(row.get("facts") or "{}") if isinstance(row.get("facts"), str) else (row.get("facts") or {})
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def stamp(db, entry_id):
    """Keep the fingerprint of a copy as it is now (just taken, or just updated)."""
    import json
    with as_everyone():
        row = db.one("SELECT * FROM assets WHERE id = ?", (entry_id,))
        if row:
            facts = dict(_facts_of(dict(row)), _taken=fingerprint(dict(row)))
            db.run("UPDATE assets SET facts = ? WHERE id = ?", (json.dumps(facts, separators=(",", ":")), entry_id))


def changed_here(row):
    """Whether a copy (a stored row) was changed in its module since it was taken or last updated."""
    taken = _facts_of(row).get("_taken")
    return bool(taken) and taken != fingerprint(row)


def newer(db, entries):
    """{copy's entry id: what is newer}: for a module's entries (kit.entries rows), each copy whose asset has a newer
    version it was not offered yet: {"asset", "name", "here", "there", "file_here", "file_there", "edited"}. file_there:
    the asset's entry changed last (its base, or its newest look); edited: the copy was changed here since it was taken."""
    copies = [e for e in entries if e.get("source_asset_id") and not e.get("look_of")]
    if not copies:
        return {}
    with as_everyone():
        rows = {r["id"]: dict(r) for r in db.all(
            "SELECT a.id, a.name, a.version, (SELECT l.id FROM assets l WHERE l.id = a.id OR l.look_of = a.id "
            "ORDER BY l.created DESC, l.id DESC LIMIT 1) AS newest "
            "FROM assets a JOIN projects p ON p.id = a.project_id WHERE p.kind = 'assets' AND a.id = ANY(?)",
            ([e["source_asset_id"] for e in copies],))}
    found = {}
    for e in copies:
        asset = rows.get(e["source_asset_id"])
        here, seen = e.get("source_version") or 1, e.get("version") or 1
        if asset and asset["version"] > max(here, seen):
            found[e["id"]] = {"asset": asset["id"], "name": asset["name"], "here": here, "there": asset["version"],
                              "file_here": e["id"], "file_there": asset["newest"] or asset["id"]}
    if found:   # the stored rows (kit.entries shows an asset's words in a copy that has none yet)
        with as_everyone():
            for row in db.all("SELECT * FROM assets WHERE id = ANY(?)", (list(found),)):
                found[row["id"]]["edited"] = changed_here(dict(row))
    return found


def newer_for(db, user_id, module_id, entries):
    """newer() for someone looking at a module's NeuralCore: only for one who may see the project's Assets (a guest of
    this module alone sees no more than before)."""
    from . import sharing
    found = newer(db, entries) if module_id else {}
    if found:
        top, _ = sharing.top_of(db, module_id)
        place = place_of(db, top["id"]) if top else None
        if place is None or sharing.role_in(db, user_id, place["id"])[0] is None:
            return {}
    return found


COPIED = ("name", "tag", "kind", "filename", "size", "about", "use_note", "facts", "variant", "from_scene", "palette")


def _copy_of(db, module_id, source_id):
    return db.one("SELECT * FROM assets WHERE project_id = ? AND source_asset_id = ?", (module_id, source_id))


class ChangedHere(HTTPException):
    """Update asked without `confirm` of a copy changed in its module: what would be replaced, said first."""


def update_copy(db, folder, keeper_id, copy_id, confirm=False):
    """Update a module's copy of an asset to the asset's newest version: its file and fields copied again (and its looks:
    one the module lacks is copied in, hung on the copy), `source_version` the asset's version. Free: no credits, and no
    model reads anything again (what the asset shows is copied with it). A file no entry uses any more is removed.
    A copy changed in its module since it was taken is updated only with `confirm` (else ChangedHere, a 409 saying
    what would be replaced). Returns the copy's entry id."""
    with db.transaction(), as_everyone():
        copy = db.one("SELECT * FROM assets WHERE id = ? AND user_id = ? FOR UPDATE", (copy_id, keeper_id))
        if copy is None or not copy["source_asset_id"] or copy["look_of"]:
            raise HTTPException(404, "That entry is not a copy of a project asset.")
        if not confirm and changed_here(dict(copy)):
            raise ChangedHere(409, "Updating replaces the changes made here to {}.".format(copy["name"]))
        base = db.one("SELECT a.* FROM assets a JOIN projects p ON p.id = a.project_id JOIN projects m ON m.id = ? "
                      "WHERE a.id = ? AND a.user_id = ? AND p.kind = 'assets' AND p.parent_id = COALESCE(m.parent_id, m.id)",
                      (copy["project_id"], copy["source_asset_id"], keeper_id))
        if base is None:
            raise HTTPException(404, "The asset it was copied from is no longer in the project's Assets.")
        group = [dict(base)] + [dict(r) for r in db.all("SELECT * FROM assets WHERE look_of = ? ORDER BY created, id", (base["id"],))]
        before = set()
        for row in group:
            mine = dict(copy) if row["id"] == base["id"] else _copy_of(db, copy["project_id"], row["id"])
            if mine is None:   # a look the module has not got yet: copied in, hung on the copy
                made, _ = _linked_copy(db, row, copy["project_id"])
                if made:
                    db.run("UPDATE assets SET look_of = ? WHERE id = ?", (copy["id"], made))
                continue
            before.add(mine["filename"])
            db.run("UPDATE assets SET {}, source_version = ? WHERE id = ?".format(", ".join(k + " = ?" for k in COPIED)),
                   (*(row[k] for k in COPIED), base["version"], mine["id"]))
        db.run("UPDATE assets SET source_version = ?, version = ? WHERE id = ?", (base["version"], base["version"], copy["id"]))
        stamp(db, copy["id"])
        gone = [f for f in before if not db.one("SELECT 1 FROM assets WHERE user_id = ? AND filename = ?", (keeper_id, f))]
    for filename in gone:   # the file the copy had, which nothing uses now
        try:
            (folder / filename).unlink(missing_ok=True)
        except OSError:
            pass
    return copy["id"]


def keep_this_one(db, keeper_id, copy_id):
    """"Keep this one": the module keeps the version it has, and is not offered this version again (the next one, it
    is). Returns the copy's entry id."""
    with as_everyone():
        done = db.all("UPDATE assets c SET version = GREATEST(s.version, c.version) FROM assets s "
                      "WHERE c.id = ? AND c.user_id = ? AND c.look_of IS NULL AND s.id = c.source_asset_id RETURNING c.id",
                      (copy_id, keeper_id))
    if not done:
        raise HTTPException(404, "That entry is not a copy of a project asset.")
    return done[0]["id"]


# ---------------------------------------------------------------- results made in Assets land as assets

# The group a result goes in by what it is, when its step did not name one ("keep"): a voice or sound, words.
TAG_BY_KIND = {"audio": "voice", "text": "script"}


def keep_result(db, assets_dir, job, item_id, source, kind):
    """A result made in a project's Assets kept there as an asset, in its group: under the name and type its step was
    planned with ("keep": a character called Asha, a look "Asha - rain"), else named as its step, its group by what it
    is (a picture "Other", a voice or sound "Voices and sound", words "Scripts and documents"). Kept under the
    project's maker, as every asset is, whoever made it. Another take of a step asked in variations is not kept. Returns
    the asset's id, or None when it is not made in Assets."""
    from . import memory
    project = job.get("project_id")
    if not project or not is_assets(db, project):
        return None
    settings = job.get("settings") or {}
    variation = settings.get("variation") if isinstance(settings.get("variation"), dict) else {}
    if (variation.get("n") or 1) > 1:
        return None
    with as_everyone():
        place = db.one("SELECT user_id FROM projects WHERE id = ?", (project,))
    keeper = place["user_id"]
    keep = memory.clean_keep(settings.get("keep"), kind)
    named = bool(keep)   # the agent named what it makes: an asset of that name and type is its newer version
    if not keep:   # named after its step, never over another asset: "Portrait", then "Portrait 2"
        name = " ".join(str(job.get("name") or "").split())[:56] or NAME
        keep = {"tag": TAG_BY_KIND.get(kind, "other"), "name": _free_name(db, keeper, project, name)}
    with as_everyone():
        return memory.keep_made(db, assets_dir / str(keeper), keeper, item_id, source, kind, keep, maker=job["user_id"],
                                checked=True, any_entry=named)


def _free_name(db, keeper, place_id, name):
    """`name`, or "<name> 2", "<name> 3"... when an asset of the place is called that already (any type)."""
    with as_everyone():
        taken = {r["n"] for r in db.all("SELECT lower(name) AS n FROM assets WHERE user_id = ? AND project_id = ?", (keeper, place_id))}
    if name.lower() not in taken:
        return name
    n = 2
    while "{} {}".format(name, n).lower() in taken:
        n += 1
    return "{} {}".format(name, n)


# ---------------------------------------------------------------- the agents and the project's assets (Release B)

# The Assets agent: the agent in a project's Assets is told where it is (a part of its message, the same every message
# of the conversation, so the cache keeps it). The server refuses video work there whatever it plans (job_problem,
# tool_problem); this tells it why, and how to send the user to a module.
IN_ASSETS = (
    "Where you are: this project's Assets, not a module. Assets keeps what every module of the project is made from: "
    "characters, locations, props, outfits, styles, voices and sounds, scripts and documents. Here you make assets only: "
    "pictures (a character sheet, a new look, a location, a prop, a style frame), voices and sounds, and words (a "
    "script). Every step fills \"keep\" with its type and a short name, so what it makes lands in Assets in its group; "
    "a new look of an asset is named \"<asset> - <look>\" (\"Asha - rain-soaked\"). Videos, clips, shots, cuts, motion "
    "and final films are made in a module, never here: for any of those, plan nothing, say in one sentence that videos "
    "are made in a module and that what is here is ready for it, and end the reply with this line as it is:\n"
    "{links}\n"
    "Modules of this project: {modules}.")
MOST_NAMES = 40          # the project's assets a module's agent is told the names of, at most
NAMES_CHARS = 700        # and in at most this many characters
MODULE_LINK = re.compile(r"\[\[module:(\d+|new)\]\]")


def place_part(db, place_id):
    """What the agent in a project's Assets is told of where it is (IN_ASSETS), with the project's modules."""
    with as_everyone():
        place = db.one("SELECT parent_id FROM projects WHERE id = ? AND kind = 'assets'", (place_id,))
    found = modules(db, place["parent_id"]) if place else []
    links = " ".join(["[[module:{}]]".format(found[0]["id"])] if found else []) + " [[module:new]]"
    return IN_ASSETS.format(links=links.strip(), modules=", ".join("{} (id {})".format(m["name"], m["id"]) for m in found) or "none yet")


def names_part(db, user_id, module_id):
    """The names of the project's assets, for its module's agent: a short part next to NeuralCore, the same all turn.
    Names and types only, at most MOST_NAMES of them in NAMES_CHARS. "" when the project has none, in its Assets, and
    for someone who can't see the project's Assets (a guest of one module)."""
    from . import sharing
    if not module_id or kind_of(db, module_id) != "module":
        return ""
    top, _ = sharing.top_of(db, module_id)
    place = place_of(db, top["id"]) if top else None
    if place is None or sharing.role_in(db, user_id, place["id"])[0] is None:
        return ""
    with as_everyone():
        rows = db.all("SELECT name, tag FROM assets WHERE user_id = ? AND project_id = ? AND look_of IS NULL ORDER BY position, created, id "
                      "LIMIT ?", (place["user_id"], place["id"], MOST_NAMES + 1))
    if not rows:
        return ""
    said, used = [], 0
    for r in rows[:MOST_NAMES]:
        one = "{} ({})".format(" ".join(str(r["name"]).split())[:40], kit.TYPES.get(r["tag"], "other"))
        if used + len(one) + 2 > NAMES_CHARS:
            break
        said.append(one)
        used += len(one) + 2
    more = len(rows) - len(said)
    return ("Project assets (the project's own, apart from this module; names only): " + "; ".join(said)
            + ("; and more" if more > 0 else "") + ". When the user asks for one, take a copy into this module's NeuralCore "
            "with book_save, \"from_assets\" its name, then use it as any entry.")


def take_by_name(db, assets_dir, user_id, module_id, name):
    """book_save's "from_assets": the project's asset of this name copied into this module's NeuralCore, as the
    picker copies it (the same asset taken twice is the copy the module has). (the module's entry id, whether it was
    copied now, the asset's name), or raises HTTPException with what to tell the model."""
    from . import sharing
    if not module_id or kind_of(db, module_id) != "module":
        raise HTTPException(409, "Assets are taken into a module; here there is nothing to take them into.")
    module = sharing.require(db, {"id": user_id}, module_id, "creator")
    place = place_of(db, module["top_id"])
    if place is None or sharing.role_in(db, user_id, place["id"])[0] is None:
        raise HTTPException(404, "This project has no assets.")
    wanted = " ".join(str(name or "").split()).lower()
    with as_everyone():
        rows = db.all("SELECT id, name FROM assets WHERE user_id = ? AND project_id = ? AND look_of IS NULL", (place["user_id"], place["id"]))
    found = next((r for r in rows if r["name"].lower() == wanted), None)
    if found is None:
        raise HTTPException(404, "No project asset is called \"{}\". The project's assets: {}.".format(
            name, ", ".join(r["name"] for r in rows[:MOST_NAMES]) or "none"))
    done = use_in_module(db, assets_dir, place["user_id"], place, module_id, [found["id"]])
    entry = (done["added"] or done["already"] or [None])[0]
    return entry, bool(done["added"]), found["name"]


def module_links(db, project_id, reply, refused=False):
    """The links a reply offers to a module ([[module:<id>]], [[module:new]]) as chips for the browser: only in a
    project's Assets, to a module of its project; taken out anywhere else. In Assets, a reply whose video work was
    refused (`refused`) ends with them when it has none. Returns (chips, reply)."""
    reply = str(reply or "")
    if not project_id or not is_assets(db, project_id):
        return {}, MODULE_LINK.sub("", reply).strip() if MODULE_LINK.search(reply) else reply
    with as_everyone():
        place = db.one("SELECT parent_id FROM projects WHERE id = ?", (project_id,))
        top = db.one("SELECT id, ref, name FROM projects WHERE id = ?", (place["parent_id"],))
    found = {m["id"]: m for m in modules(db, top["id"])}
    if refused and not MODULE_LINK.search(reply) and found:
        reply = (reply.rstrip() + "\n\n[[module:{}]] [[module:new]]".format(next(iter(found)))).strip()
    chips = {}

    def link(match):
        if match.group(1) == "new":
            chips["module:new"] = {"name": "New module", "kind": "module-new", "link": "/project/{}".format(top["ref"]),
                                   "project": top["id"], "count": len(found)}
            return match.group(0)
        module = found.get(int(match.group(1)))
        if module is None:
            return ""
        path = "/canvas/{}".format(top["ref"]) + ("" if module["id"] == top["id"] else "/module/{}".format(module["ref"]))
        chips["module:{}".format(module["id"])] = {"name": "Open " + module["name"], "kind": "module", "link": path}
        return match.group(0)
    return chips, re.sub(r"[ \t]{2,}", " ", MODULE_LINK.sub(link, reply)).strip()

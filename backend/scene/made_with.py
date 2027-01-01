"""Task 52B: which shots used this NeuralCore entry.

Only the entry's own module counts (the user's rule: never across modules or organizations). Every result already
says what it was made with: the agent's shots their "review_refs" (planned_fields), and since this
task every job that used an entry its "asset_versions" ({"asset", "version", "file", "at"}: the entry's version and file
when the job was queued, studio.create_job). made_with() reads that the other way: the results of the
module made with an entry or one of its looks, each with whether it was made with the picture the entry has now. A
result in Recently deleted is not in generations (trash.py), so it never counts.

- A result with asset_versions is "old" when the file it was made with is not the entry's file now (known).
- An older result (no asset_versions) is "before" when it was made before the entry's picture last changed (by date:
  the entry's `created`, which a replaced picture sets, or facts "_file_at", which an updated copy sets).

Only results the person may open count (sharing.item_role): a count never tells of a module they cannot see.
"Leave them" is kept on the entry for its present file (facts "_left"), so the notice comes back only for a newer one.
One query finds the uses of many entries at once (summary, for a module's NeuralCore list).
"""

import json
import time

from . import sharing
from .db import as_everyone

SHOWN = 60   # results listed for one entry, at most (the count is of all)
PRICED = 20  # results made with an earlier picture priced at once, at most


def _facts(row):
    found = row.get("facts") or {}
    if isinstance(found, str):
        try:
            found = json.loads(found or "{}")
        except ValueError:
            found = {}
    return found if isinstance(found, dict) else {}


def family(db, project_id):
    """The places whose results count: the entry's own module only (the user's rule, 31 Dec: inside a module nothing is
    personal, never across modules or organizations)."""
    return [project_id] if project_id else []


def _assets(db, places):
    with as_everyone():
        return {r["id"]: dict(r) for r in db.all(
            "SELECT id, name, project_id, look_of, source_asset_id, filename, version, created, facts FROM assets "
            "WHERE project_id = ANY(?)", (list(places),))}


def _root(rows, entry_id):
    """The picture an entry is one of: its base entry (a look's), and for a module's copy the project asset it is of."""
    row = rows.get(entry_id)
    if row is None:
        return None
    base = rows.get(row["look_of"]) or row
    return base["source_asset_id"] if base.get("source_asset_id") in rows else base["id"]


def _group(rows, entry_id):
    """Every entry that is the same picture as this one: the root, its copies, and the looks of all of them."""
    root = _root(rows, entry_id)
    if root is None:
        return set()
    heads = {root} | {i for i, r in rows.items() if r["source_asset_id"] == root and not r["look_of"]}
    return heads | {i for i, r in rows.items() if r["look_of"] in heads}


def _uses(db, places, ids):
    """[(item row, the reference it names)] for results in these places that name one of these entries."""
    if not ids:
        return []
    with as_everyone():
        return db.all(
            "SELECT g.id, g.user_id, g.project_id, g.name, g.kind, g.created, r.value AS ref FROM generations g, "
            "jsonb_array_elements(COALESCE(g.settings->'asset_versions', '[]'::jsonb) || "
            "COALESCE(g.settings->'review_refs', '[]'::jsonb)) r "
            "WHERE g.project_id = ANY(?) AND (jsonb_exists(g.settings, 'asset_versions') OR jsonb_exists(g.settings, 'review_refs')) "
            "AND jsonb_typeof(r.value) = 'object' AND (r.value->>'asset') ~ '^[0-9]+$' "
            "AND (r.value->>'asset')::bigint = ANY(?) ORDER BY g.id", (list(places), sorted(ids)))


def _changed_at(row):
    return max(float(row.get("created") or 0), float(_facts(row).get("_file_at") or 0))


def _judge(found, rows, group):
    """{item id: {"id", "name", "kind", "project_id", "created", "old", "before"}} from the use rows of one group."""
    shots = {}
    for use in found:
        ref = use["ref"] if isinstance(use["ref"], dict) else json.loads(use["ref"])
        asset = int(ref["asset"])
        if asset not in group:
            continue
        shot = shots.setdefault(use["id"], {"id": use["id"], "name": use["name"], "kind": use["kind"],
                                            "project_id": use["project_id"], "user_id": use["user_id"],
                                            "created": use["created"], "old": False, "before": False, "known": False})
        entry = rows[asset]
        if ref.get("file"):   # recorded with the job: known
            shot["known"] = True
            shot["old"] = shot["old"] or ref["file"] != entry["filename"]
        elif not shot["known"]:
            shot["before"] = shot["before"] or float(use["created"] or 0) < _changed_at(entry)
    for shot in shots.values():
        if shot["known"]:
            shot["before"] = False
    return shots


def _visible(db, user_id, shots):
    roles, kept = {}, []
    for shot in shots:
        key = (shot["project_id"], shot["user_id"] == user_id)
        if key not in roles:
            roles[key] = sharing.item_role(db, user_id, shot)
        if roles[key]:
            kept.append(shot)
    return kept


def left_for(row):
    """Whether "Leave them" was said for the entry's present picture."""
    return bool(_facts(row).get("_left")) and _facts(row).get("_left") == row.get("filename")


def made_with(db, user_id, entry_id):
    """{"used": n, "old": n (made with an earlier picture, known or by date), "left", "shots": [...]} of the results
    made with this entry (its looks and copies too) that this person may open, newest first."""
    with as_everyone():
        place = db.one("SELECT project_id FROM assets WHERE id = ?", (entry_id,))
    if place is None or not place["project_id"]:
        return {"used": 0, "old": 0, "left": False, "shots": []}
    places = family(db, place["project_id"])
    rows = _assets(db, places)
    group = _group(rows, entry_id)
    shots = _visible(db, user_id, sorted(_judge(_uses(db, places, group), rows, group).values(), key=lambda s: -s["id"]))
    for shot in shots:
        shot.pop("user_id", None)
        shot.pop("known", None)
    old = [s for s in shots if s["old"] or s["before"]]
    return {"used": len(shots), "old": len(old), "left": left_for(rows.get(entry_id) or {}), "shots": shots[:SHOWN]}


def summary(db, user_id, project_id, entry_ids):
    """{entry id: {"used", "old"}} for a module's entries, in one query; "old" is 0 once "Leave them" was said."""
    if not project_id or not entry_ids:
        return {}
    places = family(db, project_id)
    rows = _assets(db, places)
    groups = {e: _group(rows, e) for e in entry_ids if e in rows}
    found = _uses(db, places, set().union(*groups.values()) if groups else set())
    out = {}
    for entry, group in groups.items():
        shots = _visible(db, user_id, list(_judge(found, rows, group).values()))
        old = sum(1 for s in shots if s["old"] or s["before"])
        if shots:
            out[entry] = {"used": len(shots), "old": 0 if left_for(rows[entry]) else old}
    return out


def leave(db, entry_id):
    """"Leave them": the shots made with the earlier picture are not offered again for this picture."""
    with as_everyone():
        row = db.one("SELECT filename, facts FROM assets WHERE id = ?", (entry_id,))
        if row is None:
            return False
        facts = dict(_facts(dict(row)), _left=row["filename"])
        db.run("UPDATE assets SET facts = ? WHERE id = ?", (json.dumps(facts, separators=(",", ":")), entry_id))
    return True


def mark_file(db, entry_id):
    """The entry's picture changed now (an updated copy, whose `created` stays): for results older than this task."""
    with as_everyone():
        row = db.one("SELECT facts FROM assets WHERE id = ?", (entry_id,))
        if row is not None:
            facts = dict(_facts(dict(row)), _file_at=time.time())
            db.run("UPDATE assets SET facts = ? WHERE id = ?", (json.dumps(facts, separators=(",", ":")), entry_id))

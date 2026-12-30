"""Recently deleted (Task 55A, 52-recycle-bin.md): deleted work can come back for `trash_days` (30) days.

Items. Deleting one (`bin_item`) moves its row out of `generations` into `deleted_items` (the whole row, its id, who
deleted it, when; migration 0057) in one transaction, with its files moving into the bin folder (<storage>/bin, which
no route serves; only its poster is shown, to whoever may restore it). Every query of `generations` then leaves it out
by itself. Its file, poster, keyframes, Premiere version and layer sets move; a file that can't be moved (Windows holds
it open) puts back what moved and leaves the item as it was, with a clear error: never half deleted. Public links and
one-person access (`shares`, `item_access`, `access_requests`) end at deletion, as before (their keys CASCADE), and
stay ended after a restore; its vector for search by meaning is made again (semantic.py). `restore_item` puts the row
back with the same id, its file in its project's folder as it is named now, and the NeuralCore entries and moderation
records it was the source of point at it again.

Projects and modules (`bin_project`): `projects.deleted` and `deleted_by` are set; nothing is moved or removed.
sharing.role_in answers as if nobody is in it (and shared_ids, lost_projects with it), so every route closes it;
waiting and running jobs are cancelled and refunded as before (JobManager.remove), and a result that arrives later is
not filed (jobs._record). A restore clears the two columns and gives everything back. A deleted project takes its
modules with it; a module of a deleted project comes back only with or after its project.

Who: whoever may delete a thing may restore it (an item: its maker, still a creator or more in an organization's
project; a module: a manager and above; a project: its owner). A Studio admin restores anything from the console.

After `trash_days` the daily pass (`run_forever`, `sweep`) deletes for good what is older, doing what deleting did
before (`purge_item`, `purge_project`), and logs what it removed. It never touches anything not in the bin. A Studio
admin's removal of content that breaks the rules (Moderation, the console's delete) never comes here: it is final.

An approved item (Task 57, approval.py) is locked: `bin_item` refuses it with the row held. An item restored comes back
as Draft, with its history. Deleting a project or module with approved items in it stays possible.
Credits never change in any of this."""

import asyncio
import glob
import json
import logging
import shutil
import time
from pathlib import Path

from fastapi import HTTPException

from . import approval, layers, sharing
from .db import as_everyone
from .outputs import _free, _moved

log = logging.getLogger("scene.trash")

DAY = 86400
SWEEP_EVERY = 3600   # seconds between looks whether today's pass has run


class Unmovable(HTTPException):
    """A file of the item could not be moved (held open by another program): nothing was changed."""


def days(state):
    return max(1, int(getattr(state.settings, "trash_days", 30) or 30))


def bin_root(state):
    return Path(state.storage_dir) / "bin"


def _move(source, target):
    """Move a file or folder (tried again for two seconds while Windows holds it open: outputs._moved)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    _moved(lambda to: shutil.move(str(source), str(to)), target)


def _layer_cache(state, user_id):
    return Path(state.jobs.tmp_dir) / "premiere-layers" / str(int(user_id))


def _parts(state, row):
    """[(its place in the bin, where it is now)] of an item's files that are there: its file, its poster, keyframes and
    WebP copy, its preview video, the version of the motion project that made it and its finished Premiere layer sets."""
    home = state.outputs.folder(row["user_id"])
    path = home / row["filename"]
    found = [("file/" + path.name, path)]
    posters = path.parent / ".posters"
    if posters.is_dir():
        for made in [*posters.glob(glob.escape(path.name) + "*.jpg"), *posters.glob(glob.escape(path.name) + "*.webp"),
                     posters / (path.name + ".preview.mp4")]:   # Task 48: its small preview video goes with it
            found.append(("posters/" + made.name, made))
    found.append(("rendered", layers.rendered_dir(home, row["id"])))
    cache = _layer_cache(state, row["user_id"])
    if cache.is_dir():
        found += [("layers/" + kept.name, kept) for kept in cache.glob("{}-*".format(int(row["id"])))]
    return [(name, place) for name, place in found if place.exists()]


def _carry(moves):
    """Move each (source, target); when one can't be moved, the ones moved already go back, and Unmovable is raised."""
    done = []
    for source, target in moves:
        try:
            _move(source, target)
        except OSError as error:
            _undo(done)
            raise Unmovable(409, "{} can't be moved now: another program has it open ({}). Nothing was changed; try "
                                 "again in a moment.".format(Path(source).name, type(error).__name__))
        done.append((source, target))
    return done


def _undo(done):
    for source, target in reversed(done):
        try:
            _move(target, source)
        except OSError as error:   # left in the bin, where a restore still finds it
            log.error("Recently deleted: %s could not be moved back to %s: %s", target, source, error)


def _gone_item(item_id):
    return HTTPException(404, "Nothing to restore: it was restored already, or deleted for good.")


# ---------------------------------------------------------------- items

def bin_item(state, item_id, by):
    """Move an item into the bin (the caller decided `by` may delete it). Returns its row as it was."""
    db = state.db
    stamp = time.time()
    done = []   # the files moved: put back if anything after fails, the commit too (never half deleted)
    try:
        with db.transaction(), as_everyone():
            row = _bin_row(state, db, item_id, by, stamp, done)
    except BaseException:
        _undo(done)
        raise
    return row


def _bin_row(state, db, item_id, by, stamp, done):
    """bin_item's work inside its transaction; `done` collects the moves made."""
    row = db.one("SELECT * FROM generations WHERE id = ? FOR UPDATE", (item_id,))
    if row is None:
        raise HTTPException(404, "No such item.")
    approval.refuse_locked(row)   # approved: locked until a Manager or above unlocks it (Task 57), asked with the row held
    # A review (migration 0024) refuses the deletion of an item it uses; no code makes reviews yet (55-notes.md).
    if db.one("SELECT 1 FROM review_versions WHERE item_id = ? LIMIT 1", (item_id,)):
        raise HTTPException(409, "This item is part of a review, so it can't be deleted.")
    item = db.one("SELECT to_jsonb(g) - 'search' AS item FROM generations g WHERE g.id = ?", (item_id,))["item"]
    links = {"assets": [r["id"] for r in db.all("SELECT id FROM assets WHERE made_from = ?", (item_id,))],
             "moderation": [r["id"] for r in db.all("SELECT id FROM moderation WHERE generation_id = ?", (item_id,))]}
    place = "{}/{}-{}".format(int(row["user_id"]), int(item_id), int(stamp * 1000))
    folder = bin_root(state) / place
    done += _carry([(path, folder / name) for name, path in _parts(state, row)])
    db.run("INSERT INTO deleted_items (id, user_id, project_id, item, links, bin, deleted_by, deleted) "
           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
           (item_id, row["user_id"], row["project_id"], item, json.dumps(links), place, by, stamp))
    db.run("DELETE FROM generations WHERE id = ?", (item_id,))
    return row


def _columns(db):
    """The columns of generations a row is put back with (not the generated search column)."""
    with as_everyone():
        return [r["column_name"] for r in db.all(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'generations' "
            "AND is_generated = 'NEVER' ORDER BY ordinal_position")]


def may_restore_item(db, user_id, kept):
    """Whoever may delete an item may restore it, as library._own decides: its maker, and in an organization's project
    only while they are still a creator or more there (someone who lost access can't restore into it)."""
    if kept["user_id"] != user_id:
        return False
    project_id = kept["project_id"]
    if project_id and sharing.in_org_project(db, project_id):
        role = sharing.role_in(db, user_id, project_id, deleted_too=True)[0]
        return bool(role) and sharing.RANK[role] >= sharing.RANK["creator"]
    return True


def restore_item(state, item_id, user=None):
    """Put an item back with its id. `user`: who asks (None: a Studio admin, from the console). Returns the row."""
    db = state.db
    columns = _columns(db)
    done = []   # the files moved back: returned to the bin if anything after fails, the commit too
    try:
        with db.transaction(), as_everyone():
            item, folder = _restore_row(state, db, item_id, user, columns, done)
    except BaseException:
        _undo(done)
        raise
    shutil.rmtree(folder, ignore_errors=True)   # what is left of its place in the bin (nothing, or empty folders)
    return item


def _restore_row(state, db, item_id, user, columns, done):
    """restore_item's work inside its transaction; `done` collects the moves made. Returns (the row, its bin folder)."""
    kept = db.one("SELECT * FROM deleted_items WHERE id = ? FOR UPDATE", (item_id,))
    if kept is None or (user is not None and not may_restore_item(db, user["id"], kept)):
        raise _gone_item(item_id)
    item = json.loads(kept["item"]) if isinstance(kept["item"], str) else dict(kept["item"])
    project_id = item.get("project_id")
    if project_id:
        if db.one("SELECT 1 FROM projects WHERE id = ?", (project_id,)) is None:
            raise HTTPException(409, "Its project was deleted for good, so it can't come back.")
        if sharing.deleted(db, project_id):
            raise HTTPException(409, "Its project is in Recently deleted: restore the project first.")
    if db.one("SELECT 1 FROM generations WHERE id = ?", (item_id,)):
        raise HTTPException(409, "It is in the library already.")
    home = state.outputs.folder(item["user_id"])
    folder = bin_root(state) / kept["bin"]
    old = Path(item["filename"]).name
    moves = []
    file = folder / "file" / old
    if file.exists():   # back into its project's folder as it is named now (a rename meanwhile moved the folder)
        target = _free(home / state.outputs.relative(project_id) / old)
        moves.append((file, target))
        item["filename"] = target.relative_to(home).as_posix()
        if (folder / "posters").is_dir():
            moves += [(p, target.parent / ".posters" / (target.name + p.name[len(old):])) for p in (folder / "posters").iterdir()]
    if (folder / "rendered").exists():
        moves.append((folder / "rendered", layers.rendered_dir(home, item_id)))
    if (folder / "layers").is_dir():
        moves += [(p, _layer_cache(state, item["user_id"]) / p.name) for p in (folder / "layers").iterdir()]
    done += _carry(moves)
    approval.back_as_draft(db, item, user["id"] if user else None)   # back as Draft, with its history (Task 57)
    names = [c for c in columns if c in item]
    listed = ", ".join(names)
    db.run("INSERT INTO generations ({0}) SELECT {0} FROM jsonb_populate_record(NULL::generations, ?::jsonb)".format(listed),
           (json.dumps(item),))
    links = json.loads(kept["links"]) if isinstance(kept["links"], str) and kept["links"] else (kept["links"] or {})
    for asset_id in links.get("assets") or []:
        db.run("UPDATE assets SET made_from = ? WHERE id = ? AND made_from IS NULL", (item_id, asset_id))
    for record in links.get("moderation") or []:
        db.run("UPDATE moderation SET generation_id = ? WHERE id = ? AND generation_id IS NULL", (item_id, record))
    db.run("DELETE FROM deleted_items WHERE id = ?", (item_id,))
    return item, folder


def purge_item(state, item_id, user=None):
    """Delete an item in the bin for good ("Delete now", or the daily pass with `user` None): its files and its row."""
    db = state.db
    with db.transaction(), as_everyone():
        kept = db.one("SELECT * FROM deleted_items WHERE id = ? FOR UPDATE", (item_id,))
        if kept is None or (user is not None and not may_restore_item(db, user["id"], kept)):
            raise _gone_item(item_id)
        db.run("DELETE FROM deleted_items WHERE id = ?", (item_id,))
        approval.forget(db, [item_id])   # its states' history goes with it (Task 57)
    _remove_folder(bin_root(state) / kept["bin"])
    return kept


def _remove_folder(folder):
    if not folder.exists():
        return
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():   # held open: the next daily pass removes it (sweep: tidy, folders no row names)
        log.warning("Recently deleted: %s could not be removed yet", folder)


def item_listed(state, kept, names=None):
    """A deleted item as Recently deleted shows it."""
    item = json.loads(kept["item"]) if isinstance(kept["item"], str) else dict(kept["item"])
    place = names.get(kept["project_id"]) if names and kept["project_id"] else None
    left = max(0, int((kept["deleted"] + days(state) * DAY - time.time() + DAY - 1) // DAY))
    return {"id": kept["id"], "name": item.get("name") or "", "kind": item.get("kind") or "", "deleted": kept["deleted"],
            "deleted_by": kept.get("deleted_by_name") or "", "days_left": left, "project_id": kept["project_id"],
            "where": place["where"] if place else ("No project" if not kept["project_id"] else ""),
            "project_deleted": bool(place and place["deleted"]), "size": item.get("size"),
            "poster": (bin_root(state) / kept["bin"] / "posters").is_dir() or item.get("kind") == "image"}


def _places(db, ids):
    """{project id: {"where": "Project › Module", "deleted": whether it is in the bin}} for these ids."""
    if not ids:
        return {}
    with as_everyone():
        rows = db.all("SELECT p.id, p.name, p.canvas_name, p.parent_id, p.kind, p.deleted, pp.name AS parent_name, "
                      "pp.deleted AS parent_deleted FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id WHERE p.id = ANY(?)",
                      (list(ids),))
    found = {}
    for r in rows:
        if r["parent_id"]:
            where = "{} › {}".format(r["parent_name"], "Assets" if r["kind"] == "assets" else r["name"])
        else:
            where = "{} › {}".format(r["name"], r["canvas_name"] or "Main canvas")
        found[r["id"]] = {"where": where, "deleted": bool(r["deleted"] or r["parent_deleted"])}
    return found


def items_of(state, user=None):
    """The deleted items `user` may restore, newest first (None: every one, for the console)."""
    db = state.db
    with as_everyone():
        rows = db.all("SELECT d.*, u.name AS deleted_by_name FROM deleted_items d LEFT JOIN users u ON u.id = d.deleted_by "
                      + ("WHERE d.user_id = ? " if user else "") + "ORDER BY d.deleted DESC LIMIT 2000",
                      (user["id"],) if user else ())
    rows = [r for r in rows if user is None or may_restore_item(db, user["id"], r)]
    names = _places(db, {r["project_id"] for r in rows if r["project_id"]})
    return [item_listed(state, r, names) for r in rows]


def poster_of(state, item_id, user=None):
    """The poster (or, for a picture, the picture) of a deleted item, for its Recently deleted row; None if none."""
    db = state.db
    with as_everyone():
        kept = db.one("SELECT * FROM deleted_items WHERE id = ?", (item_id,))
    if kept is None or (user is not None and not may_restore_item(db, user["id"], kept)):
        return None
    folder = bin_root(state) / kept["bin"]
    if (folder / "posters").is_dir():
        posters = sorted((p for p in (folder / "posters").iterdir() if p.suffix == ".jpg"), key=lambda p: len(p.name))
        if posters:
            return posters[0]
    item = json.loads(kept["item"]) if isinstance(kept["item"], str) else dict(kept["item"])
    file = folder / "file" / Path(item.get("filename") or "").name
    if item.get("kind") == "image" and file.is_file():
        return file
    return None


# ---------------------------------------------------------------- projects and modules

def bin_project(state, project_id, by):
    """Put a project or module in the bin (the caller decided `by` may delete it): marked, nothing moved. Returns (its
    row, the ids of it and its modules), whose waiting and running jobs the caller cancels (cancel_jobs)."""
    db = state.db
    with db.transaction(), as_everyone():
        row = db.one("SELECT * FROM projects WHERE id = ? FOR UPDATE", (project_id,))
        if row is None or row["deleted"]:
            raise HTTPException(404, "No such project.")
        # a Quick creations project lets go of its place while deleted (a new one can be made): kept to give back
        db.run("UPDATE projects SET deleted = ?, deleted_by = ?, deleted_quick_of = quick_of, quick_of = NULL WHERE id = ?",
               (time.time(), by, project_id))
        places = [project_id] if row["parent_id"] else [project_id] + [
            m["id"] for m in db.all("SELECT id FROM projects WHERE parent_id = ?", (project_id,))]
    return row, places


async def cancel_jobs(state, places):
    """Waiting and running jobs there: cancelled, their credits given back (JobManager.remove, as deleting did)."""
    from .db import offload
    with as_everyone():
        jobs = await state.db.aall("SELECT id, user_id FROM jobs WHERE status IN ('queued', 'running') AND project_id = ANY(?)",
                                   (list(places),))
    from .jobs import StillCharged
    for job in jobs:
        try:
            await offload(state.jobs.remove, job["user_id"], job["id"])   # a running one stops at its next check
        except StillCharged:   # a paid model already has it: it is made and charged anyway, and never filed here
            await offload(state.jobs.remove, job["user_id"], job["id"], True)
    return len(jobs)


async def stop_turns(state, places):
    """The agent's turns running there are stopped (Turns.stop), so nothing more is queued in a deleted place."""
    turns = getattr(state, "turns", None)
    if turns is None:
        return 0
    with as_everyone():
        running = await state.db.aall("SELECT id FROM agent_turns WHERE state = 'running' AND project_id = ANY(?)", (list(places),))
    for row in running:
        await turns.stop(row["id"])
    return len(running)


def may_restore_project(db, user_id, row):
    """Whoever may delete it: a module, a manager and above in its project; a project, its owner. Asked as if it were
    not deleted, and never for someone who has since lost access."""
    role = sharing.role_in(db, user_id, row["id"], deleted_too=True)[0]
    need = "manager" if row["parent_id"] else "owner"
    return bool(role) and sharing.RANK[role] >= sharing.RANK[need]


def restore_project(state, project_id, user=None):
    """Take a project or module out of the bin. A module needs its project there: restore the project first."""
    db = state.db
    with db.transaction(), as_everyone():
        row = db.one("SELECT * FROM projects WHERE id = ? FOR UPDATE", (project_id,))
        if row is None or not row["deleted"] or (user is not None and not may_restore_project(db, user["id"], row)):
            raise HTTPException(404, "Nothing to restore: it was restored already, or deleted for good.")
        if row["parent_id"]:
            parent = db.one("SELECT name, deleted FROM projects WHERE id = ?", (row["parent_id"],))
            if parent and parent["deleted"]:
                raise HTTPException(409, "Its project {} is in Recently deleted: restore the project first.".format(parent["name"]))
        quick = row["deleted_quick_of"]
        if quick and db.one("SELECT 1 FROM projects WHERE org_id = ? AND quick_of = ?", (row["org_id"], quick)):
            quick = None   # another Quick creations was made meanwhile: this one comes back as an ordinary project
        db.run("UPDATE projects SET deleted = NULL, deleted_by = NULL, quick_of = ?, deleted_quick_of = NULL WHERE id = ?",
               (quick, project_id))
    return row


def projects_of(state, user=None):
    """The deleted projects and modules `user` may restore, newest first (None: every one, for the console)."""
    db = state.db
    with as_everyone():
        rows = db.all(
            "SELECT p.id, p.ref, p.name, p.parent_id, p.kind, p.user_id, p.deleted, pp.name AS parent_name, pp.deleted AS parent_deleted, "
            "u.name AS deleted_by_name, o.name AS org_name, "
            "(SELECT COUNT(*) FROM generations g WHERE g.project_id = p.id OR g.project_id IN "
            "   (SELECT m.id FROM projects m WHERE m.parent_id = p.id)) AS items, "
            "(SELECT g.id FROM generations g WHERE (g.project_id = p.id OR g.project_id IN (SELECT m.id FROM projects m WHERE m.parent_id = p.id)) "
            "   AND g.run = '' AND g.kind IN ('image', 'video') ORDER BY g.created DESC LIMIT 1) AS cover_id "
            "FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id LEFT JOIN users u ON u.id = p.deleted_by "
            "LEFT JOIN organizations o ON o.id = COALESCE(pp.org_id, p.org_id) "
            "WHERE p.deleted IS NOT NULL ORDER BY p.deleted DESC LIMIT 1000")
    shown = []
    for r in rows:
        if user is not None and not may_restore_project(db, user["id"], r):
            continue
        left = max(0, int((r["deleted"] + days(state) * DAY - time.time() + DAY - 1) // DAY))
        shown.append({"id": r["id"], "ref": r["ref"], "name": r["name"], "module": bool(r["parent_id"]),
                      "where": r["parent_name"] if r["parent_id"] else (r["org_name"] or ""), "items": r["items"],
                      "cover_id": r["cover_id"], "deleted": r["deleted"], "deleted_by": r["deleted_by_name"] or "",
                      "days_left": left, "project_deleted": bool(r["parent_id"] and r["parent_deleted"])})
    return shown


async def purge_project(state, project_id):
    """Delete a project or module in the bin for good, and everything in it, as deleting did before Task 55: what was
    made in it (the files, their posters and keyframes; its items in the bin too), its jobs still waiting or running
    (their credits given back), its canvases and agent tabs. A project takes its modules and its NeuralCore with it.
    The jobs' records stay, in no project, for the credit history. Returns how many items went."""
    from . import kit, media, retouch
    from .db import offload
    db = state.db
    with as_everyone():
        here = await db.aone("SELECT * FROM projects WHERE id = ?", (project_id,))
        if here is None or not here["deleted"]:
            raise HTTPException(404, "Nothing to delete: it is not in Recently deleted.")
        top = await db.aone("SELECT * FROM projects WHERE id = ?", (here["parent_id"],)) if here["parent_id"] else here
    people = await offload(sharing.people_of, db, project_id, True)   # whose work is in it: the owner's and every member's
    owner = top["user_id"]
    with as_everyone():
        gone = [project_id] if here["parent_id"] else [m["id"] for m in await db.aall("SELECT id FROM projects WHERE parent_id = ?", (project_id,))] + [project_id]
        its_folder = await offload(state.outputs.folder_of, project_id)   # a project's folder holds its modules' folders: all of it
        await cancel_jobs(state, gone)   # a running one stops at its next check; its result is not kept (jobs._record)
        removed = await db.aall("SELECT id, user_id, filename FROM generations WHERE project_id = ANY(?)", (gone,))
        for row in removed:
            await offload(media.remove_result, await offload(state.outputs.folder, row["user_id"]) / row["filename"])
            await offload(layers.forget_item, await offload(state.outputs.folder, row["user_id"]),
                          state.jobs.tmp_dir / "premiere-layers", row["user_id"], row["id"])
        await offload(approval.forget, db, [row["id"] for row in removed])   # their states' history (Task 57)
        await db.arun("DELETE FROM generations WHERE project_id = ANY(?)", (gone,))
        binned = await db.aall("SELECT id, bin FROM deleted_items WHERE project_id = ANY(?)", (gone,))
        await offload(approval.forget, db, [kept["id"] for kept in binned])
        await db.arun("DELETE FROM deleted_items WHERE project_id = ANY(?)", (gone,))
        for kept in binned:
            await offload(_remove_folder, bin_root(state) / kept["bin"])
        for one in gone:
            await db.arun("UPDATE jobs SET project_id = NULL WHERE project_id = ?", (one,))
            # Its canvas and agent tabs go with it: a project made later must not open with them.
            await db.arun("DELETE FROM boards WHERE project_id = ?", (one,))
            for row in await db.aall("SELECT id FROM assets WHERE project_id = ? AND user_id = ?", (one, owner)):   # its NeuralCore
                await offload(kit.remove, db, state.assets_dir / str(owner), owner, row["id"])   # files too
            await db.arun("DELETE FROM projects WHERE id = ?", (one,))
    for person in people:
        await offload(state.outputs.remove_folder, person, its_folder)   # whatever is left in their folder of it; never the backup's copy
        for one in gone:   # page_change's undo history of its motion projects (retouch.py)
            await offload(retouch.forget, retouch.history_root(state.assets_dir.parent, person, one))
        state.notify(person, library_changed=True)
    return len(removed) + len(binned)


# ---------------------------------------------------------------- the daily pass

async def sweep(state, now=None):
    """Delete for good what has been in the bin longer than trash_days: items, then projects and modules (a module
    whose project goes too goes with it). Never anything not in the bin. Returns what it removed, and logs it."""
    from .db import offload
    db = state.db
    cutoff = (now or time.time()) - days(state) * DAY
    removed = {"items": [], "projects": []}
    with as_everyone():
        items = await db.aall("SELECT id, user_id FROM deleted_items WHERE deleted < ? ORDER BY id", (cutoff,))
    for kept in items:
        try:
            await offload(purge_item, state, kept["id"])
            removed["items"].append(kept["id"])
            log.info("Recently deleted: item %s of user %s deleted for good after %s days", kept["id"], kept["user_id"], days(state))
        except HTTPException:
            pass   # restored or removed meanwhile
    with as_everyone():
        places = await db.aall("SELECT p.id, p.name, p.parent_id FROM projects p LEFT JOIN projects pp ON pp.id = p.parent_id "
                               "WHERE p.deleted IS NOT NULL AND p.deleted < ? "
                               "AND NOT (pp.id IS NOT NULL AND pp.deleted IS NOT NULL AND pp.deleted < ?) ORDER BY p.id",
                               (cutoff, cutoff))
    for place in places:
        try:
            count = await purge_project(state, place["id"])
            removed["projects"].append(place["id"])
            log.info("Recently deleted: %s %s (%s) deleted for good after %s days, with %s items",
                     "module" if place["parent_id"] else "project", place["id"], place["name"], days(state), count)
        except HTTPException:
            pass
    removed["folders"] = await offload(tidy, state, (now or time.time()) - ORPHAN_AFTER)
    if removed["items"] or removed["projects"]:
        print("Recently deleted: {} items and {} projects or modules deleted for good (older than {} days).".format(
            len(removed["items"]), len(removed["projects"]), days(state)))
    return removed


ORPHAN_AFTER = 86400   # a bin folder no row names is left this long (a delete in progress makes its folder first)


def tidy(state, before):
    """Remove the bin's folders that no deleted item names (one Delete now or the daily pass could not remove, held
    open then), last changed before `before`, and the people's folders left empty. Only folders inside the bin root,
    two levels down (<bin>/<user>/<item>-<ms>), never a link, never anything outside it. Returns how many went."""
    root = bin_root(state)
    if not root.is_dir():
        return 0
    with as_everyone():
        named = {r["bin"] for r in state.db.all("SELECT bin FROM deleted_items")}
    gone = 0
    base = root.resolve()
    for person in root.iterdir():
        if not person.is_dir() or person.is_symlink():
            continue
        for place in person.iterdir():
            relative = "{}/{}".format(person.name, place.name)
            if relative in named or place.is_symlink() or not place.is_dir() or base not in place.resolve().parents:
                continue
            if place.stat().st_mtime >= before:
                continue
            shutil.rmtree(place, ignore_errors=True)
            if not place.exists():
                gone += 1
                log.info("Recently deleted: removed %s, which no deleted item names", place)
        try:
            person.rmdir()   # only when it is empty
        except OSError:
            pass
    return gone


async def run_forever(state):
    """The daily pass: once a day (looked at every hour, and soon after each start)."""
    ran = None
    await asyncio.sleep(60)
    while True:
        today = time.strftime("%Y-%m-%d")
        if ran != today:
            try:
                await sweep(state)
                ran = today
            except Exception as error:   # whatever it was, the next look comes
                print("Recently deleted: the daily pass failed: {}".format(error))
        await asyncio.sleep(SWEEP_EVERY)


# ---------------------------------------------------------------- storage by organization and project (Task 55B)

# A library item's place: its project or module `q`, that project `t` (itself for a project) and its organization `o`.
_PLACED = ("FROM generations g LEFT JOIN projects q ON q.id = g.project_id "
           "LEFT JOIN projects t ON t.id = COALESCE(q.parent_id, q.id) LEFT JOIN organizations o ON o.id = t.org_id ")
_SIZED = "COUNT(*) AS items, COALESCE(SUM(g.size), 0) AS bytes, COUNT(*) FILTER (WHERE g.size IS NULL) AS unsized"


def storage(state, now=None):
    """The console's System > Storage beside "Storage by user", from generations.size (the size each item had when it
    was filed): by organization (an older project, or none, is "No organization"), by project (with its modules;
    "No project" for work in none), the totals they both add up to, and the bin: the deleted items' sizes and the items
    of projects and modules in Recently deleted, with what goes within the next 7 days. Items without a size are
    counted and said ("unsized")."""
    db = state.db
    cutoff = (now or time.time()) - (days(state) - 7) * DAY   # deleted before this: gone within 7 days
    with as_everyone():
        orgs = db.all("SELECT o.ref, o.name, o.deleted IS NOT NULL AS org_deleted, " + _SIZED + " " + _PLACED +
                      "GROUP BY o.id, o.ref, o.name, o.deleted ORDER BY bytes DESC, items DESC")
        projects = db.all("SELECT t.id, t.ref, t.name, o.ref AS org_ref, o.name AS org_name, t.deleted IS NOT NULL AS deleted, "
                          + _SIZED + " " + _PLACED +
                          "GROUP BY t.id, t.ref, t.name, o.ref, o.name, t.deleted ORDER BY bytes DESC, items DESC")
        total = db.one("SELECT " + _SIZED + " FROM generations g")
        binned = db.one("SELECT COUNT(*) AS items, COALESCE(SUM((item->>'size')::bigint), 0) AS bytes, "
                        "COUNT(*) FILTER (WHERE item->>'size' IS NULL) AS unsized, "
                        "COALESCE(SUM((item->>'size')::bigint) FILTER (WHERE deleted < ?), 0) AS soon_bytes, "
                        "COUNT(*) FILTER (WHERE deleted < ?) AS soon_items FROM deleted_items", (cutoff, cutoff))
        closed = db.one("SELECT " + _SIZED + ", "
                        "COALESCE(SUM(g.size) FILTER (WHERE LEAST(q.deleted, t.deleted) < to_timestamp(?)), 0) AS soon_bytes, "
                        "COUNT(*) FILTER (WHERE LEAST(q.deleted, t.deleted) < to_timestamp(?)) AS soon_items "
                        + _PLACED + "WHERE q.deleted IS NOT NULL OR t.deleted IS NOT NULL", (cutoff, cutoff))
    for row in orgs:
        row["org_deleted"] = bool(row["org_deleted"])
        if row["ref"] is None:
            row["name"] = "No organization"   # older projects, and work in no project
    for row in projects:
        row["deleted"] = bool(row["deleted"])
        if row["id"] is None:
            row["name"] = "No project"
    return {"by_org": orgs, "by_project": projects, "total": total,
            "bin": {"items": binned["items"] + closed["items"], "bytes": binned["bytes"] + closed["bytes"],
                    "unsized": binned["unsized"] + closed["unsized"],
                    "soon_items": binned["soon_items"] + closed["soon_items"], "soon_bytes": binned["soon_bytes"] + closed["soon_bytes"],
                    "deleted_items": binned["items"], "in_deleted_projects": closed["items"], "days": days(state)}}

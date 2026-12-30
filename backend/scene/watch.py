"""Who may watch one item at its own page, /v/<public id>, and what that page is told about it.

One question, asked by the page's data, its poster and its file (api/watch.py), and nowhere else: may this person
watch this item? Yes for the person who made it, for anyone in its project (any role: `sharing.role_in`, so a later
change of project roles is followed here too), and for someone given this one item (`item_access`, an access request
approved as "This video only"). Nothing else: `_own` in api/library.py, which the routes that edit, share and delete
ask, is not widened. A wrong id, a deleted item and one the person may not watch get the same answer (NO_SUCH).

What the page is told depends on who asks (`details`): everyone who may watch gets the name, length, size, date and who
shared it (a name, never an email); the project, module, model, prompt and "Open in canvas" only go to people in the
project (and the maker). A public link's page (/s/<token>) gets the short details, and the prompt and model only when
the link says so (`shares.show_prompt`).
"""

import json
import time

from fastapi import HTTPException

from . import core, sharing
from .db import as_everyone

NO_SUCH = "No such item."   # the one answer for a wrong id, a deleted item and one the person may not watch
MODEL_WALK_MOST = 60   # items looked at to find the models a cut was made from
MADE_FROM_MOST = 24   # pictures under "Made from" in the viewer


def no_such():
    return HTTPException(404, NO_SUCH)


def by_public_id(db, public_id):
    """The library item with this public id, or None (read for everyone: the caller asks whether the person may)."""
    with as_everyone():
        return db.one("SELECT * FROM generations WHERE public_id = ?", (public_id,)) if public_id else None


def in_project(db, user, row):
    """Whether `user` made the item or is in its project (any role): they see everything the page shows. In an
    organization's project the project role decides (sharing.item_role): someone who left it no longer sees what
    they made there."""
    if user is None:
        return False
    return sharing.item_role(db, user["id"], row) is not None


def given(db, user_id, item_id):
    """Whether this one item was given to this person to watch."""
    with as_everyone():
        return db.one("SELECT 1 AS ok FROM item_access WHERE item_id = ? AND user_id = ?", (item_id, user_id)) is not None


def may_watch(db, user, row):
    """The one question: may this person watch this item? The maker, anyone in its project, or someone given it while
    it is in a project (one-video access belongs to the project it was given in: moved out, it ends)."""
    if user is None or row is None:
        return False
    return in_project(db, user, row) or (bool(row["project_id"]) and _project_opens(db, row["project_id"])
                                         and given(db, user["id"], row["id"]))


def _project_opens(db, project_id):
    """Whether the item's project still opens: not in a deleted organization (whose projects and links stop), nor in
    Recently deleted (trash.py)."""
    top, here = sharing.top_of(db, project_id)
    if top is None or sharing.is_deleted(here, top):
        return False
    if not top.get("org_id"):
        return True
    with as_everyone():
        return db.one("SELECT 1 AS ok FROM organizations WHERE id = ? AND deleted IS NULL", (top["org_id"],)) is not None


def watchable(db, user, public_id):
    """The item with this public id when `user` may watch it, else the one 404 that says nothing about why."""
    row = by_public_id(db, public_id)
    if not may_watch(db, user, row):
        raise no_such()
    return row


def may_download(db, user, row):
    """Downloads of an item: always for people in its project; for anyone else only while its switch is on."""
    return bool(row.get("allow_download", True)) or in_project(db, user, row)


def _json(text):
    if isinstance(text, (dict, list)):
        return text
    try:
        found = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, (dict, list)) else {}


def sources_of(row):
    """The library ids an item was made from, as its saved settings name them: the item of a trim, a frame or an
    extension (core.SOURCE_KEYS), and every clip of a cut (settings.clips: ids, or {"id"} each)."""
    settings = _json(row["settings"])
    found = []
    for key in core.SOURCE_KEYS:
        value = settings.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            found.append(value)
    clips = settings.get("clips")
    for clip in clips if isinstance(clips, list) else []:   # a job's own "clips" is a count (1, 3): not a cut's clips
        value = clip.get("id") if isinstance(clip, dict) else clip
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            found.append(value)
    return list(dict.fromkeys(found))


def _model_of(row, titles):
    """The model's name of an item a model made ("MiniMax H3", "Seedance 2.5"), never a workflow's and never with a note
    on where it ran: '' for an edit, an upload, or a model whose name is not known (workflows.model_name)."""
    if core.origin_of(row["workflow"]) != "generated":
        return ""
    from .comfy.workflows import model_name
    return model_name(_json(row["settings"]), row.get("summary") or "", titles.get(row["workflow"]) or "")


def models_of(db, row, titles):
    """The models an item was made with: its own, or, for a film cut from clips, the known models of those clips (and
    of what they were made from), in order. Empty when none is known: the page then leaves the line out."""
    own = _model_of(row, titles)
    if own:
        return [own]
    found, seen, todo = [], {row["id"]}, list(sources_of(row))
    with as_everyone():
        while todo and len(seen) < MODEL_WALK_MOST:
            item_id = todo.pop(0)
            if item_id in seen:
                continue
            seen.add(item_id)
            source = db.one("SELECT id, workflow, settings, summary FROM generations WHERE id = ?", (item_id,))
            if source is None:
                continue
            name = _model_of(source, titles)
            if name:
                found.append(name)
            else:
                todo.extend(sources_of(source))
    return list(dict.fromkeys(found))


def prompt_of(row):
    """The prompt an item was made with ('' for an upload or an edit)."""
    settings = _json(row["settings"])
    if not isinstance(settings, dict) or core.origin_of(row["workflow"]) != "generated":
        return ""
    return str(settings.get("prompt") or "")


def _name_of(db, user_id):
    with as_everyone():
        found = db.one("SELECT name FROM users WHERE id = ?", (user_id,))
    return (found["name"] if found else "") or ""


def short_details(db, row):
    """What everyone who may watch the item is told: name, kind, length, size, date, picture size and who shared it."""
    context = _json(row["context"])
    context = context if isinstance(context, dict) else {}
    return {"public_id": row["public_id"], "name": row["name"], "kind": row["kind"],
            "duration": context.get("duration"), "width": context.get("width"), "height": context.get("height"),
            "size": row["size"], "created": row["created"], "shared_by": _name_of(db, row["user_id"])}


def details(db, user, row, titles):
    """The /v page's answer for `user`, who may watch the item. People in the project also get the project and module,
    the models, the prompt and the canvas the item is on; anyone else gets none of these."""
    found = short_details(db, row)
    inside = in_project(db, user, row)
    found.update(insider=inside, download=may_download(db, user, row))
    if not inside:
        return found
    found.update(item_id=row["id"], prompt=prompt_of(row), models=models_of(db, row, titles))
    if row["project_id"]:
        top, here = sharing.top_of(db, row["project_id"])
        if top:
            found["project"] = {"name": top["name"], "ref": top["ref"]}
            found["role"] = sharing.role_in(db, user["id"], row["project_id"])[0]
        if here and top and here["id"] != top["id"]:
            found["module"] = {"name": here["name"], "ref": here["ref"]}
    return found


def public_details(db, row, link, titles):
    """A public link's page: the short details, and the prompt and models only when the link was made to show them."""
    found = short_details(db, row)
    found["download"] = bool(row.get("allow_download", True))
    if link.get("show_prompt"):
        found.update(prompt=prompt_of(row), models=models_of(db, row, titles))
    return found


def give(db, item_id, user_id, giver_id):
    """Let this person watch this one item (an approved request). Given twice, it stays one row."""
    with as_everyone():
        db.run("INSERT INTO item_access (item_id, user_id, given_by, created) VALUES (?, ?, ?, ?) "
               "ON CONFLICT (item_id, user_id) DO NOTHING", (item_id, user_id, giver_id, time.time()))


def take_back(db, item_id, user_id):
    """Stop this person watching this one item. Returns whether they could."""
    with as_everyone():
        return bool(db.change("DELETE FROM item_access WHERE item_id = ? AND user_id = ?", (item_id, user_id)))


def top_id(db, project_id):
    """The top-level project a project or module id is in, or None."""
    if not project_id:
        return None
    top, _ = sharing.top_of(db, project_id)
    return top["id"] if top else None


def forget_item(db, item_id):
    """The item left its project: everyone given it alone, and every waiting request to watch it, go. Run inside the
    move's own transaction. Returns (people, requests) taken away."""
    with as_everyone():
        people = db.change("DELETE FROM item_access WHERE item_id = ?", (item_id,))
        asked = db.change("DELETE FROM access_requests WHERE item_id = ? AND status = 'pending'", (item_id,))
    return people or 0, asked or 0


def watchers(db, item_id):
    """The people given this one item, oldest first: id, name and email (for the project's managers only)."""
    with as_everyone():
        return db.all("SELECT a.user_id, a.created, u.name, u.email FROM item_access a JOIN users u ON u.id = a.user_id "
                      "WHERE a.item_id = ? ORDER BY a.created", (item_id,))

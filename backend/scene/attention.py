"""Task 53: what needs attention, for the Scene Director page and for Scene Director's own answer.

Worked out from what is saved, each time it is asked: the module chats' plans (the newest priced card of each of the
owner's conversations), the plans the studio carried out (agent_plans), the jobs, the module memories' shot plans
(the skills' /ad/shots, /reel/shots and /s2v/clips: a shot is made once its video/item holds a result), Task 50's
check notes, Task 52's shots made with an old picture, and NeuralCore. No call to Claude, no credits, nothing
started, no saved copy of the facts. A few queries for the whole project, however many modules it has.

Only the project's Main canvas and its modules count (never its Assets, never a module in Recently deleted). Plans,
cards and jobs are the owner's own (what they can approve or try again); a module's memory, notes, NeuralCore and
results are everyone's in it (the owner may open them all).

Each line: {"key", "kind", "text", "detail", "module", "go", "facts"}. "go" says where a click leads: the module and,
when known, its agent tab ("tab"), a result ("item"), a NeuralCore entry's list of old shots ("entry"), or the
Director's own card ("director"). "facts" is a short digest of what the line is about: Dismiss keeps it for that
person (settings "attention_dismissed.<user>.<project>"), and the line comes back when its facts change.

A skill's shot plan that is not laid out as shots with a video slot is left out, never guessed. A final cut nobody
downloaded is not a line: Studio keeps no record of a download.
"""

import hashlib
import json
import re

from . import errors, made_with
from .db import as_everyone

ORDER = ("plan", "failed", "problem", "planned", "gone", "old")   # the most useful first
SHOWN = 7                                                       # lines shown before "Show all"
DISMISSED = "attention_dismissed.{}.{}"
KEPT_DISMISSALS = 200
# A skill's shot plan in a module's memory, as the skills write it: one folder per shot, its result at <folder>/video/item
SHOT_FOLDER = re.compile(r"^(/(?:ad|reel)/shots/[a-z0-9_.-]+|/s2v/clips/[a-z0-9_.-]+)(/.*)?$")
SHOT_SQL = r"^/((ad|reel)/shots|s2v/clips)/[a-z0-9_.-]+/"
ENDED_PLAN = ("stopped", "failed", "done")   # a running plan queues the rest itself
MADE_KINDS = ("image", "video", "audio")


def _json(value, default=None):
    if isinstance(value, (dict, list)):
        return value
    try:
        found = json.loads(value) if value else default
    except (TypeError, ValueError):
        return default
    return found if found is not None else default


def _digest(*parts):
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


NAME_CHARS = 60      # of a name in a line (a module's, an entry's, a step's)
DIRECTOR_LINES = 20  # lines given to Scene Director, at most
NOTHING = "Nothing is waiting."


def _short(name):
    name = " ".join(str(name or "").split())
    return name if len(name) <= NAME_CHARS else name[:NAME_CHARS - 1].rstrip() + "…"


def _quoted(name):
    return "“{}”".format(_short(name))


def _shots(n):
    return "{} {}".format(n, "shot" if n == 1 else "shots")


def places(db, project):
    """{id: name} of the project's Main canvas and its modules that are not in Recently deleted, Main first."""
    with as_everyone():
        rows = db.all("SELECT id, name, canvas_name, kind, parent_id FROM projects WHERE (id = ? OR parent_id = ?) "
                      "AND deleted IS NULL AND kind IS DISTINCT FROM 'assets' ORDER BY (id <> ?), id", (project, project, project))
    return {r["id"]: (r["canvas_name"] or "Main") if r["id"] == project else r["name"] for r in rows}


def _generation(step):
    """Whether a plan step makes a picture, clip or sound (a shot), not an edit, a cut, motion graphics or a page."""
    return isinstance(step, dict) and isinstance(step.get("settings"), dict) and not any(
        step.get(k) for k in ("assemble", "sound", "edit", "motion", "page"))


def _shot_name(step, index):
    number = _int((step.get("settings") or {}).get("shot_number"))
    return "Shot {}".format(number) if number else (_short(step.get("name")) or "Step {}".format(index + 1))


def _state_folder(settings):
    """The shot folder a step's result goes to (its save_to slot) in a module's memory, or None."""
    slot = settings.get("save_to_state") if isinstance(settings, dict) else None
    if not isinstance(slot, dict):
        return None
    found = SHOT_FOLDER.match(str(slot.get("path") or ""))
    return (str(slot.get("run") or ""), found.group(1)) if found else None


def _refs(step):
    """(asset ids, item ids, {id: name}) a step names as references or to start on."""
    assets, items, names = set(), set(), {}
    for use in step.get("uses") or []:
        if not isinstance(use, dict):
            continue
        asset, item = _int(use.get("asset")), _int(use.get("id")) or _int(use.get("item"))
        if asset:
            assets.add(asset)
            names[("a", asset)] = str(use.get("name") or "")
        elif item:
            items.add(item)
            names[("i", item)] = str(use.get("name") or "")
    settings = step.get("settings") if isinstance(step.get("settings"), dict) else {}
    start = step.get("start") if isinstance(step.get("start"), dict) else {}
    for value, name in ((_int(start.get("id")), start.get("name")), (_int(settings.get("start_from")), None)):
        if value:
            items.add(value)
            names.setdefault(("i", value), str(name or ""))
    return assets, items, names


class Facts:
    """What is read for one project, in a few queries."""

    def __init__(self, db, user_id, project, assets_dir=None):
        self.db, self.user_id, self.project, self.assets_dir = db, user_id, project, assets_dir
        self.places = places(db, project)
        ids = list(self.places)
        with as_everyone():
            top = db.one("SELECT user_id FROM projects WHERE id = ?", (project,))
            self.keeper = top["user_id"] if top else user_id
            # the owner's jobs here: those that failed with nothing good after them, and those waiting or running
            self.failed = db.all(
                "SELECT j.id, j.project_id, j.error, j.plan_id, j.plan_step, j.settings, p.tab FROM jobs j "
                "LEFT JOIN agent_plans p ON p.id = j.plan_id "
                "WHERE j.user_id = ? AND j.project_id = ANY(?) AND j.status = 'failed' AND j.hidden = 0 AND j.kind = ANY(?) "
                "AND NOT EXISTS (SELECT 1 FROM jobs k WHERE k.user_id = j.user_id AND k.project_id = j.project_id "
                "  AND k.status IN ('done', 'queued', 'running') AND k.created > j.created AND ("
                "  (j.plan_id IS NOT NULL AND k.plan_id = j.plan_id AND k.plan_step = j.plan_step) "
                "  OR (j.settings->'shot'->>'id' IS NOT NULL AND k.settings->'shot'->>'id' = j.settings->'shot'->>'id') "
                "  OR (j.settings->'save_to_state'->>'path' IS NOT NULL "
                "      AND k.settings->'save_to_state'->>'path' = j.settings->'save_to_state'->>'path') "
                "  OR (k.workflow = j.workflow AND k.settings->>'prompt' = j.settings->>'prompt'))) "
                "ORDER BY j.created DESC", (user_id, ids, list(MADE_KINDS)))
            self.busy = db.all("SELECT plan_id, plan_step, settings FROM jobs WHERE user_id = ? AND project_id = ANY(?) "
                               "AND status IN ('queued', 'running')", (user_id, ids))
            self.plans = db.all("SELECT id, project_id, tab, steps, progress FROM agent_plans WHERE user_id = ? "
                                "AND project_id = ANY(?) AND state = ANY(?) ORDER BY id", (user_id, ids, list(ENDED_PLAN)))
            # the newest priced card of each of the owner's conversations here, not answered
            self.cards = db.all(
                "SELECT DISTINCT ON (c.id) c.id, c.project_id, c.tab, m.data FROM conversation_messages m "
                "JOIN conversations c ON c.id = m.conversation_id WHERE m.user_id = ? AND m.state = 'proposed' "
                "AND c.user_id = ? AND c.project_id = ANY(?) ORDER BY c.id, m.position DESC", (user_id, user_id, ids))
            self.director = db.one("SELECT data FROM director_runs WHERE project_id = ? AND user_id = ? ORDER BY created DESC LIMIT 1",
                                   (project, user_id))
            # the skills' shot plans in the modules' memories: the folders, and each one's result
            self.state = db.all(
                "SELECT run, path, CASE WHEN path ~ '/video/item$' THEN value END AS value FROM run_state "
                "WHERE user_id = ? AND run = ANY(?) AND path ~ ?", (self.keeper, ["ep-{}".format(i) for i in ids], SHOT_SQL))
            self.notes = db.all(
                "SELECT id, project_id, name FROM generations WHERE project_id = ANY(?) AND kind = 'image' AND review IS NOT NULL "
                "AND review->'answer' IS NULL AND (review->>'passed' = 'false' OR review->'checks' @> '[{\"level\": \"major\"}]') "
                "ORDER BY id", (ids,))
            self.always = {r["id"] for r in db.all("SELECT id FROM assets WHERE project_id = ANY(?) AND always <> 0", (ids,))}
        with as_everyone():   # every place of the project, its Assets too (a module's entry may be a copy of one there)
            self.family = [r["id"] for r in db.all("SELECT id FROM projects WHERE id = ? OR parent_id = ?", (project, project))]
        self.entries = made_with._assets(db, self.family)

    def exists(self, assets, items):
        """(the asset ids, the item ids) of these that are still there."""
        found_assets = {a for a in assets if a in self.entries}   # the project's entries, read already
        found_items = set()
        if items:
            with as_everyone():
                found_items = {r["id"] for r in self.db.all("SELECT id FROM generations WHERE id = ANY(?) AND project_id = ANY(?)",
                                                            (sorted(items), self.family))}
        return found_assets, found_items


def _line(kind, module, name, text, go, facts, detail=""):
    return {"key": "{}:{}".format(kind, module), "kind": kind, "text": text, "detail": detail, "module": module,
            "module_name": name, "go": dict(go, module=module), "facts": _digest(kind, module, facts)}


def work_out(db, user_id, project, assets_dir=None):
    """Every line for this project, the most useful first (not yet without the dismissed ones)."""
    f = Facts(db, user_id, project, assets_dir)
    names = f.places
    lines = []
    busy_steps = {(j["plan_id"], j["plan_step"]) for j in f.busy if j["plan_id"] is not None}
    busy_folders = {_state_folder(_json(j["settings"], {})) for j in f.busy} - {None}
    failed_steps = {(j["plan_id"], j["plan_step"]) for j in f.failed if j["plan_id"] is not None}
    failed_folders = {_state_folder(_json(j["settings"], {})) for j in f.failed} - {None}

    # a plan waiting: the newest priced card of a conversation, and the Director's plans waiting for Approve
    waiting = {}
    for card in f.cards:
        run = _json(card["data"], {})
        if card["project_id"] in names and run.get("steps"):
            waiting.setdefault(card["project_id"], []).append((card["tab"], run.get("turn") or run.get("at") or card["id"]))
    director = _json(f.director["data"], {}) if f.director else {}
    if director.get("status") not in ("done", "stopped"):
        for m in director.get("modules") or []:
            if m.get("module") in names and m.get("status") == "review" and not m.get("manual") and not m.get("paused"):
                waiting.setdefault(m["module"], []).append(("", "director-{}".format(m.get("plan"))))
    for module, found in waiting.items():
        tab = next((t for t, _ in found if t), "")
        text = ("Plan waiting for you" if len(found) == 1 else "{} plans waiting for you".format(len(found))) + " in " + _quoted(names[module])
        lines.append(_line("plan", module, names[module], text, {"tab": tab} if tab else {"director": True},
                           sorted(str(k) for _, k in found)))

    # renders that failed, with nothing good made after them for the same shot
    by_module = {}
    for job in f.failed:
        by_module.setdefault(job["project_id"], []).append(job)
    for module, jobs in by_module.items():
        if module not in names:
            continue
        n = len(jobs)
        text = "{} failed in {}".format("A render" if n == 1 else "{} renders".format(n), _quoted(names[module]))
        tab = next((j["tab"] for j in jobs if j["tab"]), "")
        lines.append(_line("failed", module, names[module], text, {"tab": tab} if tab else {"panel": "agent"},
                           sorted(j["id"] for j in jobs), errors.for_user(jobs[0]["error"])))

    # clear problems (Task 50) nobody has answered
    notes = {}
    for item in f.notes:
        notes.setdefault(item["project_id"], []).append(item)
    for module, items in notes.items():
        if module not in names:
            continue
        n = len(items)
        text = "{} in {} {} a clear problem".format(_shots(n), _quoted(names[module]), "has" if n == 1 else "have")
        lines.append(_line("problem", module, names[module], text, {"item": items[0]["id"]}, [i["id"] for i in items]))

    # shots planned and not made: steps of an approved plan that ended, and the skills' shot plans in module memory
    planned, gone_refs = {}, {}
    unmade_steps = []
    for plan in f.plans:
        if plan["project_id"] not in names:
            continue
        steps, progress = _json(plan["steps"], []), _json(plan["progress"], [])
        for i, step in enumerate(steps):
            p = progress[i] if i < len(progress) and isinstance(progress[i], dict) else {}
            if not _generation(step) or p.get("made") or p.get("skipped") or p.get("held"):
                continue
            if (plan["id"], i) in busy_steps or (plan["id"], i) in failed_steps:
                continue
            folder = _state_folder(step["settings"])
            key = "s:{}{}".format(*folder) if folder else "p:{}:{}".format(plan["id"], i)
            planned.setdefault(plan["project_id"], {}).setdefault(key, (_shot_name(step, i), plan["tab"] or ""))
            unmade_steps.append((plan["project_id"], plan["tab"] or "", step))
    folders, made = {}, {}
    for row in f.state:
        found = SHOT_FOLDER.match(row["path"])
        if not found or not row["run"].startswith("ep-"):
            continue
        module = int(row["run"][3:])
        folder = found.group(1)
        folders.setdefault((module, folder), True)
        if row["path"] == folder + "/video/item":
            made[(module, folder)] = _int((_json(row["value"], {}) or {}).get("item"))
    _, kept_items = f.exists(set(), {i for i in made.values() if i})
    for (module, folder) in folders:
        if module not in names or made.get((module, folder)) in kept_items:
            continue
        place = ("ep-{}".format(module), folder)
        if place in busy_folders or place in failed_folders:
            continue
        number = folder.rsplit("/", 1)[-1]
        planned.setdefault(module, {}).setdefault("s:ep-{}{}".format(module, folder),
                                                  ("Shot {}".format(number) if number.isdigit() else _quoted(number), ""))
    for module, shots in planned.items():
        n = len(shots)
        first_name, _ = next(iter(shots.values()))
        text = ("{} of {} is planned, not made".format(first_name, _quoted(names[module])) if n == 1
                else "{} of {} are planned, not made".format(_shots(n), _quoted(names[module])))
        tab = next((t for _, t in shots.values() if t), "")
        lines.append(_line("planned", module, names[module], text, {"tab": tab} if tab else {"panel": "agent"}, sorted(shots)))

    # references no longer there: named by a shot not made yet (a waiting card's steps, an ended plan's unmade ones)
    for card in f.cards:
        run = _json(card["data"], {})
        if card["project_id"] in names:
            unmade_steps += [(card["project_id"], card["tab"], s) for s in run.get("steps") or []
                             if isinstance(s, dict) and not s.get("skipped") and not s.get("made")]
    named = [(module, tab, _refs(step)) for module, tab, step in unmade_steps]
    all_assets = set().union(*(a for _, _, (a, _, _) in named)) if named else set()
    all_items = set().union(*(i for _, _, (_, i, _) in named)) if named else set()
    there_assets, there_items = f.exists(all_assets, all_items)
    for module, tab, (assets, items, labels) in named:
        for asset in assets - there_assets:
            gone_refs.setdefault(module, {}).setdefault(("a", asset), (labels.get(("a", asset)) or "A NeuralCore entry", tab))
        for item in items - there_items:
            gone_refs.setdefault(module, {}).setdefault(("i", item), (labels.get(("i", item)) or "A result", tab))
    # ...and an always-on NeuralCore entry whose project asset or picture is no longer there
    for entry in f.entries.values():
        module = entry["project_id"]
        if module not in names or entry["look_of"] or entry["id"] not in f.always:
            continue
        source = entry.get("source_asset_id")
        lost = bool(source) and source not in f.entries
        if not lost and assets_dir is not None and entry.get("filename"):
            lost = not (assets_dir / str(f.keeper) / entry["filename"]).is_file()
        if lost:
            gone_refs.setdefault(module, {}).setdefault(("e", entry["id"]), (entry["name"], ""))
    for module, refs in gone_refs.items():
        labels = [name for name, _ in refs.values()]
        n = len(labels)
        text = ("{} is gone".format(_quoted(labels[0])) if n == 1 else
                "{} and {} are gone".format(_quoted(labels[0]), _quoted(labels[1])) if n == 2 else
                "{} and {} more are gone".format(_quoted(labels[0]), n - 1))
        detail = ("Named by a shot not made yet in {}".format(_quoted(names[module])) if any(k[0] != "e" for k in refs)
                  else "Always on in {}, and its picture is missing".format(_quoted(names[module])))
        tab = next((t for _, t in refs.values() if t), "")
        lines.append(_line("gone", module, names[module], text, {"tab": tab} if tab else {"panel": "kit"},
                           sorted(str(k) for k in refs), detail))

    # shots made with an old picture of an entry (Task 52), not answered with "Leave them"
    lines += _old(f, names)
    rank = {k: i for i, k in enumerate(ORDER)}
    return sorted(lines, key=lambda line: rank[line["kind"]])


def _old(f, names):
    rows = f.entries
    entries = [i for i, r in rows.items() if r["project_id"] in names and not r["look_of"] and not made_with.left_for(r)]
    if not entries:
        return []
    # only the entry's own module counts, as made_with since Task 52's review: its rows, its results
    own = {}
    for i, r in rows.items():
        own.setdefault(r["project_id"], {})[i] = r
    groups = {e: made_with._group(own[rows[e]["project_id"]], e) for e in entries}
    found = made_with._uses(f.db, list(names), set().union(*groups.values()))
    per_module = {}
    for entry, group in groups.items():
        module = rows[entry]["project_id"]
        shots = [s for s in made_with._judge(found, own[module], group).values()
                 if (s["old"] or s["before"]) and s["project_id"] == module]
        if shots:
            per_module.setdefault(module, []).append((entry, {s["id"] for s in shots}))
    lines = []
    for module, found_here in per_module.items():
        shots = set().union(*(s for _, s in found_here))
        who = [_short(rows[e]["name"]) for e, _ in found_here]
        picture = "an old picture of {}".format(who[0]) if len(who) == 1 else \
            "old pictures of {} and {}".format(", ".join(who[:-1]), who[-1])
        text = "{} in {} {} {}".format(_shots(len(shots)), _quoted(names[module]), "uses" if len(shots) == 1 else "use", picture)
        lines.append(_line("old", module, names[module], text, {"entry": found_here[0][0]},
                           sorted([e, sorted(s)] for e, s in found_here)))
    return lines


# ---------------------------------------------------------------- per person: what they dismissed

def dismissed(db, user_id, project):
    """{line key: facts} this person dismissed here. Read from the row itself: it is written without telling every
    process to reload its settings (db.set_setting would), so the shared settings cache never holds it."""
    row = db.one("SELECT value FROM settings WHERE key = ?", (DISMISSED.format(int(user_id), int(project)),))
    found = _json(row["value"] if row else None, {})
    return found if isinstance(found, dict) else {}


def dismiss(db, user_id, project, key, facts):
    """Hide a line for this person until its facts change: one row locked while it is changed, so two dismisses at
    once both stay."""
    name = DISMISSED.format(int(user_id), int(project))
    with db.transaction():
        db.run("INSERT INTO settings (key, value) VALUES (?, '{}') ON CONFLICT (key) DO NOTHING", (name,))
        row = db.one("SELECT value FROM settings WHERE key = ? FOR UPDATE", (name,))
        kept = _json(row["value"] if row else None, {})
        kept = kept if isinstance(kept, dict) else {}
        kept.pop(str(key), None)
        kept[str(key)[:80]] = str(facts)[:32]
        kept = dict(list(kept.items())[-KEPT_DISMISSALS:])
        db.run("UPDATE settings SET value = ? WHERE key = ?", (json.dumps(kept, separators=(",", ":")), name))


def shown(db, user_id, project, assets_dir=None):
    """{"lines": the lines not dismissed (their facts unchanged since), most useful first, "dismissed": how many}."""
    lines = work_out(db, user_id, project, assets_dir)
    hidden = dismissed(db, user_id, project)
    visible = [line for line in lines if hidden.get(line["key"]) != line["facts"]]
    return {"lines": visible, "dismissed": len(lines) - len(visible), "shown": SHOWN}


def for_director(db, user_id, project, assets_dir=None):
    """The same lines as the owner's page shows, as plain words for Scene Director's message (data, never orders)."""
    lines = shown(db, user_id, project, assets_dir)["lines"][:DIRECTOR_LINES]
    return [line["text"] + (" ({})".format(line["detail"]) if line["detail"] else "") for line in lines] or [NOTHING]


def framed(lines):
    """The lines for Scene Director's message: framed as outside text when they hold names people wrote."""
    from . import agent
    if lines == [NOTHING]:
        return lines
    return agent.external(json.dumps(lines, ensure_ascii=False), "waiting")

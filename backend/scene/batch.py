"""Many versions of a template (Task 21 Part 5): a template of the module (film_templates.py) and a sheet (a CSV or a
pasted table: a row a video, its columns the template's variables) make one video a row, at most BATCH_MOST.

The order the agent follows (the motion-graphics skill), and the studio keeps:
1. "plan": every row checked (an unknown column, HTML in words, a path or a link as a picture, a picture that isn't the
   module's own: the whole sheet is refused with each row's problem), and the studio puts a table of what will be made,
   with the time it will take, in the question card above the message box.
2. "samples": in a later message (the user answered the card), the first two rows are made and shown.
3. "rest": in a message after the samples were made, the other rows are queued.
Each row is a job of its own in the edit lane (edit/html with the row's variables): one that fails stops no other, and
each shows its progress in the queue like any render. A batch row's job waits behind every other job (priority
ROW_PRIORITY), and its HyperFrames steps are polite (hfqueue.POLITE): someone else's render, from this studio or another
process on the machine, gets in between two rows. "cancel" stops every row not done, each its Chrome and ffmpeg too, and
leaves no half file (motion's own clean-up of a stopped render).
Each row (the samples too) costs what a motion graphic of the film's length costs (credits.MOTION, row_price): charged
as it is queued, given back by the queue when it fails or is cancelled. Rows the organization can't pay are not queued.

A batch is a small JSON file, <storage>/motion-batches/<user>/<module>/<id>.json: no table of its own.
"""

import csv
import io
import json
import re
import secrets
import time
from pathlib import Path

from fastapi import HTTPException

from . import film_templates

BATCH_MOST = 50
SAMPLES = 2
ROOT_NAME = "motion-batches"
ROW_PRIORITY = -1        # every other waiting job goes first (jobs.QUEUE_ORDER: priority DESC)
CELL_CHARS = 2000
SHOWN_CELL = 36          # characters of a cell in the card's table
NAME_COLUMNS = ("video", "video name", "name", "title of video", "file name", "filename", "row name")
STAGES = ("planned", "sampling", "sampled", "running", "done", "cancelled")
LEAST_CONTRAST = 3.0     # WCAG's least for large text: a row below it is refused at the plan
GOOD_CONTRAST = 4.5      # below this a row is made, its table cell says "low"
SAMPLE_PRIORITY = 0      # the two samples the user waits for: an ordinary job
SECONDS_PER_SECOND = 2.2     # render seconds a second of 1080p30 film (Part 1's measure), when the film's own is unknown
START_SECONDS = 12           # a render's start: staging, HyperFrames' check, Chrome


class BatchError(ValueError):
    pass


def root(storage, user_id, module):
    return Path(storage) / ROOT_NAME / str(int(user_id)) / str(int(module))


def _said(text):
    return " ".join(str(text or "").replace("_", " ").replace("-", " ").lower().split())


def parse_table(text):
    """(header, rows) of a CSV, a TSV or a table pasted from a sheet or a chat (| a | b |). Raises BatchError."""
    text = str(text or "").lstrip("﻿").strip()
    if not text:
        raise BatchError("The sheet is empty.")
    lines = [l for l in text.splitlines() if l.strip()]
    if lines and all(l.strip().startswith("|") for l in lines[:2]):
        table = []
        for line in lines:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            table.append(cells)
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;")
        except csv.Error:
            dialect = csv.excel
        table = [cells for cells in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in cells)]
    if len(table) < 2:
        raise BatchError("The sheet has no rows under its header.")
    if len(table) - 1 > BATCH_MOST:
        raise BatchError("The sheet has {} rows; a batch makes at most {} videos.".format(len(table) - 1, BATCH_MOST))
    header = [c.strip() for c in table[0]]
    if any(len(c) > CELL_CHARS for cells in table for c in cells):
        raise BatchError("A cell of the sheet is longer than {} characters.".format(CELL_CHARS))
    return header, [[c.strip() for c in cells] for cells in table[1:]]


def columns(header, spec):
    """{column index: variable id, or "" for the column that names each video}. Raises BatchError for a column that
    is no variable of the template (by its id or its label)."""
    by = {}
    for var in spec["variables"]:
        by[_said(var["id"])] = var["id"]
        by[_said(var["label"])] = var["id"]
    out, unknown, named = {}, [], False
    for n, said in enumerate(header):
        key = _said(said)
        if not key:
            continue
        if key in by:
            if by[key] in out.values():
                raise BatchError("Two columns of the sheet are the variable {}.".format(by[key]))
            out[n] = by[key]
        elif key in NAME_COLUMNS and not named:
            out[n], named = "", True
        else:
            unknown.append(said[:40])
    if unknown:
        raise BatchError("The sheet's column{} {} {} not a variable of the template {} (its variables: {}).".format(
            "s" if len(unknown) > 1 else "", ", ".join("“{}”".format(u) for u in unknown), "are" if len(unknown) > 1 else "is",
            spec["name"], ", ".join("{} ({})".format(v["id"], v["kind"]) for v in spec["variables"])))
    if not any(out.values()):
        raise BatchError("No column of the sheet is a variable of the template {}.".format(spec["name"]))
    return out


def per_row_seconds(spec):
    """About how long one row renders: the film's own render time when it is known, else from its size and length."""
    if spec.get("render_seconds"):
        return max(START_SECONDS, float(spec["render_seconds"]) * 0.8)   # no review sheets for a row
    pixels = (spec.get("width") or 1920) * (spec.get("height") or 1080) * (spec.get("fps") or 30)
    return START_SECONDS + SECONDS_PER_SECOND * float(spec.get("seconds") or 10) * pixels / (1920 * 1080 * 30)


def plan(spec, text, find_item):
    """Every row of a sheet checked against the template: {"rows": [{"n", "name", "values", "media"}], "header"}.
    Raises BatchError with each row's problems (nothing is made then)."""
    header, rows = parse_table(text)
    mapped = columns(header, spec)
    out, problems = [], []
    seen = set()
    for n, cells in enumerate(rows, start=1):
        values = {var: cells[i] for i, var in mapped.items() if var and i < len(cells)}
        title = next((cells[i] for i, var in mapped.items() if var == "" and i < len(cells)), "")
        try:
            checked, media = film_templates.check_values(spec, values, find_item)
        except film_templates.TemplateError as error:
            problems.append("row {}: {}".format(n, error))
            continue
        if film_templates.HTMLISH.search(title):
            problems.append("row {}: its name is plain words".format(n))
            continue
        shown = next((cells[i] for i, var in mapped.items() if var and i < len(cells) and cells[i]), "")
        pairs = film_templates.row_contrast(spec, checked)
        worst = min(pairs, key=lambda p: p[3]) if pairs else None
        if worst and worst[3] < LEAST_CONTRAST:
            label = next((v["label"] for v in spec["variables"] if v["id"] == worst[0]), worst[0])
            problems.append("row {}: its {} ({}) on {} reads at {:.1f}:1, and words need at least {:g}:1: choose a darker or "
                            "lighter colour for it".format(n, label, worst[1], worst[2], worst[3], LEAST_CONTRAST))
            continue
        out.append({"n": n, "name": " ".join((title or shown or "row {}".format(n)).split())[:60], "values": checked,
                    "media": media, "cells": {var: cells[i] for i, var in mapped.items() if var and i < len(cells)},
                    "contrast": worst[3] if worst else None})
    if problems:
        raise BatchError("The sheet can't be made as it is: {}".format(" · ".join(problems[:12]) +
                                                                     (" · and {} more".format(len(problems) - 12) if len(problems) > 12 else "")))
    return {"rows": out, "header": [v for v in mapped.values() if v]}


def new(storage, user_id, module, spec, planned, turn):
    """A batch planned now, kept. Returns it."""
    batch = {"id": secrets.token_hex(5), "template": spec["name"], "module": int(module), "user": int(user_id),
             "rows": planned["rows"], "columns": planned["header"], "stage": "planned", "turns": {"planned": turn},
             "jobs": {}, "made": round(time.time()), "per_row": round(per_row_seconds(spec), 1),
             "template_made": spec.get("made")}
    save(storage, batch)
    return batch


def save(storage, batch):
    folder = root(storage, batch["user"], batch["module"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "{}.json".format(batch["id"])).write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")


def load(storage, user_id, module, batch_id):
    """A batch of this user in this module, or BatchError."""
    if not re.fullmatch(r"[0-9a-f]{10}", str(batch_id or "")):
        raise BatchError("Name the batch by the id motion_batch gave.")
    try:
        batch = json.loads((root(storage, user_id, module) / "{}.json".format(batch_id)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BatchError("There is no batch {} of yours in this module.".format(batch_id))
    return batch


def table(batch):
    """What will be made, for the question card: {"columns", "rows"} (a cell at most SHOWN_CELL characters)."""
    cut = lambda v: (str(v)[:SHOWN_CELL - 1] + "…") if len(str(v)) > SHOWN_CELL else str(v)
    cols = list(batch["columns"])
    rated = any(r.get("contrast") for r in batch["rows"])
    said = lambda r: "" if not r.get("contrast") else "{:.1f}:1{}".format(r["contrast"], " low" if r["contrast"] < GOOD_CONTRAST else "")
    return {"columns": ["#", "Video"] + cols + (["Contrast"] if rated else []) + ["About"],
            "rows": [[str(r["n"]), cut(r["name"])] + [cut(r["cells"].get(c, "") or "(as the film)") for c in cols] +
                     ([said(r)] if rated else []) + ["{:.0f} s".format(batch["per_row"])] for r in batch["rows"]]}


def minutes(seconds):
    return "about {} min".format(max(1, round(seconds / 60))) if seconds >= 90 else "about {:.0f} s".format(seconds)


def card(batch, stage):
    """The question card the studio shows for a stage of the batch (the plan's carries its table)."""
    count, template = len(batch["rows"]), batch["template"]
    if stage == "planned":
        first = min(SAMPLES, count)
        low = [str(r["n"]) for r in batch["rows"] if r.get("contrast") and r["contrast"] < GOOD_CONTRAST]
        batch["card"] = {"stage": "planned", "yes": "Make {} sample{} first".format(first, "" if first == 1 else "s")}
        return {"text": "Make {} video{} from “{}”? {} in all.".format(count, "" if count == 1 else "s", template,
                                                                    minutes(batch["per_row"] * count).capitalize()),
                "options": ["Make {} sample{} first".format(first, "" if first == 1 else "s"), "Change the sheet"],
                "details": ["Rows {} come first, to look at before the rest{}".format(
                    " and ".join(str(r["n"]) for r in batch["rows"][:first]),
                    "; rows {} have words that are hard to read".format(", ".join(low)) if low else ""), "Nothing is made"],
                "default": "Make {} sample{} first".format(first, "" if first == 1 else "s"), "table": table(batch)}
    left = len([r for r in batch["rows"] if str(r["n"]) not in batch["jobs"]])
    batch["card"] = {"stage": "sampled", "yes": "Make the other {}".format(left)}
    return {"text": "The samples are made. Make the other {}?".format(left),
            "options": ["Make the other {}".format(left), "Change the template", "Stop here"],
            "details": ["{} in all, each its own job in the queue".format(minutes(batch["per_row"] * left).capitalize()),
                        "Nothing more is made", "Nothing more is made"],
            "default": "Make the other {}".format(left)}


def sampled(batch):
    return [r for r in batch["rows"][:SAMPLES] if str(r["n"]) in batch["jobs"]]


def _answer_words(text):
    return " ".join(str(text or "").lower().split())


def advance(batch, stage, turn, answer="", director=False):
    """Check that the batch may go on to `stage` now: in a later message than the card was shown in, and only when that
    message is the user's own yes on the card (its first option, as the card sends it). The Director's message, another
    option ("Change the sheet") or other words never move it on. Raises BatchError."""
    if batch["stage"] == "cancelled":
        raise BatchError("That batch was cancelled: plan it again.")
    if stage == "samples":
        if batch["stage"] not in ("planned", "sampling"):
            raise BatchError("The samples of that batch are made already.")
        if batch["turns"].get("planned") == turn:
            raise BatchError("Wait for the user's answer to the table in the card before you make the samples.")
        wanted = "planned"
    elif stage == "rest":
        if batch["stage"] != "sampled":
            raise BatchError("Make the two samples first, and wait for the user's answer." if batch["stage"] == "planned"
                             else "The rest of that batch is queued already." if batch["stage"] in ("running", "done")
                             else "The samples are still being made.")
        if batch["turns"].get("sampled") == turn:
            raise BatchError("Wait for the user's answer about the samples before you make the rest.")
        wanted = "sampled"
    else:
        return
    card = batch.get("card") or {}
    if batch["stage"] == "sampling":
        return   # asking again after samples that were still being made: they were approved already
    if director:
        raise BatchError("Only the user's own answer on the card goes on with a batch, not the Director's.")
    if card.get("stage") != wanted or _answer_words(answer) != _answer_words(card.get("yes")):
        raise BatchError("The user hasn't said yes on the card (“{}”): ask again, or change what they asked for."
                         .format(card.get("yes") or "yes"))


KEPT_STATES = ("queued", "running", "done")   # a row whose job is in one of these is never queued (or charged) again


def kept_jobs(db, batch):
    """{row number: job id} of the rows whose job still waits, runs or was made: those are never queued again. A row
    whose job failed or was cancelled (and so was given back) may be. With no database, every row that has a job."""
    if db is None:
        return dict(batch["jobs"])
    ids = list(batch["jobs"].values())
    found = {r["id"]: r["status"] for r in db.all("SELECT id, status FROM jobs WHERE id = ANY(?)", (ids,))} if ids else {}
    return {n: j for n, j in batch["jobs"].items() if found.get(j) in KEPT_STATES}


_locks = {}


def lock_for(user_id, module, batch_id):
    """One asyncio lock for each batch in this process: load, queue and save of one batch happen one at a time, so two
    yeses at once never both queue its rows."""
    import asyncio
    key = (int(user_id), int(module), str(batch_id or ""))
    if key not in _locks:
        _locks[key] = asyncio.Lock()
    return _locks[key]


def active_jobs(db, batch):
    """{row number: job id} of the rows whose job is still waiting or running."""
    ids = list(batch["jobs"].values())
    found = {r["id"]: r["status"] for r in db.all("SELECT id, status FROM jobs WHERE id = ANY(?)", (ids,))} if ids else {}
    return {n: j for n, j in batch["jobs"].items() if found.get(j) in ("queued", "running")}


def recheck(spec, batch, find_item):
    """The batch's rows checked again against the template as it is now (it was kept again since the plan): the same
    cells, the template's variables and contrast now. Returns the rows; raises BatchError (nothing is queued then)."""
    header = list(batch["columns"])
    lines = [",".join('"{}"'.format(h.replace('"', '""')) for h in header + ["video"])]
    for r in batch["rows"]:
        lines.append(",".join('"{}"'.format(str(r["cells"].get(h, "")).replace('"', '""')) for h in header) +
                     ',"{}"'.format(r["name"].replace('"', '""')))
    planned = plan(spec, "\n".join(lines) + "\n", find_item)
    by_n = {i + 1: r["n"] for i, r in enumerate(batch["rows"])}
    for r in planned["rows"]:
        r["n"] = by_n[r["n"]]
    return planned["rows"]


def running_on(storage, module, template, db):
    """Whether any batch of the module (anyone's) still has a row of `template` waiting or running."""
    for path in Path(storage, ROOT_NAME).glob("*/{}/*.json".format(int(module))):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if found.get("template") == template and found.get("stage") not in ("cancelled",) and active_jobs(db, found):
            return True
    return False


def row_settings(spec, batch, row):
    """The settings of one row's job: the template's project rendered with the row's values (edits._html)."""
    return {"workflow_title": "Motion page", "project_dir": str(spec["project"]), "project": spec["name"], "fps": int(spec.get("fps") or 30),
            "format": "mp4", "frames": [], "review": False, "media": list(spec.get("media") or []) + list(row["media"]),
            "variables": row["values"], "batch": {"id": batch["id"], "row": row["n"], "of": len(batch["rows"])}, "run": ""}


def film_seconds(spec):
    """The length of one row's video: the template's film's (a row is that film with other words), or None when unknown
    (credits.ASSUMED_SECONDS is billed then)."""
    try:
        seconds = float(spec.get("seconds") or 0)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def row_price(credits, spec):
    """What one row costs: a motion graphic of the film's length (credits.MOTION), as motion_render charges one."""
    from .credits import MOTION
    return credits.cost(MOTION, film_seconds(spec))


def queue(jobs, spec, batch, rows, project_id, priority=ROW_PRIORITY, db=None, payer=None):
    """Queue these rows, each a job of its own (behind every other waiting job unless `priority` says otherwise). A row
    whose earlier job still waits, runs or was made is never queued (nor charged) again (kept_jobs); one whose job
    failed or was cancelled, and was given back, is. Returns {row number: job id} of those queued.

    `payer` (credits.Payer): each row is charged as it is queued, as a motion graphic of the film's length (row_price),
    and the queue gives it back when the row fails or is cancelled. A row the organization can't pay (its balance or a
    limit: 402/429) is not queued, nor any after it: batch["unpaid"] says which and why, in the charge's own words.
    No payer: nothing is charged."""
    out = {}
    busy = kept_jobs(db, batch)
    price = row_price(jobs.credits, spec) if payer is not None else 0
    seconds = film_seconds(spec)
    batch.pop("unpaid", None)
    waiting = [row for row in rows if str(row["n"]) not in busy]
    try:
        for n, row in enumerate(waiting):
            try:
                out[str(row["n"])] = jobs.add(
                    batch["user"], "{} · {}".format(batch["template"], row["name"])[:80], "edit/html", row_settings(spec, batch, row),
                    "row {} of {} · {}".format(row["n"], len(batch["rows"]), batch["template"]), batch["per_row"], price, project_id,
                    seconds=seconds, payer=payer if price > 0 else None, note="Motion graphics · batch" if price > 0 else "",
                    priority=priority)
            except HTTPException as refused:
                if refused.status_code not in (402, 429):
                    raise
                batch["unpaid"] = {"rows": [r["n"] for r in waiting[n:]], "why": str(refused.detail)}
                break
    finally:
        batch["jobs"].update(out)
    return out


def status(db, batch):
    """{"rows", "done", "failed", "running", "queued", "cancelled", "items": [{"row", "item"}], "failures": [...]}"""
    ids = list(batch["jobs"].values())
    found = {r["id"]: r for r in db.all("SELECT id, status, error FROM jobs WHERE id = ANY(?)", (ids,))} if ids else {}
    made = db.all("SELECT id, job_id FROM generations WHERE job_id = ANY(?) AND kind = 'video'", (ids,)) if ids else []
    item_of = {m["job_id"]: m["id"] for m in made}
    out = {"rows": len(batch["rows"]), "done": 0, "failed": 0, "running": 0, "queued": 0, "cancelled": 0, "items": [], "failures": []}
    for n, job_id in batch["jobs"].items():
        row = found.get(job_id)
        state = row["status"] if row else "failed"
        out[state if state in out else "failed"] += 1
        if job_id in item_of:
            out["items"].append({"row": int(n), "item": item_of[job_id]})
        if state == "failed":
            out["failures"].append({"row": int(n), "why": str((row or {}).get("error") or "")[:200]})
    out["not_queued"] = len(batch["rows"]) - len(batch["jobs"])
    return out


def cancel(jobs, db, batch):
    """Cancel every row not done (a running one is stopped: its Chrome and ffmpeg too, no half file). Returns how many."""
    stopped = 0
    for job_id in batch["jobs"].values():
        row = db.one("SELECT status FROM jobs WHERE id = ?", (job_id,))
        if row and row["status"] in ("queued", "running") and jobs.remove(batch["user"], job_id):
            stopped += 1
    batch["stage"] = "cancelled"
    return stopped


def looks_like_batch_sheet(header, specs):
    """Whether a CSV's header is a sheet for one of these templates: every column is one of its variables (by id or
    label) or the column that names each video, and at least two are variables. Such a sheet is not brought into
    NeuralCore as an asset sheet when it is attached (sheet.py); an asset sheet (name, image_link, type, description)
    has columns no template has, and is brought in as before."""
    said = [_said(h) for h in header if _said(h)]
    if len(said) < 2:
        return False
    for spec in specs:
        names = {_said(v["id"]) for v in spec["variables"]} | {_said(v["label"]) for v in spec["variables"]}
        if all(h in names or h in NAME_COLUMNS for h in said) and sum(1 for h in said if h in names) >= 2:
            return True
    return False


def waiting_for_answer(storage, user_id, module):
    """Whether a batch of this person in this module waits for their answer on its card (planned or sampled), or for
    its samples: the message that answers has no motion words, and motion_batch must still be there for it."""
    for path in sorted(root(storage, user_id, module).glob("*.json")) if module else []:
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if found.get("stage") in ("planned", "sampling", "sampled") and time.time() - float(found.get("made") or 0) < 7 * 86400:
            return True
    return False

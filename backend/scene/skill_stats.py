"""Task 37E: which skill each agent turn used (table `skill_uses`, migration 0055), and the console's report of it: per
skill, how often it ran, its turns finished or failed, its jobs' failures and retakes, and its grade.

A turn is one message to the agent (traces.RUN: the id agent_calls.run and a job's settings "turn" carry). The skills
it followed are written when they are picked (api/workspace._planning) and when the agent loads one (read_skill), each
once a turn. A job counts for every skill of the turn that queued it (a retake keeps its first job's turn). Nothing of
a skill's text is kept or answered: a Studio or craft skill by its id and title, a user's own skills only as one group
("Users' own skills"), never by their command or title. Sync (it queries): called through db.offload from async code.
"""

import time

from . import skills

KINDS = ("studio", "craft", "user")
USER_GROUP = "Users' own skills"
DAYS = (1, 7, 30)
TITLES_KEPT = 60   # seconds the skills' titles are kept before the files are read again (a skill saved shows within a minute)
_titles = {"at": 0.0, "titles": {}}


def titles():
    """{skill id: its title}, read from the skill files at most every TITLES_KEPT seconds, not on every request."""
    if time.time() - _titles["at"] > TITLES_KEPT or not _titles["titles"]:
        _titles.update(at=time.time(), titles={s["id"]: s.get("title") or s["id"] for s in skills.load()})
    return _titles["titles"]


def kind_of(skill):
    """studio (a skill a user may pick), craft (the agent's only: craft skills, scene notes, guides) or user (a user's own)."""
    if skill.get("private"):
        return "user"
    return "craft" if skills.hidden(skill) else "studio"


def record(db, run, user_id, project_id, org_id, used):
    """Write down that this turn used these skills (dicts as skills.load() and user_skills give them), each once.
    Never stops a turn: a failure here is only printed."""
    if not run or not user_id:
        return 0
    now, made = time.time(), 0
    for skill in used or ():
        kind = kind_of(skill)
        name = "" if kind == "user" else str(skill.get("id") or "")[:100]
        try:
            made += db.change("INSERT INTO skill_uses (run, user_id, project_id, org_id, skill, kind, at) "
                              "VALUES (?, ?, ?, ?, ?, ?, to_timestamp(?)) ON CONFLICT DO NOTHING",
                              (str(run)[:64], int(user_id), project_id or None, org_id, name, kind, now))
        except Exception as problem:   # the stats are a help: the turn goes on
            print("A skill's use could not be written down: {}".format(problem))
    return made


def finish(db, run, outcome):
    """The turn ended: done (it answered) or failed (an error ended it). Only rows still open change."""
    if not run or outcome not in ("done", "failed"):
        return 0
    try:
        return db.change("UPDATE skill_uses SET outcome = ? WHERE run = ? AND outcome = ''", (outcome, str(run)[:64]))
    except Exception as problem:
        print("A turn's end could not be written down for its skills: {}".format(problem))
        return 0


def graded(db, run, score):
    """The fast model's grade of the turn (0 to 1), beside the score Langfuse is sent."""
    try:
        score = min(1.0, max(0.0, float(score)))
    except (TypeError, ValueError):
        return 0
    if not run:
        return 0
    try:
        return db.change("UPDATE skill_uses SET grade = ? WHERE run = ?", (score, str(run)[:64]))
    except Exception as problem:
        print("A turn's grade could not be written down for its skills: {}".format(problem))
        return 0


def report(db, days=7, org_id=None, now=None):
    """Per skill, over the last `days` days (1, 7 or 30), for one organization or all:
    {"days", "org_id", "skills": [{"skill", "title", "kind", "turns", "people", "done", "failed", "open", "jobs",
    "jobs_failed", "retakes", "graded", "grade"}], "totals": {...}, "organizations": [{"id", "name"}]}.
    Studio skills first, then craft skills, by turns; the users' own skills as one row at the end."""
    days = days if days in DAYS else 7
    since = (now or time.time()) - days * 86400
    where, params = "at > to_timestamp(?)", [since]
    if org_id:
        where += " AND org_id = ?"
        params.append(int(org_id))
    rows = db.all("SELECT run, user_id, skill, kind, outcome, grade FROM skill_uses WHERE " + where, tuple(params))
    runs = {r["run"] for r in rows}
    jobs_of = {}   # run -> [(failed, retake)]
    if runs:
        # jobs.settings is JSONB: the turn's run and the shot's take read in the database, never the prompts
        for job in db.all("SELECT status, settings->'turn'->>'run' AS run, settings->'shot'->>'take' AS take FROM jobs "
                          "WHERE created > to_timestamp(?) AND settings->'turn'->>'run' = ANY(?)", (since, sorted(runs))):
            take = int(job["take"]) if str(job["take"] or "").isdigit() else 1
            jobs_of.setdefault(job["run"], []).append((job["status"] == "failed", take >= 2))
    titles_of = titles()
    groups = {}
    for row in rows:
        key = (row["kind"], row["skill"])
        g = groups.setdefault(key, {"runs": set(), "people": set(), "done": 0, "failed": 0, "open": 0, "grades": []})
        g["runs"].add(row["run"])
        g["people"].add(row["user_id"])
        g[row["outcome"] or "open"] += 1
        if row["grade"] is not None:
            g["grades"].append(float(row["grade"]))
    out = []
    for (kind, skill), g in groups.items():
        made = [j for run in g["runs"] for j in jobs_of.get(run, ())]
        out.append({
            "skill": skill if kind != "user" else "", "kind": kind,
            "title": USER_GROUP if kind == "user" else titles_of.get(skill) or titles_of.get(skills.canonical(skill)) or skill,
            "turns": len(g["runs"]), "people": len(g["people"]), "done": g["done"], "failed": g["failed"], "open": g["open"],
            "jobs": len(made), "jobs_failed": sum(1 for f, _ in made if f), "retakes": sum(1 for _, r in made if r),
            "graded": len(g["grades"]), "grade": round(sum(g["grades"]) / len(g["grades"]), 3) if g["grades"] else None})
    order = {k: i for i, k in enumerate(KINDS)}
    out.sort(key=lambda s: (order[s["kind"]], -s["turns"], s["title"].lower()))
    every = [j for run in runs for j in jobs_of.get(run, ())]
    totals = {"turns": len(runs), "people": len({r["user_id"] for r in rows}),
              "jobs": len(every), "jobs_failed": sum(1 for f, _ in every if f), "retakes": sum(1 for _, r in every if r)}
    organizations = db.all("SELECT DISTINCT o.id, o.name FROM organizations o JOIN skill_uses s ON s.org_id = o.id ORDER BY o.name")
    return {"days": days, "org_id": int(org_id) if org_id else None, "skills": out, "totals": totals,
            "organizations": [{"id": o["id"], "name": o["name"]} for o in organizations]}

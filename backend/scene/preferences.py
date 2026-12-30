"""A user's own choices, kept on the server so they follow the user to any browser: the agent's (which model, how hard
it thinks per model, whether a plan runs without Approve, the "explain" switch per conversation) and the studio's
(the workflow used last for each kind, the kind and the project Create opened on last, the skills used lately). Kept as
JSON in the settings table, one row each. Only the browser's own view stays in it: theme, motion, panel width, tab."""

import json
import re

AGENT_KEY = "agent_prefs.{}"
STUDIO_KEY = "studio_prefs.{}"
MODES = ("lite", "pro", "ultra", "custom")   # the agent's mode button (Task 17); null: worked out from model and effort
PERMISSIONS = ("all", "videos", "always")   # run at once; ask before videos; ask before every plan (the default)
NAME = re.compile(r"^[\w./:@ -]{1,120}$")   # a model, a workflow or a skill id; a conversation's id; an effort level


def _read(db, key):
    try:
        found = json.loads(db.setting(key, "{}"))
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def _names(value, most):
    """A map of short names to short names (effort per model, workflow per kind); None when it is not one."""
    if not isinstance(value, dict) or len(value) > most:
        return None
    if not all(isinstance(k, str) and isinstance(v, str) and NAME.match(k) and NAME.match(v) for k, v in value.items()):
        return None
    return dict(value)


def agent(db, user_id):
    """{"model": name or None (the studio's default), "effort": {model: level}, "permission", "explain": {tab: bool}}, and
    "mode": the mode last chosen ("lite", "pro", "ultra" or "custom") when one was: left out when none was (the mode is
    then worked out from model and effort). "custom" stays Custom in every browser even with a mode's own model and
    effort."""
    kept = _read(db, AGENT_KEY.format(int(user_id)))
    permission = kept.get("permission")
    return {"model": kept.get("model") if isinstance(kept.get("model"), str) else None,
            "effort": kept.get("effort") if isinstance(kept.get("effort"), dict) else {},
            "permission": permission if permission in PERMISSIONS else "always",
            "explain": kept.get("explain") if isinstance(kept.get("explain"), dict) else {},
            **({"mode": kept["mode"]} if kept.get("mode") in MODES else {})}


def set_agent(db, user_id, body):
    """Change what the body names; anything else stays. A bad value is refused (ValueError), nothing changed."""
    kept = agent(db, user_id)
    if "model" in body:
        if body["model"] is not None and not (isinstance(body["model"], str) and NAME.match(body["model"])):
            raise ValueError("That is not a model's name.")
        kept["model"] = body["model"]
    if "effort" in body:
        effort = _names(body["effort"], 50)
        if effort is None:
            raise ValueError("Effort is a level for each model.")
        kept["effort"] = dict(list({**kept["effort"], **effort}.items())[-50:])
    if "mode" in body:
        if body["mode"] is not None and body["mode"] not in MODES:
            raise ValueError("The mode is one of: {}.".format(", ".join(MODES)))
        kept.pop("mode", None)
        if body["mode"] is not None:
            kept["mode"] = body["mode"]
    if "permission" in body:
        if body["permission"] not in PERMISSIONS:
            raise ValueError("The permission is one of: {}.".format(", ".join(PERMISSIONS)))
        kept["permission"] = body["permission"]
    if "explain" in body:
        explain = body["explain"]
        if not isinstance(explain, dict) or not all(isinstance(v, bool) and isinstance(k, str) and NAME.match(k)
                                                     for k, v in explain.items()):
            raise ValueError("Explain is on or off for each conversation.")
        kept["explain"] = dict(list({**kept["explain"], **explain}.items())[-200:])
    db.set_setting(AGENT_KEY.format(int(user_id)), json.dumps(kept))
    return kept


def runs_without_approve(prefs, kinds):
    """Whether a plan of steps of these kinds may start without the user's Approve, under their permission."""
    return prefs["permission"] == "all" or (prefs["permission"] == "videos" and "video" not in kinds)


LIBRARY_SIZES = ("compact", "normal", "large")


def studio(db, user_id):
    """{"workflows": {kind: workflow id}, "kind": the kind Create shows, "project": id or None, "skills": [ids, newest
    first], "seen": the one-time tips already shown, "hover_play": frames on the canvas play when the pointer rests on
    them (on unless turned off), "library_size": the Library's card size (compact, normal or large; normal unless
    chosen)}."""
    kept = _read(db, STUDIO_KEY.format(int(user_id)))
    project = kept.get("project")
    return {"workflows": kept.get("workflows") if isinstance(kept.get("workflows"), dict) else {},
            "kind": kept.get("kind") if isinstance(kept.get("kind"), str) else None,
            "project": project if isinstance(project, int) and not isinstance(project, bool) else None,
            "skills": kept.get("skills") if isinstance(kept.get("skills"), list) else [],
            "seen": kept.get("seen") if isinstance(kept.get("seen"), list) else [],
            "hover_play": kept.get("hover_play") if isinstance(kept.get("hover_play"), bool) else True,
            "library_size": kept.get("library_size") if kept.get("library_size") in LIBRARY_SIZES else "normal"}


def set_studio(db, user_id, body):
    kept = studio(db, user_id)
    if "workflows" in body:
        workflows = _names(body["workflows"], 20)
        if workflows is None:
            raise ValueError("Workflows are a workflow for each kind.")
        kept["workflows"] = dict(list({**kept["workflows"], **workflows}.items())[-20:])
    if "kind" in body:
        if body["kind"] is not None and not (isinstance(body["kind"], str) and NAME.match(body["kind"])):
            raise ValueError("That is not a kind.")
        kept["kind"] = body["kind"]
    if "project" in body:
        if body["project"] is not None and (not isinstance(body["project"], int) or isinstance(body["project"], bool)):
            raise ValueError("A project is its number.")
        kept["project"] = body["project"]
    if "skills" in body:
        skills = body["skills"]
        if not isinstance(skills, list) or not all(isinstance(s, str) and NAME.match(s) for s in skills):
            raise ValueError("Skills are a list of their ids.")
        kept["skills"] = skills[:5]
    if "hover_play" in body:
        if not isinstance(body["hover_play"], bool):
            raise ValueError("Playing frames on hover is on or off.")
        kept["hover_play"] = body["hover_play"]
    if "library_size" in body:
        if body["library_size"] not in LIBRARY_SIZES:
            raise ValueError("The Library's cards are compact, normal or large.")
        kept["library_size"] = body["library_size"]
    if "seen" in body:   # the one-time tips the user has seen (the canvas's first tip): added to, never taken from
        seen = body["seen"]
        if not isinstance(seen, list) or not all(isinstance(s, str) and NAME.match(s) for s in seen):
            raise ValueError("Seen is a list of the tips' names.")
        kept["seen"] = list(dict.fromkeys(kept["seen"] + seen))[:50]
    db.set_setting(STUDIO_KEY.format(int(user_id)), json.dumps(kept))
    return kept

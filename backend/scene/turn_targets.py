"""Task 58B item 8: soft targets, in tokens read, for each kind of agent turn. Nothing is ever stopped or cut by a
target (quality first): a turn over its target is marked in the console's runs list and counted in the Agent overview.

The kinds: a greeting or a simple question; the first turn of a skill; a card's answer; a plan with steps; one turn of
a long run. The defaults are the 39B/58A measurement runs (29 Dec) times 1.5; the outside review's goal for the first
ad turn (15,000 to 30,000 read in total, 5,000 to 12,000 without cache reads) is shown beside them, as a goal to report
against, not a promise."""

import json
import time
from pathlib import Path

KINDS = ("greeting", "skill_first", "card_answer", "plan_steps", "run_turn")
WORDS = {"greeting": "A greeting or a simple question", "skill_first": "The first turn of a skill",
         "card_answer": "A card's answer", "plan_steps": "A plan with steps", "run_turn": "One turn of a long run"}
# measured (tokens read): the red car's turn 47,277; Ad film C2: first turn 46,149, the card's answer 48,589, its first
# plan with steps 177,664, its turns of the run 157k to 1.1M (about 400k a turn); times 1.5
DEFAULTS = {"greeting": 71_000, "skill_first": 70_000, "card_answer": 73_000, "plan_steps": 267_000, "run_turn": 600_000}
REVIEW_GOAL = "The outside review's goal for the first ad turn: 15,000 to 30,000 read in total, 5,000 to 12,000 without cache reads."
LOW, HIGH = 1_000, 10_000_000


def key(kind):
    return "agent_target_" + kind


def targets(db):
    """{kind: tokens} as an admin set them, or the defaults."""
    found = {}
    for kind in KINDS:
        try:
            value = int(float(db.setting(key(kind), DEFAULTS[kind])))
        except (TypeError, ValueError):
            value = DEFAULTS[kind]
        found[kind] = min(HIGH, max(LOW, value))
    return found


def save(db, body):
    """Save {kind: tokens}; ValueError for a kind or a number that can't be. Returns targets()."""
    for kind, value in (body or {}).items():
        if kind not in KINDS:
            raise ValueError("There is no kind of turn “{}”.".format(kind))
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or not LOW <= int(value) <= HIGH:
            raise ValueError("{}: give a whole number of tokens from {:,} to {:,}.".format(WORDS[kind], LOW, HIGH))
    for kind, value in (body or {}).items():
        db.set_setting(key(kind), str(int(value)))
    return targets(db)


def kind_of(card_answer, small_talk, skill_first, run_turn, steps):
    """What kind of turn this was, for its target: a card's answer, a skill's first turn, a long run's turn, a plan with
    steps, else a greeting or a simple question."""
    if card_answer:
        return "card_answer"
    if skill_first:
        return "skill_first"
    if run_turn:
        return "run_turn"
    if steps:
        return "plan_steps"
    return "greeting"


def mark(db, folder, run, kind, read):
    """Write down a finished turn's kind, what it read and its target (folder: the calls' folder, traces); count it in
    today's "over target" when it read more. Returns the record."""
    target = targets(db)[kind]
    record = {"kind": kind, "read": int(read or 0), "target": target, "over": int(read or 0) > target}
    if run:
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / "turn-{}.json".format("".join(ch for ch in str(run) if ch.isalnum() or ch in "-_")[:80])).write_text(
                json.dumps(record), encoding="utf-8")
        except OSError:
            pass
    if record["over"]:
        day = "agent_over_target:" + time.strftime("%Y-%m-%d")
        try:
            before = int(db.setting(day, "0") or 0)
        except (TypeError, ValueError):
            before = 0
        db.set_setting(day, str(before + 1))
    return record


def of_run(folder, run):
    """The turn record of a run (mark), or None."""
    try:
        return json.loads((Path(folder) / "turn-{}.json".format("".join(ch for ch in str(run) if ch.isalnum() or ch in "-_")[:80]))
                          .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def over_by_day(db, days=7, now=None):
    now = now or time.time()
    found = []
    for back in range(days - 1, -1, -1):
        day = time.strftime("%Y-%m-%d", time.localtime(now - back * 86400))
        try:
            found.append({"day": day, "over": int(db.setting("agent_over_target:" + day, "0") or 0)})
        except (TypeError, ValueError):
            found.append({"day": day, "over": 0})
    return found

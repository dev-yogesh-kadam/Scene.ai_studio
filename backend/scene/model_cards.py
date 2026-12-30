"""Task 39: the agent's question cards never offer a model this turn cannot use, and a Studio skill's run spends no
turn on asking which model.

The words alone did not hold (29 December: on "ComfyUI models only" the agent offered a paid picture model on its card,
then apologised and asked again). So the server checks every card the agent finishes with:

- An option that names (by title or id, the longest name only: agent.named_models) a workflow that is not usable in
  this turn (locked by the organization, switched off, no key) is never shown; nor is such a name in a question's text
  or its "details" lines. The answer goes back once with the usable titles of that kind (send_back). If it comes back
  wrong again, the server puts the usable ones in itself, two to four in the order "Workflows" lists them (fix_cards).
- A question with one option left after that is not shown: that model is taken, said in one line of the reply, and
  kept in "direction" ("Image model: <id>"); the turn then goes on with it (workspace.py asks the model once more).
- Inside a run of a Studio header skill (Script to Video, Ad film, Reel, Image set, Motion graphics) a card that asks
  which model ("model" in its words, its options models) is sent back once with the model to use (the conversation's,
  the pinned one, else the recommended usable one); if it comes again, the server takes that model itself.

Pure functions: workspace.py gives them the catalogue's video and picture models, the usable ids and the offers
("Workflows")."""

import re

from . import agent, skills

# The Studio skills whose run never asks which model (their header skills, Task 39 fix 3), by their canonical id
RUN_SKILLS = ("story-to-screen", "ad-film", "reel", "image-set", "motion-graphics")
KIND_WORDS = {"video": "video", "image": "picture", "audio": "sound"}
CARD_KINDS = ("video", "image")   # the kinds of model a card may ask about and the check reads
# a provider's tools whose plain titles ("Lip sync", "Upscale") are no model choice: never read as a model on a card
NOT_MODELS = ("lip_sync", "upscale_video", "upscale_image", "remove_background")
DIRECTION_KEYS = {"video": "Video model", "image": "Image model"}
RECOMMENDED_VIDEO = "MiniMax H3"   # the video model the agent recommends where it is usable
MODEL_WORD = re.compile(r"\bmodels?\b|मॉडल", re.IGNORECASE)
DETAIL_CHARS = 100   # a replaced option's "details" line: the start of its model's pick_when

LOCKED_OPTION = ("Your card names {bad}, which this project cannot use (not available to its organization, switched "
                 "off or not set up). Never offer or name a model that \"Workflows\" does not list. {fix} Finish again "
                 "with the card corrected; say nothing about the model you left out.")
ONLY_ONE = ("Only {title} can make {words}s here: do not ask about it; use it, and say so in one line of the reply "
            "(keep \"{key}: {id}\" in \"direction\").")
CHOOSE_FROM = "The {words} models you may offer: {titles}."
NONE_OF_KIND = "No {words} model can be used here: leave that question out, and say so in one line."
MODEL_IN_RUN = ("Inside this skill's run, do not spend a question on which {words} model to use: use {title} ({id}){why}. "
                "Name it in one line beside the plan, keep \"{key}: {id}\" in \"direction\", and finish again without "
                "that question. The approval card's model menu is where the user changes it.")
TAKEN = "I'll use {title} for the {words}s."
NONE_LINE = "No {words} model can be used here, so I left that question out."
GO_ON = ("(Studio: {said} Go on with the work now with that model, without asking about it again; keep \"{key}: {id}\" "
         "in \"direction\".)")
PLAIN_TEXT = "Which {words} model?"


def capability(workflow):
    """A provider workflow's capability ("text_to_video", "lip_sync" ...), or None."""
    return (((workflow or {}).get("profile") or {}).get("provider") or {}).get("capability")


def in_skill_run(picked, run, long_skill):
    """Whether this turn is a run of a Studio header skill (fix 3)."""
    return bool(run and long_skill and any(skills.canonical(s.get("id")) in RUN_SKILLS for s in picked or ()))


def questions_of(answer):
    """The answer's card as a list of raw questions, and whether it came as "questions" (several) or "question"."""
    many = answer.get("questions")
    if isinstance(many, list) and any(isinstance(q, dict) for q in many):
        return [q for q in many if isinstance(q, dict)], True
    one = answer.get("question")
    return ([one] if isinstance(one, dict) and one.get("options") else []), False


def _options(question):
    options = question.get("options")
    return [str(o or "") for o in options] if isinstance(options, list) else []


def _details(question):
    details = question.get("details")
    return [str(d or "") for d in details] if isinstance(details, list) else []


def _bad_in(text, models, usable):
    """The models named in a text (the longest name only) that are not usable now."""
    by_id = {m["id"]: m for m in models}
    return [by_id[i] for i in sorted(agent.named_models(text, models)) if i not in usable]


def locked_options(question, models, usable):
    """The options of one question that name a model not usable now (also beside a usable one): [(option, model)]."""
    found = []
    for option in _options(question):
        bad = _bad_in(option, models, usable)
        if bad:
            found.append((option, bad[0]))
    return found


def locked_words(question, models, usable):
    """The models not usable now that a question's own text or its "details" lines name."""
    return _bad_in(" | ".join([str(question.get("text") or "")] + _details(question)), models, usable)


def model_question(question, models):
    """The kind ("video", "image") a question asks the model of, or None: every option names a model of one kind, or
    the question says "model" and an option names one."""
    by_id = {m["id"]: m for m in models}
    kinds = []
    for option in _options(question):
        names = agent.named_models(option, models)
        kinds.append(by_id[sorted(names)[0]]["kind"] if names else None)
    named = [k for k in kinds if k]
    if not named:
        return None
    if all(kinds) or MODEL_WORD.search(str(question.get("text") or "")):
        return max(sorted(set(named)), key=named.count)
    return None


def asks_model_in_run(question, models):
    """The kind of model a question of a skill's run asks for, or None: its words say "model" and its options name
    models of that kind ("Same model for the retakes?" with yes and no is no model question)."""
    kind = model_question(question, models)
    return kind if kind in DIRECTION_KEYS and MODEL_WORD.search(str(question.get("text") or "")) else None


def usable_of_kind(offers, kind):
    """The usable models of a kind in the order "Workflows" lists them: [{"id", "title", "pick_when"}]."""
    return [{"id": o["id"], "title": o.get("title") or o["id"], "pick_when": o.get("pick_when") or o.get("about") or ""}
            for o in offers if o.get("makes") == kind]


def recommended(kind, offers, direction="", pins=()):
    """The model a Studio skill's run uses for a kind when nobody asked: the one the conversation settled ("direction"),
    the user's pin, else MiniMax H3 for video where usable, else the first usable one "Workflows" lists. (model, why)
    or (None, "") when no model of the kind is usable."""
    usable = usable_of_kind(offers, kind)
    if not usable:
        return None, ""
    key = DIRECTION_KEYS.get(kind)
    if key:
        said = re.search(r"(?im)^\s*" + re.escape(key) + r"\s*:\s*(\S+)", str(direction or ""))
        if said:
            hit = next((m for m in usable if m["id"] == said.group(1).strip()), None)
            if hit:
                return hit, ", the model this conversation settled"
    pinned = next((m for m in usable for p in pins or () if m["id"] == p), None)
    if pinned:
        return pinned, ", the model the user pinned"
    if kind == "video":
        h3 = next((m for m in usable if m["title"].lower() == RECOMMENDED_VIDEO.lower()), None)
        if h3:
            return h3, ", the recommended video model"
    return usable[0], ", the first {} model \"Workflows\" lists".format(KIND_WORDS.get(kind, kind))


def _fix_line(kind, offers):
    words = KIND_WORDS.get(kind, kind)
    choices = usable_of_kind(offers, kind)
    if not choices:
        return NONE_OF_KIND.format(words=words)
    if len(choices) == 1:
        return ONLY_ONE.format(title=choices[0]["title"], words=words, id=choices[0]["id"], key=DIRECTION_KEYS.get(kind, "Model"))
    return CHOOSE_FROM.format(words=words, titles=", ".join(m["title"] for m in choices[:4]))


def send_back(answer, models, usable, offers, skill_run=False, direction="", pins=()):
    """The one message that sends a card back (fix 1 and fix 3), or "" when the card is fine."""
    questions, _ = questions_of(answer)
    said = []
    for question in questions:
        bad = locked_options(question, models, usable)
        bad_words = locked_words(question, models, usable)
        in_run = asks_model_in_run(question, models) if skill_run else None
        if bad or bad_words:
            kind = model_question(question, models) or (bad[0][1] if bad else bad_words[0])["kind"]
            fix = _fix_line(kind, offers)
            if in_run and usable_of_kind(offers, in_run):
                model, why = recommended(in_run, offers, direction, pins)
                fix = MODEL_IN_RUN.format(words=KIND_WORDS[in_run], title=model["title"], id=model["id"], why=why,
                                          key=DIRECTION_KEYS[in_run])
            names = list(dict.fromkeys(["“{}”".format(o) for o, _ in bad] + ["“{}”".format(m["title"]) for m in bad_words]))
            said.append(LOCKED_OPTION.format(bad=", ".join(names), fix=fix))
        elif in_run:
            model, why = recommended(in_run, offers, direction, pins)
            if model:
                said.append(MODEL_IN_RUN.format(words=KIND_WORDS[in_run], title=model["title"], id=model["id"], why=why,
                                                key=DIRECTION_KEYS[in_run]))
    return "\n".join(said)


def with_direction(direction, kind, model):
    key = DIRECTION_KEYS.get(kind)
    if not key or not model:
        return direction
    lines = [line for line in str(direction or "").splitlines()
             if not re.match(r"\s*" + re.escape(key) + r"\s*:", line, re.IGNORECASE)]
    return "\n".join([*lines, "{}: {}".format(key, model["id"])]).strip()


def clean_reply(text, models, usable):
    """The reply without its sentences that name a model not usable now (the user never reads its name)."""
    text = str(text or "")
    if not _bad_in(text, models, usable):
        return text
    lines = []
    for line in text.split("\n"):
        if _bad_in(line, models, usable):
            line = "".join(s for s in agent.SENTENCE.findall(line) if s.strip() and not _bad_in(s, models, usable)).strip()
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


class Fixed:
    """What fix_cards did: `changed` (the card or the reply was put right), `said` (the lines added to the reply) and
    `taken` ([(kind, model)] the models the server took itself, so the turn goes on with them)."""

    def __init__(self):
        self.changed, self.said, self.taken = False, [], []

    def __bool__(self):
        return self.changed


def fix_cards(answer, models, usable, offers, skill_run=False, direction="", pins=(), named=()):
    """The server's own correction of a card that still names a model not usable here (fix 1, after the send-back), or
    that still asks the model inside a skill's run (fix 3). Changes `answer` in place ("question", "questions", "reply",
    "direction") and returns a Fixed. `named`: the ids of locked models the user named in this message, which the
    reply may name (to say why it cannot be used), never a card."""
    done = Fixed()
    questions, many = questions_of(answer)
    if not questions:
        return done
    kept, named_bad = [], False
    direction_now = answer.get("direction") or direction or ""
    for question in questions:
        bad = locked_options(question, models, usable)
        bad_words = locked_words(question, models, usable)
        in_run = asks_model_in_run(question, models) if skill_run else None
        if not bad and not bad_words and not in_run:
            kept.append(question)
            continue
        done.changed = True
        named_bad = named_bad or bool(bad or bad_words)
        kind = in_run or model_question(question, models) or (bad[0][1] if bad else bad_words[0])["kind"]
        words = KIND_WORDS.get(kind, kind)
        if in_run:
            model, _ = recommended(kind, offers, direction_now, pins)
            choices = [model] if model else []
        else:
            choices = usable_of_kind(offers, kind)[:4]
        if len(choices) >= 2:
            titles = [m["title"] for m in choices]
            default = str(question.get("default") or "")
            text = str(question.get("text") or "")
            kept.append(dict(question, text=PLAIN_TEXT.format(words=words) if bad_words or not text.strip() else text,
                             options=titles, details=[" ".join(m["pick_when"].split())[:DETAIL_CHARS] for m in choices],
                             default=default if default in titles else titles[0]))
        elif len(choices) == 1:
            done.said.append(TAKEN.format(title=choices[0]["title"], words=words))
            done.taken.append((kind, choices[0]))
            direction_now = with_direction(direction_now, kind, choices[0])
        else:
            done.said.append(NONE_LINE.format(words=words))
    if many:
        answer["questions"] = kept
        answer["question"] = None
    else:
        answer["question"] = kept[0] if kept else None
    if named_bad:   # a card that named a model not usable here: nor does its reply (unless the user named that model)
        answer["reply"] = clean_reply(answer.get("reply"), models, set(usable) | set(named))
    if done.said:
        answer["reply"] = (str(answer.get("reply") or "").rstrip() + "\n\n" + " ".join(done.said)).strip()
    if direction_now != (answer.get("direction") or direction or ""):
        answer["direction"] = direction_now
    return done


def go_on(done):
    """The note that asks the model once more, with the model the server took, when the card it dropped was all the
    turn had: so no turn is spent only on the model."""
    kind, model = done.taken[0]
    return GO_ON.format(said=" ".join(done.said), key=DIRECTION_KEYS.get(kind, "Model"), id=model["id"])


def picked_unusable(instruction, models, usable):
    """Fix 5: whether the message answers a question card (agent.card_answers) with a model that is not usable here.
    The card was the agent's own offer, so the turn that only puts it right is not charged."""
    return any(_bad_in(said, models, usable) for said in agent.card_answers(instruction))

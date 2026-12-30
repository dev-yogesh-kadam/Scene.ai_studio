"""What a reader is shown of the agent's work (Task 7: the same steps for everyone).

Everyone gets the same rows, in the same order, with the same states: the names of studio skills and guides,
NeuralCore, file names inside the project, model names, renders, reviews, searches, retries and failures. Only an admin
and anyone whose staff role may read "internals" (staff.py: the built-in Insider role, or any role an admin gives it)
also sees what the rows say of the studio's own workings:
- token counts (the "info" row, a tally at the foot of the work, and a plan's "tokens");
- the Claude account and session: everyone else reads "Switched to another connection and carried on", "Picked up the
  conversation", "Tidied up the conversation";
- the raw text of an error: everyone else reads one fixed sentence (steps.REASONS);
- the model's thought written out (a plan's "thought"): everyone else reads only how long it took.

Nobody is shown, in a row: a studio skill's text (skills.copied_lines), keys, email addresses, server addresses, or a
path outside the project. A skill a user uploaded is private: anyone but its owner reads "a private skill".

The filter is turned round: a row of a turn (steps.py, with a "state") is shown to a user in its "safe" words, built by
the studio from the tool, its state and a few named fields; a row with none reads "Worked on it". An old row kept
before the steps had states has only its text: it goes through OLD, the few word rules kept for those, and the same
cleaning. The filter is the reader's, not the owner's: an admin's turn read by a user is filtered again. Only what is
sent changes: the server's own copy (the admin's Sessions page, Langfuse, a running turn's events) stays whole.
"""

import re

from . import drafts, skills, staff, steps

AREA = "internals"   # the staff area that shows them (staff.AREAS)
ROW_KEYS = ("type", "id", "tool", "state", "icon", "text", "safe", "at", "seconds", "why", "details")   # details: Task 58A
STOPPED = "The agent stopped before it finished."


def shown_to(user):
    """Whether this user sees the agent's workings as they are."""
    return staff.sees(user.get("role") if user else None, AREA)


# A row kept before steps had states, in a user's words, by what it says: (pattern, the words shown instead). The
# first that matches wins; a row that matches none keeps its words (cleaned). None of them removes a row.
OLD = [
    (re.compile(r"^Went on with this conversation's .* session"), steps.PICKED_UP),
    (re.compile(r"^Compacted this conversation's context"), steps.TIDIED),
    (re.compile(r"\. Continuing on the API key|^This chat now runs on |is back, so this chat runs on it again|"
                r"carries the whole conversation"), steps.SWITCHED),
    (re.compile(r"^Read “\d*” of “(?P<title>[^”]+)”"), lambda m: "Read “{}”".format(m.group("title").split(" — ")[0])),
    (re.compile(r"^No (automatic )?second opinion( on the film)? this time"), "No second opinion this time: " + steps.REASONS["other"]),
]

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
KEY = re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{8,}|\b(?:ghp|gho|ghs|xox[abps])[-_][A-Za-z0-9_-]{8,}|\bAKIA[A-Z0-9]{12,}|"
                 r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
# Any scheme://host[:port]... (a single-label host such as http://zoro:8188 too), and a bare IP address or localhost.
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://(?P<host>[^\s/“”\"'<>)?#:]+)(?::\d+)?[^\s“”\"'<>)]*", re.IGNORECASE)
BARE_HOST = re.compile(r"\b(?:localhost|\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?\b", re.IGNORECASE)
PUBLIC = ("youtube.com", "youtu.be", "vimeo.com", "wikipedia.org", "github.com", "example.com")   # links a row may keep
PATH = re.compile(r"(?:\b[A-Za-z]:[\\/]|\\\\[\w.$-]+\\)[^\s“”\"'<>|]*|"
                  r"(?<![\w.~-])/(?:home|tmp|var|usr|etc|root|Users|opt|mnt|srv|private|proc|run|data|app|workspace)/[^\s“”\"'<>]*|"
                  r"%(?:TEMP|TMP|APPDATA|LOCALAPPDATA|USERPROFILE)%[^\s“”\"'<>]*", re.IGNORECASE)
TOKENS = re.compile(r"\b\d[\d,.]*\s*k?\s+tokens?\b", re.IGNORECASE)
# The events a reader is sent at all (the filter turned round: an event of another kind is dropped).
EVENTS = {"activity", "thought", "draft", "status", "plan", "error", "ping", "stopped", "interrupted", "held_elsewhere", "closed", "turn",
          "none"}
# What a plan line, and a kept turn of a conversation, keep for someone who is neither its owner nor an admin: what the
# conversation view draws. Credits, the balance, the session's context, the account and the token counts are not in it.
PLAN_KEYS = {"type", "reply", "concept", "content_note", "thought", "activity", "seconds", "chips", "memory_used", "direction",
             "steps", "total", "question", "questions", "run", "continues"}
RUN_KEYS = {"instruction", "parts", "auto", "turn", "reply", "thought", "activity", "seconds", "chips", "memoryUsed",
            "contentNote", "steps", "total", "state", "forked", "at", "approvedAt", "ui", "error", "question", "questions",
            "picks", "questionsSent", "questionsSkipped", "continues", "continued", "work", "revised", "rest", "plan",
            "planState", "title"}


def _server(found):
    host = found.group("host").lower()
    return found.group(0) if any(host == p or host.endswith("." + p) for p in PUBLIC) else "a server"


def secrets_out(text):
    """Keys, email addresses, server addresses and paths outside the project taken out of some words."""
    text = KEY.sub("a key", str(text or ""))
    text = EMAIL.sub("an email address", text)
    text = URL.sub(_server, text)
    text = BARE_HOST.sub("a server", text)
    return PATH.sub("a file", text)


def _studio():
    try:
        return skills.studio_text()
    except OSError:
        return ""


def private_names(db, owner_id):
    """The names of the skills `owner_id` uploaded and that are not published (their titles and /my-commands): only
    they read them in a row."""
    if not owner_id:
        return ()
    from .db import as_everyone
    try:
        with as_everyone():
            rows = db.all("SELECT title, slug FROM user_skills WHERE user_id = ? AND status <> 'published'", (owner_id,))
    except Exception:   # a database without the table: no private skills
        return ()
    names = {str(r["title"]) for r in rows if r["title"]} | {skills.PRIVATE + str(r["slug"]) for r in rows if r["slug"]}
    return tuple(sorted((n for n in names if len(n) > 1), key=len, reverse=True))


def _private(text, names):
    """A private skill named "a private skill": its title only where it is quoted, its /my-command anywhere."""
    for name in names:
        if name.startswith((skills.PRIVATE, skills.ORG)):
            pattern = r"(?<![\w-])/?{}(?![\w-])".format(re.escape(name))
        else:
            pattern = r"[“\"‘']\s*{}\s*[”\"’']".format(re.escape(name))
        text = re.sub(pattern, "a private skill", text, flags=re.IGNORECASE)
    return text


QUOTED = re.compile(r"“([^”]{%d,})”" % skills.COPIED_CHARS)
SENTENCES = re.compile(r"(?<=[.;:!?])\s+")   # how skills.copied_lines splits a line into its sentences


def skill_free(text, studio):
    """A row's words, or only skills.LEFT_OUT when they (or a quoted part of them, where a query or a model's words go)
    copy a studio skill's text: nobody reads a skill's text in a step, an admin neither."""
    text = str(text or "")
    if not studio:
        return text
    if any(skills.copied_lines(part, studio) for part in [text] + QUOTED.findall(text)) or skills.studio_overlap(text)["copies"]:
        return skills.LEFT_OUT
    return text


def clean(text, studio=None, private=()):
    """Words a user is shown in a row: no studio skill's copied lines, keys, email addresses, server addresses, paths
    outside the project, token counts, or another person's private skill; at most steps.MAX_TEXT characters."""
    text = secrets_out(skill_free(text, studio))
    text = TOKENS.sub("some tokens", text)
    if private:
        text = _private(text, private)
    return steps.short(text)


def _old(text):
    for pattern, words in OLD:
        found = pattern.search(text)
        if found:
            return words(found) if callable(words) else words
    return text


def _scrub(text, titles=None, studio=None):
    """The model's own words (a reply) as a user reads them: any line copied from a studio skill's text left out
    (skills.copied_lines). Skill names may stay now; `titles` is no longer used."""
    return skills.without_copied(text, studio) if studio else text


class Reader:
    """The filter of one reader on one person's agent work: view(event) is the event as they may see it, or None.

    - An admin reads the rows as they are (keys and copied skill lines taken out); an Insider (internals, not an admin)
      too, but without emails, server addresses or paths; everyone else reads each row's safe words, cleaned.
    - Someone who is neither the owner nor an admin gets a plan or a kept turn built from an allow list (PLAN_KEYS,
      RUN_KEYS), a failure as one fixed sentence, and another person's private skill as "a private skill"."""

    def __init__(self, reader, owner_id=None, private=()):
        self.whole = shown_to(reader)
        self.admin = bool(reader) and reader.get("role") == "admin"
        self.owner = owner_id is None or (bool(reader) and reader.get("id") == owner_id)
        self.private = () if self.owner else tuple(private or ())
        self._studio = None

    @property
    def studio(self):
        if self._studio is None:
            self._studio = _studio()
        return self._studio

    def _whole_words(self, text):
        """A row's words for an admin or an Insider: as they are, without keys or a copied skill line; an Insider also
        without emails, server addresses and paths (an error's own text is an admin's only)."""
        text = KEY.sub("a key", skill_free(text, self.studio))
        if not self.admin:
            text = secrets_out(text)
        return _private(text, self.private) if self.private else text

    def row(self, event):
        if event.get("gone"):
            return {"type": "activity", "id": event.get("id"), "gone": True}
        if event.get("icon") == "info" and not self.whole:   # what the model read and wrote, in tokens: a tally, not a step
            return None
        new = event.get("state") in steps.STATES
        # Task 38: the studio's own notes on how it steered the model (steps.Quiet) read in plain words in Studio for
        # everyone, an admin too; the console's session view keeps their text
        if self.whole and not (new and event.get("quiet")):
            found = {k: event[k] for k in ROW_KEYS if k in event}
            found["text"] = self._whole_words(found.get("text"))
            if "safe" in found:
                found["safe"] = clean(found["safe"], self.studio, self.private)
            return found
        if new:
            safe = event.get("safe")
            words = safe if isinstance(safe, str) and safe else steps.WORKED_ON_IT
            found = {k: event[k] for k in ROW_KEYS if k in event and k not in ("text", "safe")}
        else:
            words = _old(str(event.get("text") or ""))
            found = {k: event[k] for k in ("type", "icon", "at", "seconds") if k in event}
        words = clean(words, self.studio, self.private)
        found["text"] = words
        if new:
            found["safe"] = words   # read again (a fork, a colleague), it stays these words
        return found

    def reply(self, text):
        text = str(text or "")
        if not self.admin:   # Task 37B: an Insider too; only the Studio admin reads a reply unfiltered
            text = _scrub(text, None, self.studio)
        return _private(text, self.private) if self.private else text

    def draft(self, text):
        """The reply as it is being written, through the same filter as the finished one. A colleague reads whole lines
        only: the quoted name of a private skill is known for one once its closing quote is there. Anyone else who does
        not see the workings never sees the start of a line copied from a studio skill: the last line waits while it (or
        its last sentence) is still word for word in a skill's text, so under skills.COPIED_CHARS too."""
        text = drafts.tidy(text)
        if self.private:
            text = text.rpartition("\n")[0]
        elif not self.admin:
            head, _, last = text.rpartition("\n")
            plain = skills._plain(last)
            if plain and (plain in self.studio or SENTENCES.split(plain)[-1] in self.studio):
                text = head
        return self.reply(text)

    def message(self, data):
        """The message of a turn (a turn line, a kept turn) with another person's private skill named so."""
        if not self.private:
            return data
        found = dict(data)
        if isinstance(found.get("instruction"), str):
            found["instruction"] = _private(found["instruction"], self.private)
        if isinstance(found.get("parts"), list):
            found["parts"] = [dict(p, text=_private(p["text"], self.private)) if isinstance(p, dict) and isinstance(p.get("text"), str)
                              else p for p in found["parts"]]
        return found

    def thought(self, text):
        """The model's thought written out: an admin's and an Insider's (without keys; an Insider also without emails,
        server addresses and paths); empty for everyone else, who read how long it took."""
        if not self.whole:
            return ""
        text = KEY.sub("a key", str(text or ""))
        return text if self.admin else secrets_out(text)

    def context(self, context):
        """How full the session is, for an owner who may not see the workings: the share only, no token counts."""
        return {k: context[k] for k in ("percent", "offer") if k in context} if isinstance(context, dict) else context

    def view(self, event):
        """The event as this reader may see it, or None to leave it out."""
        if not isinstance(event, dict):
            return None
        kind = event.get("type")
        if kind not in EVENTS:
            return None
        if kind == "activity":
            return self.row(event)
        if kind == "thought":   # the model's thought written out: only how long it took, for a user
            return dict(event, text=self.thought(event.get("text")))
        if kind == "draft":
            return {"type": "draft", "text": self.draft(event.get("text"))}
        if kind == "plan":
            return self.plan(event)
        if kind == "error":
            raw = event.get("raw")
            if not self.owner and not self.admin:
                return {"type": "error", "message": STOPPED}
            found = {k: v for k, v in event.items() if k != "raw"}
            if raw and self.admin:   # an error's own text is an admin's only
                found["message"] = raw
            elif not self.admin:
                found["message"] = secrets_out(found.get("message"))
            return found
        if kind == "turn":
            return self.message(event)
        return event

    def plan(self, event):
        found = dict(event, activity=self.log(event.get("activity")), reply=self.reply(event.get("reply")),
                     thought=self.thought(event.get("thought")))
        if not self.whole:
            found.pop("tokens", None)
            found.pop("account", None)   # the Claude account the chat ran on: admins' and Insiders' only
            if "context" in found:
                found["context"] = self.context(found["context"])
        if not self.owner and not self.admin:
            found = {k: v for k, v in found.items() if k in PLAN_KEYS}
        return found

    def log(self, log):
        return [found for found in (self.view(e) for e in log or []) if found is not None]

    def run(self, run):
        """A kept turn of a conversation (another person's, read or forked)."""
        if not isinstance(run, dict):
            return run
        found = dict(run, reply=self.reply(run.get("reply")))
        if isinstance(run.get("activity"), list):
            found["activity"] = self.log(run["activity"])
        if "thought" in run:
            found["thought"] = self.thought(run.get("thought"))
        if not self.whole:
            if isinstance(run.get("work"), list):   # the page's own rows of a plan's work: the old rules and cleaning
                found["work"] = [dict(w, text=clean(_old(str(w.get("text") or "")), self.studio, self.private))
                                 if isinstance(w, dict) else w for w in run["work"]]
            if "context" in found:
                found["context"] = self.context(found["context"])
        if run.get("error") and not self.whole:   # a failed turn's reply is its error: the studio's own words only
            found["reply"] = STOPPED if not self.owner else secrets_out(found["reply"])
        if not self.owner and not self.admin:
            found = {k: v for k, v in found.items() if k in RUN_KEYS}
            if found.get("error"):
                found["reply"] = STOPPED
        return self.message(found)

    def conversation(self, data):
        """A kept conversation as this reader may see it."""
        if not isinstance(data, dict):
            return data
        found = dict(data)
        if isinstance(data.get("runs"), list):
            found["runs"] = [self.run(r) for r in data["runs"]]
        return found


def viewer(reader, owner_id=None, private=()):
    """The view of `reader` on the work of `owner_id` (their own when None): a function event -> event or None."""
    return Reader(reader, owner_id, private).view


async def for_user(events, user, owner_id=None, private=()):
    """The events of a plan as `user` may see them (the owner's own, unless owner_id says whose they are)."""
    view = viewer(user, owner_id, private)
    async for event in events:
        found = view(event)
        if found is not None:
            yield found


def plain(event, titles=None, studio=None):
    """An event as someone who may not see the workings reads it (a reader without "internals"), or None."""
    return Reader(None).view(event)


def plain_log(log, titles=None, studio=None):
    """A whole log as someone who may not see the workings reads it: the same rows, none merged or left out."""
    return Reader(None).log(log)


def _titles():
    """Skill names are no longer taken out of what a reader is shown (Task 7): nothing to match."""
    return None

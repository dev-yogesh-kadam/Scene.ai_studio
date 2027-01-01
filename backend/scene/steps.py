"""Every step of the agent's work in a turn, while it happens (Task 7).

A step is one row of the chat's "Working" list: {"type": "activity", "id", "tool", "state", "icon", "text", "safe", "at",
"seconds"}. It is sent when it starts and sent again, with the same id, whenever it changes; the page updates that row
in place, and the turn's log keeps it once, as it is last.

- state: "running", "done", "failed" or "stopped" (a Stop, an error or a restart ends every running step so).
- text: the words as they are (an admin, an Insider). safe: the words everyone else is shown, built from the tool and
  a few named safe fields: never an error's own text, an account's label or a session's details (internals.py, which
  also takes out emails, keys, server addresses and paths outside the project, and a studio skill's copied lines).
- Every tool of the agent (the `tools` dict of api/workspace._planning) is wrapped once (Steps.wrap): its step starts
  with its running words (WORDS) and ends with its finished words. noted() inside the tool sets those finished words;
  a second note inside the same tool is a row of its own. The step a tool runs in is found with a context variable
  (CURRENT), so two tools at the same time never mix their rows.
- A tool says it failed with Failed (a str: the model is told the same words as before) and why ("time", "read",
  "render", "limit", "other"); a user reads one fixed sentence for each (REASONS). The wrapper also keeps the agent's
  limits itself (the call limit refuses before the tool starts; the time limit cancels it), so a test's fake Claude
  that calls the tools straight away (tests/conftest.chat_session) meets them as Claude Code does.
- While the model thinks and no tool runs, the last row is "Thinking", with its own clock: kept as "Thought for 1m 12s"
  when it took THOUGHT_KEPT seconds or more, else taken away ({"gone": true}). The model's own thinking is never shown.
- Only a tool's finished work goes in `said` (claude_takeover.continuing: what the next account is told was done
  already): never a running or failed step, nor the rows said outside a tool.
- A row's words are at most MAX_TEXT characters, and a turn keeps at most MAX_ROWS rows; the first row then says how
  many earlier ones were left out.
"""

import asyncio
import contextvars
import time

from . import drafts, guardrails

STATES = ("running", "done", "failed", "stopped")
MAX_TEXT = 200      # characters of a row's words
MAX_ROWS = 500      # rows a turn keeps
THOUGHT_KEPT = 10   # seconds of thinking that stay in the list ("Thought for 12s"); a shorter spell is taken away
WORKED_ON_IT = "Worked on it"   # what a user reads of a row of a kind nobody named
# The one sentence a user reads of why a step failed: never the error's own words.
REASONS = {
    "time": "it took too long",
    "read": "the file could not be read",
    "render": "the render failed",
    "limit": "a limit was reached",
    "other": "it did not work, so the agent is trying another way",
}
# Rows about the Claude account and session, in the words a user reads (the account's label and the session's
# details are for admins).
SWITCHED = "Switched to another connection and carried on"
PICKED_UP = "Picked up the conversation"
TIDIED = "Tidied up the conversation"

CURRENT = contextvars.ContextVar("scene_step", default=None)   # the step of the tool running in this task


class Failed(str):
    """A tool's answer that says it did not work: the same words for the model, and why, for its step."""

    failed = True

    def __new__(cls, text, why="other"):
        made = super().__new__(cls, text)
        made.why = why if why in REASONS else "other"
        return made


def clock(seconds):
    """"45s", "1m 12s": a span as the page writes it (shots.ts span)."""
    seconds = max(0, int(round(seconds or 0)))
    return "{}s".format(seconds) if seconds < 60 else "{}m {:02d}s".format(seconds // 60, seconds % 60)


def short(text):
    text = " ".join(str(text or "").split())
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1].rstrip() + "…"


def _field(call, key, most=60):
    """One named field of a tool call, as words in a row: a query, a path, an op."""
    value = call.get(key) if isinstance(call, dict) else None
    return " ".join(str(value if value is not None else "").split())[:most]


def _quoted(word, call, key="query"):
    found = _field(call, key)
    return " for “{}”".format(found) if found else ""


def _project(call):
    """The motion project a page call names (its path's first part)."""
    return _field(call, "path", 120).strip("/").split("/")[0] or _field(call, "project") or "the project"


def _guide(call):
    path = _field(call, "path", 120)
    return path[len("@hyperframes"):].strip("/") or "the guides" if path.startswith("@hyperframes") else ""


def _look(call):
    op = _field(call, "op").lower()
    return {"see": ("Looking at the pictures", "Looked at the pictures"), "deep": ("Studying it closely", "Studied it closely")}.get(
        op, ("Looking at it", "Looked at it"))


def _memory(call):
    op = _field(call, "op").lower()
    return {"remember": ("Remembering it", "Saved to memory"), "forget": ("Forgetting it", "Forgot it"),
            "recall": ("Recalling what it remembers", "Recalled what it remembers")}.get(op, ("Looking at its memory", "Looked at its memory"))


# A film operation's words: (running, finished). The render of a page or a motion project is "the motion film".
FILM_WORDS = {
    "reference": ("Making a reference at 1500 px", "Made a reference at 1500 px"),
    "slice": ("Cutting an audio slice", "Cut an audio slice"),
    "track": ("Making a timing track", "Made a timing track"),
    "trim": ("Trimming to frames", "Trimmed to frames"),
    "retime": ("Retiming the lips to the master", "Retimed the lips to the master"),
    "proof": ("Making proof sheets", "Made proof sheets"),
    "subtitles": ("Burning in the subtitles", "Burned in the subtitles"),
    "film": ("Putting the film on the master audio", "Put the film on the master audio"),
    "speech": ("Finding the speech spans", "Found the speech spans"),
    "reframe": ("Cropping to a new shape", "Cropped to a new shape"),
    "shots": ("Finding the shots", "Found the shots"),
    "keyframes": ("Taking keyframes", "Took keyframes"),
    "board": ("Making a board of stills", "Made a board of stills"),
    "beats": ("Finding the beats", "Found the beats"),
    "beat_cut": ("Cutting on the beats", "Cut on the beats"),
    "multicam": ("Cutting between cameras", "Cut between cameras"),
    "gif": ("Making a looping GIF", "Made a looping GIF"),
    "composite": ("Laying on an overlay", "Laid on an overlay"),
    "audio_check": ("Checking the sound", "Checked the sound"),
    "html": ("Rendering the motion film", "Rendered the motion film"),
    "ffmpeg": ("Running the ffmpeg command", "Ran the ffmpeg command"),
    "logo": ("Cutting out the logo", "Cut out the logo"),
    "captions": ("Putting the captions on", "Put the captions on"),
    "level": ("Levelling the sound", "Levelled the sound"),
    "cut_pauses": ("Cutting the long pauses", "Cut the long pauses"),
    "grade": ("Changing the clip's colours", "Changed the clip's colours"),
    "speed": ("Changing the speed", "Changed the speed"),
    "hide": ("Hiding the face", "Hid the face"),
    "cutout": ("Cutting the person out", "Cut the person out"),
    "capture": ("Taking the colours and words from the web page", "Took the colours and words from the web page"),
    "export": ("Exporting the film", "Exported the film"),
}


def film_words(op, call=None):
    """(running, finished) of a film operation, in plain words, from its op and a few of its fields: "Put 3 looks
    side by side", "Hid the number plate"."""
    call = call if isinstance(call, dict) else {}
    if op == "grade" and isinstance(call.get("compare"), list) and call["compare"]:
        n = len(call["compare"])
        return "Putting {} looks side by side".format(n), "Put {} looks side by side".format(n)
    if op == "hide":
        what = _field(call, "what", 10).lower()
        thing = {"face": "the face", "box": "that part of the picture"}.get(what, "the faces")   # faces by default (film.py)
        return "Hiding " + thing, "Hid " + thing
    return FILM_WORDS.get(op, ("Running a film operation", "Ran a film operation"))


def _film(call):
    return film_words(_field(call, "op"), call)


# What the library's ready-made items are called in a step, by kind (library.KIND_WORDS' keys): (one, many).
# "Found 3 chart styles", never "Found 3 ready-made items for “bar chart race”".
FOUND_NAMES = {"chart": ("chart style", "chart styles"), "map": ("map", "maps"), "transition": ("transition", "transitions"),
               "lower-third": ("lower third", "lower thirds"), "caption": ("caption style", "caption styles"),
               "carousel": ("carousel", "carousels"), "device": ("device frame", "device frames"),
               "background": ("moving background", "moving backgrounds"), "title": ("title style", "title styles"),
               "logo": ("logo reveal", "logo reveals"), "3d": ("piece in 3D", "pieces in 3D"), "overlay": ("overlay", "overlays"),
               "counter": ("number style", "number styles"), "glass": ("glass piece", "glass pieces"),
               "lottie": ("animation", "animations")}
READY_MADE = ("ready-made style", "ready-made styles")


def found_words(count, kind="", kinds=()):
    """motion_find's finished words. The name comes from what was found: the kind all the found items share (kinds:
    each item's, library.kind_of), else the kind motion_find was asked for, else "ready-made styles". Never from the
    query's words. "Found 3 chart styles", "Found 5 ready-made styles", "Found no ready-made map"."""
    shared = set(kinds or ())
    name = FOUND_NAMES.get(next(iter(shared))) if len(shared) == 1 else None
    name = name or FOUND_NAMES.get(str(kind or "").strip().lower()) or READY_MADE
    if not count:
        return "Found no ready-made {}".format(name[0].replace("ready-made ", ""))
    return "Found {} {}".format(count, name[0] if count == 1 else name[1])


# Every tool's words: tool -> (icon, running(call), finished(call)). The finished words are the tool's own (noted())
# when it says them; these are for a tool that finishes without a word. A test goes through the tools dict and fails
# for a tool missing here (tests/test_agent_steps.py), so a new tool can't be silent.
WORDS = {
    "find_assets": ("book", lambda c: "Looking in NeuralCore" + _quoted("for", c), lambda c: "Looked in NeuralCore" + _quoted("for", c)),
    "look": ("look", lambda c: _look(c)[0], lambda c: _look(c)[1]),
    "check_shots": ("plan", lambda c: "Checking the steps", lambda c: "Checked the steps"),
    "review": ("look", lambda c: "Reviewing the result", lambda c: "Reviewed the result"),
    "save_note": ("book", lambda c: "Updating the direction", lambda c: "Kept the direction as it was"),
    "book_save": ("book", lambda c: "Keeping it in NeuralCore", lambda c: "Kept it in NeuralCore"),
    "book_import": ("book", lambda c: "Bringing a sheet into NeuralCore", lambda c: "Brought a sheet into NeuralCore"),
    "page_build": ("code", lambda c: "Writing the pages of {}".format(_project(c)), lambda c: "Wrote the pages of {}".format(_project(c))),
    "motion_find": ("look", lambda c: "Looking for a ready-made {}".format(_field(c, "query", 60) or "item"),
                    lambda c: "Looked for a ready-made {}".format(_field(c, "query", 60) or "item")),
    "motion_use": ("code", lambda c: "Putting your words in the {}".format(_field(c, "item", 60).replace("-", " ") or "item"),
                   lambda c: "Put your words in the {}".format(_field(c, "item", 60).replace("-", " ") or "item")),
    "page_write": ("code", lambda c: "Writing {}".format(_field(c, "path", 120) or "a page"), lambda c: "Wrote {}".format(_field(c, "path", 120) or "a page")),
    "page_read": ("code", lambda c: "Reading the HyperFrames guide “{}”".format(_guide(c)) if _guide(c) else "Reading {}".format(_field(c, "path", 120) or "the pages"),
                  lambda c: "Read the HyperFrames guide “{}”".format(_guide(c)) if _guide(c) else "Read {}".format(_field(c, "path", 120) or "the pages")),
    "state_read": ("book", lambda c: "Reading {} of the run".format(_field(c, "path", 120) or "the notes"), lambda c: "Read {} of the run".format(_field(c, "path", 120) or "the notes")),
    "state_write": ("book", lambda c: "Writing {} of the run".format(_field(c, "path", 120) or "the notes"), lambda c: "Wrote {} of the run".format(_field(c, "path", 120) or "the notes")),
    "state_check": ("check", lambda c: "Checking {} against {}".format(_field(c, "path", 80) or "the notes", _field(c, "against", 80) or "the plan"),
                    lambda c: "Checked {} against {}".format(_field(c, "path", 80) or "the notes", _field(c, "against", 80) or "the plan")),
    "film": ("wrench", lambda c: _film(c)[0], lambda c: _film(c)[1]),
    "render_html": ("wrench", lambda c: FILM_WORDS["html"][0], lambda c: FILM_WORDS["html"][1]),
    "ffmpeg": ("wrench", lambda c: FILM_WORDS["ffmpeg"][0], lambda c: FILM_WORDS["ffmpeg"][1]),
    "import_url": ("attach", lambda c: "Bringing in a file from a link", lambda c: "Brought in a file from a link"),
    "transcript": ("book", lambda c: "Reading the transcript", lambda c: "Read the transcript"),
    "timing": ("clock", lambda c: "Timing the shots", lambda c: "Timed the shots"),
    "read_text": ("book", lambda c: "Reading the text", lambda c: "Read the text"),
    "read_skill": ("skill", lambda c: "Reading a skill", lambda c: "Read a skill"),
    "memory": ("book", lambda c: _memory(c)[0], lambda c: _memory(c)[1]),
    "preset_search": ("bulb", lambda c: "Looking up presets" + _quoted("for", c), lambda c: "Looked up presets" + _quoted("for", c)),
    "craft_search": ("bulb", lambda c: "Reading the craft notes" + _quoted("for", c), lambda c: "Read the craft notes" + _quoted("for", c)),
    "web_fetch": ("search", lambda c: "Reading a page on the web", lambda c: "Read a page on the web"),
    "skill_draft": ("skill", lambda c: "Making your skill", lambda c: "Made your skill"),
    "second_opinion": ("bulb", lambda c: "Asking for a second opinion", lambda c: "Got a second opinion"),
    "change_shot": ("plan", lambda c: "Finding the smallest way to change it", lambda c: "Found the way to change it"),   # Task 52A
    "workflow_info": ("plan", lambda c: "Reading the workflow {}".format(_field(c, "op", 80)).strip(), lambda c: "Read the workflow {}".format(_field(c, "op", 80)).strip()),
    "voices": ("bulb", lambda c: "Looking up voices", lambda c: "Looked up voices"),
    "brand": ("book", lambda c: "Keeping your brand" if _field(c, "op", 10) == "save" else "Reading your brand's colours, logo and fonts",
              lambda c: "Kept your brand" if _field(c, "op", 10) == "save" else "Read your brand's colours, logo and fonts"),
    "motion_template": ("code", lambda c: "Keeping the film as a template" if _field(c, "op", 10) == "keep" else "Looking at your templates",
                        lambda c: "Kept the film as a template" if _field(c, "op", 10) == "keep" else "Looked at your templates"),
    "motion_batch": ("plan", lambda c: {"plan": "Planning the videos from the sheet", "samples": "Making the two samples",
                                        "rest": "Queueing the other videos"}.get(_field(c, "op", 10), "Checking the batch"),
                     lambda c: {"plan": "Planned the videos from the sheet", "samples": "Made the samples",
                                "rest": "Queued the other videos"}.get(_field(c, "op", 10), "Checked the batch")),
    "site_capture": ("search", lambda c: "Reading the web page", lambda c: "Read the web page"),
    "page_change": ("code", lambda c: "Undoing the last change" if _field(c, "op", 10) == "undo" else "Making a small change to the film",
                    lambda c: "Undid the last change" if _field(c, "op", 10) == "undo" else "Made a small change to the film"),
}


SAFE = True   # safe=SAFE: the row's own words are a user's too (names, counts, file names in the project)


class Quiet(str):
    """safe=Quiet("Preparing the questions"): a row whose text is the studio's own note on how it steered the model
    ("The run has no brief yet, so the model was asked to ..."). Everyone in Studio's chat reads these plain words, an
    admin and an Insider too (internals.Reader: the row is marked "quiet"); the text stays whole in the server's own
    copy, for the console's session view (Task 38)."""


def safe_words(safe, text, default):
    """The words a user reads of a row: its text when it is marked SAFE, the words given, or `default` (the tool's
    finished words, or WORKED_ON_IT): never the text itself unless the studio said so."""
    if safe is True:
        return text
    if isinstance(safe, str) and safe:
        return safe
    return default or WORKED_ON_IT


def default_words(kind):
    """A row's words for a user when nothing safer was said: its tool's finished words, else WORKED_ON_IT."""
    return words_of(kind, {})[2] if kind in WORDS else WORKED_ON_IT


def words_of(name, call):
    """(icon, running words, finished words) of a call of a tool."""
    icon, running, finished = WORDS.get(name, ("wrench", lambda c: "Working on it", lambda c: WORKED_ON_IT))
    call = call if isinstance(call, dict) else {}
    try:
        return icon, short(running(call)), short(finished(call))
    except Exception:   # a call with odd fields still gets a row
        return icon, "Working on it", WORKED_ON_IT


class Step:
    """A running step: a tool's own, or a piece of work inside one (a render, a review)."""

    def __init__(self, steps, row, finished=None, parent=None):
        self.steps, self.row, self.finished, self.parent = steps, row, finished, parent
        self.words = None    # (icon, text, safe): the finished words its tool said (noted())
        self.inner = []      # rows and steps of work inside it, in order
        self.open = True

    def note(self, icon, text, safe=None, state="done", why=None):
        """noted() inside this step's tool: its finished words, the first time; a row of its own after that."""
        if state == "done" and self.words is None:
            self.words = (icon, text, safe)
            return None
        row = self.steps.row(self.row["tool"], icon, text, state=state,
                             safe=safe_words(safe, text, self.finished or default_words(self.row["tool"])), why=why)
        self.inner.append(row)
        return row

    def running(self, text, safe=None):
        """New words for it while it runs ("Rendering the motion film: waiting in the queue, number 2"). A user keeps
        reading the words they had unless these are marked SAFE."""
        if self.open:
            self.row.update(text=short(text), safe=short(safe_words(safe, text, self.row.get("safe"))))
            self.steps.send(self.row)

    def child(self, kind, icon, text, safe=None):
        """Work inside this step, as a step of its own (a review, a render)."""
        row = self.steps.row(kind, icon, text, state="running", safe=safe)
        made = Step(self.steps, row, parent=self)
        self.inner.append(made)
        return made

    def finish(self, state, why=None, raw=None, text=None, safe=None, icon=None):
        if not self.open:
            return
        self.open = False
        if state == "done":
            found_icon, found_text, found_safe = self.words or (None, text or self.finished, safe if text else SAFE)
            found_text = found_text or self.row["text"]
            self.steps.end(self.row, "done", found_text, safe_words(found_safe, found_text, self.finished or WORKED_ON_IT),
                           icon=found_icon or icon)
        elif state == "failed":
            label = self.row["text"]
            why = why if why in REASONS else "other"
            self.steps.end(self.row, "failed", text or "{}: {}".format(label, " ".join(str(raw or REASONS[why]).split())),
                           safe or "{}: {}".format(self.row.get("safe") or label, REASONS[why]), why=why)
        else:
            self.steps.end(self.row, "stopped")
        for inner in self.inner:   # work inside it still running ends with it
            if isinstance(inner, Step) and inner.open:
                inner.finish("done" if state == "done" else "stopped" if state == "stopped" else "failed", why=why)
        if state == "done" and self.parent is None:
            for inner in self.inner:
                found = inner.row if isinstance(inner, Step) else inner
                if found.get("state") == "done":
                    self.steps.said.append(found["text"])
            self.steps.said.append(self.row["text"])


class Steps:
    """The steps of one turn: its log (the list the plan's "activity" is), what is waiting to be sent, and the clock."""

    def __init__(self, log, started=None):
        self.log = log
        self.started = time.monotonic() if started is None else started
        self.began = {}      # row id -> when it started (monotonic)
        self.waiting = []    # events not sent yet
        self.wake = asyncio.Event()
        self.count = 0
        self.left = 0        # rows left out of the log (MAX_ROWS)
        self.thinking = None
        self.asking = False  # the model is being asked
        self.running = 0     # the tools running now
        self.said = []       # the finished work of the tools (claude_takeover.continuing)
        self.calls = 0       # the tool calls of the model's answer being asked (guard_tool_calls)
        self.searches = {}   # a web search's call id -> its row, while it runs
        self.searched = 0    # the web searches seen as they happened
        self.compacting = False   # the studio compacts the session itself: that has its own row
        self.draft, self.drafted = None, 0.0   # the reply as it is being written, not sent yet; when one was last sent
        self.drafting = False   # a reply is shown as written: a step that starts after it takes it away (draft "")
        self.asked = ""      # the user's message: its drafts are cleaned of cost talk unless it asks the cost (take)

    # ------------------------------------------------------------ rows

    def _at(self):
        return round(time.monotonic() - self.started, 1)

    def send(self, row):
        self.waiting.append(dict(row))
        self.wake.set()

    def take(self):
        """The events waiting to be sent, in order."""
        found, self.waiting = self.waiting, []
        if self.draft is not None:   # shown only: it is no row, and never in the log
            from .agent import no_costs_draft   # (agent builds on this module) no cost talk the user didn't ask about
            found.append({"type": "draft", "text": no_costs_draft(self.draft, self.asked)})
            self.draft, self.drafted = None, time.monotonic()
        self.wake.clear()
        return found

    def row(self, kind, icon, text, state="done", safe=None, why=None, send=True):
        """A new row. Returns it (the log's own dict: it is updated in place). safe: SAFE (its text is a user's too),
        the words a user reads, or None: its tool's finished words, or WORKED_ON_IT (steps.safe_words)."""
        self.count += 1
        made = {"type": "activity", "id": "s{}".format(self.count), "tool": str(kind or "note"), "state": state,
                "icon": icon, "text": short(text), "safe": short(safe_words(safe, text, default_words(kind))),
                "at": self._at(), "seconds": 0}
        if why:
            made["why"] = why
        if isinstance(safe, Quiet):
            made["quiet"] = True
        self.began[made["id"]] = time.monotonic()
        if state == "running" and self.drafting:   # work again after a reply was written (it was sent back): the steps show
            self.draft, self.drafting = "", False
        self.log.append(made)
        self._trim()
        if send:
            self.send(made)
        return made

    def end(self, row, state, text=None, safe=None, icon=None, why=None):
        row["state"] = state
        row["seconds"] = round(time.monotonic() - self.began.get(row["id"], time.monotonic()), 1)
        if text is not None:
            row["text"] = short(text)
        if safe is not None:
            row["safe"] = short(safe_words(safe, row["text"], row.get("safe")))
            if isinstance(safe, Quiet):
                row["quiet"] = True
        if icon:
            row["icon"] = icon
        if why:
            row["why"] = why
        self.send(row)

    def drop(self, row):
        if row in self.log:
            self.log.remove(row)
        self.waiting.append({"type": "activity", "id": row["id"], "gone": True})
        self.wake.set()

    def _trim(self):
        rows = [e for e in self.log if e.get("type") == "activity" and e.get("id") != "left"]
        while len(rows) > MAX_ROWS - 1:
            oldest = next((e for e in rows if e.get("state") != "running"), None)
            if oldest is None:
                return
            rows.remove(oldest)
            self.log.remove(oldest)
            self.left += 1
        if self.left:
            head = next((e for e in self.log if e.get("id") == "left"), None)
            words = "{} earlier step{} not shown".format(self.left, " is" if self.left == 1 else "s are")
            if head is None:
                head = {"type": "activity", "id": "left", "tool": "left_out", "state": "done", "icon": "skip", "at": 0, "seconds": 0}
                self.log.insert(0, head)
            head.update(text=words, safe=words)
            self.send(head)

    def stop_all(self):
        """Every row still running ends as stopped (a Stop, an error, the end of the turn)."""
        self.asking = False
        if self.thinking is not None:
            self._unthink()
        for row in self.log:
            if row.get("type") == "activity" and row.get("state") == "running":
                self.end(row, "stopped")

    # ------------------------------------------------------------ thinking

    def thinking_on(self):
        """The model is being asked: while no tool runs, it thinks."""
        self.asking, self.calls = True, 0
        self._think()

    def thinking_off(self):
        self.asking = False
        self._end_searches()
        self._unthink()

    def _think(self):
        if self.asking and not self.running and not self.searches and self.thinking is None:
            self.thinking = self.row("thinking", "bulb", "Thinking", state="running", safe=SAFE)

    def _unthink(self):
        row, self.thinking = self.thinking, None
        if row is None:
            return
        took = time.monotonic() - self.began.get(row["id"], time.monotonic())
        if took >= THOUGHT_KEPT:
            self.end(row, "done", "Thought for " + clock(took), SAFE)
        else:
            self.drop(row)

    # ------------------------------------------------------------ Claude Code's own work (claude.STEPS)

    def heard(self, kind, name, data=None):
        """What Claude Code does by itself, told as it happens (claude._told): a web search, a compaction, and the
        reply as it is written ("draft": at most one every drafts.EVERY seconds; the rest goes with the next)."""
        if kind == "draft":
            self.draft, self.drafting = name, bool(name)
            if time.monotonic() - self.drafted >= drafts.EVERY:
                self.wake.set()
            return
        from .claude import WEB_TOOLS
        data = data if isinstance(data, dict) else {}
        if kind == "tool_call" and name in WEB_TOOLS:
            self._unthink()
            self.calls += 1
            asked = (data.get("input") or {}).get("query") if isinstance(data.get("input"), dict) else ""
            words = " for “{}”".format(" ".join(str(asked).split())[:80]) if asked else ""
            row = self.row("search", "search", "Searching the web" + words, state="running", safe=SAFE)
            self.searches[str(data.get("id") or row["id"])] = (row, "Searched the web" + words)
            self.searched += 1
            return
        if kind == "tool_result" and str(data.get("id")) in self.searches:
            row, done = self.searches.pop(str(data.get("id")))
            if data.get("error"):
                self.end(row, "failed", "{}: {}".format(row["text"], REASONS["other"]), SAFE, why="other")
            else:
                self.end(row, "done", done, SAFE)
            self._think()
            return
        if kind == "compact":
            if not self.compacting:   # Claude Code compacted by itself, in the middle of the turn
                self.row("compact", "book", TIDIED, safe=SAFE)
            return
        if kind in ("text", "thinking", "tool_call") and self.searches:   # the model moved on: its searches are over
            self._end_searches()
            self._think()

    def _end_searches(self):
        for row, done in self.searches.values():
            self.end(row, "done", done, SAFE)
        self.searches = {}

    # ------------------------------------------------------------ the tools

    def wrap(self, tools, most, seconds=guardrails.tool_seconds):
        """The tools dict with every tool a step: started with its running words, ended with its finished words (or
        failed, or stopped), within the call limit (`most` calls an answer, refused before the tool starts) and its
        time (seconds(name), cancelled after it)."""
        return {name: self._wrapped(name, tool, most, seconds) for name, tool in tools.items()}

    def _wrapped(self, name, tool, most, seconds):
        async def run(call):
            self.calls += 1
            icon, running, finished = words_of(name, call)
            problem = guardrails.tool_call_problem(self.calls, most)
            if problem:   # refused before it starts
                self.row(name, icon, "{}: {}".format(running, problem), state="failed",
                         safe="{}: {}".format(running, REASONS["limit"]), why="limit")
                return problem
            self._unthink()
            self.running += 1
            step = Step(self, self.row(name, icon, running, state="running", safe=SAFE), finished)
            context = contextvars.copy_context()
            context.run(CURRENT.set, step)
            task = asyncio.get_running_loop().create_task(tool(call), context=context)
            try:
                result = await asyncio.wait_for(task, seconds(name))
            except TimeoutError:
                said = guardrails.timed_out(name)
                self._ended(step, "failed", why="time", raw=said)
                return said
            except asyncio.CancelledError:
                self._ended(step, "stopped")
                raise
            except Exception as error:
                self._ended(step, "failed", why="other", raw=str(error) or type(error).__name__)
                raise
            if getattr(result, "failed", False):
                self._ended(step, "failed", why=getattr(result, "why", "other"), raw=str(result))
            else:
                self._ended(step, "done")
            return result
        run.own_limits = True   # claude._handlers: guardrails.run_tool leaves the limits to it
        run.__name__ = name
        return run

    def _ended(self, step, state, **how):
        step.finish(state, **how)
        self.running = max(0, self.running - 1)
        self._think()


def note(steps, icon, text, safe=None, state="done", why=None, kind="note"):
    """A row of the turn's work: inside a tool, its finished words (or a row of its own after them); outside one, a
    row of its own, finished."""
    step = CURRENT.get()
    if step is not None and step.steps is steps and step.open:
        return step.note(icon, text, safe, state, why)
    return steps.row(kind, icon, text, state=state, safe=safe, why=why)


def current(steps):
    """The step of the tool running here, or None."""
    step = CURRENT.get()
    return step if step is not None and step.steps is steps and step.open else None

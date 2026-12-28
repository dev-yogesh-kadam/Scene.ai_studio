"""The agent's reply as it is being written, for the chat to show word by word before the turn ends.

Claude answers a turn in the plan's shape (agent.reply_format): one JSON object, written as the input of Claude Code's
StructuredOutput tool and streamed a few characters at a time. Reply reads that text as it comes and gives the words of
its top-level "reply" so far, and nothing else of it: never the thought, a step's prompt or the notes.

A draft is only shown, never kept: the plan line that ends the turn carries the reply that counts. Each reader is sent
it through their own filter (internals.Reader.draft), as they are the finished reply."""

import json
import re

TOOL = "StructuredOutput"   # Claude Code's tool for an answer in a shape (--json-schema)
EVERY = 0.15                # seconds between two drafts sent (steps.Steps.heard)
# What the end of a draft may hold half of: a [[item:12]] mark, or the "[from memory: ...]" line (recall.USED).
OPEN_MARK = re.compile(r"\n?[ \t]*\[[^\]\n]*\]?\Z")
MARK = re.compile(r"\[\[(?:show:)?(?:item|asset):\d+\]\]|(?<![\w:\[])asset_id:\d*")
MEMORY = re.compile(r"\n?[ \t]*\[from memory:[^\]]*\]?\s*\Z", re.IGNORECASE)


class Reply:
    """Reads one answer's JSON as it is written: feed(piece) returns whether the reply grew; text() is it so far."""

    def __init__(self):
        self.depth, self.string, self.escaped = 0, False, False
        self.key, self.value, self.word, self.raw = "", False, [], []
        self.reading = False   # inside the top-level "reply"
        self.done = False

    def feed(self, piece):
        before = len(self.raw)
        for char in piece:
            if self.done:
                break
            if self.string:
                self._in_string(char)
            elif char == '"':
                self.string, self.word = True, []
                self.reading = self.depth == 1 and self.value and self.key == "reply"
            elif char in "{[":
                self.depth += 1
            elif char in "}]":
                self.depth -= 1
            elif self.depth == 1 and char == ":":
                self.value = True
            elif self.depth == 1 and char == ",":
                self.value = False
        return len(self.raw) > before

    def _in_string(self, char):
        if not self.escaped and char == '"':
            self.string = False
            if self.reading:
                self.reading, self.done = False, True
            elif self.depth == 1 and not self.value:
                self.key = "".join(self.word)
            return
        self.escaped = char == "\\" and not self.escaped
        if self.reading:
            self.raw.append(char)
        elif self.depth == 1 and not self.value:
            self.word.append(char)

    def text(self):
        raw = "".join(self.raw)
        for cut in range(0, 13):   # an escape cut in half (\, \u00, half of a surrogate pair) waits for its rest
            try:
                found = json.loads('"' + raw[:len(raw) - cut] + '"', strict=False)
                found.encode("utf-8")
                return found
            except ValueError:
                if cut >= len(raw):
                    break
        return ""


class Listener:
    """The drafts of one turn: heard(event) takes a stream event of Claude Code's and returns the reply so far when it
    grew, else None. An answer written again (sent back to be fixed) starts afresh: "" as it starts, so the reply
    that was sent back is no longer shown while the new one is worked out."""

    def __init__(self):
        self.reply, self.index = None, None

    def heard(self, event):
        kind = event.get("type")
        if kind == "content_block_start":
            block = event.get("content_block") or {}
            if block.get("type") == "tool_use" and block.get("name") == TOOL:
                self.reply, self.index = Reply(), event.get("index")
                return ""
        elif kind == "content_block_stop" and event.get("index") == self.index:
            self.reply, self.index = None, None
        elif kind == "content_block_delta" and self.reply is not None and event.get("index") == self.index:
            piece = (event.get("delta") or {}).get("partial_json")
            if isinstance(piece, str) and self.reply.feed(piece):
                return self.reply.text()
        return None


def tidy(text):
    """A draft without the marks the finished reply turns into pictures or chips, whole or half written."""
    text = MEMORY.sub("", str(text or ""))
    text = MARK.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", OPEN_MARK.sub("", text)).strip()

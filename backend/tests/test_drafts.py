"""The agent's reply shown as it is written (drafts.py): read from the answer's JSON a few characters at a time, sent
to the chat through each reader's filter, and never kept."""

import asyncio
import json

import claude_agent_sdk as sdk
import pytest

from scene import claude, claude_policy, drafts, internals, skills, steps, turns
from test_claude_sdk import brain, fake_sdk, init, result   # noqa: F401 (a fixture)

ANSWER = {"thought": 'The user says "reply": "no".', "concept": {"reply": "not this one"},
          "reply": 'Here is "Mira" \\ on the beach.\nTwo lines, हिन्दी and \U0001f3ac.',
          "steps": [{"name": "Shot", "prompt": "secret prompt", "reply": "nor this"}], "direction": "notes"}


def fed(text, size):
    reply, seen = drafts.Reply(), []
    for at in range(0, len(text), size):
        if reply.feed(text[at:at + size]):
            seen.append(reply.text())
    return seen


@pytest.mark.parametrize("ascii_only", [True, False])
@pytest.mark.parametrize("size", [1, 2, 7, 5000])
def test_only_the_reply_is_read_and_it_only_grows(size, ascii_only):
    seen = fed(json.dumps(ANSWER, ensure_ascii=ascii_only), size)
    assert seen[-1] == ANSWER["reply"]
    assert all(ANSWER["reply"].startswith(part) for part in seen)


def test_an_answer_without_a_reply_or_cut_short_gives_nothing_wrong():
    assert fed(json.dumps({"thought": "reply", "steps": ["reply", {"reply": "x"}]}), 3) == []
    assert fed('{"thought": "a", "reply": "Hel', 4)[-1] == "Hel"


def test_marks_whole_or_half_written_are_not_shown():
    assert drafts.tidy("Here is [[item:12]] now") == "Here is now"
    for half in ("Here is [", "Here is [[it", "Here is [[item:12", "Here is [[item:12]", "Here is\n[from memory: pref.fr",
                 "Here is\n[from memory: pref.framing]"):
        assert drafts.tidy(half) == "Here is", half
    assert drafts.tidy("A [link] in words") == "A [link] in words"


def test_a_copied_skill_line_never_shows_past_the_filters_own_limit(monkeypatch):
    line = "Always open on a wide shot of the place before you cut to the face of the person who speaks."
    monkeypatch.setattr(internals, "_studio", lambda: skills._plain(line))
    reader = internals.Reader({"id": 1, "role": "user"})
    whole = "Sure.\n" + line
    for end in range(1, len(whole) + 1):
        shown = reader.view({"type": "draft", "text": whole[:end]})["text"]
        assert line[:skills.COPIED_CHARS + 1] not in shown
    # the line, once whole and followed by another, is left out with the note (while it is the last line, it waits)
    assert skills.LEFT_OUT in reader.view({"type": "draft", "text": whole + "\nNext"})["text"]


def test_a_colleague_reads_whole_lines_with_a_private_skill_unnamed():
    reader = internals.Reader({"id": 2, "role": "user"}, owner_id=1, private=("Monsoon Method",))
    text = "I used “Monsoon Method” here.\nNext line"
    for end in range(len(text) + 1):
        assert "Monsoon" not in reader.view({"type": "draft", "text": text[:end]})["text"]
    assert reader.view({"type": "draft", "text": text})["text"] == "I used a private skill here."


def test_a_turn_keeps_only_the_latest_draft():
    turn = turns.Turn("t" * 10, 1, 1, "main")
    for n in range(50):
        turn.add({"type": "draft", "text": "x" * n})
    assert [e["text"] for e in turn.events if e] == ["x" * 49]


def test_drafts_are_spaced_and_never_in_the_log():
    log = []
    tracker = steps.Steps(log)
    tracker.heard("draft", "Hel")
    assert tracker.wake.is_set() and tracker.take() == [{"type": "draft", "text": "Hel"}]
    tracker.heard("draft", "Hello")
    assert not tracker.wake.is_set()   # too soon: it goes with the next look
    assert tracker.take() == [{"type": "draft", "text": "Hello"}] and tracker.take() == [] and log == []


def event(kind, parent=None, **fields):
    return sdk.StreamEvent(uuid="u", session_id="s-1", event={"type": kind, **fields}, parent_tool_use_id=parent)


def written(answer, index=1, name=drafts.TOOL):
    text = json.dumps(answer)
    return [event("content_block_start", index=index, content_block={"type": "tool_use", "name": name}),
            *(event("content_block_delta", index=index, delta={"type": "input_json_delta", "partial_json": text[at:at + 9]})
              for at in range(0, len(text), 9)),
            event("content_block_stop", index=index)]


def test_the_live_session_tells_the_reply_and_nothing_else(fake_sdk):
    made, scripts = fake_sdk
    answer = {"thought": "Hidden thought.", "reply": "A dog on the beach.", "steps": []}
    scripts.append([init("s-1"), *written({"reply": "a tool's own input"}, name="mcp__studio__find_assets"), *written(answer),
                    result(answer)])
    heard, kept = [], []

    async def ask():
        claude.STEPS.set(lambda kind, text, data: heard.append((kind, text)))
        s, name = brain()._service_of("claude/sonnet")
        return await claude.converse(s, name, "Rules", "A dog", {"type": "object"},
                                     {"key": "tab-1", "id": None, "record": lambda *a: kept.append(a)}, {}, {}, "finish", 5)
    got = asyncio.run(ask())
    said = [text for kind, text in heard if kind == "draft"]
    assert json.loads(got[0]) == answer and said[-1] == "A dog on the beach."
    assert all("A dog on the beach.".startswith(text) for text in said)
    assert kept == [] and made[0].options.include_partial_messages is True


def test_the_flag_the_sdk_adds_is_let_through():
    options = sdk.ClaudeAgentOptions(cli_path="claude", include_partial_messages=True)
    args, _ = claude.sdk_arguments(options)
    assert "--include-partial-messages" in args and claude_policy.FLAGS["--include-partial-messages"] == claude_policy.BOOL


def test_an_answer_sent_back_to_be_fixed_is_drafted_afresh_and_the_fixed_reply_is_the_last(fake_sdk):
    made, scripts = fake_sdk
    first = {"thought": "", "reply": "Two shots of the beach, the second one long.", "steps": []}
    fixed = {"thought": "", "reply": "One shot.", "steps": []}
    scripts.append([init("s-1"), *written(first), result(first)])
    scripts.append([*written(fixed), result(fixed)])
    heard, hints = [], []

    async def finishing(answer):   # the first answer goes back once, as a plan with a step that cannot run would
        hints.append(answer["reply"])
        return "Put it right." if len(hints) == 1 else None

    async def go():
        claude.STEPS.set(lambda kind, text, data: heard.append(text) if kind == "draft" else None)
        return await brain().ask_with_tools("You plan.", "A beach", ["w"], {}, finishing, model="claude/sonnet",
                                            thread={"key": "1:tab:0", "id": None})
    got = asyncio.run(go())
    assert got["reply"] == "One shot." and heard[-1] == "One shot."
    at = heard.index(first["reply"])   # the first answer was drafted whole, then the fixed one from its start
    assert all("One shot.".startswith(text) for text in heard[at + 1:]) and len(made[0].sent) == 2


def test_a_new_answer_takes_the_old_draft_away_as_it_starts():
    listener = drafts.Listener()

    def heard(e):
        return listener.heard(e.event)
    first = [heard(e) for e in written({"reply": "Two shots."})]
    assert first[0] == "" and first[-2] == "Two shots."   # "" as the answer starts: no draft before its words
    again = [heard(e) for e in written({"reply": "One."})]
    assert again[0] == "" and again[-2] == "One."   # sent back to be fixed: the rejected reply goes at once
    assert heard(event("content_block_start", index=2, content_block={"type": "tool_use", "name": "mcp__studio__x"})) is None


def test_a_step_that_starts_after_a_draft_takes_it_away_so_the_work_shows_again():
    tracker = steps.Steps([])
    assert tracker.row("look", "search", "Looked up", state="running") and tracker.take()[-1]["type"] == "activity"
    tracker.heard("draft", "These three shots")
    assert tracker.take()[-1] == {"type": "draft", "text": "These three shots"}
    tracker.row("plan", "check", "Checked", state="done")   # a finished row (the studio's own notes) leaves it
    assert all(e["type"] == "activity" for e in tracker.take())
    tracker.row("find", "search", "Finding the workflow", state="running")   # work again (the answer was sent back)
    sent = tracker.take()
    assert sent[0]["type"] == "activity" and sent[-1] == {"type": "draft", "text": ""}
    tracker.row("find", "search", "Again", state="running")
    assert all(e["type"] == "activity" for e in tracker.take())   # once only


def test_the_start_of_a_line_copied_from_a_skill_is_never_shown_to_the_owner(monkeypatch):
    line = "Always open on a wide shot of the place before you cut to the face of the person who speaks."
    monkeypatch.setattr(internals, "_studio", lambda: skills._plain(line))
    reader = internals.Reader({"id": 1, "role": "user"})
    whole = "Sure.\n" + line + "\nA dog runs on the beach."
    seen = [reader.view({"type": "draft", "text": whole[:end]})["text"] for end in range(1, len(whole) + 1)]
    assert not any("Always" in text for text in seen)
    assert seen[len("Sure.\nAl")] == "Sure." and "A dog runs on the beach." in seen[-1] and skills.LEFT_OUT in seen[-1]
    assert any("A dog runs" in text and "beach" not in text for text in seen)   # a line of its own grows word by word
    admin = internals.Reader({"id": 1, "role": "admin"})
    assert "Always open" in admin.view({"type": "draft", "text": "Sure.\nAlways open"})["text"]   # who sees the workings

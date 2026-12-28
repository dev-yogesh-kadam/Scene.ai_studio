"""What a user is shown of the agent's workings (internals.py): as they are for an admin or an Insider, in plain words
for everyone else."""

import asyncio

from scene import internals, staff


def test_an_admin_and_an_insider_see_the_workings_and_a_user_does_not():
    assert internals.shown_to({"role": "admin"}) and internals.shown_to({"role": "insider"})
    assert not internals.shown_to({"role": "user"}) and not internals.shown_to({"role": "support"}) and not internals.shown_to(None)
    assert "internals" in staff.AREAS and staff.sees("insider", "internals") and not staff.sees("finance", "internals")


def test_the_rows_of_work_say_no_session_or_tokens_and_keep_skill_and_neuralcore_names():
    titles = internals._titles()
    rows = [{"type": "activity", "icon": "skill", "text": "Read the skill “Script to Video”"},
            {"type": "activity", "icon": "skill", "text": "Carried on with “Script to Video”, the skill of this run"},
            {"type": "activity", "icon": "book", "text": "Opened NeuralCore: 1 entry"},
            {"type": "activity", "icon": "book", "text": "Went on with this conversation's Claude session: sent only what is new"},
            {"type": "activity", "icon": "plan", "text": "Checked and priced 8 steps"},
            {"type": "activity", "icon": "info", "text": "Read 70,357 tokens (67,123 from the cache) and wrote 6,887"},
            {"type": "thought", "text": "The script-to-video skill wants the sheets first; a short film needs a director's eye."}]
    shown = internals.plain_log(rows, titles)
    texts = [r["text"] for r in shown]
    # Task 7: the same rows for everyone (none merged or left out); skill names and NeuralCore stay; the session and the
    # tokens do not.
    assert texts[:5] == ["Read the skill “Script to Video”", "Carried on with “Script to Video”, the skill of this run",
                         "Opened NeuralCore: 1 entry", "Picked up the conversation", "Checked and priced 8 steps"]
    assert not any("token" in t or "Claude" in t for t in texts)
    # The thought written out is not a user's to read (Task 7): only how long it took.
    assert texts[5] == "" and len(texts) == 6


def test_a_plan_streamed_to_a_user_is_in_plain_words_and_to_an_admin_as_it_is():
    async def events():
        yield {"type": "activity", "icon": "skill", "text": "Read the skill “Script to Video”"}
        yield {"type": "activity", "icon": "skill", "text": "Loaded the skill “Script to Video”"}
        yield {"type": "plan", "reply": "Done.", "thought": "", "activity": [{"type": "activity", "icon": "info", "text": "Read 9 tokens"}]}

    async def collect(user):
        return [e async for e in internals.for_user(events(), user)]

    plain = asyncio.run(collect({"role": "user"}))
    assert [e.get("text") for e in plain[:-1]] == ["Read the skill “Script to Video”", "Loaded the skill “Script to Video”"]
    assert plain[-1]["activity"] == []
    whole = asyncio.run(collect({"role": "admin"}))
    assert whole[0]["text"] == "Read the skill “Script to Video”" and whole[-1]["activity"][0]["text"] == "Read 9 tokens"

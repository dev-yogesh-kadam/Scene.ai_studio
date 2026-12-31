"""The agent's list of every model offered to the user (agent.models_overview): to answer from, never to switch by."""

from scene import agent


def test_assistant_titles_as_the_picker_says_them():
    assert agent.assistant_title("claude/claude-opus-5-5") == "Opus 5.5"
    assert agent.assistant_title("claude/claude-sonnet-4-5-20250929") == "Sonnet 4.5"
    assert agent.assistant_title("chatgpt/gpt-6.3-astra") == "gpt-6.3-astra (ChatGPT)"


def test_every_kind_is_listed_with_the_chat_models():
    note = agent.models_overview(
        ["claude/claude-opus-5-5", "claude/claude-sonnet-5", "chatgpt/gpt-6-sol"], "claude/claude-opus-5-5",
        [{"title": "FastH3", "group": "video"}, {"title": "MiniMax H3", "group": "video", "default": True},
         {"title": "FLUX.2 dev", "group": "image"}, {"title": "MiniMax Music 3", "group": "music"},
         {"title": "ElevenLabs Voice", "group": "voice"}, {"title": "ElevenLabs Sound Effects", "group": "sound"},
         {"title": "RelayVSR", "group": "upscale"}])
    assert "this chat runs on Opus 5.5): Opus 5.5, Sonnet 5, gpt-6-sol (ChatGPT)" in note
    assert "- Video: MiniMax H3 (default), FastH3" in note   # the default first
    for line in ("- Image: FLUX.2 dev", "- Music: MiniMax Music 3", "- Voice: ElevenLabs Voice",
                 "- Sound effects: ElevenLabs Sound Effects", "- Upscaler: RelayVSR"):
        assert line in note


def test_the_list_changes_no_model():
    note = agent.models_overview(["claude/claude-opus-5-5"], "claude/claude-opus-5-5", [{"title": "FastH3", "group": "video"}])
    assert "look at only" in note
    assert "never switch a model" in note and "unless the user asks" in note
    assert "model picker" in note


def test_paid_models_by_family_and_no_chatgpt_when_off():
    note = agent.models_overview(
        ["claude/claude-opus-5-5"], "claude/claude-opus-5-5",
        [{"title": "Seedance 2.6", "group": "video", "paid": True},
         {"title": "Seedance 2.6 Flash", "group": "video", "paid": True}, {"title": "Veo 3.1", "group": "video", "paid": True}])
    assert "- Video: paid: Seedance (2), Veo" in note
    assert "ChatGPT" not in note


def test_nothing_offered_says_nothing():
    assert agent.models_overview([], "", []) == ""


def test_locked_models_are_shown_marked_and_never_to_be_used():
    note = agent.models_overview(
        ["claude/claude-opus-5-5"], "claude/claude-opus-5-5",
        [{"title": "MiniMax H3", "group": "video", "default": True},
         {"title": "Seedance 2.6", "group": "video", "paid": True, "locked": True},
         {"title": "Nano Banana Pro", "group": "image", "paid": True, "locked": True}])
    assert "- Video: MiniMax H3 (default); LOCKED: Seedance 2.6" in note
    assert "- Image: LOCKED: Nano Banana Pro" in note
    assert "paid:" not in note   # a locked paid model is said as locked only
    assert "never plan a step on it" in note and "locked here" in note and "same kind" in note


def test_hidden_models_leave_the_picker_but_still_run():
    import asyncio

    class GPT:
        async def refresh(self):
            return ["chatgpt/gpt-6.3-astra", "chatgpt/gpt-6-sol"]
    brain = agent.Agent("claude-opus-5-5", services=[{"id": "claude", "cli": "claude", "models": ["claude-opus-5-5", "haiku"],
                                                      "fast": "haiku"}])
    brain.chatgpt, brain.hidden = GPT(), {"haiku", "chatgpt/gpt-6-sol"}
    assert asyncio.run(brain.offered()) == ["claude/claude-opus-5-5", "chatgpt/gpt-6.3-astra"]
    assert brain.helper("claude/claude-opus-5-5") == "claude/haiku"            # the small jobs keep Haiku
    assert asyncio.run(brain.pick_model("claude/haiku")) == "claude/haiku"     # and it still runs when asked for

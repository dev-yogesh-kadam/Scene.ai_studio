"""Task 33 part 2 (30-home-models-bugs-invites.md): one model at a time in each kind a chat is pinned to. The server
does the same as the page (api/workspace.py, chat_pins): of two pins of one kind, whatever a page sends, the last one
counts. One image and one video together are fine; a model the user names in the message still works, two to compare."""

from scene.api.workspace import one_pin_per_kind
from test_agent_conversation import STEP
from test_agent_shots import hosted
import pytest

from test_api import register

# since 0039 the agent works only in a project: the person's Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")


def chosen_line(plan):
    return next((e["text"] for e in plan["activity"] if e.get("text", "").startswith("Uses the models chosen for this chat")), "")


def test_the_last_pin_of_each_kind_counts():
    assert one_pin_per_kind([]) == []
    assert one_pin_per_kind(["video/@a", "video/@b"]) == ["video/@b"]
    # an older chat with four pins: the last of each kind, in the order chosen
    assert one_pin_per_kind(["video/@a", "image/@x", "video/@b", "image/@y"]) == ["video/@b", "image/@y"]
    assert one_pin_per_kind(["video/@a", "image/@x", "video/@b", "video/@a"]) == ["image/@x", "video/@a"]
    assert one_pin_per_kind(["audio/@s", "upscaler/@u", "upscaler/@v"]) == ["audio/@s", "upscaler/@v"]
    assert one_pin_per_kind(["image/@x", "video/@a"]) == ["image/@x", "video/@a"]   # an image and a video together


def test_two_pins_of_one_kind_sent_straight_to_the_server_use_the_last(client, monkeypatch):
    register(client)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "One.", "steps": [dict(STEP, workflow="video/@seedance_2_5")]})
    plan = client.post("/api/agent/plan", json={"instruction": "a dog running",
                                                 "workflows": ["video/@seedance_2_5", "video/@kling_4_0"]}).json()
    assert chosen_line(plan) == "Uses the models chosen for this chat: Kling 4.0"
    assert plan["steps"][0]["settings"]["workflow"] == "video/@kling_4_0"   # the first one is not offered: the last pin is
    # with an image too: one of each
    plan = client.post("/api/agent/plan", json={"instruction": "a dog running", "workflows": [
        "image/@seedream_5", "video/@kling_4_0", "image/@nano_banana_pro", "video/@seedance_2_5"]}).json()
    assert chosen_line(plan) == "Uses the models chosen for this chat: Nano Banana Pro, Seedance 2.5"


def test_two_models_named_in_the_message_still_work_with_one_pinned(client, monkeypatch):
    register(client)
    seen = hosted(monkeypatch, client, {"tool": "finish", "reply": "Two to compare.", "steps": [
        dict(STEP, workflow="video/@seedance_2_5"), dict(STEP, workflow="video/@kling_4_0")]})
    plan = client.post("/api/agent/plan", json={"instruction": "compare Seedance 2.5 and Kling 4.0 on a dog running",
                                                 "workflows": ["video/@kling_4_0"]}).json()
    assert [s["settings"]["workflow"] for s in plan["steps"]] == ["video/@seedance_2_5", "video/@kling_4_0"]
    offered = str(seen[0])
    assert "video/@seedance_2_5" in offered and "video/@kling_4_0" in offered

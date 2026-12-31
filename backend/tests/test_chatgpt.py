import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from scene import agent, chatgpt
from test_api import console, register


def test_device_login_model_discovery_and_message(monkeypatch, tmp_path):
    calls = []

    class Fake:
        async def call(self, method, params):
            calls.append((method, params))
            if method == "account/login/start":
                return {"verificationUrl": "https://auth.openai.com/codex/device", "userCode": "TEST-CODE"}
            if method == "account/read":
                return {"account": {"type": "chatgpt"}}
            if method == "model/list":
                return {"data": [{"model": "gpt-test"}, {"model": "hidden", "hidden": True}]}
            if method == "thread/start":
                assert params["sandbox"] == "read-only" and params["approvalPolicy"] == "never"
                return {"model": "gpt-test", "thread": {"id": "demo"}}
            if method == "account/logout":
                (tmp_path / "auth.json").unlink()
            return {}

        async def read(self):
            if calls[-1][0] == "account/login/start":
                (tmp_path / "auth.json").touch()
                return {"method": "account/login/completed", "params": {"success": True}}
            if calls[-1][0] == "turn/start":
                calls.append(("answer", {}))
                return {"method": "item/completed", "params": {"item": {"type": "agentMessage",
                        "text": json.dumps({"reply": "Studio answer", "steps": []})}}}
            return {"method": "turn/completed", "params": {"turn": {"status": "completed"}}}

    @asynccontextmanager
    async def fake(home):
        assert home == tmp_path.resolve()
        yield Fake(), str(tmp_path)

    monkeypatch.setattr(chatgpt, "server", fake)

    async def run():
        brain = agent.Agent()
        c = brain.chatgpt = chatgpt.Connection(tmp_path)
        assert (await c.manage("login"))["code"] == "TEST-CODE"
        await c.pending
        assert await brain.models() == ["chatgpt/gpt-test"]
        result = await brain.ask_with_tools("system", "hi", [], {}, model="chatgpt/gpt-test")
        assert result["reply"] == "Studio answer" and result["model"] == "chatgpt/gpt-test"
        await c.manage("logout")
        assert not await c.refresh()
        with pytest.raises(agent.AgentError):
            await brain.pick_model("chatgpt/gpt-test")
    asyncio.run(run())


@pytest.mark.usefixtures("in_quick")
def test_chatgpt_in_studio_model_picker_and_prices(client, monkeypatch):
    register(client)
    state = client.app.state
    model = "chatgpt/gpt-test"

    async def refresh(force=False):
        return [model]

    async def ask(name, messages, schema, images, timeout):
        assert name == model
        return '{"reply":"Studio answer","steps":[]}', {"prompt": 10, "answer": 3}

    monkeypatch.setattr(state.agent.chatgpt, "refresh", refresh)
    monkeypatch.setattr(state.agent.chatgpt, "ask", ask)
    monkeypatch.setattr(state.agent.chatgpt, "info", {model: {"about": "Our most capable model.", "context": "272K",
                                                              "levels": ["low", "high"], "default": "low"}})
    seen = client.get("/api/agent/status").json()
    assert model in seen["models"]
    assert seen["efforts"][model] == {"levels": ["low", "high"], "default": "low"}
    assert seen["details"][model] == {"about": "Our most capable model.", "context": "272K"}
    body = {"instruction": "hi", "run": "tab1", "model": model}
    unpriced = client.post("/api/agent/plan", json=body)
    assert unpriced.status_code == 400 and "no price" in unpriced.text
    state.credits.set_llm_price(model, 1)
    response = client.post("/api/agent/plan", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "Studio answer"
    assert console(client).get("/api/admin/chatgpt/status").status_code == 200


def test_a_chatgpt_model_has_its_words_context_and_efforts_and_the_chosen_one_is_sent(monkeypatch, tmp_path):
    (tmp_path / "auth.json").touch()
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": [{"slug": "gpt-test", "context_window": 272000,
                                                                       "max_context_window": 872000}]}))
    started = []

    class Fake:
        async def call(self, method, params):
            if method == "account/read":
                return {"account": {"type": "chatgpt"}}
            if method == "model/list":
                return {"data": [{"model": "gpt-test", "description": "Our most capable model.", "defaultReasoningEffort": "low",
                                  "supportedReasoningEfforts": [{"reasoningEffort": e} for e in
                                                                ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")]}]}
            if method == "thread/start":
                started.append(params)
                return {"model": "gpt-test", "thread": {"id": "demo"}}
            return {}

        async def read(self):
            if not getattr(self, "said", False):
                self.said = True
                return {"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": "{}"}}}
            return {"method": "turn/completed", "params": {"turn": {"status": "completed"}}}

    @asynccontextmanager
    async def fake(home):
        yield Fake(), str(tmp_path)

    monkeypatch.setattr(chatgpt, "server", fake)

    async def run():
        c = chatgpt.Connection(tmp_path)
        await c.refresh()
        assert c.info["chatgpt/gpt-test"] == {"about": "Our most capable model.", "context": "800K", "window": 800000,
                                              "levels": ["low", "medium", "high", "xhigh", "max"], "default": "low"}
        assert c.chosen("chatgpt/gpt-test", "ultra") == "" and c.chosen("chatgpt/gpt-test", "High") == "high"
        await c.ask("chatgpt/gpt-test", [], {})                     # nothing chosen: its own default
        token = chatgpt.EFFORT.set("high")
        try:
            await c.ask("chatgpt/gpt-test", [], {})
        finally:
            chatgpt.EFFORT.reset(token)
        assert started[0]["config"] == {"model_context_window": 800000}
        assert started[1]["config"] == {"model_reasoning_effort": "high", "model_context_window": 800000}
    asyncio.run(run())
    assert chatgpt.context_words(1_000_000) == "1M" and chatgpt.context_words(500000) == "500K" and chatgpt.context_words(None) == ""

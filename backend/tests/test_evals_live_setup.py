"""Task 50: a live eval or check-set run reaches Claude as a request of its user would, with a small model for the
skill pick, and stops before any Claude call when it can't. No Claude is called: the program is never started."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals import run, studio as live_studio  # noqa: E402
from scene import claude  # noqa: E402


def never_started(monkeypatch, seen):
    """Claude Code is never started: the call stops just before, with the account it would have run on."""
    async def run_(args, line, room, timeout, files=None, program=None, account=None):
        seen.append(account)
        raise claude.Failed("not started in a test")
    monkeypatch.setattr(claude, "_run", run_)


def test_work_with_no_chat_runs_for_the_eval_user_and_there_is_a_small_model(tmp_path, monkeypatch):
    seen = []
    with live_studio.studio(tmp_path, live=True) as client:
        never_started(monkeypatch, seen)
        me = client.post("/api/auth/register", json=run.USER).json()
        agent = client.app.state.agent
        # before: a review has no caller, so only an API key would do (runs A and B, 30 Dec)
        with pytest.raises(Exception, match="isn't set up"):
            client.portal.call(agent.review, ["eA=="], ["the result"], "A dog runs.", "image")
        assert seen == []
        assert live_studio.preflight(client, me["id"]) == ""
        live_studio.run_for(client, me["id"])
        with pytest.raises(Exception, match="not started in a test"):
            client.portal.call(agent.review, ["eA=="], ["the result"], "A dog runs.", "image")
        assert len(seen) == 1 and not seen[0].get("refused")   # it reached the program, on a usable account
        assert agent.cheapest(None) and "haiku" in agent.cheapest(None)   # the skill pick's small model


def test_a_live_run_stops_before_any_claude_call_when_it_has_no_small_model(tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(live_studio, "LIVE_MODELS", "claude-sonnet-5-5")   # as runs A and B had it
    monkeypatch.setattr(live_studio, "LIVE_FAST", "")
    never_started(monkeypatch, seen)
    assert run.main(["--live", "--max-tokens", "1000000", "--case", "hi-greeting"]) == 2
    assert seen == [] and "stopped before any Claude call" in capsys.readouterr().out


def test_a_live_case_keeps_the_models_it_was_written_for():
    case = next(c for c in run.load() if c["id"] == "en-twelve-shot-film")
    assert run.pinned_models(case) == ["Video model: video/@seedance_2_5"]
    assert run.tokens_of({"prompt": 44934, "cached": 34930, "written": 10002, "answer": 804}) == 45738   # never counted twice


def test_a_live_case_answers_a_question_card_with_its_defaults_in_one_more_turn(tmp_path, monkeypatch):
    """Run B, case 1: the live agent asked Shape / Style / Resolution with defaults and made no steps. A live case now
    answers with the defaults (as the panel sends a tapped card), and both turns' tokens count. Claude is played: the
    session is the tests' fake converse (conftest.chat_session) over a played agent.chat."""
    import contextlib
    case = next(c for c in run.load() if c["id"] == "en-three-chained-shots")
    planned = case["recorded"][0]
    card = dict(planned, steps=[], reply="Three quick choices first.", claims_making=False,
                questions=[{"text": "Shape", "options": ["Portrait 9:16", "Square"], "default": "Portrait 9:16", "details": []},
                           {"text": "Style", "options": ["Cinematic", "Documentary"], "default": "Cinematic", "details": []},
                           {"text": "Resolution", "options": ["720p", "1080p"], "default": "1080p", "details": []}])
    answers, told = [card, planned], []
    real_studio = live_studio.studio

    @contextlib.contextmanager
    def played_studio(folder, live=False):
        with real_studio(folder, live=live) as client:
            agent = client.app.state.agent
            support = live_studio.test_support()
            monkeypatch.setattr(claude, "converse", support.chat_session(agent))

            async def chat(messages, schema, model=None, thread=None, **_):
                if not (isinstance(schema, dict) and "steps" in (schema.get("properties") or {})):
                    return {}
                told.append(messages[-1]["content"])
                return dict(answers.pop(0), _usage={"prompt": 45_000, "cached": 35_000, "written": 10_000, "answer": 800})
            monkeypatch.setattr(agent, "chat", chat)
            yield client
    monkeypatch.setattr(live_studio, "studio", played_studio)
    monkeypatch.setattr("evals.studio.studio", played_studio)
    result = run.run_case(case, tmp_path, live=True, keep_plan=True)
    assert result["full"]["answered_card"] == "My answers:\n1. Shape — Portrait 9:16\n2. Style — Cinematic\n3. Resolution — 1080p"
    assert any("My answers:" in t for t in told[1:]) and not answers   # the second turn was the defaults
    assert len(result["full"]["steps"]) == 3 and result["ok"], result["checks"]
    assert run.tokens_of(result["tokens"]) == 2 * 45_800   # both turns counted, once each


def test_check_set_runs_only_the_new_cases_and_merges_the_earlier_verdicts(client, monkeypatch, tmp_path):
    import io
    import json
    from evals import check_set
    from test_check_set import a_set, played
    a_set(tmp_path)   # c0, c1 right; c2, c3 faulty
    cases = json.loads((tmp_path / "set.json").read_text(encoding="utf-8"))
    cases[0]["fault"] = "face"           # moved to faults after a run: the check was right
    cases[1]["new"] = True
    (tmp_path / "set.json").write_text(json.dumps(cases), encoding="utf-8")
    earlier = {"results": [{"id": "c0", "kind": "image", "fault": "", "word": "Clear problem", "tokens": 7000, "credits": 1},
                           {"id": "c2", "kind": "image", "fault": "product", "word": "Clear problem", "tokens": 7000, "credits": 1},
                           {"id": "c3", "kind": "image", "fault": "product", "word": "Small issue", "tokens": 7000, "credits": 1}]}
    calls = played(monkeypatch, client)
    out = io.StringIO()
    marks = check_set.run(tmp_path, 10 ** 6, out, only=[c["id"] for c in cases if c.get("new")], merge=earlier)
    assert len(calls) == 1   # only c1 was checked
    assert marks["faults"] == 3 and marks["found"] == 2 and marks["right"] == 1 and marks["wolf"] == 0


async def resolved_kit(client, answer):
    """A recorded answer's "@ref" NeuralCore entries as their ids in this studio (run_case resolves its own copy)."""
    import json
    from scene.db import as_everyone
    with as_everyone():
        rows = await client.app.state.db.aall("SELECT id, filename FROM assets")
    ids = {r["filename"].split("_", 1)[-1].rsplit(".", 1)[0]: r["id"] for r in rows}
    return run.resolved(json.loads(json.dumps(answer)), ids)


def played_live(monkeypatch, plan_for, check=None, usage=True):
    """The live studio (real routes, accounts, skills, preflight) with Claude played: the session is conftest's fake
    converse over agent.chat, which answers by the call's shape. plan_for(text) gives the plan turn's answer."""
    import contextlib
    real_studio = live_studio.studio
    told, checked = [], []
    spend = {"prompt": 45_000, "cached": 35_000, "written": 10_000, "answer": 800} if usage else None

    @contextlib.contextmanager
    def played_studio(folder, live=False):
        with real_studio(folder, live=live) as client:
            agent = client.app.state.agent
            monkeypatch.setattr(claude, "converse", live_studio.test_support().chat_session(agent))

            async def chat(messages, schema, model=None, thread=None, **_):
                props = (schema or {}).get("properties") or {}
                text = messages[-1]["content"] if isinstance(messages[-1]["content"], str) else str(messages[-1]["content"])
                if "steps" in props:
                    told.append(text)
                    answer = await resolved_kit(client, plan_for(text))
                elif "ready" in props:   # the skill's check (agent.preflight): it asks for what the message does not say
                    given = all(w in text for w in ("Shape:", "Style:", "Resolution:"))
                    answer = check or ({"ready": True, "missing": [], "unsupported": [], "adaptation": "", "message": ""} if given else
                                       {"ready": False, "missing": ["the shape", "the style"], "unsupported": [], "adaptation": "",
                                        "message": "Before I start, I need two choices: the shape and the style."})
                    checked.append(given)
                elif "skill" in props:   # the skill pick (agent.pick_skill): a set of pictures, as Run B3a had it
                    answer = {"skill": "image-set"}
                else:
                    answer = {}
                return dict(answer, **({"_usage": {"prompt": 2000, "answer": 50}} if usage and "steps" not in props else {}),
                            **({"_usage": spend} if spend and "steps" in props else {}))
            monkeypatch.setattr(agent, "chat", chat)
            yield client
    monkeypatch.setattr(live_studio, "studio", played_studio)
    monkeypatch.setattr("evals.studio.studio", played_studio)
    return told, checked


def test_the_probe_case_runs_whole_and_reaches_its_steps_with_shape_style_and_resolution_given(tmp_path, monkeypatch):
    """The Supervisor's condition for the live probe: en-product-four-shots through the whole case flow (the real
    studio, its skill pick and check, the plan turn), 0 tokens, the model played: with the shape, the style and the
    resolution given up front it plans; asked without them, it asks in plain words (Run B3a) and makes nothing."""
    case = next(c for c in run.load() if c["id"] == "en-product-four-shots")
    planned = case["recorded"][0]
    asking = dict(planned, steps=[], reply="Before I start, I need two choices:\n- Shape: 1:1, 4:5, 9:16 or 16:9\n- Style",
                  claims_making=False)

    def plan_for(text):
        given = all(w in text for w in ("Shape: 1:1.", "Style: realistic photo.", "Resolution: the lowest the model offers."))
        return planned if given else asking
    told, checked = played_live(monkeypatch, plan_for)
    case = dict(case, ask=dict(case["ask"], instruction="/image-set " + case["ask"]["instruction"]))   # its skill checked too
    result = run.run_case(case, tmp_path, live=True, keep_plan=True)
    assert checked == [True]   # the skill's check was given the choices in the message, and let the turn plan
    assert len(told) == 1 and "Image model: image/@nano_banana_pro" in told[0]
    assert len(result["full"]["steps"]) == 4 and result["ok"], result["checks"]
    assert run.tokens_of(result["tokens"]) >= 45_800   # the plan turn, and the skill's check when one ran


def test_a_live_turn_with_no_token_figures_stops_the_run(tmp_path, monkeypatch, capsys):
    case = next(c for c in run.load() if c["id"] == "en-three-chained-shots")
    played_live(monkeypatch, lambda text: case["recorded"][0], usage=False)
    assert run.main(["--live", "--max-tokens", "1000000", "--case", "en-three-chained-shots"]) == 3
    assert "no token figures" in capsys.readouterr().out

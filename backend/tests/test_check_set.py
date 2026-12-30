"""Task 50's check-set driver (evals/check_set.py), with the model played: it counts found faults and right results
called wrong, and stops before a review could pass its token ceiling. No real Claude is called."""

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals import check_set  # noqa: E402
from test_agent_review import FAILED, PASSED  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def a_set(folder, n_right=2, n_faulty=2):
    cases = []
    for n in range(n_right + n_faulty):
        (folder / "r{}.png".format(n)).write_bytes(PNG)
        cases.append({"id": "c{}".format(n), "result": "r{}.png".format(n), "kind": "image", "prompt": "A steel bottle on a desk.",
                      "references": [{"file": "ref.png", "name": "Steel bottle", "type": "prop"}],
                      "fault": "product colour" if n >= n_right else ""})
    (folder / "ref.png").write_bytes(PNG)
    (folder / "set.json").write_text(json.dumps(cases), encoding="utf-8")


def played(monkeypatch, client, tokens=5000, wrong_on_right=0):
    from scene import review

    async def still(path):
        return "still"

    async def frames(path, kind):
        return [("the result", "f")]
    monkeypatch.setattr(review, "_still", still)
    monkeypatch.setattr(review, "result_frames", frames)
    calls = []

    async def chat(messages, schema, images=None, purpose=None, **_):
        calls.append(messages[-1]["content"])
        faulty = len(calls) > 2 or len(calls) <= wrong_on_right
        return dict(FAILED if faulty else PASSED, _usage={"prompt": tokens, "answer": 100}, _model="claude/sonnet")
    monkeypatch.setattr(client.app.state.agent, "chat", chat)

    @contextlib.contextmanager
    def the_studio(folder, live=False):
        assert live   # it reviews with the real model in the studio; here the model is played
        yield client
    monkeypatch.setattr("evals.studio.studio", the_studio)
    return calls


def test_it_counts_found_faults_and_right_ones_called_wrong(client, monkeypatch, tmp_path):
    a_set(tmp_path)
    calls = played(monkeypatch, client, wrong_on_right=1)
    out = io.StringIO()
    marks = check_set.run(tmp_path, 10 ** 6, out)
    assert len(calls) == 4 and marks["found"] == 2 and marks["faults"] == 2 and marks["wolf"] == 1 and marks["right"] == 2
    assert "found 2 of 2 faults; called 1 of 2 right ones" in out.getvalue() and "picture:" in out.getvalue()
    assert "reference, a product or prop: Steel bottle" in calls[0]


def test_it_stops_before_a_review_could_pass_the_ceiling(client, monkeypatch, tmp_path):
    a_set(tmp_path)
    calls = played(monkeypatch, client, tokens=check_set.REVIEW_TOKENS)
    out = io.StringIO()
    marks = check_set.run(tmp_path, 2 * check_set.REVIEW_TOKENS, out)
    assert len(calls) == 1 and len(marks["results"]) == 1 and "stopped before c1" in out.getvalue()


def test_a_set_with_a_missing_file_is_refused(tmp_path):
    a_set(tmp_path)
    (tmp_path / "ref.png").unlink()
    with pytest.raises(ValueError, match="ref.png"):
        check_set.load(tmp_path)

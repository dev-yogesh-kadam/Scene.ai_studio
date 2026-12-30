"""Task 50's check set: how often the shot check finds a known fault, and how often it calls a right result wrong.

    python -m evals.check_set FOLDER --max-tokens N [--json out.json]

FOLDER holds the pictures and clips and a set.json: a list of
    {"id", "result": "file", "kind": "image" | "video", "prompt",
     "references": [{"file", "name", "type": "character" | "location" | "outfit" | "prop"}],
     "previous": "file" (optional, the shot it continues), "fault": "" | "face" | "product colour" | "logo" | "room" | "outfit"}
A result with no fault is a right one. The same file measures the check's cost (3 pictures and 3 clips with no fault).

It calls the real Claude (the studio's review model, as the background check does): ask before running it. It stops
cleanly before a review whose tokens could pass --max-tokens (the tokens used so far plus the most one review used, at
least REVIEW_TOKENS). It runs on the test database (SCENE_TEST_DATABASE_URL), never the studio's.

Marks: found = faulty results called a clear problem; cried wolf = right results called a clear problem (Task 50: more
than 1 of 10 stops the go-live). Tokens and credits per picture and per clip.
"""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

REVIEW_TOKENS = 15_000   # what one review may take before one has run: a clip is up to 11 frames and 3 references
KIND_OF = {"character": "character", "location": "background", "outfit": "outfit", "prop": "prop", "product": "prop"}


def load(folder):
    cases = json.loads((Path(folder) / "set.json").read_text(encoding="utf-8"))
    for c in cases:
        for key in ("id", "result", "kind"):
            if not c.get(key):
                raise ValueError("{}: {} is missing".format(c.get("id") or "a case", key))
        for f in [c["result"]] + [r["file"] for r in c.get("references") or []] + ([c["previous"]] if c.get("previous") else []):
            if not (Path(folder) / f).is_file():
                raise ValueError("{}: {} is not in the folder".format(c["id"], f))
    return cases


def run(folder, ceiling, out=sys.stdout, only=None, merge=None):
    """Check the set's results (only: these case ids, when given) and print the marks. merge: the results of an earlier
    run ({"results": [...]}, its --json), whose verdicts stand for every case not checked now; the marks then count
    both, each case by its label in set.json now (a case moved from right to faulty counts as faulty)."""
    from evals.studio import studio
    from scene import review
    cases = load(folder)
    labels = {c["id"]: c.get("fault") or "" for c in cases}
    if only:
        unknown = sorted(set(only) - set(labels))
        if unknown:
            raise ValueError("no such case: {}".format(", ".join(unknown)))
        cases = [c for c in cases if c["id"] in only]
    results, used, most = [], 0, REVIEW_TOKENS
    with tempfile.TemporaryDirectory(prefix="scene-checkset-") as tmp, studio(Path(tmp), live=True) as client:
        state = client.app.state
        user = client.post("/api/auth/register", json={"name": "Checks", "email": "checks@example.com", "password": "correct horse battery"}).json()
        from evals.studio import preflight, run_for
        run_for(client, user["id"])   # reviews run for this user, as in a request of theirs
        problem = preflight(client, user["id"])
        if problem:   # stopped before any Claude call: 0 tokens
            print("stopped before any Claude call: {}".format(problem), file=out)
            return {"results": [], "found": 0, "faults": 0, "wolf": 0, "right": 0, "tokens": 0, "not_ready": problem}
        folder_out = state.outputs.folder(user["id"])
        folder_out.mkdir(parents=True, exist_ok=True)
        spent = {}
        real = state.agent.chat

        async def counted(*a, **k):
            answer = await real(*a, **k)
            for key, value in (answer.get("_usage") or {}).items():
                if key in ("prompt", "cached", "written", "answer"):
                    spent[key] = spent.get(key, 0) + int(value or 0)
            spent["_model"] = answer.get("_model")
            return answer
        state.agent.chat = counted
        for c in cases:
            if used + most > ceiling:
                print("stopped before {} ({} tokens used, a review may take {}, the ceiling is {})".format(c["id"], used, most, ceiling), file=out)
                break
            shutil.copyfile(Path(folder) / c["result"], folder_out / c["result"])
            item = state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, seconds, size, "
                                "created) VALUES (?, 'x/y', ?, ?, ?, '', ?, '{}', 1, 1, 1)",
                                (user["id"], c["kind"], c["id"], c["result"], json.dumps({"prompt": c.get("prompt") or ""})))
            row = dict(state.db.one("SELECT * FROM generations WHERE id = ?", (item,)))
            refs = [(review.reference_label(KIND_OF.get(r.get("type"), r.get("type")), r["name"]), Path(folder) / r["file"])
                    for r in c.get("references") or []]
            previous = (Path(folder) / c["previous"], "video" if c["previous"].endswith(".mp4") else "image") if c.get("previous") else None
            spent.clear()
            try:
                verdict = client.portal.call(review.review_item, state, user["id"], row, c.get("prompt") or "", refs, previous)
                error = ""
            except Exception as problem:   # one that cannot be checked is counted as such; the rest still run
                verdict, error = None, "{}: {}".format(type(problem).__name__, problem)
            tokens = spent.get("prompt", 0) + spent.get("answer", 0)   # "prompt" counts the cached and written ones too
            if verdict is not None and not tokens:   # an answer with no token figures: the ceiling can't hold (fail closed)
                print("stopped: the review of {} answered with no token figures".format(c["id"]), file=out)
                results.append({"id": c["id"], "kind": c["kind"], "fault": c.get("fault") or "", "word": review.word(verdict),
                                "error": "no token figures", "problem": verdict.get("problem", ""), "tokens": 0, "credits": 0, "checks": []})
                break
            used, most = used + tokens, max(most, tokens)
            credits = state.credits.message_cost(spent.get("_model") or "", {k: v for k, v in spent.items() if k != "_model"}) if tokens else 0
            word = review.word(verdict) if verdict else "not checked"
            results.append({"id": c["id"], "kind": c["kind"], "fault": c.get("fault") or "", "word": word, "error": error,
                            "problem": (verdict or {}).get("problem", ""), "tokens": tokens, "credits": credits,
                            "checks": (verdict or {}).get("checks", [])})
            print("{:<24} {:<6} fault={:<15} {:<14} {:>7} tokens {}".format(c["id"], c["kind"], c.get("fault") or "-", word, tokens,
                                                                          error or (verdict or {}).get("problem", "")[:80]), file=out)
    if merge:   # the earlier verdicts stand for the cases not checked now; labels as set.json has them now
        now = {r["id"] for r in results}
        results = [r for r in merge.get("results") or [] if r["id"] not in now and r["id"] in labels] + results
        for r in results:
            r["fault"] = labels.get(r["id"], r["fault"])
    faulty = [r for r in results if r["fault"]]
    right = [r for r in results if not r["fault"]]
    found = sum(r["word"] == "Clear problem" for r in faulty)
    wolf = sum(r["word"] == "Clear problem" for r in right)
    print("found {} of {} faults; called {} of {} right ones a clear problem{}".format(
        found, len(faulty), wolf, len(right), " (MORE THAN 1: show the user before GO LIVE)" if wolf > 1 else ""), file=out)
    for kind, said in (("image", "pictures"), ("video", "clips")):   # pictures and clips apart: a false alarm differs
        f = [r for r in faulty if r["kind"] == kind]
        g = [r for r in right if r["kind"] == kind]
        print("{}: found {} of {} faults; called {} of {} right ones a clear problem".format(
            said, sum(r["word"] == "Clear problem" for r in f), len(f), sum(r["word"] == "Clear problem" for r in g), len(g)), file=out)
    for kind in ("image", "video"):
        rs = [r for r in results if r["kind"] == kind and r["tokens"]]
        if rs:
            print("{}: {:.0f} tokens and {:.2f} credits a check on average ({} checks)".format(
                "picture" if kind == "image" else "clip", sum(r["tokens"] for r in rs) / len(rs), sum(r["credits"] for r in rs) / len(rs), len(rs)), file=out)
    print("{} tokens in all".format(used), file=out)
    by_kind = {k: {"found": sum(r["word"] == "Clear problem" for r in faulty if r["kind"] == k), "faults": sum(r["kind"] == k for r in faulty),
                   "wolf": sum(r["word"] == "Clear problem" for r in right if r["kind"] == k), "right": sum(r["kind"] == k for r in right)}
               for k in ("image", "video")}
    return {"results": results, "found": found, "faults": len(faulty), "wolf": wolf, "right": len(right), "tokens": used, "by_kind": by_kind}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.check_set", description=__doc__.split("\n\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--max-tokens", type=int, required=True, help="a hard ceiling on the run's tokens")
    parser.add_argument("--json")
    parser.add_argument("--case", action="append", default=[], help="only this case (again for more)")
    parser.add_argument("--new", action="store_true", help="only the cases marked \"new\" in set.json")
    parser.add_argument("--merge", help="an earlier run's --json: its verdicts count for the cases not checked now")
    args = parser.parse_args(argv)
    only = list(args.case) or None
    if args.new:
        only = (only or []) + [c["id"] for c in load(args.folder) if c.get("new")]
    merge = json.loads(Path(args.merge).read_text(encoding="utf-8")) if args.merge else None
    marks = run(args.folder, args.max_tokens, only=only, merge=merge)
    if args.json:
        Path(args.json).write_text(json.dumps(marks, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Task 45, Part 1: how fast the studio is (speed.py, api/speed.py). The routes' times are kept by their pattern (never
an id, never a query), in memory; the queue's times come from the jobs rows; the browser's own times arrive beside the
Web Vitals; the System section's Speed card reads them all, and a staff role without System gets nothing."""

from scene import speed
from test_api import console, register
from test_staff_roles import staff_member


def test_a_routes_times_give_its_median_95th_percentile_and_largest_answer_per_window():
    book = speed.RouteBook()
    now = 1_000_000.0
    for ms in range(1, 101):   # 1 ms to 100 ms, in the last hour
        book.add("GET /api/x/{id}", ms, ms * 10, now=now - 60)
    book.add("GET /api/x/{id}", 5000, 99999, now=now - 5 * 3600)   # earlier today: in the day, not the hour
    book.add("GET /api/x/{id}", 9000, 1, now=now - 2 * 86400)       # two days ago: in neither
    found = book.summary(now=now)
    assert [r["route"] for r in found] == ["/api/x/{id}"]
    hour, day = found[0]["hour"], found[0]["day"]
    assert hour["count"] == 100 and day["count"] == 101
    assert abs(hour["median_ms"] - 50) <= 50 * 0.05 and abs(hour["p95_ms"] - 95) <= 95 * 0.05
    assert hour["largest_bytes"] == 1000 and day["largest_bytes"] == 99999


def test_the_slowest_route_comes_first_and_old_buckets_go():
    book = speed.RouteBook()
    now = 2_000_000.0
    book.add("GET /api/fast", 2, 10, now=now)
    book.add("POST /api/slow", 900, 10, now=now)
    assert [(r["method"], r["route"]) for r in book.summary(now=now)] == [("POST", "/api/slow"), ("GET", "/api/fast")]
    book.add("GET /api/fast", 2, 10, now=now + 2 * 86400)   # a new bucket two days on: the old ones are dropped
    assert len(book.routes["GET /api/fast"]) == 1


def test_waits_and_runs_by_kind_and_the_jobs_behind_another_organization():
    now = 10_000_000.0
    rows = []

    def job(i, org, created, started=None, finished=None, status="done", workflow="video/@m", filed=None, kind="video"):
        rows.append({"id": str(i), "kind": kind, "workflow": workflow, "status": status, "created": now - created,
                     "started": now - started if started is not None else None,
                     "finished": now - finished if finished is not None else None,
                     "org_id": org, "user_id": 1, "filed": now - filed if filed is not None else None})
    # organization 1 queues six videos on one model; organization 2's comes after them and waits behind all six
    for i in range(6):
        job(i, 1, created=1000 - i, started=900 - i, finished=800 - i, filed=801 - i)
    job(10, 2, created=990, started=100, finished=50, filed=51)
    job(11, 2, created=980, status="queued")                   # also behind the six (and behind 10: its own)
    job(12, 3, created=970, workflow="image/@p", kind="image", started=969, finished=960)   # another model: not behind
    job(13, 1, created=3 * 86400, started=3 * 86400 - 5, finished=3 * 86400 - 20)          # only in the 7 days
    found = speed.queue_times(rows, now=now)
    video = found["24h"]["video"]
    assert video["waited"]["count"] == 7 and video["ran"]["count"] == 7 and found["24h"]["image"]["waited"]["count"] == 1
    assert found["7d"]["video"]["waited"]["count"] == 8
    assert video["filed_to_finished"]["median_s"] == 1
    behind = found["behind_other_org"]
    assert behind["jobs"] == 10 and behind["behind"] == 2 and behind["most_ahead"] == 6 and behind["more_than"] == 5


def test_the_browsers_own_times_are_taken_with_their_size_group_and_checked(client):
    register(client)
    sent = [("canvas_open", 640, 450), ("canvas_open", 1700, 1800), ("canvas_layout", 6.5, 2400), ("page_change", 210, None)]
    for name, value, size in sent:
        body = {"app": "studio", "kind": "vital", "message": name, "value": value, "page": "/canvas"}
        if size is not None:
            body["size"] = size
        assert client.post("/api/client-errors", json=body).status_code == 204
    assert client.post("/api/client-errors", json={"app": "studio", "kind": "vital", "message": "canvas_spin", "value": 3}).status_code == 400
    assert client.post("/api/client-errors", json={"app": "studio", "kind": "vital", "message": ["canvas_open"], "value": 3}).status_code == 400
    kept = sorted(r["message"] for r in client.app.state.db.all("SELECT message FROM client_errors WHERE kind = 'vital'"))
    assert kept == ["canvas_layout@more", "canvas_open@2000", "canvas_open@500", "page_change"]
    vitals = console(client).get("/api/admin/client-errors").json()["vitals"]   # the Web Vitals' summary is unchanged
    assert [v["name"] for v in vitals] == ["LCP", "INP", "CLS"] and all(v["count"] == 0 for v in vitals)
    card = console(client).get("/api/admin/system/speed").json()
    assert [(b["name"], b["group"], b["count"]) for b in card["browser"]] == [
        ("canvas_open", "500", 1), ("canvas_open", "2000", 1), ("canvas_layout", "more", 1), ("page_change", "", 1)]


def test_the_speed_card_names_routes_by_pattern_and_only_reads_for_system(client):
    register(client)
    for item in ("4711", "4712", "abcdef123456"):
        client.get("/api/library/{}?secret=yes&q=hello".format(item))
    client.get("/api/no/such/route/4711")   # answered by no route: not kept at all
    client.get("/api/jobs?mine=1")
    desk = console(client)
    card = desk.get("/api/admin/system/speed")
    assert card.status_code == 200
    found = card.json()
    names = [r["route"] for r in found["routes"]]
    assert "/api/library/{item_id}" in names and "/api/jobs" in names
    seen = {(r["method"], r["route"]): r for r in client.app.state.route_times.summary()}
    assert seen[("GET", "/api/library/{item_id}")]["day"]["count"] == 3
    text = repr(client.app.state.route_times.routes) + repr(found["routes"])
    for leak in ("4711", "4712", "abcdef123456", "secret", "hello", "mine", "?", "/api/no/such"):
        assert leak not in text
    assert len(found["routes"]) <= speed.SHOWN
    assert set(found["targets"]) >= {"canvas_open_500", "canvas_layout", "library_search", "job_accepted"}
    assert {"24h", "7d", "behind_other_org"} <= set(found["queue"])
    # a staff role that doesn't read System gets nothing; one that does (Support) reads it
    finance, _, _ = staff_member(client, "finance")
    refused = finance.get("/api/admin/system/speed")
    assert refused.status_code == 403 and "routes" not in refused.text
    client.console.cookies.clear()   # no one signed in
    assert client.console.get("/api/admin/system/speed").status_code == 401


def test_a_streamed_answer_counts_its_time_to_the_first_byte():
    import asyncio

    book = speed.RouteBook()

    class Route:
        path = "/api/stream/{id}"

    async def app(scope, receive, send):
        scope["route"] = Route()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"first", "more_body": True})
        await asyncio.sleep(0.3)   # the rest comes later: not counted in the time
        await send({"type": "http.response.body", "body": b"rest", "more_body": False})

    async def nothing(message):
        return None

    timed = speed.RouteTimes(app, book)
    asyncio.run(timed({"type": "http", "path": "/api/stream/77", "method": "GET"}, None, nothing))
    route = book.summary()[0]
    assert route["route"] == "/api/stream/{id}" and route["day"]["largest_bytes"] == 9
    assert route["day"]["median_ms"] < 200


def _behind_simple(rows, now, most=speed.OTHER_ORG_JOBS):
    """The first version (every job against every job before it): what the walk in speed.behind_other_org must give."""
    by_model = {}
    for r in rows:
        if r["created"] >= now - speed.WEEK and not str(r["workflow"]).startswith("edit/"):
            by_model.setdefault(r["workflow"], []).append(r)
    looked = behind = worst = 0
    for jobs in by_model.values():
        jobs.sort(key=lambda r: r["created"])
        for i, job in enumerate(jobs):
            looked += 1
            counts = {}
            for ahead in jobs[:i]:
                still = ahead["started"] is None and ahead["status"] == "queued" or (ahead["started"] or 0) > job["created"]
                if still and ahead["created"] < job["created"] and speed._who(ahead) != speed._who(job):
                    counts[speed._who(ahead)] = counts.get(speed._who(ahead), 0) + 1
            top = max(counts.values()) if counts else 0
            worst = max(worst, top)
            behind += top > most
    return {"jobs": looked, "behind": behind, "share": round(behind / looked, 4) if looked else None,
            "more_than": most, "most_ahead": worst}


def test_the_jobs_behind_another_organization_are_counted_fast_and_as_the_simple_count_does():
    import random
    import time as clock
    rng = random.Random(45)
    now = 50_000_000.0
    rows = []
    for n in range(4000):
        created = now - rng.uniform(0, 8 * 86400)
        if rng.random() < 0.1:
            created = round(created / 100) * 100   # some asked for at the same moment
        status = rng.choice(["done", "done", "failed", "queued", "running", "cancelled"])
        started = None if status in ("queued", "cancelled") and rng.random() < 0.8 else created + rng.uniform(0, 3000)
        rows.append({"id": str(n), "kind": "video", "workflow": rng.choice(["video/@a", "video/@b", "image/@c", "edit/x"]),
                     "status": status, "created": created, "started": started, "finished": None,
                     "org_id": rng.choice([None, 1, 2, 3, 4]), "user_id": rng.choice([1, 2, 3]), "filed": None})
    began = clock.perf_counter()
    found = speed.behind_other_org(rows, now=now)
    took = clock.perf_counter() - began
    assert found == _behind_simple(rows, now) and found["behind"] > 0
    assert took < 1.0


def test_an_unknown_method_and_a_405_keep_no_route_and_the_book_has_a_most():
    import asyncio

    class Route:
        path = "/api/things/{id}"

    def app_of(status):
        async def app(scope, receive, send):
            scope["route"] = Route()
            await send({"type": "http.response.start", "status": status, "headers": []})
            await send({"type": "http.response.body", "body": b"x"})
        return app

    async def nothing(message):
        return None

    book = speed.RouteBook()
    for method, status in (("FROBNICATE", 200), ("GET", 405), ("get", 200), ("GET", 200)):
        asyncio.run(speed.RouteTimes(app_of(status), book)({"type": "http", "path": "/api/things/1", "method": method},
                                                           None, nothing))
    assert list(book.routes) == ["GET /api/things/{id}"]
    full = speed.RouteBook()
    for n in range(speed.MOST_ROUTES + 50):
        full.add("GET /api/r{}".format(n), 1, 1)
    assert len(full.routes) == speed.MOST_ROUTES
    full.add("GET /api/r0", 1, 1)   # a route kept already is still counted
    assert full.summary()[-1]["day"]["count"] >= 1 and sum(r["day"]["count"] for r in full.summary()) == speed.MOST_ROUTES + 1


def test_the_queue_numbers_are_counted_once_at_a_time(client, monkeypatch):
    import asyncio
    from scene.api import speed as speed_api
    state = client.app.state
    counted = []
    real = speed.queue_times

    def slow(rows, now=None):
        counted.append(1)
        __import__("time").sleep(0.3)
        return real(rows, now)
    monkeypatch.setattr(speed, "queue_times", slow)
    state.speed_queue = None

    async def three():
        return await asyncio.gather(*(speed_api._queue_numbers(state) for _ in range(3)))
    answers = client.portal.call(three)
    assert len(counted) == 1 and all(a is answers[0] for a in answers)
    state.speed_queue = (0, answers[0][1])   # stale: one still waiting for a recount gets the kept numbers
    async def during():
        first = asyncio.ensure_future(speed_api._queue_numbers(state))
        await asyncio.sleep(0.05)
        second = await speed_api._queue_numbers(state)
        return second, await first
    second, first = client.portal.call(during)
    assert second[0] == 0 and first[0] > 0 and len(counted) == 2

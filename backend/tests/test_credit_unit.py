"""Task 8 (4-one-credit-one-rupee.md; 8-organization-credits-only.md section 4): 1 credit = ₹1 everywhere. The stored
numbers stay units (1 unit = ₹0.10) and nothing is charged differently; what people and the agent's model read is
credits (units / 10, scene/units.py), and what a person types in credits is stored as units."""

import csv
import io
import time

import pytest
from fastapi import HTTPException

from scene import agent, guardrails, module_limits, orgs, people, units
from scene.credits import CLOSED_MARK, NoCredits, OverCap
from scene.db import as_everyone
from test_api import ADMIN, JOB, console, register
from test_org_credits import grant, payer, script, set_limits, team


def org_ref(client):
    return client.get("/api/orgs").json()["orgs"][0]["ref"]


def balance(client, ref):
    with as_everyone():
        return client.app.state.db.one("SELECT credits FROM organizations WHERE ref = ?", (ref,))["credits"]


def test_typing_50_in_add_credits_adds_500_units_and_50_shown_credits(client):
    register(client)
    ref = org_ref(client)
    before = balance(client, ref)
    # the console's field turns "50" into 500 units (format.ts unitsFromTyped); the server stores units
    added = console(client).post("/api/admin/organizations/%s/credits" % ref, json={"amount": 500, "note": "Top-up"}).json()
    assert added["credits"] == before + 500 and balance(client, ref) == before + 500
    assert units.shown(added["credits"]) == units.shown(before + 500) and units.shown(500) == "50"
    refused = console(client).post("/api/admin/organizations/%s/credits" % ref, json={"amount": 2.5, "note": "x"})
    assert refused.status_code == 400 and "one decimal" in refused.json()["detail"]   # 0.25 credits can't be typed
    audit = [(e["action"], e["detail"]) for e in console(client).get("/api/admin/audit?q=credits").json()["entries"]]
    assert ("Added credits to an organization", "+50 credits · Top-up") in audit


def test_what_each_job_costs_in_units_is_the_same_as_before(client):
    register(client)
    # the rates of a new installation (credits.RATES) and a 5 s video at 720p: 20 units a second, 100 units, as before
    pricing = console(client).get("/api/admin/pricing").json()
    assert pricing["rates"] == {"image": 40, "video": 20, "audio": 5, "motion": 30, "overlay": 10, "upscaler": 20, "capture": 50}
    assert pricing["inr_per_1000_credits"] == 100
    assert client.post("/api/estimate", json=JOB).json()["credits"] == 100
    assert units.credits_text(100) == "10 credits"   # what people read for it


def test_pricing_saved_unchanged_stores_the_same_numbers_and_the_worth_of_a_credit_is_fixed(client):
    register(client)
    desk = console(client)
    loaded = desk.get("/api/admin/pricing").json()
    with as_everyone():
        client.app.state.db.set_setting("rate_video", 2.37)   # an old price with more decimals than may be typed now
    loaded["rates"]["video"] = 2.37
    # Task 9: the dollar (code default now 100) and the markups sent as loaded
    same = desk.put("/api/admin/pricing", json={"rates": loaded["rates"], "electricity_inr_per_kwh": 8, "inr_per_usd": loaded["inr_per_usd"],
                                                **{k: loaded[k] for k in ("paid_markup", "agent_markup", "least_markup")}})
    assert same.status_code == 200 and same.json()["rates"] == loaded["rates"]          # the same stored numbers
    assert "Changed pricing" not in [e["action"] for e in desk.get("/api/admin/audit").json()["entries"]]
    changed = desk.put("/api/admin/pricing", json={"inr_per_1000_credits": 1000})
    assert changed.status_code == 400 and "1 credit = ₹1" in changed.json()["detail"]
    assert desk.put("/api/admin/pricing", json={"inr_per_1000_credits": 100}).status_code == 200   # the same: nothing to refuse
    assert desk.put("/api/admin/pricing", json={"rates": {"video": 2.5}}).json()["rates"]["video"] == 2.5   # 0.25 credits a second
    refused = desk.put("/api/admin/pricing", json={"rates": {"video": 2.25}})                        # 0.225 credits: three decimals
    assert refused.status_code == 400 and "two decimals" in refused.json()["detail"]
    audit = [e["detail"] for e in desk.get("/api/admin/audit").json()["entries"] if e["action"] == "Changed pricing"]
    assert audit == ["video: 0.24 credits to 0.25 credits"]


def test_model_prices_packages_and_agent_prices_are_typed_in_credits(client):
    register(client)
    desk = console(client)
    own = {"workflow": "video/@seedance_2_5", "credits_per_second": 2.37}
    refused = desk.put("/api/admin/pricing/workflow", json=own)
    assert refused.status_code == 400 and "two decimals" in refused.json()["detail"]
    own["credits_per_second"] = 2.5
    assert desk.put("/api/admin/pricing/workflow", json=own).status_code == 200
    assert desk.put("/api/admin/pricing/workflow", json=own).status_code == 200                     # saved unchanged
    assert desk.post("/api/admin/pricing/packages", json={"name": "Half", "price_inr": 5, "credits": 2.5}).status_code == 400
    assert desk.post("/api/admin/pricing/packages", json={"name": "Starter", "price_inr": 100, "credits": 1000}).status_code == 200
    llm = desk.put("/api/admin/pricing/llm", json={"model": "claude/claude-opus-5-5", "credits": 2.5})
    assert llm.status_code == 400 and "one decimal" in llm.json()["detail"]
    assert desk.put("/api/admin/pricing/llm", json={"model": "claude/claude-opus-5-5", "credits": 25}).status_code == 200
    said = [e["detail"] for e in desk.get("/api/admin/audit").json()["entries"] if e["action"] == "Changed agent model pricing"]
    assert said == ["0 cr to 2.5 cr a message"]


def test_limits_are_whole_units_and_said_in_credits(client):
    assert orgs.limit_value(25) == 25 and orgs.limit_value(None) is None
    with pytest.raises(HTTPException) as found:
        orgs.limit_value(2.5)
    assert "one decimal" in found.value.detail
    with pytest.raises(HTTPException) as found:
        orgs.limit_value(10_000_001)
    assert found.value.detail == "A limit is between 0 and 1,000,000 credits."
    with pytest.raises(HTTPException) as found:
        people.credits_amount(0)
    assert found.value.detail == "Enter an amount between 0.1 and 1,000,000 credits."
    assert module_limits.words(18600) == "1,860 credits"


def test_guardrail_limits_in_credits(client):
    register(client)
    desk = console(client)
    assert desk.put("/api/admin/guardrails", json={"limits": {"guard_plan_max": 6000}}).status_code == 200
    db = client.app.state.db
    assert guardrails.plan_problem(db, {"role": "member"}, 7000) == \
        "This plan costs 700 credits; one plan may cost at most 600. Make it in parts, or ask an admin."
    over = desk.put("/api/admin/guardrails", json={"limits": {"guard_run_max": 20_000_000}})
    assert over.status_code == 400 and over.json()["detail"] == "guard_run_max must be 0 to 1,000,000 (0: no limit)."
    assert desk.put("/api/admin/guardrails", json={"limits": {"guard_tool_calls": 3}}).json()   # not credits: as it was
    assert "5 to 5000" in desk.put("/api/admin/guardrails", json={"limits": {"guard_tool_calls": 3}}).text


@pytest.mark.unfunded
def test_the_stops_say_credits(client):
    north, _, film = team(client)
    grant(client, north, 25)
    from test_sharing import CAT
    with pytest.raises(NoCredits) as empty:
        client.app.state.credits.charge(payer(client, north, CAT, film), 600, "generation")
    assert empty.value.detail.startswith("North Films has 2.5 credits left. This needs 60.")
    grant(client, north, 10_000)
    set_limits(client, north, member_day=50)
    with pytest.raises(OverCap) as day:
        client.app.state.credits.charge(payer(client, north, CAT, film), 600, "generation")
    assert day.value.detail == "You have 5 credits left today in North Films. This needs 60."
    assert day.value.limit["need"] == 600 and day.value.limit["left"] == 50   # the JSON keeps units


def test_the_agent_reads_credits(client):
    assert "1 credit is ₹1." in agent.system()
    parts = [("always", "a"), ("history", "Conversation so far: 240 credits"), ("message", "m")]
    noted = agent.with_credits_note(parts, True)
    assert [name for name, _ in noted] == ["always", "history", "credits_note", "message"]
    assert agent.with_credits_note(parts, False) == parts
    first = agent.follow_up(noted, agent.fingerprints(parts))           # a thread that goes on: the note is new, sent
    assert units.OLD_AMOUNTS in first
    again = agent.follow_up(noted, agent.fingerprints(noted))           # and once only
    assert units.OLD_AMOUNTS not in again


def test_a_paid_models_price_reaches_the_model_in_credits(client):
    from scene.api import workspace

    class Prices:
        def pricing(self, _):
            return {"credits_per_second": 25, "factors": '{"resolution": {"480": 0.6, "720": 1.0}}'}

        def image_table(self, _):
            return None

        def factors(self, _):
            return {"resolution": {"480": 0.6, "720": 1.0, "1080": 2.0}}

        def _json(self, text):
            import json
            return json.loads(text)

    state = type("State", (), {"credits": Prices()})()
    line = workspace.paid_line(state, {"id": "video/x", "title": "Veo 3.1"})
    assert line["price"] == "2.5 credits a second (1.5 at 480p, 2.5 at 720p)"


def test_csv_exports_show_credits(client):
    register(client)
    ref = org_ref(client)
    console(client).post("/api/admin/organizations/%s/credits" % ref, json={"amount": 13980, "note": "Big"})
    rows = list(csv.reader(io.StringIO(console(client).get("/api/admin/export/credits.csv").text)))
    head = rows[0]
    assert units.CSV_HEADER in head and "amount" not in head
    amounts = [r[head.index(units.CSV_HEADER)] for r in rows[1:]]
    assert "1398" in amounts
    users = list(csv.reader(io.StringIO(console(client).get("/api/admin/export/users.csv").text)))
    assert units.CSV_HEADER in users[0]


def test_accounts_made_before_go_live_see_the_notice_once(client):
    """The mark close_personal_credits.py --apply writes at go-live is the moment: no mark (not live yet), no notice;
    an account made before it is told once; one made after it, never."""
    from test_sharing import BOB, as_
    register(client)
    assert client.get("/api/auth/me").json()["credit_notice"] is False         # no mark: nobody
    time.sleep(0.01)
    with as_everyone():
        client.app.state.db.run("INSERT INTO settings (key, value) VALUES (?, ?)", (CLOSED_MARK, str(time.time())))
    assert client.get("/api/auth/me").json()["credit_notice"] is True          # made before go-live
    time.sleep(0.01)
    register(client, **BOB, org=False)
    as_(client, BOB)
    assert client.get("/api/auth/me").json()["credit_notice"] is False         # made after it: nothing to tell


def test_a_directors_turn_says_credits_and_is_marked(client):
    """A turn the Director adds to a module's tab is marked like the page's (credit_words 2), so that tab never makes
    the next message say its amounts were 10 times larger."""
    from scene import conversations
    from scene.api import director
    register(client)
    me = client.get("/api/auth/me").json()["id"]
    project = client.post("/api/projects", json={"name": "Film", "org": org_ref(client)}).json()["id"]
    db = client.app.state.db
    director.turn(db, me, project, "Make the opening", "", waiting=True)
    director.turn(db, me, project, "Make the opening", "Done: three shots.")
    runs = conversations.read(db, me, project, "director")["runs"]
    assert len(runs) == 1 and runs[0]["credit_words"] == 2 and runs[0]["reply"] == "Done: three shots."
    assert "26 December" not in units.OLD_AMOUNTS and "10 times larger" in units.OLD_AMOUNTS


def test_closing_old_credits_shows_credits(client, capsys):
    register(client)
    me = client.get("/api/auth/me").json()["id"]
    with as_everyone():
        client.app.state.db.run("UPDATE users SET credits = 13980 WHERE id = ?", (me,))
    script("close_personal_credits").main([], client.app.state.db)
    said = capsys.readouterr().out
    assert "1,398 credits" in said and "13,980 units" in said
    assert ADMIN["email"] in said

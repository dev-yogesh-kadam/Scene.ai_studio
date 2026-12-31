"""The limits hold when charges come at the same moment (credits.Credits.charge, Task 5: rewritten on purpose from the
personal 24-hour limit to an organization's member limits and balance): the limits and the balance are checked and the
credits taken in one transaction, with the member's and the organization's rows locked, so two requests on the
database's threads can't both pass a limit only one of them fits under. And Database.transaction: all of a block, or
none of it."""

import threading
import time
import types

import pytest

from scene import credits as credits_module
from scene.credits import Credits, NoCredits, OverCap, Payer
from scene.db import as_everyone

def a_user(db, credits=0, role="user"):
    return db.run("INSERT INTO users (email, name, password_hash, role, created, credits) VALUES (?, ?, 'x', ?, ?, ?)",
                  ("cap{}@example.com".format(time.time_ns()), "Cap", role, time.time(), credits))


def an_org(db, balance=1000, member_day=100, role="member", user_role="user"):
    """A person who is `role` in a new organization with `balance` credits and the Members' daily limit: their Payer."""
    user = a_user(db, role=user_role)
    with as_everyone():
        org = db.run("INSERT INTO organizations (ref, name, created, credits, member_day, admin_day) VALUES (?, 'Cap Films', ?, ?, ?, ?)",
                     ("ORG" + str(time.time_ns())[-13:], time.time(), balance, member_day, member_day))
        db.run("INSERT INTO organization_members (org_id, user_id, role, joined) VALUES (?, ?, ?, ?)", (org, user, role, time.time()))
    return Payer(org, user, None, "Cap Films")


@pytest.fixture
def slow_used(monkeypatch):
    """What was used today is read, then a pause: the window in which another charge used to slip in."""
    read = Credits.used

    def used(self, org_id, user_id, now=None):
        found = read(self, org_id, user_id, now)
        time.sleep(0.3)
        return found
    monkeypatch.setattr(Credits, "used", used)


def at_once(*calls):
    """Run the calls on two threads at the same moment: what each returned, or the exception it raised."""
    start, results = threading.Barrier(len(calls)), [None] * len(calls)

    def run(n, call):
        start.wait()
        try:
            results[n] = call()
        except Exception as error:   # noqa: BLE001 - kept, to be looked at by the test
            results[n] = error
    threads = [threading.Thread(target=run, args=(n, call)) for n, call in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    return results


def credits_of(db):
    return Credits(db, types.SimpleNamespace())


def test_two_charges_at_once_never_pass_the_daily_limit_together(database, slow_used):
    db = database
    credits = credits_of(db)
    who = an_org(db, member_day=100)
    results = at_once(lambda: credits.charge(who, 60, "generation"), lambda: credits.charge(who, 60, "generation"))
    assert sorted(type(r).__name__ for r in results) == ["OverCap", "bool"], results
    over = next(r for r in results if isinstance(r, OverCap))
    assert over.status_code == 429 and over.detail == "You have 4 credits left today in Cap Films. This needs 6."   # Task 8: the words say credits (10 stored units each)
    assert credits.balance_of(who.org_id) == 940 and credits.used(who.org_id, who.user_id)[0] == 60
    with as_everyone():
        assert db.one("SELECT COUNT(*) AS n FROM credit_events WHERE org_id = ?", (who.org_id,))["n"] == 1


def test_the_callers_way_early_check_then_charge_holds_too(database, slow_used):
    """What the routes do (check, then charge): both early checks pass at the same moment, the charge stops one."""
    db = database
    credits = credits_of(db)
    who = an_org(db, member_day=100)

    def queue():
        if credits.problem(who, 60):
            return "early no"
        return credits.charge(who, 60, "generation")
    results = at_once(queue, queue)
    assert sum(r is True for r in results) == 1, results
    assert credits.used(who.org_id, who.user_id)[0] == 60 and credits.balance_of(who.org_id) == 940


def test_charges_that_fit_together_both_pass(database, slow_used):
    db = database
    credits = credits_of(db)
    who = an_org(db, member_day=120)
    assert at_once(lambda: credits.charge(who, 60, "generation"), lambda: credits.charge(who, 60, "generation")) == [True, True]
    assert credits.used(who.org_id, who.user_id)[0] == 120


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_what_was_already_used_the_owner_and_a_studio_admin_are_not_capped(database):
    db = database
    credits = credits_of(db)
    who = an_org(db, member_day=50)
    with pytest.raises(OverCap):
        credits.charge(who, 60, "generation")
    assert credits.balance_of(who.org_id) == 1000                           # nothing taken
    assert credits.charge(who, 60, "generation", cap=False)                 # an admin's decision (the console's run again)
    assert credits.charge_up_to(who, 30, "agent") == 30                     # tokens already used: taken anyway
    owner = an_org(db, member_day=10, role="owner")
    assert credits.charge(owner, 500, "generation")
    studio_admin = an_org(db, member_day=10, user_role="admin")             # Task 32: no limit stops a Studio admin
    assert credits.charge(studio_admin, 11, "generation")
    with pytest.raises(NoCredits):                                          # the balance still does
        credits.charge(studio_admin, 5000, "generation")
    # a plan's step: checked at approval, so past the daily limit, but never more than is left of what was reserved
    plan = db.run("INSERT INTO agent_plans (user_id, steps, progress, state, created, reserved_left, org_id) "
                  "VALUES (?, '[]', '[]', 'running', 0, 10, ?)", (who.user_id, who.org_id))
    token = credits_module.PREPAID.set(plan)
    try:
        assert credits.charge(who, 5, "generation")
        with pytest.raises(OverCap):
            credits.charge(who, 50, "generation")
    finally:
        credits_module.PREPAID.reset(token)


def test_a_charge_larger_than_the_balance_takes_nothing(database):
    db = database
    credits = credits_of(db)
    who = an_org(db, balance=30, member_day=None)
    with pytest.raises(NoCredits) as refused:
        credits.charge(who, 40, "generation")
    assert refused.value.detail == "Cap Films has 3 credits left. This needs 4. Ask its owner."   # Task 8: the words say credits (10 stored units each)
    assert credits.balance_of(who.org_id) == 30
    with as_everyone():
        assert not db.all("SELECT 1 FROM credit_events WHERE org_id = ?", (who.org_id,))


def test_a_transaction_keeps_all_or_nothing(database):
    db = database
    user = a_user(db, credits=1000)
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.run("UPDATE users SET credits = 1 WHERE id = ?", (user,))
            with db.transaction():   # inside another: part of it
                db.run("INSERT INTO settings (key, value) VALUES ('tx', '1')")
            raise RuntimeError("stop")
    assert db.one("SELECT credits FROM users WHERE id = ?", (user,))["credits"] == 1000
    assert db.one("SELECT 1 FROM settings WHERE key = 'tx'") is None
    with db.transaction():
        db.run("UPDATE users SET credits = 2 WHERE id = ?", (user,))
    assert db.one("SELECT credits FROM users WHERE id = ?", (user,))["credits"] == 2


def test_a_rolled_back_transaction_does_not_leave_a_connection_showing_the_wrong_rows(database):
    """set_config inside a transaction that rolls back is undone: the connection must say whose rows again after."""
    from scene import db as storage
    db = database
    mine, theirs = a_user(db), a_user(db)
    token = storage.ACTING.set(str(mine))
    try:
        with pytest.raises(RuntimeError):
            with db.transaction():
                assert {r["id"] for r in db.all("SELECT id FROM users")} == {mine}
                raise RuntimeError("stop")
    finally:
        storage.ACTING.reset(token)
    assert {r["id"] for r in db.all("SELECT id FROM users")} == {mine, theirs}   # back to everyone's

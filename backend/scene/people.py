"""Changes to a person's account that the admin console (api/admin.py) and the studio's Manage team page (api/team.py)
both make, in one place: turn the account off or on, sign them out everywhere. Nobody is given credits or a daily limit
of their own any more (Task 5): credits belong to organizations (credits_amount reads the amount a Studio admin adds to
one, in the console)."""

from fastapi import HTTPException

from . import units

MOST_CREDITS = 10000000


def credits_amount(value):
    """Stored units to add to an organization (negative takes), a whole number from 1 to MOST_CREDITS either way: typed
    in credits with one decimal at most (Task 8: 50 credits are 500 units)."""
    try:
        amount = int(value)
        if isinstance(value, float) and value != amount:
            raise ValueError("more than one decimal of a credit")
    except (TypeError, ValueError):
        raise HTTPException(400, "Credits: a number with at most one decimal.")
    if amount == 0 or abs(amount) > MOST_CREDITS:
        raise HTTPException(400, "Enter an amount between 0.1 and {} credits.".format(units.shown(MOST_CREDITS)))
    return amount


def sign_out_everywhere(state, user_id, keep=""):
    """End every session of a user (but `keep`, a token hash: the caller's own) and their live connections at once."""
    ended = state.db.change("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, keep))
    state.hub.drop(user_id)
    return ended


def set_disabled(state, user_id, disabled):
    """Turn an account off (signed out everywhere at once, live connections closed) or on again."""
    state.db.run("UPDATE users SET disabled = ? WHERE id = ?", (1 if disabled else 0, user_id))
    if disabled:
        sign_out_everywhere(state, user_id)

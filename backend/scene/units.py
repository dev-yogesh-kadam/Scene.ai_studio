"""Credits as people see them (Task 8: 1 credit = ₹1).

The database, the API, the live messages and saved conversations keep stored UNITS: 1 unit = ₹0.10, 10 units = 1
credit, as a payment system keeps paise and shows rupees. `inr_per_1000_credits` stays 100: ₹100 for 1,000 units.

Only these functions turn units into words (shown, credits_text) or what a person typed into units (units_from_typed).
Nothing else multiplies or divides credits by 10. Compare and add in units, never shown numbers. The web app's
apps/web/src/common/format.ts is the same and gives the same text for the same units (credit-cases.json there holds the
cases both test suites check).
"""

import math
import re
from decimal import Decimal

UNITS_PER_CREDIT = 10
ONE_CREDIT_IS = "1 credit is ₹1."
# Said to the agent's model when a conversation with turns from before 1 credit became ₹1 goes on (the page knows them:
# they have no credit_words mark, which every turn made since carries). No date: whatever day go-live is, the mark says.
OLD_AMOUNTS = ("Credit amounts in the earlier turns of this conversation, written before 1 credit became ₹1, were 10 "
               "times larger; use the current prices.")


def _commas(digits):
    return "{:,}".format(int(digits))


def shown(units, decimals=1):
    """Stored units as the number people see: "1,398", "302.9", "0.5", "0". At most `decimals` decimals (one; rates two),
    none when whole; anything above zero never shows as 0 ("<0.1"). No locale."""
    try:
        value = float(units if units is not None else 0)
    except (TypeError, ValueError):
        value = 0.0
    if not math.isfinite(value) or value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    steps = math.floor(abs(value) * 10 ** (decimals - 1) + 0.5)   # tenths (or hundredths) of a credit, as format.ts
    if steps == 0:
        return "{}<{}".format(sign, "0.1" if decimals == 1 else "0.01")
    scale = 10 ** decimals
    part = str(steps % scale).rjust(decimals, "0").rstrip("0")
    return sign + _commas(steps // scale) + ("." + part if part else "")


def credits_text(units, decimals=1):
    """Stored units in words: "1 credit", "0.5 credits", "1,398 credits"."""
    number = shown(units, decimals)
    return "{} {}".format(number, "credit" if number in ("1", "-1") else "credits")


def credits_input(units):
    """Stored units as exact credits, no rounding or commas (13980 → "1398", 2.5 → "0.25"); "" for none."""
    if units is None or units == "":
        return ""
    value = Decimal(repr(units) if isinstance(units, float) else str(units)) / UNITS_PER_CREDIT
    text = format(value.normalize(), "f")
    return "0" if text in ("-0", "") else text


CSV_HEADER = "credits (1 = INR 1)"   # a CSV export's credits column (Task 8)


def csv_credits(units):
    """Stored units as a CSV cell: exact credits, a number with no commas (13980 → 1398, 3029 → 302.9); "" for none."""
    text = credits_input(units)
    return Decimal(text) if text else ""


_TYPED = re.compile(r"^(-?)(\d*)(?:\.(\d*))?$")


def units_from_typed(text, decimals=1, was=None):
    """What a person typed, in credits, as stored units: "50" → 500, "2.5" → 25, "0.25" (a rate, decimals=2) → 2.5;
    empty → None. Raises ValueError with a clear message for more decimals or no number. `was`, the stored value the
    field started from, comes back exactly when it is typed back unchanged."""
    typed = re.sub(r"[,\s]", "", str(text if text is not None else ""))
    if not typed:
        return None
    if was is not None and typed == credits_input(was):
        return was
    found = _TYPED.match(typed)
    if not found or not (found.group(2) + (found.group(3) or "")):
        raise ValueError("Type a number of credits, like 50 or 2.5.")
    part = found.group(3) or ""
    if len(part) > decimals:
        raise ValueError("Use at most one decimal, like 2.5 credits." if decimals == 1
                         else "Use at most two decimals, like 0.25 credits.")
    steps = int((found.group(2) or "0") + part.ljust(decimals, "0"))
    units = steps if decimals == 1 else steps / 10 ** (decimals - 1)
    return -units if found.group(1) and units else units


def fits(units, decimals=1):
    """Whether stored units can be typed as credits with `decimals` decimals (whole units for one; tenths for two)."""
    try:
        scaled = float(units) * 10 ** (decimals - 1)
    except (TypeError, ValueError):
        return False
    return math.isfinite(scaled) and abs(scaled - round(scaled)) < 1e-9

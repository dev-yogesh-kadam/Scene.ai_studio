"""Prices that cover their real cost (Task 9, docs/pricing.md "Paid models").

Every paid model (OpenRouter's videos and pictures, ElevenLabs' voiceover and sound effects) is priced from what it
costs us: its dollars (the table in code, or OpenRouter's current listed price when that is higher) at the landed dollar
(`inr_per_usd`), in stored units, times `paid_markup`:

    units = dollars × inr_per_usd × 1,000 / inr_per_1000_credits × paid_markup

A video rounds up to 5 units a second at its base resolution (720p, or its only one) and each other resolution gets a
factor rounded up to two decimals, so no resolution falls below the markup; its least a job (Runway Aleph) rounds up to
5 and each picture given (OpenRouter adds one for some) to a unit. A picture rounds up to a unit, as do what each
picture given and each job add; a prompt byte is not rounded. ElevenLabs: credits per 1,000 characters, and a sound
effect's flat price, each rounded up to a unit.

Nothing here changes a price by itself: `preview` shows the new prices beside today's, and `apply` writes only the
models the admin ticked (a model whose price was changed by hand starts unticked), each change in the audit log.

MiniMax H3 on our own server (`H3`) has its own suggested prices (`h3_preview`, `h3_apply`): 40 units a second with
resolution, quality and length factors (a long clip takes far longer to render than its seconds)."""

import hashlib
import json
import math

from . import credits as credits_module
from . import units
from .credits import IMAGE_PRICES, PER_PICTURE

H3 = "video/@h3_all_in_one"   # MiniMax H3 on Zoro (ComfyUI's workflow h3_all_in_one)
H3_PRICE = {"credits_per_second": 40,
            "resolution": {"480": 0.4, "720": 1.0, "1080": 2.0},
            "quality": {"low": 0.3, "medium": 0.6, "high": 1.0},
            "length": {"5": 1.0, "10": 1.5, "15": 2.0}}
H3_LENGTHS = (5, 10, 15)
# What a change made by hand is written as in the audit log (api/admin.py): such a model starts unticked
BY_HAND = ("Changed workflow pricing", "Changed a workflow's price factors")
REPRICED = "Repriced a paid model"


def up_to(value, step):
    """`value` rounded up to a multiple of `step` (5 units a second, 1 unit, 0.01 of a factor)."""
    return round(math.ceil(round(value / step, 6)) * step, 6)


def _json(text):
    return credits_module.Credits._json(text)


def _margin(price, cost):
    return round((price - cost) / cost * 100) if price is not None and cost else None


# ---------------------------------------------------------------- what each model should cost

def video_price(model_id, per_usd, markup, listed=None):
    """A video model's new price: {"credits_per_second", "factors": {tier: factor}, "min_credits", "per_picture",
    "costs": {resolution: units a second}}. `listed`: OpenRouter's current price at each resolution, in our unit; the
    higher of it and our table's is used."""
    from .providers import openrouter
    entry = openrouter.MODELS[model_id]
    dollars = {r: max(float(usd), float((listed or {}).get(r) or 0)) for r, usd in entry["usd"].items()}
    costs = {r: openrouter.usd_per_second(model_id, r, dollars) * per_usd for r in dollars}
    base = next((r for r in dollars if openrouter.tier(r) == "720"), next(iter(dollars)))
    per_second = up_to(costs[base] * markup, 5)
    factors = {}
    for resolution, cost in costs.items():
        tier = openrouter.tier(resolution)
        if tier:
            factors[tier] = 1.0 if resolution == base else up_to(cost * markup / per_second, 0.01)
    least = up_to(float(entry["least_usd"]) * per_usd * markup, 5) if entry.get("least_usd") else None
    each = up_to(float(entry["usd_per_image"]) * per_usd * markup, 1) if entry.get("usd_per_image") else None
    return {"credits_per_second": per_second, "factors": factors, "min_credits": least, "per_picture": each,
            "costs": costs, "dollars": dollars}


def picture_price(model_id, per_usd, markup, listed=None):
    """A picture model's new price table (credits.image_table's form), from the higher of our dollars and OpenRouter's
    listed ones for each size and quality."""
    from .providers import openrouter_images as images
    entry = images.IMAGES[model_id]
    dollars = {k: max(float(usd), float((listed or {}).get(k) or 0)) for k, usd in entry["usd"].items()}
    table = {"prices": {k: up_to(usd * per_usd * markup, 1) for k, usd in dollars.items()}, "default": images.default_key(entry)}
    if isinstance(entry.get("per_ref"), dict):
        table["per_reference"] = {r: up_to(v * per_usd * markup, 1) for r, v in entry["per_ref"].items()}
    elif entry.get("per_ref"):
        table["per_reference"] = up_to(entry["per_ref"] * per_usd * markup, 1)
    if entry.get("per_job"):
        table["per_job"] = up_to(entry["per_job"] * per_usd * markup, 1)
    if entry.get("per_byte"):
        table["per_prompt_byte"] = round(entry["per_byte"] * per_usd * markup, 8)
    for name in ("prices", "per_reference"):   # whole units stored as whole numbers
        if isinstance(table.get(name), dict):
            table[name] = {k: int(v) if float(v).is_integer() else v for k, v in table[name].items()}
    for name in ("per_reference", "per_job"):
        if isinstance(table.get(name), float) and table[name].is_integer():
            table[name] = int(table[name])
    return table, dollars


def eleven_price(model, per_usd, markup):
    """ElevenLabs: (field, units) — a voiceover's credits for each 1,000 characters, or a sound effect's flat price."""
    from .providers import elevenlabs
    if model == elevenlabs.SPEECH:
        return "credits_per_1000_chars", int(up_to(elevenlabs.USD_PER_1000_CHARACTERS * per_usd * markup, 1))
    return "base_credits", int(up_to(elevenlabs.USD_PER_SOUND * per_usd * markup, 1))


# ---------------------------------------------------------------- the preview and the change

def paid_models():
    """Every paid model with a price: [(workflow id, kind "video" | "image" | "eleven", model id, name)]."""
    from .providers import elevenlabs, openrouter, openrouter_images as images
    from .providers import workflows as provider_workflows
    found = [(provider_workflows.workflow_id(e.get("capability", "text_to_video"), m), "video", m, e["name"])
             for m, e in openrouter.MODELS.items()]
    found += [(provider_workflows.workflow_id("image", m), "image", m, images.IMAGES[m]["name"]) for m in images.priced_ids()]
    found += [("audio/@" + elevenlabs.SPEECH, "eleven", elevenlabs.SPEECH, "Eleven v4"),
              ("audio/@" + elevenlabs.SOUND, "eleven", elevenlabs.SOUND, elevenlabs.SOUND_NAME)]
    return found


def by_hand(db, workflow_ids):
    """The workflows whose price an admin changed by hand in the console (the audit log says so)."""
    rows = db.all("SELECT DISTINCT target FROM audit_log WHERE action = ANY(?) AND target = ANY(?)",
                  (list(BY_HAND), list(workflow_ids))) if workflow_ids else []
    return {r["target"] for r in rows}


def _stored(credits, workflow_id):
    row = credits.pricing(workflow_id) or {}
    return row, _json(row.get("factors") or "{}")


def _video_entry(credits, workflow_id, model_id, listed, per_usd, markup):
    from .providers import openrouter
    entry = openrouter.MODELS[model_id]
    new = video_price(model_id, per_usd, markup, listed)
    row, factors = _stored(credits, workflow_id)
    now_factors = credits.factors(workflow_id)["resolution"] if row else {}
    per_second = row.get("credits_per_second")
    rows = []
    for resolution, cost in new["costs"].items():
        tier = openrouter.tier(resolution)
        now = per_second * (now_factors.get(tier, 1.0) if tier else 1.0) if per_second is not None else None
        price = new["credits_per_second"] * (new["factors"].get(tier, 1.0) if tier else 1.0)
        rows.append({"what": resolution or "any size", "unit": "a second", "usd": new["dollars"][resolution], "cost": round(cost, 2),
                     "now": None if now is None else round(now, 2), "new": round(price, 2),
                     "margin_now": _margin(now, cost), "margin_new": _margin(price, cost)})
    if new["min_credits"] is not None:
        cost = float(entry["least_usd"]) * per_usd
        rows.append({"what": "least a job", "unit": "a job", "usd": entry["least_usd"], "cost": round(cost, 2),
                     "now": row.get("min_credits"), "new": new["min_credits"],
                     "margin_now": _margin(row.get("min_credits"), cost), "margin_new": _margin(new["min_credits"], cost)})
    if new["per_picture"] is not None:
        cost = float(entry["usd_per_image"]) * per_usd
        now = factors.get(PER_PICTURE)
        rows.append({"what": "each picture given", "unit": "a picture", "usd": entry["usd_per_image"], "cost": round(cost, 2),
                     "now": now, "new": new["per_picture"], "margin_now": _margin(now, cost), "margin_new": _margin(new["per_picture"], cost)})
    stored_res = {k: float(v) for k, v in (factors.get("resolution") or {}).items()}
    changed = (per_second != new["credits_per_second"] or stored_res != new["factors"]
               or (new["min_credits"] is not None and row.get("min_credits") != new["min_credits"])
               or factors.get(PER_PICTURE) != new["per_picture"])
    write = {"credits_per_second": new["credits_per_second"], "resolution": new["factors"], "min_credits": new["min_credits"],
             PER_PICTURE: new["per_picture"]}
    return rows, changed, write


def _picture_entry(credits, workflow_id, model_id, listed, per_usd, markup):
    from .providers import openrouter_images as images
    entry = images.IMAGES[model_id]
    table, dollars = picture_price(model_id, per_usd, markup, listed)
    now_table = credits.image_table(workflow_id)
    rows = []
    for k, usd in dollars.items():
        resolution, _, quality = k.partition("|")
        cost = (usd + float(entry.get("per_job") or 0)) * per_usd
        chosen = {"resolution": resolution, "quality": quality}
        now = credits.table_price(now_table, chosen) if now_table else None
        price = credits.table_price(table, chosen)
        rows.append({"what": " ".join(x for x in (resolution, quality) if x) or "any size", "unit": "a picture", "usd": usd,
                     "cost": round(cost, 2), "now": now, "new": price, "margin_now": _margin(now, cost), "margin_new": _margin(price, cost)})
    each = max([images.per_ref(entry, k.split("|")[0]) for k in entry["usd"]] or [0])
    if each:
        given = lambda t: (max(t["per_reference"].values()) if isinstance(t.get("per_reference"), dict) else t.get("per_reference")) if t else None  # noqa: E731
        rows.append({"what": "each picture given", "unit": "a picture", "usd": each, "cost": round(each * per_usd, 2),
                     "now": given(now_table), "new": given(table), "margin_now": _margin(given(now_table), each * per_usd),
                     "margin_new": _margin(given(table), each * per_usd)})
    return rows, now_table != table, {IMAGE_PRICES: table}


def _eleven_entry(credits, workflow_id, model, per_usd, markup):
    from .providers import elevenlabs
    field, price = eleven_price(model, per_usd, markup)
    row, _ = _stored(credits, workflow_id)
    speech = model == elevenlabs.SPEECH
    usd = elevenlabs.USD_PER_1000_CHARACTERS if speech else elevenlabs.USD_PER_SOUND
    cost = usd * per_usd
    now = row.get(field) if speech else (credits.cost(workflow_id, elevenlabs.SOUND_DEFAULT_SECONDS) if row else None)
    rows = [{"what": "1,000 characters" if speech else "a sound effect", "unit": "1,000 characters" if speech else "a job",
             "usd": usd, "cost": round(cost, 2), "now": now, "new": price, "margin_now": _margin(now, cost), "margin_new": _margin(price, cost)}]
    changed = row.get(field) != price or (not speech and row.get("credits_per_second") not in (0, None))
    return rows, changed, {field: price}


def preview(state, listed=None):
    """Every paid model's cost, today's price and the new one: [{"workflow", "kind", "model", "name", "by_hand",
    "changed", "tick", "rows": [{"what", "unit", "usd", "cost", "now", "new", "margin_now", "margin_new"}]}], with
    the settings it is made at. `listed`: {workflow id: OpenRouter's current dollars}, from the catalog."""
    credits = state.credits
    per_usd, markup = credits.credits_per_usd, credits.paid_markup
    models = paid_models()
    hand = by_hand(state.db, [w for w, *_ in models])
    found, writes = [], {}
    for workflow_id, kind, model_id, name in models:
        rows, changed, write = _entry(credits, workflow_id, kind, model_id, listed, per_usd, markup)
        writes[workflow_id] = write
        found.append({"workflow": workflow_id, "kind": kind, "model": model_id, "name": name, "rows": rows,
                      "by_hand": workflow_id in hand, "changed": changed, "tick": changed and workflow_id not in hand})
    return {"models": found, "inr_per_usd": credits.inr_per_usd, "paid_markup": markup, "least_markup": credits.least_markup,
            "credits_per_usd": per_usd, "token": token_of(writes, credits.inr_per_usd, markup)}


def _entry(credits, workflow_id, kind, model_id, listed, per_usd, markup):
    """(rows shown, changed, what apply writes) of one paid model."""
    if kind == "video":
        return _video_entry(credits, workflow_id, model_id, (listed or {}).get(workflow_id), per_usd, markup)
    if kind == "image":
        return _picture_entry(credits, workflow_id, model_id, (listed or {}).get(workflow_id), per_usd, markup)
    return _eleven_entry(credits, workflow_id, model_id, per_usd, markup)


def token_of(writes, inr_per_usd, markup):
    """A short hash of every new price a preview showed: confirming sends it back, and a change since (the dollar, the
    markup, OpenRouter's listed price) is refused rather than written unseen."""
    text = json.dumps({"writes": writes, "inr_per_usd": inr_per_usd, "markup": markup}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class Changed(Exception):
    """The prices are no longer those the preview showed."""


CHANGED = "The prices changed since the preview: preview them again."


def apply(state, workflow_ids, listed=None, token=None):
    """Write the new prices of these workflows (only those: what was not ticked keeps its price), exactly as the preview
    with this `token` showed them: Changed when they are no longer those (None: no check, for the tests and scripts).
    Returns [(workflow id, name, what it was, what it is now)] for the audit log. A model's other settings (who it is
    offered to, its quality factors, the console's model prices) are kept."""
    credits, db = state.credits, state.db
    per_usd, markup = credits.credits_per_usd, credits.paid_markup
    models = paid_models()
    planned = {w: _entry(credits, w, kind, m, listed, per_usd, markup)[2] for w, kind, m, _ in models}
    if token is not None and token != token_of(planned, credits.inr_per_usd, markup):
        raise Changed(CHANGED)
    wanted = {str(w) for w in workflow_ids or []}
    done = []
    for workflow_id, kind, model_id, name in models:
        if workflow_id not in wanted:
            continue
        row, factors = _stored(credits, workflow_id)
        before = _words(row, factors)
        write = planned[workflow_id]
        if kind == "video":
            if write["resolution"]:
                factors["resolution"] = write["resolution"]
            else:
                factors.pop("resolution", None)
            if write[PER_PICTURE] is not None:
                factors[PER_PICTURE] = write[PER_PICTURE]
            else:
                factors.pop(PER_PICTURE, None)
            columns = {"credits_per_second": write["credits_per_second"]}
            if write["min_credits"] is not None:
                columns["min_credits"] = write["min_credits"]
        elif kind == "image":
            factors[IMAGE_PRICES] = write[IMAGE_PRICES]
            columns = {}
        else:
            columns = dict(write)
            if "base_credits" in columns:
                columns["credits_per_second"] = 0
        columns["factors"] = json.dumps(factors)
        if row:
            db.run("UPDATE workflow_pricing SET {} WHERE workflow = ?".format(", ".join(k + " = ?" for k in columns)),
                   (*columns.values(), workflow_id))
        else:   # a new row is offered to admins only, as the migrations made them
            columns.update(enabled=1, admins_only=1)
            db.run("INSERT INTO workflow_pricing (workflow, {}) VALUES (?, {})".format(", ".join(columns), ", ".join("?" * len(columns))),
                   (workflow_id, *columns.values()))
        credits.pricing_changed()
        row, factors = _stored(credits, workflow_id)
        done.append((workflow_id, name, before, _words(row, factors)))
    return done


def _words(row, factors):
    """A price row in a few words, for the audit log (shown credits)."""
    if not row:
        return "no price"
    parts = []
    if row.get("credits_per_second"):
        parts.append("{} cr/s".format(units.shown(row["credits_per_second"], 2)))
    if row.get("base_credits"):
        parts.append("{} cr a job".format(units.shown(row["base_credits"], 2)))
    if row.get("credits_per_1000_chars") is not None:
        parts.append("{} cr per 1,000 characters".format(units.shown(row["credits_per_1000_chars"], 2)))
    if row.get("min_credits"):
        parts.append("at least {} cr".format(units.shown(row["min_credits"], 2)))
    if factors.get("resolution"):
        parts.append(" ".join("{}p ×{:g}".format(k, float(v)) for k, v in sorted(factors["resolution"].items(), key=lambda kv: int(kv[0]))))
    if factors.get(PER_PICTURE):
        parts.append("+{} cr a picture".format(units.shown(factors[PER_PICTURE], 2)))
    table = factors.get(IMAGE_PRICES)
    if isinstance(table, dict):
        parts.append(", ".join("{} {} cr".format(k.strip("|") or "one size", units.shown(v, 2)) for k, v in (table.get("prices") or {}).items()))
    return "; ".join(parts) or "free"


# ---------------------------------------------------------------- MiniMax H3 on our own server

def h3_row(current):
    """The H3 price row the suggested prices make, from the one it has (None: none): 40 a second, no base price, no
    least, multipliers 1, and the suggested resolution, quality and length factors over its other factors."""
    row = dict(current or {}, workflow=H3)
    factors = _json(row.get("factors") or "{}")
    for group in ("resolution", "quality", "length"):
        factors[group] = dict(H3_PRICE[group])
    row.update(credits_per_second=H3_PRICE["credits_per_second"], base_credits=None, min_credits=None,
               resolution_multiplier=1, quality_multiplier=1, factors=json.dumps(factors))
    row.setdefault("enabled", 1)
    row.setdefault("admins_only", 0)
    return row


class _Suggested(credits_module.Credits):
    """The studio's Credits with H3's row as the suggested prices make it: what the preview's "new" is priced by,
    with the one pricing function (credits.costs) that charges it after."""

    def __init__(self, credits, row):
        super().__init__(credits.db, credits.settings)
        self._row = row

    def pricing(self, workflow_id):
        return self._row if workflow_id == H3 else super().pricing(workflow_id)


def h3_preview(state):
    """Today's price of H3 beside the suggested one, at each resolution, quality and length step; the new one priced by
    credits.costs on the suggested row, so the preview is what is charged after."""
    credits = state.credits
    suggested = _Suggested(credits, h3_row(credits.pricing(H3)))
    rows = []
    for resolution in (480, 720, 1080):
        for quality in ("low", "medium", "high"):
            for seconds in H3_LENGTHS:
                chosen = {"resolution": resolution, "quality": quality, "duration": seconds}
                rows.append({"resolution": "{}p".format(resolution), "quality": quality, "seconds": seconds,
                             "now": credits.cost(H3, seconds, chosen), "new": suggested.cost(H3, seconds, chosen)})
    return {"workflow": H3, "suggested": H3_PRICE, "rows": rows}


H3_COLUMNS = ("credits_per_second", "base_credits", "min_credits", "resolution_multiplier", "quality_multiplier", "factors")


def h3_apply(state):
    """Write the suggested H3 prices (h3_row): 40 a second and its factors, its base price, least and multipliers reset,
    other factors kept."""
    credits, db = state.credits, state.db
    current = credits.pricing(H3)
    row, factors = _stored(credits, H3)
    before = _words(row, factors) + _h3_factor_words(factors)
    new = h3_row(current)
    values = [new[c] for c in H3_COLUMNS]
    if current:
        db.run("UPDATE workflow_pricing SET {} WHERE workflow = ?".format(", ".join(c + " = ?" for c in H3_COLUMNS)), (*values, H3))
    else:
        db.run("INSERT INTO workflow_pricing (workflow, {}) VALUES (?, {})".format(", ".join(H3_COLUMNS), ", ".join("?" * len(H3_COLUMNS))),
               (H3, *values))
    credits.pricing_changed()
    row, factors = _stored(credits, H3)
    return before, _words(row, factors) + _h3_factor_words(factors)


def _h3_factor_words(factors):
    words = []
    for group in ("quality", "length"):
        if factors.get(group):
            words.append("{} {}".format(group, " ".join("{} ×{:g}".format(k, float(v)) for k, v in factors[group].items())))
    return ("; " + "; ".join(words)) if words else ""

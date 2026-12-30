"""Credits: what a generation costs, and charging and refunding users.

The price is what the customer asked for, never the GPU time it took: an image costs a flat amount, and a video,
a sound, a motion graphic, a title laid over a video or an upscale costs an amount per second of the result. An admin sets the rates in the
admin console (Pricing), for each kind and, where one needs its own, for a single workflow.

What was chosen changes the price too: a resolution and a quality each multiply it (FACTORS), so a 480p draft costs
less than a 1080p final. The factors are the studio's, set in the console, and a workflow may have its own.

A job is charged when it is queued and refunded if it fails or is cancelled. Credits belong to organizations: the
project decides who pays, and every charge goes through Credits.charge (or charge_up_to) with an explicit Payer.
"""

import contextvars
import math
import re
import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .db import as_everyone
from . import org_plan, units

# The rates a new installation starts with. Per generation for the kinds in PER_JOB, per second for the rest.
RATES = {"image": 40, "video": 20, "audio": 5, "motion": 30, "overlay": 10, "upscaler": 20, "capture": 50}
PER_JOB = ("image", "capture")
MOTION = "edit/motion"       # what a motion graphic is priced and filed under; it has no workflow file (a batch's rows too)
OVERLAY = "edit/overlay"     # what a motion graphic laid over a video the user has is priced under
CAPTURE = "edit/capture"     # a website captured (capture.py): a price a capture, the job's own workflow
ASSUMED_SECONDS = 5          # billed when a per-second workflow does not say how long its result is
# How much each resolution and quality multiplies the price, to begin with. 720p and final cost the rate itself; 768p (the
# short edge MiniMax H3 renders at) is priced as 720p. Quality is "draft"/"final" for most workflows and
# "low"/"medium"/"high" for some video ones. A picture is priced by its quality only, not its size.
FACTORS = {"resolution": {"480": 0.6, "720": 1.0, "1080": 2.0},
           "quality": {"draft": 0.5, "final": 1.0, "low": 0.6, "medium": 0.8, "high": 1.0}}
RESOLUTION_TIER = {480: "480", 720: "720", 768: "720", 1080: "1080"}
TIERS = ("480", "720", "1080")
# Resolutions an admin switched off (the console's Workflows section), in the setting "resolutions_off":
# {"video": ["1080"], "video/h3_all_in_one": ["480"]}. A kind's list holds for each of its workflows, a workflow's adds to it.
RESOLUTIONS_OFF = "resolutions_off"
# A paid picture model's own prices (OpenRouter's, migration 0034): kept in its pricing row's factors under this name.
IMAGE_PRICES = "image_prices"
# A paid video model's price for each picture given (frames too), in stored units, in its pricing row's factors (Task 9)
PER_PICTURE = "per_picture"
INR_PER_1000_CREDITS = 100
ELECTRICITY_INR_PER_KWH = 8
# What Anthropic charges for a Claude model, in US dollars per million tokens: (input, output, cache read, cache write).
# Claude Code writes its cache for an hour, at twice the input price. The first key in the model's name wins, so the
# older models come before the names Claude Code gives the current ones ("claude/opus" is Opus 5.5, as old records name
# it), Opus 5.5 and 5.6 before Opus 5 ("opus-5"), Sonnet 5.5 and 5.6 before Sonnet 5, Fable 5.2 and 5.1 before Fable 5.
# The Fable and Mythos rows stay for old records, though neither is offered any more. Read at
# https://platform.claude.com/docs/en/about-claude/pricing on 26 December 2026 (Task 9). Haiku 5.5's are for prompts up
# to 100,000 tokens; a request with a longer prompt pays HAIKU_LONG (token_usd).
CLAUDE_PRICES = (("fable-5-2", (8, 40, 0.20, 16)), ("mythos-5-2", (8, 40, 0.20, 16)),
                 ("fable-5-1", (10, 50, 0.25, 20)), ("mythos-5-1", (10, 50, 0.25, 20)),
                 ("fable-5", (10, 50, 1.00, 20)), ("mythos-5", (10, 50, 1.00, 20)),
                 ("fable", (10, 50, 0.25, 20)), ("mythos", (10, 50, 0.25, 20)),
                 ("opus-4", (5, 25, 0.50, 10)), ("opus-5-5", (4, 20, 0.20, 8)), ("opus-5-6", (4, 20, 0.20, 8)),
                 ("opus-5", (5, 25, 0.50, 10)), ("opus", (4, 20, 0.20, 8)),
                 ("sonnet-4", (3, 15, 0.30, 6)), ("sonnet-5-5", (2, 10, 0.10, 4)), ("sonnet-5-6", (2, 10, 0.10, 4)),
                 ("sonnet-5", (2, 10, 0.20, 4)), ("sonnet", (2, 10, 0.10, 4)),
                 ("haiku-4", (1, 5, 0.10, 2)), ("haiku", (0.10, 0.50, 0.01, 0.20)))
# Haiku 5.5 with a prompt over 100,000 tokens (all its input, cache reads and writes included), for each request.
HAIKU_LONG = (0.50, 2.50, 0.05, 1.00)
LONG_PROMPT = 100_000
# The landed US dollar (Task 9): the exchange rate, OpenRouter's 5.5% fee and a small margin for card charges. A value
# already stored is never changed; this is only what a new installation starts with.
INR_PER_USD = 100
LOW_INR_PER_USD = 98   # below this the console says the stored dollar may not cover the fees
PAID_MARKUP = 1.5      # OpenRouter's and ElevenLabs' models: our cost times this (Reprice paid models)
AGENT_MARKUP = 1.25    # Claude's tokens: what Anthropic charges times this (token_cost); a flat price is not multiplied
LEAST_MARKUP = 1.3     # the lowest a paid model may be priced: below cost times this is a warning and blocks Offer all


def _number(value):
    try:
        return float(value) >= 0
    except (TypeError, ValueError):
        return False


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _lines(value):
    """The lines of a resolution: 720, "720" or a choice named "768p" (the generation workflows' Resolution option)."""
    found = re.match(r"\s*(\d{3,4})\s*p?\s*$", str(value or ""), re.I)
    return int(found.group(1)) if found else None


def length_steps(factors):
    """A model's own length factors (Task 9: {"length": {"5": 1, "10": 1.5, "15": 2}}) as [(seconds, factor)] in order,
    or [] when it has none (priced by its seconds alone, as before)."""
    given = (factors or {}).get("length") if isinstance(factors, dict) else None
    if not isinstance(given, dict):
        return []
    found = []
    for step, factor in given.items():
        try:
            if float(step) > 0 and _number(factor):
                found.append((float(step), float(factor)))
        except (TypeError, ValueError):
            continue
    return sorted(found)


def length_factor(steps, seconds):
    """The factor of the first step at or above a clip's length, on its whole length; past the last step, the last's."""
    if not steps:
        return 1.0
    try:
        seconds = float(seconds or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    return next((factor for step, factor in steps if seconds <= step + 1e-9), steps[-1][1])


def kind_of(workflow_id):
    return {MOTION: "motion", OVERLAY: "overlay", CAPTURE: "capture"}.get(workflow_id) or workflow_id.split("/", 1)[0]


# The plan whose reservation pays for what is charged now: set by the plan runner while it queues a step (plans.py).
PREPAID = contextvars.ContextVar("prepaid", default=None)


class OverCap(HTTPException):
    """A charge that would take a person past their daily or monthly limit in an organization (Credits.charge): a 429,
    its detail the limit's words. `limit`: which limit stopped it, for the page's "Ask for more" (Task 6): {"period":
    "day"|"month", "org": the organization's ref, "need", "left"}; None for a plan's reservation (no limit to raise)."""

    def __init__(self, detail, limit=None):
        super().__init__(429, detail)
        self.limit = limit


class Credits:
    def __init__(self, db, settings):
        self.db = db
        self.settings = settings
        self.on_change = None   # (org_id) -> None: an organization's balance changed (main.py: its people's pages are told)

    @property
    def inr_per_1000(self):
        return float(self.db.setting("inr_per_1000_credits", INR_PER_1000_CREDITS))

    @property
    def electricity_rate(self):
        return float(self.db.setting("electricity_inr_per_kwh", ELECTRICITY_INR_PER_KWH))

    def rates(self):
        return {kind: float(self.db.setting("rate_" + kind, default)) for kind, default in RATES.items()}

    def llm_prices(self):
        """What a message to the agent costs, by model: {"claude/opus": 2}. A model not listed is free."""
        try:
            found = json.loads(self.db.setting("llm_prices", "{}") or "{}")
        except ValueError:
            found = {}
        return {str(k): int(v) for k, v in found.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0}

    def set_llm_price(self, model, credits):
        prices = self.llm_prices()
        if credits:
            prices[model] = int(credits)
        else:
            prices.pop(model, None)
        self.db.set_setting("llm_prices", json.dumps(prices))

    def llm_cost(self, model):
        return self.llm_prices().get(str(model or ""), 0)

    @property
    def inr_per_usd(self):
        """The landed dollar (Task 9): exchange rate, OpenRouter's fee and a margin for card charges."""
        return float(self.db.setting("inr_per_usd", INR_PER_USD))

    def _markup(self, key, default):
        try:
            value = float(self.db.setting(key, default))
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    @property
    def paid_markup(self):
        """What OpenRouter's and ElevenLabs' models are priced at: our cost times this (Reprice paid models)."""
        return self._markup("paid_markup", PAID_MARKUP)

    @property
    def agent_markup(self):
        """What Claude's tokens are charged at: Anthropic's price times this."""
        return self._markup("agent_markup", AGENT_MARKUP)

    @property
    def least_markup(self):
        """The lowest a paid model may be priced at: its cost times this."""
        return self._markup("least_markup", LEAST_MARKUP)

    @property
    def credits_per_usd(self):
        """Stored units one landed dollar is worth (1,000 at ₹100 a dollar)."""
        return self.inr_per_usd * 1000 / self.inr_per_1000 if self.inr_per_1000 > 0 else 0.0

    @staticmethod
    def token_prices(model, prompt=0):
        """Anthropic's prices for a Claude model ("claude/opus", "claude/claude-sonnet-5-5"), as in CLAUDE_PRICES, or None
        for a model that is not Claude's. `prompt`: one request's prompt in tokens (all its input): Haiku 5.5 over
        100,000 pays HAIKU_LONG."""
        name = str(model or "").lower()
        if not name.startswith("claude/"):
            return None
        found = next(((key, prices) for key, prices in CLAUDE_PRICES if key in name), None)
        if found is None:
            return None
        if found[0] == "haiku" and prompt > LONG_PROMPT:
            return HAIKU_LONG
        return found[1]

    @staticmethod
    def token_usd(model, tokens, one_request=False):
        """What Anthropic charges for these tokens ({"prompt", "cached", "written", "answer"}, as claude.judged counts
        them; "prompt" holds the other two), in US dollars, or None for a model that is not Claude's. Haiku 5.5's higher
        price for a prompt over 100,000 tokens is per request: it is used only when `tokens` are one request's
        (`one_request`). A turn's sum of several calls is charged at the lower price."""
        count = lambda key: max(0, int((tokens or {}).get(key) or 0))   # noqa: E731
        prices = Credits.token_prices(model, count("prompt") if one_request else 0)
        if not prices:
            return None
        read, written = count("cached"), count("written")
        fresh = max(0, count("prompt") - read - written)
        return (fresh * prices[0] + count("answer") * prices[1] + read * prices[2] + written * prices[3]) / 1e6

    def token_cost(self, model, tokens, one_request=False, markup=True):
        """Credits for the tokens one answer of a Claude model used: what Anthropic charges for them (token_usd), in
        rupees at the landed dollar, times the agent's markup (agent_markup; `markup=False`: our cost alone), in stored
        units, rounded up. 0 for a model that is not priced by its tokens. A flat price per message (llm_prices) is set
        over this, not added to it, and is never multiplied."""
        usd = self.token_usd(model, tokens, one_request) if tokens else None
        if not usd or self.inr_per_1000 <= 0:
            return 0
        return math.ceil(round(usd * self.credits_per_usd * (self.agent_markup if markup else 1), 6))

    def message_cost(self, model, tokens):
        """What one answer of the agent costs: the model's flat price per message when an admin set one, else its tokens."""
        return self.llm_cost(model) or self.token_cost(model, tokens)

    def pricing(self, workflow_id):
        """The workflow's own pricing, or None when it follows the rate of its kind. Kept in the shared cache with several
        processes (shared.py), dropped when a price changes (pricing_changed)."""
        read = lambda: self.db.one("SELECT * FROM workflow_pricing WHERE workflow = ?", (workflow_id,))   # noqa: E731
        return self.db.shared.cached("pricing", workflow_id, read) if self.db.shared is not None else read()

    def pricing_changed(self):
        """A workflow's price or audience changed: every process reads it again."""
        if self.db.shared is not None:
            self.db.shared.changed("pricing")

    def enabled(self, workflow_id, user=None):
        """Whether `user` may use the workflow: it is switched on and, while it is tried out by admins alone (the
        console's Workflows section), they are one. With no user, as for anyone who is not an admin."""
        row = self.pricing(workflow_id)
        if not row:
            return True
        return bool(row["enabled"]) and (not row["admins_only"] or bool(user and user.get("role") == "admin"))

    def enabled_of(self, workflow_ids, user=None):
        """The ids of these workflows `user` may use (enabled()), their pricing read in one query: the agent's turn and the
        Create page asked for each workflow of the catalog in turn."""
        ids = list(dict.fromkeys(workflow_ids))
        rows = {r["workflow"]: r for r in self.db.all("SELECT workflow, enabled, admins_only FROM workflow_pricing WHERE workflow = ANY(?)",
                                                      (ids,))} if ids else {}
        admin = bool(user and user.get("role") == "admin")
        return {i for i in ids if i not in rows or (bool(rows[i]["enabled"]) and (not rows[i]["admins_only"] or admin))}

    def rate_for(self, workflow_id):
        """(base credits, credits per second, multiplier) for one workflow."""
        kind = kind_of(workflow_id)
        rate = float(self.db.setting("rate_" + kind, RATES[kind])) if kind in RATES else 0   # its kind's rate alone, not all six
        base, per_second = (rate, 0) if kind in PER_JOB else (0, rate)
        row = self.pricing(workflow_id) or {}
        if row.get("base_credits") is not None:
            base = row["base_credits"]
        if row.get("credits_per_second") is not None:
            per_second = row["credits_per_second"]
        return base, per_second, row.get("resolution_multiplier", 1) * row.get("quality_multiplier", 1)

    def cost(self, workflow_id, seconds=None, chosen=None):
        """Credits for one job. `seconds` is the length of the result that was asked for, when it has one; `chosen`, what
        was picked (the job's context: its resolution and quality), which multiplies the price (factors)."""
        return self.costs(workflow_id, seconds, [chosen])[0]

    def costs(self, workflow_id, seconds, choices):
        """cost() of one workflow for each of several choices (an estimate prices every resolution and quality beside
        the one picked), its rates and factors read once: they were read again for each, nine queries a price.

        A generation workflow's model (the choice "model") at a resolution the console gave a price is priced at that
        price: credits a second for a video, a picture's credits for a picture (model_prices)."""
        table = self.image_table(workflow_id)
        if table is not None:   # a paid picture model: its own price at each size and quality, nothing multiplied
            return [self.table_price(table, chosen) for chosen in choices]
        base, per_second, multiplier = self.rate_for(workflow_id)
        seconds = ASSUMED_SECONDS if seconds is None else seconds
        found = self.factors(workflow_id) if any(choices) else None
        by_model = self.model_prices(workflow_id) if any(c and c.get("model") for c in choices) else {}
        row = self.pricing(workflow_id) or {}
        own_factors = self._json(row.get("factors") or "{}")
        steps = length_steps(own_factors)
        # A paid video model's price for each picture given (Task 9, its factors' PER_PICTURE: OpenRouter adds one for each)
        each_picture = own_factors.get(PER_PICTURE) if _number(own_factors.get(PER_PICTURE)) else 0
        priced = []
        for chosen in choices:
            own = (by_model.get(str((chosen or {}).get("model"))) or {}).get(str((chosen or {}).get("resolution")))
            if own is not None:
                price = own if kind_of(workflow_id) in PER_JOB else own * seconds
            else:
                # a long clip costs more than its seconds (Task 9, H3's length factors): the factor of its length's step
                length = length_factor(steps, (chosen or {}).get("duration") or seconds) if steps else 1.0
                price = (base + per_second * seconds) * multiplier * self.choice_factor(workflow_id, chosen, found) * length
            pictures = max(0, int((chosen or {}).get("pictures") or 0)) if each_picture else 0
            priced.append(math.ceil(round(price + float(each_picture or 0) * pictures, 6)))
        # The least one job costs (min_credits), for a price by the second: a paid model's own least (Runway Aleph's 56
        # cents a job, migration 0032). A voiceover's least (by its characters) is character_cost's.
        least = row.get("min_credits")
        if least and row.get("credits_per_1000_chars") is None:
            priced = [max(p, math.ceil(round(float(least), 6))) for p in priced]
        return priced

    def image_table(self, workflow_id):
        """A paid picture model's price table (its pricing row's factors, IMAGE_PRICES; migration 0034), or None: {"prices":
        {"<resolution>|<quality>": credits}, "default": the key of the provider's default, "per_reference": credits a
        picture given (or by resolution), "per_job", "per_prompt_byte"}. No other model has one, so no other price changes."""
        found = self._json((self.pricing(workflow_id) or {}).get("factors") or "{}").get(IMAGE_PRICES)
        if not isinstance(found, dict) or not isinstance(found.get("prices"), dict):
            return None
        return found

    @staticmethod
    def table_price(table, chosen):
        """Credits for one picture by its price table: the price of the chosen resolution and quality (the default's where
        a choice is not shown), with what the pictures given, the job and the prompt add, rounded up. None when that
        size and quality has no price of its own: the job is refused, never priced at another rate."""
        chosen = chosen or {}
        default_resolution, _, default_quality = str(table.get("default") or "|").partition("|")
        resolution = str(chosen.get("resolution") or default_resolution)
        quality = str(chosen.get("quality") or default_quality)
        picture = table["prices"].get("{}|{}".format(resolution, quality))
        if not _number(picture):
            return None
        each = table.get("per_reference") or 0
        each = each.get(resolution, max(each.values(), default=0)) if isinstance(each, dict) else each
        total = (float(picture) + float(each or 0) * max(0, int(chosen.get("references") or 0))
                 + float(table.get("per_job") or 0) + float(table.get("per_prompt_byte") or 0) * max(0, int(chosen.get("prompt_bytes") or 0)))
        return math.ceil(round(total, 6))

    def character_cost(self, workflow_id, count):
        """Credits for a job priced by its characters (a voiceover: workflow_pricing.credits_per_1000_chars, migration
        0031): that many for each 1,000, rounded up, and at least min_credits. None when the workflow has no such price."""
        row = self.pricing(workflow_id) or {}
        per_1000 = row.get("credits_per_1000_chars")
        if per_1000 is None:
            return None
        least = row.get("min_credits") or 0
        return max(math.ceil(round(float(least), 6)), math.ceil(round(float(per_1000) * max(0, int(count)) / 1000, 6)))

    def model_prices(self, workflow_id):
        """The console's prices of a generation workflow's models: {model: {resolution: credits}}, credits a second for
        a video and a picture's for a picture. Kept in its pricing row's factors, as "models"."""
        found = self._json((self.pricing(workflow_id) or {}).get("factors") or "{}").get("models")
        if not isinstance(found, dict):
            return {}
        return {str(m): {str(r): float(v) for r, v in res.items() if _number(v)} for m, res in found.items() if isinstance(res, dict)}

    def set_model_prices(self, workflow_id, prices):
        """Set (or, with an empty value, take away) the console's prices of a generation workflow's models."""
        row = self.pricing(workflow_id)
        factors = self._json((row or {}).get("factors") or "{}")
        kept = {str(m): {str(r): float(v) for r, v in (res or {}).items() if _number(v) and float(v) >= 0}
                for m, res in (prices or {}).items() if isinstance(res, dict)}
        factors["models"] = {m: res for m, res in kept.items() if res}
        if row is None:
            self.db.run("INSERT INTO workflow_pricing (workflow, factors) VALUES (?, ?)", (workflow_id, json.dumps(factors)))
        else:
            self.db.run("UPDATE workflow_pricing SET factors = ? WHERE workflow = ?", (json.dumps(factors), workflow_id))
        self.pricing_changed()
        return factors["models"]

    def factors(self, workflow_id=None):
        """The resolution and quality factors in force: the studio's (setting price_factors, over FACTORS), and over them
        a workflow's own, when it has some (workflow_pricing.factors)."""
        found = {group: dict(values) for group, values in FACTORS.items()}
        for layer in (self._json(self.db.setting("price_factors", "") or "{}"),
                      self._json((self.pricing(workflow_id) or {}).get("factors") or "{}") if workflow_id else {}):
            for group in found:
                found[group].update({str(k): float(v) for k, v in (layer.get(group) or {}).items() if _number(v)})
        return found

    def choice_factor(self, workflow_id, chosen, found=None):
        """What the chosen resolution and quality multiply a workflow's price by (1 for what has no factor). found: the
        workflow's factors() when they were read already."""
        if not chosen:
            return 1.0
        found, factor = found or self.factors(workflow_id), 1.0
        tier = RESOLUTION_TIER.get(_lines(chosen.get("resolution")))
        if tier and kind_of(workflow_id) not in PER_JOB:   # a picture is priced by its quality, not its size
            factor *= found["resolution"].get(tier, 1.0)
        if chosen.get("quality") is not None:
            factor *= found["quality"].get(str(chosen["quality"]), 1.0)
        return factor

    # ------------------------------------------------------------ resolutions switched off

    def resolutions_off(self):
        """Every switch: {kind or workflow id: ["1080", ...]}, the tiers in TIERS order."""
        found = self._json(self.db.setting(RESOLUTIONS_OFF, "") or "{}")
        return {str(key): [t for t in TIERS if t in {str(v) for v in values}]
                for key, values in found.items() if isinstance(values, list) and any(str(v) in TIERS for v in values)}

    def set_resolutions_off(self, key, tiers):
        """Switch off these tiers ("480", "720", "1080") for a kind or one workflow; an empty list switches them all on."""
        switches = self.resolutions_off()
        tiers = [t for t in TIERS if t in {str(v) for v in tiers or []}]
        if tiers:
            switches[str(key)] = tiers
        else:
            switches.pop(str(key), None)
        self.db.set_setting(RESOLUTIONS_OFF, json.dumps(switches))
        return tiers

    def tiers_off(self, workflow_id):
        """The tiers switched off for a workflow: its kind's and its own."""
        switches = self.resolutions_off()
        return set(switches.get(kind_of(workflow_id), [])) | set(switches.get(workflow_id, []))

    def allowed_resolutions(self, workflow_id, offered=(480, 720, 768, 1080)):
        """The resolutions of `offered` (a workflow's, as workflows.describe lists them) that are not switched off. What
        the agent may choose from; a job asked at another one is made at the next one allowed (fit_resolution)."""
        off = self.tiers_off(workflow_id)
        return [r for r in offered if RESOLUTION_TIER.get(_int(r)) not in off]

    def fit_resolution(self, workflow_id, resolution, offered=(480, 720, 768, 1080)):
        """(the resolution a job is made at, a note saying why it is not the one asked for, or ""). A switched-off one
        steps down to the largest allowed below it, or else up to the smallest allowed above it. ValueError when the
        workflow has none left."""
        asked = _int(resolution)
        allowed = self.allowed_resolutions(workflow_id, offered)
        if asked is None or asked in allowed or RESOLUTION_TIER.get(asked) is None:
            return resolution, ""
        if not allowed:
            raise ValueError("Every resolution of this workflow is switched off for now. Try another workflow.")
        below = [r for r in allowed if r < asked]
        used = max(below) if below else min(allowed)
        return used, "{}p is switched off for this workflow, so it is made at {}p.".format(asked, used)

    @staticmethod
    def _json(text):
        if isinstance(text, dict):   # a JSON column read as what it holds
            return text
        try:
            found = json.loads(text)
        except (TypeError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}


    # ------------------------------------------------------------ who pays, and the limits (Task 5)
    #
    # Credits belong to organizations (8-organization-credits-only.md): the project decides who pays (payer_for), never
    # the page. One charging path (charge, charge_up_to), with an explicit Payer: the limits of the person who uses them
    # (their day and month in settings.time_zone, by their role or their own) and the organization's balance are checked,
    # the credits taken and the event written in one transaction, with the rows locked in one order (_lock): the member,
    # then the module and the project (Task 14, module_limits.py), then the organization. A refund goes to the payer of the charge it gives
    # back, and lowers the use of that charge's day and month (refund). A person is never charged any more; their old
    # credits only get back what work paid before the change gives back (and are closed again: CLOSED).

    def payer_for(self, user, project_id):
        """Who pays for work started by `user` in this project or module: its organization, the person who starts it.
        Refused (409 OLDER) in an older project or none, refused when the organization is deleted or switched off, when
        the person is no longer in it, or is a Viewer there (orgs.VIEW_ONLY: a Viewer spends nothing). A Studio admin
        is the one exception to "in it": their work there is paid by that organization (orgs.studio_admin). The caller
        has checked the person's role in the project."""
        from . import orgs, sharing
        top, _ = sharing.top_of(self.db, project_id) if project_id else (None, None)
        if not top or not top.get("org_id"):
            raise HTTPException(409, sharing.OLDER if top else sharing.NO_PROJECT)
        with as_everyone():
            org = self.db.one("SELECT id, name, deleted, switched_off FROM organizations WHERE id = ?", (top["org_id"],))
        if org is None or org["deleted"]:
            raise HTTPException(409, "This project's organization was deleted.")
        if org["switched_off"]:
            raise HTTPException(403, SWITCHED_OFF.format(org["name"]))
        role = orgs.acting_role(self.db, org["id"], user["id"])
        if role is None:
            raise HTTPException(403, orgs.LEFT)
        if not orgs.may_make(role):
            raise HTTPException(403, orgs.VIEW_ONLY.format(org["name"]))
        return Payer(org["id"], user["id"], project_id, org["name"], top_id=top["id"])

    def saved_payer(self, org_id, user_id, project_id=None, prepaid=False):
        """The Payer saved with a job, plan or turn (its org_id and person), as it was when the work started."""
        name = ""
        if org_id:
            with as_everyone():
                row = self.db.one("SELECT name FROM organizations WHERE id = ?", (org_id,))
            name = row["name"] if row else ""
        from . import module_limits
        return Payer(org_id, user_id, project_id, name, prepaid, top_id=module_limits.top_id_of(self.db, project_id))

    def periods(self, now=None):
        """(start of today, start of tomorrow, start of this month, start of next month), in seconds: the calendar day and
        month in the studio's time zone (settings.time_zone). Nothing is reset: use is counted from these starts."""
        zone = ZoneInfo(self.db.time_zone)
        local = datetime.fromtimestamp(clock() if now is None else now, zone)
        day = datetime(local.year, local.month, local.day, tzinfo=zone)
        tomorrow = day.date() + timedelta(days=1)
        month = datetime(local.year, local.month, 1, tzinfo=zone)
        later = datetime(local.year + (local.month == 12), local.month % 12 + 1, 1, tzinfo=zone)
        return (day.timestamp(), datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=zone).timestamp(),
                month.timestamp(), later.timestamp())

    def used(self, org_id, user_id, now=None):
        """(used today, used this month) of a person in an organization: its charges less refunds, each refund counted on
        the day of the charge it gives back (charged_at). Never below 0."""
        day, tomorrow, month, later = self.periods(now)
        with as_everyone():
            row = self.db.one(
                "SELECT COALESCE(-SUM(amount) FILTER (WHERE COALESCE(charged_at, created) >= to_timestamp(?) "
                "AND COALESCE(charged_at, created) < to_timestamp(?)), 0) AS day, "
                "COALESCE(-SUM(amount), 0) AS month FROM credit_events WHERE org_id = ? AND user_id = ? AND reason IN ('generation', 'agent', 'refund') "
                "AND COALESCE(charged_at, created) >= to_timestamp(?) AND COALESCE(charged_at, created) < to_timestamp(?)",
                (day, tomorrow, org_id, user_id, month, later))
        return max(0, int(row["day"] or 0)), max(0, int(row["month"] or 0))

    def used_by_person(self, org_id, now=None):
        """`used` for everyone in an organization at once, in one query (Manage team, Task 35): {user id: (today, this
        month)}. Someone who used nothing this month is not in it (0, 0)."""
        day, tomorrow, month, later = self.periods(now)
        with as_everyone():
            rows = self.db.all(
                "SELECT user_id, COALESCE(-SUM(amount) FILTER (WHERE COALESCE(charged_at, created) >= to_timestamp(?) "
                "AND COALESCE(charged_at, created) < to_timestamp(?)), 0) AS day, "
                "COALESCE(-SUM(amount), 0) AS month FROM credit_events WHERE org_id = ? AND reason IN ('generation', 'agent', 'refund') "
                "AND COALESCE(charged_at, created) >= to_timestamp(?) AND COALESCE(charged_at, created) < to_timestamp(?) "
                "GROUP BY user_id",
                (day, tomorrow, org_id, month, later))
        return {r["user_id"]: (max(0, int(r["day"] or 0)), max(0, int(r["month"] or 0))) for r in rows}

    def limits_of(self, org, member, now=None, raised=True):
        """(daily limit, monthly limit) of a member (their organization_members row, with role) in `org` (its row): None
        for no limit, 0 a real limit. The Owner has none; a person's own ('own' or 'none') before their role's. With
        `raised` (the default), a raise allowed "for today" or "for this month" (Task 6, limit_requests.py) is added
        until its end (`*_raise_until`, the next midnight or the 1st): it ends by itself, nothing resets it."""
        if member["role"] == "owner":
            return None, None
        found = []
        at = None
        for period in ("day", "month"):
            rule = member.get(period + "_rule") or "role"
            from . import orgs   # a Manager follows the Managers' limits (the columns the Admins had), a Creator the Creators'
            limit = (None if rule == "none" else member[period + "_limit"] if rule == "own"
                     else org.get("{}_{}".format(orgs.limit_role(member["role"]), period)))
            until = member.get(period + "_raise_until")
            if raised and limit is not None and until and member.get(period + "_raise"):
                at = (clock() if now is None else now) if at is None else at
                if until > at:
                    limit += int(member[period + "_raise"])
            found.append(limit)
        return found[0], found[1]

    def standing(self, org_id, user_id, now=None):
        """What a person sees of an organization's credits: {"balance", "day_limit", "month_limit", "used_today",
        "used_month", "left_today", "left_month" (None: no limit), "day_resets", "month_resets" (seconds)}."""
        with as_everyone():
            org = self.db.one("SELECT * FROM organizations WHERE id = ?", (org_id,))
            member = self.db.one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ?", (org_id, user_id))
        if org is None:
            return None
        from . import orgs
        free = orgs.studio_admin(self.db, user_id)   # a Studio admin: no limit shown, none stops them (Task 32)
        day_limit, month_limit = self.limits_of(org, member, now) if member and not free else (None, None)
        used_today, used_month = self.used(org_id, user_id, now)
        _, tomorrow, _, later = self.periods(now)
        left = lambda limit, used: None if limit is None else max(0, limit - used)   # noqa: E731
        base = self.limits_of(org, member, now, raised=False) if member and not free else (None, None)
        raises = [0 if a is None or b is None else a - b for a, b in zip((day_limit, month_limit), base)]
        return {"balance": int(org["credits"]), "day_limit": day_limit, "month_limit": month_limit, "used_today": used_today,
                # what of each limit is a raise allowed until the day or month ends (Task 6): 0 when none
                "day_raise": raises[0], "month_raise": raises[1],
                "used_month": used_month, "left_today": left(day_limit, used_today), "left_month": left(month_limit, used_month),
                "day_resets": tomorrow, "month_resets": later, "switched_off": bool(org["switched_off"]),
                # when each starts again, in words of the studio's time zone (the page's clock may be elsewhere)
                "day_resets_words": "at midnight", "month_resets_words": "on " + _day_name(later, self.db.time_zone),
                # the plan it has (Task 29 Fix 7): its name and credits for everyone, its price and date for the Owner
                # and Admins only (org_plan.shown)
                "plan": org_plan.shown(org, member["role"] if member else None, self.db.time_zone)}

    def standings(self, user_id, now=None):
        """Every organization the person is in, with what they may see of its credits (standing): {ref: {...}}. Their
        own use only, never another member's. For the live message and the top bar."""
        with as_everyone():
            rows = self.db.all("SELECT o.id, o.ref, o.name, m.role FROM organization_members m JOIN organizations o ON o.id = m.org_id "
                               "WHERE m.user_id = ? AND o.deleted IS NULL ORDER BY o.id", (user_id,))
        found = {}
        for row in rows:
            self._shown_standing(found, row, user_id, now)
        return found

    def standing_in(self, user_id, org_id, now=None):
        """Task 47: of `standings`, only this one organization ({ref: {...}}), for a live message about a change there;
        {} when the person is not (or no longer) in it, or it is deleted. Their own use only, never another member's."""
        with as_everyone():
            row = self.db.one("SELECT o.id, o.ref, o.name, m.role FROM organization_members m JOIN organizations o ON o.id = m.org_id "
                              "WHERE m.user_id = ? AND o.id = ? AND o.deleted IS NULL", (user_id, org_id))
        found = {}
        if row is not None:
            self._shown_standing(found, row, user_id, now)
        return found

    def _shown_standing(self, found, row, user_id, now):
        """One organization's entry of `standings` ({"id", "ref", "name", "role"} of the membership row) put in `found`."""
        standing = self.standing(row["id"], user_id, now)
        if standing is not None:
            found[row["ref"]] = dict(standing, name=row["name"], role=row["role"])
            if row["role"] == "owner":   # the low balance warning (Task 6), for the one who can ask for more
                from . import org_usage
                found[row["ref"]]["low"] = org_usage.low_balance(self.db, row["id"])

    def _lock(self, payer, checked=True):
        """Inside the charge's transaction: the rows it reads, locked in one order for every charge, so two at once wait
        for each other and never deadlock: the member, then the module and its project (module_limits.lock, Task 14),
        then the organization. Returns (organization, member or None, {"module", "top"}). `checked`: the organization
        must be open and switched on, and the person still in it and not a Viewer (a Studio admin needn't be in it) (a
        charge for work done already, charge_up_to, asks none of these)."""
        from . import module_limits
        member = self.db.one("SELECT * FROM organization_members WHERE org_id = ? AND user_id = ? FOR UPDATE",
                             (payer.org_id, payer.user_id))
        scope = module_limits.lock(self.db, payer)
        # FOR NO KEY UPDATE: a job or plan row naming the organization (a foreign key, FOR KEY SHARE) does not wait on it,
        # nor it on them; two charges still wait for each other. The module and project locks take the same kind.
        org = self.db.one("SELECT * FROM organizations WHERE id = ? FOR NO KEY UPDATE", (payer.org_id,))
        if org is None:
            raise HTTPException(409, "This project's organization was deleted.")
        if checked:
            from . import orgs
            if org["deleted"]:
                raise HTTPException(409, "This project's organization was deleted.")
            if org["switched_off"]:
                raise HTTPException(403, SWITCHED_OFF.format(org["name"]))
            if member is None and not orgs.studio_admin(self.db, payer.user_id):
                raise HTTPException(403, orgs.LEFT)
            if member is not None and not orgs.may_make(member["role"]) and not orgs.studio_admin(self.db, payer.user_id):
                raise HTTPException(403, orgs.VIEW_ONLY.format(org["name"]))
        return org, member, scope

    def hold(self, payer):
        """Inside the caller's transaction: the payer's rows locked (_lock) before anything else is written, so a job
        queued with its charge never waits on a lock it holds itself."""
        _payer_needed(payer)
        with as_everyone():
            return self._lock(payer)

    def problem(self, payer, amount, now=None):
        """Why a charge of `amount` can't be made now, in words, or None: an early no before the work starts (charge()
        asks again with the rows locked, as it takes the credits)."""
        try:
            self.check(payer, amount, now)
        except HTTPException as refused:
            return refused.detail
        return None

    def check(self, payer, amount, now=None):
        """The early no of problem() as its HTTP answer: 429 a limit, 402 the balance, 403/409 the organization. A plan's
        step (PREPAID) is not checked against the limits again."""
        _payer_needed(payer)
        plan = PREPAID.get()
        with self.db.transaction(), as_everyone():
            org, member, scope = self._lock(payer)
            if plan is None:
                self._fits(payer, org, member, amount, now, scope=scope)
                return
        from . import guardrails   # a plan's step: paid from its reservation, never more than is left of it
        problem = guardrails.plan_step_problem(self.db, plan, payer.user_id, amount)
        if problem:
            raise OverCap(problem)

    def _fits(self, payer, org, member, amount, now, limits=True, scope=None):
        """Raises when `amount` does not fit: the person's day, then their month (OverCap, 429; with `limits`), then the
        module's and the project's limits (OverCap; always, for everybody: Task 14), then the balance (NoCredits, 402),
        each in its own plain words. A Studio admin passes every limit of a person, project or module (only the balance
        holds: orgs.studio_admin)."""
        if amount <= 0:
            return
        from . import orgs
        free = orgs.studio_admin(self.db, payer.user_id)
        if limits and not free:
            day_limit, month_limit = self.limits_of(org, member, now)
            if day_limit is not None or month_limit is not None:
                used_today, used_month = self.used(org["id"], payer.user_id, now)
                if day_limit is not None and used_today + amount > day_limit:
                    left = max(0, day_limit - used_today)
                    raise OverCap(DAY.format(left=_n(left), org=org["name"], need=_n(amount)),
                                  {"period": "day", "org": org.get("ref"), "need": int(amount), "left": left})
                if month_limit is not None and used_month + amount > month_limit:
                    _, _, _, later = self.periods(now)
                    left = max(0, month_limit - used_month)
                    raise OverCap((MONTH_REACHED if left == 0 else MONTH).format(
                        left=_n(left), org=org["name"], need=_n(amount), on=_day_name(later, self.db.time_zone)),
                        {"period": "month", "org": org.get("ref"), "need": int(amount), "left": left})
        from . import module_limits
        if not free:
            module_limits.fits(self.db, org, scope, amount)
        if org["credits"] < amount:
            raise NoCredits(EMPTY.format(org=org["name"], left=_n(org["credits"]), need=_n(amount),
                                         ask=ASK_ADMIN if member and member["role"] == "owner" else ASK_OWNER))

    def charge(self, payer, amount, reason, job_id=None, note="", cap=True, plan_id=None, model=None, cost_usd=None):
        """Take `amount` credits from the payer's organization for work its person starts. `cap` (the default): the
        person's daily and monthly limits hold; cap=False only for what a Studio admin decides (the console's run
        again). The balance always holds. Over a limit: OverCap (429); over the balance: NoCredits (402); the words say
        which, by name. Nothing is ever charged to a person (no organization: 409, sharing.OLDER).

        While a plan's step is queued (PREPAID), a generation is paid from what was reserved for the plan at its
        approval: not checked against the limits again (they were at approval), and only what the reservation lacks is
        charged now. Returns True."""
        _payer_needed(payer)
        if amount <= 0:
            return True
        plan = PREPAID.get()
        if plan is not None and reason == "generation":
            return self._charge_plan(payer, plan, amount, reason, job_id, note)
        self._charge(payer, amount, reason, job_id, note, cap, plan_id, model, cost_usd)
        return True

    def _charge_plan(self, payer, plan, amount, reason, job_id, note):
        """A plan's step paid from its reservation, never more than is left of it: checked again with the plan's row
        locked, and a step that would need more is refused (its plan was approved at a lower price), never charged to
        the balance past the limits."""
        from . import guardrails
        with self.db.transaction():
            row = self.db.one("SELECT reserved_left, org_id FROM agent_plans WHERE id = ? AND user_id = ? FOR UPDATE", (plan, payer.user_id))
            if row is not None and row["org_id"] and row["org_id"] != payer.org_id:
                raise HTTPException(409, "This plan is paid by another organization.")
            problem = guardrails.plan_step_problem(self.db, plan, payer.user_id, amount)
            if problem:
                raise OverCap(problem)
            self.db.run("UPDATE agent_plans SET reserved_left = reserved_left - ? WHERE id = ?", (amount, plan))
        return True

    def _charge(self, payer, amount, reason, job_id=None, note="", cap=True, plan_id=None, model=None, cost_usd=None, now=None):
        """The one place credits are taken: the rows locked (_lock), the limits (with `cap`) and the balance checked, the
        balance lowered and the event written, in one transaction."""
        with self.db.transaction(), as_everyone():
            org, member, scope = self._lock(payer)
            self._fits(payer, org, member, amount, now, limits=cap, scope=scope)
            self.db.run("UPDATE organizations SET credits = credits - ? WHERE id = ?", (amount, org["id"]))
            self._log(payer.user_id, -amount, reason, job_id, note, payer.project_id, org_id=org["id"], plan_id=plan_id,
                      model=model, cost_usd=cost_usd, top_id=_top(scope, payer))
        self._changed(org["id"])

    def charge_up_to(self, payer, amount, reason, note="", model=None, cost_usd=None):
        """A charge for what was already used (an answer's tokens): the real price, even past the person's limits, but
        never more than the balance (all of it when it is less). Made even after the person left or the organization was
        switched off: the payer saved when the work started pays. Returns what was taken."""
        _payer_needed(payer)
        if amount <= 0:
            return 0
        with self.db.transaction(), as_everyone():
            org, _, scope = self._lock(payer, checked=False)
            taken = min(int(amount), int(org["credits"]))
            if taken > 0:
                self.db.run("UPDATE organizations SET credits = credits - ? WHERE id = ?", (taken, org["id"]))
                self._log(payer.user_id, -taken, reason, None, note, payer.project_id, org_id=org["id"], model=model, cost_usd=cost_usd,
                          top_id=_top(scope, payer))
        if taken > 0:
            self._changed(org["id"])
        return max(taken, 0)

    def refund(self, org_id, user_id, amount, charged_at, job_id=None, note="", project_id=None, plan_id=None, top_id=None):
        """Give back what a charge took: to the organization that paid it (even if the person has left, the project moved
        or the module was deleted since), lowering the person's use on the day and month of that charge (`charged_at`),
        and the use of the module and project of that charge (`project_id`, `top_id`: the original's, Task 14).
        A charge from before this change (no organization) goes back to the person, and their old credits are closed
        again at once once they were closed (CLOSED): they stay at 0. Inside the caller's transaction when there is one."""
        if amount <= 0:
            return 0
        with self.db.transaction(), as_everyone():
            if org_id:
                self.db.run("UPDATE organizations SET credits = credits + ? WHERE id = ?", (amount, org_id))
                self._log(user_id, amount, "refund", job_id, note, project_id, org_id=org_id, charged_at=charged_at, plan_id=plan_id,
                          top_id=top_id)
            else:
                self.db.one("SELECT id FROM users WHERE id = ? FOR UPDATE", (user_id,))
                self.db.run("UPDATE users SET credits = credits + ? WHERE id = ?", (amount, user_id))
                self._log(user_id, amount, "refund", job_id, note, project_id, charged_at=charged_at, plan_id=plan_id)
                # read here, not from the settings cache: the closing script writes it from its own process
                if self.db.one("SELECT 1 FROM settings WHERE key = ?", (CLOSED_MARK,)):
                    self.db.run("UPDATE users SET credits = credits - ? WHERE id = ?", (amount, user_id))
                    self._log(user_id, -amount, CLOSED, job_id, "Refund of work paid with old credits", project_id)
        if org_id:
            self._changed(org_id)
        return amount

    def original(self, job_id=None, plan_id=None):
        """The charge a refund gives back ({"org_id", "project_id", "top_id", "at"}): a job's own (by its id); else, of a plan, its
        reservation still unspent, the first one first (FIFO: "Reserved for plan N" events, not later charges). None
        when there is no such event (work charged before this change named neither)."""
        with as_everyone():
            if job_id:
                row = self.db.one("SELECT org_id, project_id, top_id, COALESCE(charged_at, created) AS at FROM credit_events "
                                  "WHERE job_id = ? AND reason = 'generation' AND amount < 0 ORDER BY id LIMIT 1", (job_id,))
                if row or not plan_id:
                    return row
            if plan_id:
                return self.db.one("SELECT org_id, project_id, top_id, COALESCE(charged_at, created) AS at FROM credit_events "
                                   "WHERE plan_id = ? AND reason = 'generation' AND amount < 0 AND note LIKE 'Reserved for plan %' "
                                   "ORDER BY id LIMIT 1", (plan_id,))
        return None

    def grant(self, org_id, amount, by_user_id, note=""):
        """A Studio admin adds credits to an organization (or takes them, with a negative amount; never below 0). The
        event names the admin as its person, reason "admin grant". Returns (the change made, the new balance)."""
        with self.db.transaction(), as_everyone():
            org = self.db.one("SELECT id, credits FROM organizations WHERE id = ? FOR NO KEY UPDATE", (org_id,))
            if org is None:
                raise HTTPException(404, "No such organization.")
            made = max(int(amount), -int(org["credits"]))
            if made:
                self.db.run("UPDATE organizations SET credits = credits + ? WHERE id = ?", (made, org_id))
                self._log(by_user_id, made, "admin grant", None, note, None, org_id=org_id)
            balance = int(org["credits"]) + made
        if made:
            self._changed(org_id)
        return made, balance

    def balance_of(self, org_id):
        with as_everyone():
            row = self.db.one("SELECT credits FROM organizations WHERE id = ?", (org_id,))
        return int(row["credits"]) if row else 0

    def balance(self, user_id):
        """A person's own old credits (before organizations): nothing spends them any more; they are closed at go-live."""
        row = self.db.one("SELECT credits FROM users WHERE id = ?", (user_id,))
        return row["credits"] if row else 0

    def _changed(self, org_id):
        """An organization's balance changed: its people's open pages are told (main.py sets on_change). Never from inside
        a transaction: the pages would be told before it is kept, and the work handed to the event loop would carry the
        transaction's connection into another thread. The caller that opened it tells them once it is kept."""
        from .db import _IN_TRANSACTION
        open_one = _IN_TRANSACTION.get()
        if open_one is not None and open_one[0] is self.db:
            return
        if self.on_change is not None:
            try:
                self.on_change(org_id)
            except Exception as problem:   # telling the pages never undoes a charge
                print("The pages could not be told of a balance change: {}".format(problem))

    def _log(self, user_id, amount, reason, job_id, note="", project_id=None, org_id=None, charged_at=None, plan_id=None,
             model=None, cost_usd=None, top_id=None):
        """Write one event. `top_id`: the project its module (`project_id`) is in (Task 14), looked up when not given: a
        refund names its charge's, so a deleted module's use stays in its project's total."""
        if project_id and not top_id:
            from . import module_limits
            top_id = module_limits.top_id_of(self.db, project_id)
        self.db.run("INSERT INTO credit_events (user_id, amount, reason, job_id, note, created, project_id, org_id, charged_at, "
                    "plan_id, model, cost_usd, top_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (user_id, amount, reason, job_id, note, clock(), project_id, org_id, charged_at, plan_id, model, cost_usd, top_id))


class Payer:
    """Who pays for a piece of work, fixed when it starts and saved with it (jobs, agent_plans, agent_turns): the
    organization (`org_id`; None only for work paid with a person's old credits, which is never charged again), the
    person who started it, the project or module it is in, the organization's name for the words. `prepaid`: inside
    work that was charged already (a job's captions, its review): a paid call there needs no balance left."""

    __slots__ = ("org_id", "user_id", "project_id", "org_name", "prepaid", "top_id")

    def __init__(self, org_id, user_id, project_id=None, org_name="", prepaid=False, top_id=None):
        self.org_id, self.user_id, self.project_id, self.org_name, self.prepaid = org_id, user_id, project_id, org_name, prepaid
        self.top_id = top_id   # the project its module is in (Task 14): kept on its events, even after the module is deleted

    def __repr__(self):
        return "Payer(org={}, user={}, project={})".format(self.org_id, self.user_id, self.project_id)


def _payer_needed(payer):
    """Nothing is charged to a person any more, by any route: a charge names an organization."""
    if not isinstance(payer, Payer) or not payer.org_id:
        from . import sharing
        raise HTTPException(409, sharing.OLDER)


def _n(amount):
    """Stored units in a sentence: the credits people see (Task 8)."""
    return units.shown(amount)


def _day_name(seconds, zone):
    found = datetime.fromtimestamp(seconds, ZoneInfo(zone))
    return "{} {}".format(found.day, found.strftime("%B"))


class NoCredits(HTTPException):
    """A charge the organization's balance can't pay: a 402, its detail EMPTY's words."""

    def __init__(self, detail):
        super().__init__(402, detail)


# What stops a charge, in plain words (2-video-links-and-organizations.md, 3.4; file 8 for who to ask).
DAY = "You have {left} credits left today in {org}. This needs {need}."
MONTH = "You have {left} credits left this month in {org}. This needs {need}. It starts again on {on}."
MONTH_REACHED = "You've reached your monthly limit in {org}. It starts again on {on}."
EMPTY = "{org} has {left} credits left. This needs {need}. {ask}"
ASK_OWNER = "Ask its owner."
ASK_ADMIN = "Ask the Studio admin to add credits."
SWITCHED_OFF = "{} is switched off for now. Ask the Studio admin."
CLOSED = "old credits closed"   # the reason of the events that took old personal credits to 0 (scripts/close_personal_credits.py)
CLOSED_MARK = "personal_credits_closed"   # the setting that script writes: when it closed them
USE = ("generation", "agent", "refund")   # what counts against a limit: charges, less refunds


def _top(scope, payer):
    """The project a charge's module is in, for its event: the row locked (module_limits.lock), else the payer's."""
    top = (scope or {}).get("top")
    return top["id"] if top else getattr(payer, "top_id", None)


clock = time.time   # what "now" is for charges and limits (a test moves it past midnight, or to the 1st)

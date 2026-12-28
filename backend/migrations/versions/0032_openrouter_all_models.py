"""Every OpenRouter video model OpenRouter listed on 24 Dec 2026 (providers/openrouter.py, MODELS): a price row for each
of the 35 beyond Seedance 2.6 Flash and Seedance 2.6 (migration 0029), all offered to admins only (admins_only = 1).

- Prices: our cost plus about 30%, at ₹88 a dollar and ₹100 per 1,000 credits (1 dollar = 880 credits), rounded up
  (docs/pricing.md, "OpenRouter's video models"). credits_per_second is the price at factor 1; factors holds every
  resolution tier the model makes ("480", "720", "1080"; 768p is the 720 tier), so the studio's own factors never apply.
  Runway Aleph 2.0 has min_credits too: the least a job costs (Runway's 56 cents a job).
- A model of the six made from a video or a voice track that is kept off in the adapter (Avatar IV, FLUX Video Edit,
  Runway Aleph 2.0, FLUX Video Upscale) gets its price row as well, so it is priced when it is switched on.
- Rows that may change: some of these ids (video/@seedance_2_5, video/@seedance_2_0 and the others) were models of an
  earlier provider, so a row may exist already at a lower price. Such a row is RAISED to this price where it was below it
  (credits_per_second, a factor, min_credits) and set to admins_only = 1; a row at or above this price keeps its price
  and is set to admins_only = 1. No row is ever lowered.
- Running it again changes nothing more.

The downgrade removes only this migration's rows that are still as it left them (admins only, at these prices, no base
credits). A row it raised stays raised: its earlier price was not kept.

Revision 0032, after 0031. Made 2026-12-24."""

import json

from scene.schema import sql

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

# workflow -> (credits a second at factor 1, factors by tier, the least a job costs or None)
PRICES = {
    "video/@seedance_2_5": (265, {"480": 0.47, "720": 1.0, "1080": 2.46}, None),
    "video/@seedance_2_5_flash": (175, {"480": 0.46, "720": 1.0}, None),
    "video/@seedance_2_0": (175, {"480": 0.46, "720": 1.0, "1080": 2.45}, None),
    "video/@seedance_2_0_fast": (140, {"480": 0.46, "720": 1.0}, None),
    "video/@seedance_2_0_mini": (90, {"480": 0.45, "720": 1.0}, None),
    "video/@happywan_prime": (165, {"480": 0.48, "720": 1.0, "1080": 1.95}, None),
    "video/@happywan": (115, {"480": 0.5, "720": 1.0, "1080": 1.99}, None),
    "video/@wan_3_0_prime": (165, {"480": 0.48, "720": 1.0, "1080": 1.95}, None),
    "video/@wan_3_0": (115, {"480": 0.5, "720": 1.0, "1080": 1.99}, None),
    "video/@happyhorse_1_1": (115, {"720": 1.0, "1080": 1.28}, None),
    "video/@happyhorse_1_0": (115, {"720": 1.0, "1080": 1.69}, None),
    "video/@veo_3_1": (460, {"720": 1.0, "1080": 1.0}, None),
    "video/@veo_3_1_fast": (115, {"720": 1.0, "1080": 1.2}, None),
    "video/@veo_3_1_lite": (60, {"720": 1.0, "1080": 1.53}, None),
    "video/@gemini_omni_1_2_flash": (80, {"720": 1.0, "1080": 1.5}, None),
    "video/@gemini_omni_1_1_flash": (80, {"720": 1.0, "1080": 1.5}, None),
    "video/@grok_imagine_1_5": (165, {"480": 0.56, "720": 1.0, "1080": 1.74}, None),
    "video/@grok_imagine_1_5_lite": (35, {"480": 0.66, "720": 1.0, "1080": 4.58}, None),
    "video/@grok_imagine": (85, {"480": 0.68, "720": 1.0}, None),
    "video/@flux_3_1_video": (140, {"720": 1.0, "1080": 1.8}, None),
    "video/@flux_3_video": (175, {"720": 1.0, "1080": 1.57}, None),
    "video/@minimax_h3_2k": (150, {}, None),   # 2K only: no resolution is chosen, factor 1
    "video/@minimax_h3_max": (95, {"480": 0.61, "720": 1.0}, None),   # 768p is the 720 tier
    "video/@hailuo_2_3": (95, {"1080": 1.0}, None),
    "video/@muse_video_2": (95, {"720": 1.0}, None),
    "video/@runway_gen_4_5": (140, {"720": 1.0}, None),
    "video/@heygen_video": (45, {"480": 0.51, "720": 1.0, "1080": 1.91}, None),   # 768p is the 720 tier
    "video/@mischief_2": (25, {"720": 1.0}, None),   # 768p
    "video/@mischief_1": (15, {"480": 0.39, "720": 1.0}, None),
    # made from a picture and a voice track, or from a video: billed by the source's length
    "video/@heygen_avatar_6": (115, {"1080": 1.0}, None),
    "video/@heygen_avatar_6_turbo": (60, {"1080": 1.0}, None),
    "video/@heygen_avatar_iv": (60, {"1080": 1.0}, None),
    "video/@flux_video_edit": (35, {}, None),
    "video/@runway_aleph_2": (325, {}, 645),
    "upscaler/@flux_video_upscale": (85, {}, None),   # output up to 1080p only
}


def _factors(factors):
    return json.dumps({"resolution": factors}, sort_keys=True)


MARK = "openrouter_0032_rows"   # a setting: the rows this migration added (not those it found), for the downgrade


def _list(values):
    return "ARRAY[{}]::text[]".format(", ".join("'{}'".format(v) for v in values))


def upgrade():
    # The rows that are not there yet are this migration's own: kept in a setting the first time it runs.
    sql("""
    INSERT INTO settings (key, value)
    SELECT '{k}', COALESCE((SELECT json_agg(w)::text FROM unnest({ids}) AS w
                            WHERE NOT EXISTS (SELECT 1 FROM workflow_pricing p WHERE p.workflow = w)), '[]')
    ON CONFLICT (key) DO NOTHING""".format(k=MARK, ids=_list(PRICES)))
    for workflow, (per_second, factors, least) in PRICES.items():
        sql("""
        INSERT INTO workflow_pricing (workflow, credits_per_second, factors, min_credits, enabled, admins_only)
        VALUES ('{w}', {p}, '{f}', {m}, 1, 1)
        ON CONFLICT (workflow) DO NOTHING""".format(w=workflow, p=per_second, f=_factors(factors),
                                                    m="NULL" if least is None else least))
        # A row that was there already (an earlier provider's model of the same id): never below this price, admins only.
        sql("""
        UPDATE workflow_pricing SET admins_only = 1,
          credits_per_second = GREATEST(COALESCE(credits_per_second, 0), {p})
        WHERE workflow = '{w}'""".format(w=workflow, p=per_second))
        # factors is JSONB (migration 0004): make sure it is an object with a "resolution" object, then raise each tier
        # to at least ours
        sql("""
        UPDATE workflow_pricing SET factors = jsonb_set(
          CASE WHEN jsonb_typeof(factors) = 'object' THEN factors ELSE '{{}}'::jsonb END, '{{resolution}}',
          CASE WHEN jsonb_typeof(factors -> 'resolution') = 'object' THEN factors -> 'resolution' ELSE '{{}}'::jsonb END, true)
        WHERE workflow = '{w}'""".format(w=workflow))
        for tier, value in factors.items():
            sql("""
            UPDATE workflow_pricing SET factors = jsonb_set(factors, '{{resolution,{t}}}',
              to_jsonb(GREATEST(CASE WHEN jsonb_typeof(factors #> '{{resolution,{t}}}') = 'number'
                                     THEN (factors #>> '{{resolution,{t}}}')::float ELSE 0 END, {v})), true)
            WHERE workflow = '{w}'""".format(w=workflow, t=tier, v=value))
        if least is not None:
            sql("""
            UPDATE workflow_pricing SET min_credits = GREATEST(COALESCE(min_credits, 0), {m})
            WHERE workflow = '{w}'""".format(w=workflow, m=least))


def downgrade():
    for workflow, (per_second, factors, least) in PRICES.items():
        sql("""
        DELETE FROM workflow_pricing WHERE workflow = '{w}' AND admins_only = 1 AND credits_per_second = {p}
          AND base_credits IS NULL AND {m} AND factors = '{f}'::jsonb
          AND EXISTS (SELECT 1 FROM settings WHERE key = '{k}' AND value::jsonb ? '{w}')""".format(
            w=workflow, p=per_second, f=_factors(factors), k=MARK,
            m="min_credits IS NULL" if least is None else "min_credits = {}".format(least)))
    sql("DELETE FROM settings WHERE key = '{}'".format(MARK))

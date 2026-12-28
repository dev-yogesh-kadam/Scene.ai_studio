"""OpenRouter's picture models (providers/openrouter_images.py, IMAGES): a price row for each of the 57 with a price of
their own, as OpenRouter listed them on 24 Dec 2026, all offered to admins only (admins_only = 1).

- Prices: our cost plus about 30%, at ₹88 a dollar and ₹100 per 1,000 credits (1 dollar = 880 credits), each rounded
  up to a whole credit (docs/pricing.md, "OpenRouter's picture models"). factors["image_prices"] holds the price of one
  picture at each size and quality ("1K|", "2K|high"), the default's key, and what each picture given, each job and each
  byte of the prompt add (credits.table_price): a picture model is priced by it alone, no factor applies. base_credits is
  the default's price, the price shown where a table is not read.
- The six vector models (kept off in the adapter until an SVG converter is installed) get their row too, so they are
  priced when switched on. The 11 with no price source (6 OpenAI, 4 Microsoft MAI, HY-World Panorama) get none: a job on
  them is refused.
- A row that is there already is RAISED to these prices where it is below (base_credits, each size, each extra) and set
  to admins only; no price is ever lowered. Running it again changes nothing more. Every other row (every other image
  model's price) is not touched.

The downgrade removes only this migration's rows that are still as it left them (admins only, at these prices). A row
it raised stays raised: its earlier price was not kept.

Revision 0034, after 0033 (access requests). Made 2026-12-24."""

import json

from scene.schema import sql

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

MARK = "openrouter_0034_rows"   # a setting: the rows this migration added (not those it found), for the downgrade
KEY = "image_prices"

# workflow -> its price table (credits): {"default", "prices": {"<resolution>|<quality>": credits}, "per_reference",
# "per_job", "per_prompt_byte"}
PRICES = {
    "image/@nano_banana_3": {"default": "1K|", "prices": {"1K|": 39, "2K|": 58, "4K|": 130}},
    "image/@nano_banana_2_1": {"default": "1K|", "prices": {"1K|": 39, "2K|": 58, "4K|": 130}},
    "image/@nano_banana_2": {"default": "1K|", "prices": {"1K|": 77, "2K|": 116, "4K|": 173}},
    "image/@nano_banana_2_lite": {"default": "1K|", "prices": {"1K|": 39}},
    "image/@nano_banana_pro": {"default": "1K|", "per_reference": 2, "prices": {"1K|": 154, "2K|": 154, "4K|": 275}},
    "image/@nano_banana": {"default": "|", "per_reference": 1, "prices": {"|": 45}},
    "image/@seedream_5_5": {"default": "1K|", "per_reference": 10, "prices": {"1K|": 23, "2K|": 91}},
    "image/@seedream_5_0_pro": {"default": "1K|", "per_reference": 4, "prices": {"1K|": 52, "2K|": 103}},
    "image/@seedream_5_0_flash": {"default": "1K|", "prices": {"1K|": 21, "2K|": 21}},
    "image/@seedream_5_0_lite": {"default": "2K|", "prices": {"2K|": 41, "4K|": 41}},
    "image/@seedream_4_5": {"default": "1K|", "prices": {"1K|": 46, "2K|": 46, "4K|": 46}},
    "image/@flux_3_1_image": {"default": "1K|high", "prices": {"1K|high": 26, "1K|low": 13, "2K|high": 52, "2K|low": 35, "4K|high": 241, "4K|low": 95}},
    "image/@flux_3_image": {"default": "1K|", "prices": {"1K|": 55, "2K|": 115, "4K|": 695}},
    "image/@flux_3_image_klein": {"default": "1K|", "prices": {"1K|": 11, "2K|": 17, "4K|": 42}},
    "image/@flux_2_max": {"default": "|", "prices": {"|": 161}},
    "image/@flux_2_pro": {"default": "|", "prices": {"|": 69}},
    "image/@flux_2_flex": {"default": "|", "per_reference": 69, "prices": {"|": 138}},
    "image/@flux_2_klein_4b": {"default": "|", "per_reference": 2, "prices": {"|": 33}},
    "image/@qwen_image_3_pro": {"default": "1K|", "per_reference": 4, "prices": {"1K|": 46, "2K|": 86}},
    "image/@qwen_image_3": {"default": "1K|", "per_reference": 4, "prices": {"1K|": 35, "2K|": 35}},
    "image/@qwen_image_2_1_pro": {"default": "1K|", "prices": {"1K|": 53, "2K|": 53}},
    "image/@qwen_image_2_1_turbo": {"default": "1K|", "prices": {"1K|": 22, "2K|": 22}},
    "image/@minimax_h3_image": {"default": "1K|", "per_prompt_byte": 0.0026312, "per_reference": 6, "prices": {"1K|": 28, "2K|": 30, "4K|": 87}},
    "image/@minimax_h3_image_highspeed": {"default": "1K|", "per_prompt_byte": 0.0026312, "per_reference": 13, "prices": {"1K|": 45, "2K|": 46, "4K|": 164}},
    "image/@muse_image_2": {"default": "1K|", "prices": {"1K|": 12, "2K|": 12, "4K|": 12}},
    "image/@muse_image": {"default": "|", "prices": {"|": 12}},
    "image/@grok_imagine_image_2": {"default": "1K|medium", "per_reference": 12, "prices": {"1K|low": 46, "1K|medium": 69, "2K|low": 69, "2K|medium": 92}},
    "image/@krea_k3_edit": {"default": "1K|", "per_job": 23, "per_reference": {"1K": 23, "2K": 81}, "prices": {"1K|": 35, "2K|": 69}},
    "image/@krea_2_large": {"default": "1K|", "per_reference": 12, "prices": {"1K|": 69}},
    "image/@krea_2_medium": {"default": "1K|", "per_reference": 12, "prices": {"1K|": 35}},
    "image/@krea_2_medium_turbo": {"default": "1K|", "per_reference": 6, "prices": {"1K|": 18}},
    "image/@hy_image_3_5": {"default": "1K|", "prices": {"1K|": 41, "2K|": 41}},
    "image/@riverflow_2_7_pro": {"default": "1K|", "prices": {"1K|": 149, "2K|": 172, "4K|": 195}},
    "image/@riverflow_2_6_pro": {"default": "1K|", "prices": {"1K|": 149, "2K|": 172, "4K|": 195}},
    "image/@riverflow_2_5_pro": {"default": "1K|", "prices": {"1K|": 149, "2K|": 172, "4K|": 195}},
    "image/@riverflow_2_5_fast": {"default": "1K|", "prices": {"1K|": 22, "2K|": 25}},
    "image/@riverflow_2_pro": {"default": "1K|", "per_reference": 229, "prices": {"1K|": 172, "2K|": 172, "4K|": 378}},
    "image/@riverflow_2_fast": {"default": "1K|", "per_reference": 229, "prices": {"1K|": 23, "2K|": 46}},
    "image/@recraft_v4_1": {"default": "|", "prices": {"|": 41}},
    "image/@recraft_v4_1_pro": {"default": "|", "prices": {"|": 241}},
    "image/@recraft_v4_1_utility": {"default": "|", "prices": {"|": 41}},
    "image/@recraft_v4_1_utility_pro": {"default": "|", "prices": {"|": 241}},
    "image/@recraft_v4_1_flash": {"default": "|", "prices": {"|": 9}},
    "image/@recraft_v4_1_flash_v2": {"default": "|", "prices": {"|": 9}},
    "image/@recraft_v4_1_vector": {"default": "|", "prices": {"|": 92}},
    "image/@recraft_v4_1_pro_vector": {"default": "|", "prices": {"|": 344}},
    "image/@recraft_v4": {"default": "|", "prices": {"|": 46}},
    "image/@recraft_v4_pro": {"default": "|", "prices": {"|": 286}},
    "image/@recraft_v4_vector": {"default": "|", "prices": {"|": 92}},
    "image/@recraft_v4_pro_vector": {"default": "|", "prices": {"|": 344}},
    "image/@recraft_v4_styles": {"default": "|", "per_job": 6, "prices": {"|": 41}},
    "image/@recraft_v4_styles_pro": {"default": "|", "per_job": 6, "prices": {"|": 115}},
    "image/@recraft_v4_styles_vector": {"default": "|", "per_job": 6, "prices": {"|": 58}},
    "image/@recraft_v4_styles_pro_vector": {"default": "|", "per_job": 6, "prices": {"|": 138}},
    "image/@recraft_v3": {"default": "|", "prices": {"|": 46}},
    "image/@recraft_v2": {"default": "|", "prices": {"|": 26}},
    "image/@recraft_remove_background": {"default": "|", "prices": {"|": 12}},
}


def _rows(statement):
    from alembic import op
    return op.get_bind().connection.driver_connection.execute(statement).fetchall()


def _list(values):
    return "ARRAY[{}]::text[]".format(", ".join("'{}'".format(v) for v in values))


def _raised(theirs, ours):
    """Their price table with each of our prices where theirs is lower or missing: never lower than either."""
    if not isinstance(theirs, dict) or not isinstance(theirs.get("prices"), dict):
        return dict(ours)
    found = dict(theirs, prices=dict(theirs["prices"]), default=theirs.get("default") or ours["default"])
    for k, v in ours["prices"].items():
        mine = found["prices"].get(k)
        found["prices"][k] = max(float(mine), v) if isinstance(mine, (int, float)) and not isinstance(mine, bool) else v
    for extra in ("per_reference", "per_job", "per_prompt_byte"):
        if extra not in ours:
            continue
        mine, want = found.get(extra), ours[extra]
        if isinstance(want, dict):
            mine = mine if isinstance(mine, dict) else {}
            found[extra] = {r: max(float(mine.get(r) or 0), v) for r, v in want.items()}
        else:
            found[extra] = max(float(mine), want) if isinstance(mine, (int, float)) and not isinstance(mine, bool) else want
    return found


def upgrade():
    sql("""
    INSERT INTO settings (key, value)
    SELECT '{k}', COALESCE((SELECT json_agg(w)::text FROM unnest({ids}) AS w
                            WHERE NOT EXISTS (SELECT 1 FROM workflow_pricing p WHERE p.workflow = w)), '[]')
    ON CONFLICT (key) DO NOTHING""".format(k=MARK, ids=_list(PRICES)))
    for workflow, table in PRICES.items():
        base = table["prices"][table["default"]]
        sql("""
        INSERT INTO workflow_pricing (workflow, base_credits, factors, enabled, admins_only)
        VALUES ('{w}', {b}, '{f}', 1, 1)
        ON CONFLICT (workflow) DO NOTHING""".format(w=workflow, b=base, f=json.dumps({KEY: table}, sort_keys=True)))
        # A row there already: admins only, never below these prices.
        found = _rows("SELECT factors, base_credits FROM workflow_pricing WHERE workflow = '{}'".format(workflow))
        factors = found[0][0] if found else {}
        factors = json.loads(factors) if isinstance(factors, str) else factors
        factors = factors if isinstance(factors, dict) else {}
        merged = dict(factors, **{KEY: _raised(factors.get(KEY), table)})
        sql("""
        UPDATE workflow_pricing SET admins_only = 1, base_credits = GREATEST(COALESCE(base_credits, 0), {b}),
          factors = '{f}'::jsonb
        WHERE workflow = '{w}'""".format(w=workflow, b=base, f=json.dumps(merged, sort_keys=True)))


def downgrade():
    for workflow, table in PRICES.items():
        sql("""
        DELETE FROM workflow_pricing WHERE workflow = '{w}' AND admins_only = 1 AND base_credits = {b}
          AND credits_per_second IS NULL AND factors = '{f}'::jsonb
          AND EXISTS (SELECT 1 FROM settings WHERE key = '{k}' AND value::jsonb ? '{w}')""".format(
            w=workflow, b=table["prices"][table["default"]], f=json.dumps({KEY: table}, sort_keys=True), k=MARK))
    sql("DELETE FROM settings WHERE key = '{}'".format(MARK))

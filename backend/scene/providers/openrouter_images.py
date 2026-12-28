"""OpenRouter's picture models (the Image API, https://openrouter.ai/api/v1/images, read 24 Dec 2026): the allow-list,
their prices, the body of one picture and the checks on what comes back. The adapter (openrouter.py) sends them on the
same key and the same card as the video models (docs/servers.md, "OpenRouter's picture models").

How a picture differs from a clip, and why each rule here exists:

- One call makes it (POST /images answers with the picture itself) and OpenRouter documents no idempotency key for it.
  So a picture is never sent twice: only a call whose connection was never made may go to another key; a timeout, a
  dropped connection or a 5xx fails the job (MAY_HAVE_MADE) and the person gets their credits back.
- The picture is written to a file of its own as soon as it comes (never into the database or a log), checked to be a
  picture of the type it says (PNG, JPEG or WebP), and no larger than PICTURE_MOST.
- One picture a job: n is sent as 1 where the model lists it, else left out.
- Reference pictures go in input_references as base64 data URLs, never as a link to a user's file, up to the model's own
  maximum (and its minimum: an edit model needs one). A model billed by the megapixels of what it is given has them
  shrunk to its ref_pixels first, so the price is known.
- Settings: resolution (1K, 2K, 4K where listed; never 8K), shape (Studio's five, where listed), quality where listed
  (never "auto": its cost is the provider's to pick), and a transparent background where listed. GIF and layers are left
  out. A model with one resolution has it sent, with no choice shown.
- Vector models (6 Recraft ones) answer with SVG, which can carry scripts: kept off until a converter that runs no
  script is installed (VECTOR_OFF). An SVG that comes back from any model is refused, never saved or shown.

Prices (usd): our cost of one picture at each size and quality, key "<resolution>|<quality>" ("1K|high", "2K|", "|"
for a model with neither). per_ref: what each reference picture adds (a number, or by resolution); per_job: what each
job adds (Recraft Styles' reference fee is per request, Krea K3's thinking surcharge); per_byte: what each byte of the
prompt adds, for a model billed by its text tokens (a token is at least one byte, so this is never below cost).
Models billed by tokens are priced from the maker's documented tokens per picture (each named below); one with no
such source is kept off and says so. The studio's own price in credits is its workflow_pricing row (migration 0034),
checked against these in the console.

LISTED holds every pricing line OpenRouter's endpoints listed for each model on 24 Dec 2026
(openrouter_image_prices.json): a model whose lines are no longer these gets an alert to check its price."""

import base64
import io
import json
import math
import re
from pathlib import Path

ENDPOINT = "/images"
SHAPES = ("16:9", "9:16", "1:1", "4:3", "3:4")     # Studio's five, where the model lists them
RESOLUTIONS = ("1K", "2K", "4K")                    # 512, 768, 1.5K, 2.5K, 3.5K and 8K left out
PICTURE_MOST = 40 * 1024 * 1024                     # bytes of one picture, at most (a 4K PNG is well below)
ANSWER_MOST = 64 * 1024 * 1024                      # bytes of the whole answer (base64 is a third larger)
TYPES = {"image/png": ("PNG", ".png"), "image/jpeg": ("JPEG", ".jpg"), "image/webp": ("WEBP", ".webp")}
MEDIA_HOSTS = ("storage.googleapis.com", "openrouter.ai")   # where a signed picture URL may point (fetched with no key)
REF_PREFIX = "or-img-"                              # the job ref of a picture (a clip's is OpenRouter's own id)

MAY_HAVE_MADE = ("OpenRouter may have made this picture and charged for it: it did not answer in full, so it was not "
                 "sent again (that could charge twice). The credits came back. An admin can check OpenRouter's "
                 "activity before it is made again.")
BLOCKED = "The picture model's content filter refused this. Nothing more is tried: change what it shows and make it again."
NOT_A_PICTURE = "OpenRouter answered with something that is not a picture of the type it said, so it was not kept."
SVG_REFUSED = ("OpenRouter answered with an SVG drawing. Studio never shows or keeps an SVG it has not made safe, so it "
               "was not kept.")
TOO_LARGE = "OpenRouter's answer was larger than Studio takes ({} MB), so it was not kept."
NEEDS_PICTURE = "{} works on a picture you give it: add one."
NO_PROMPT_NEEDED = ""
VECTOR_OFF = ("Answers with SVG, which can carry scripts: kept off until a converter that runs no script (resvg-py, "
              "requirements.txt) is installed to make the library's PNG, with the SVG offered as a download only.")
NO_TOKENS_OPENAI = ("OpenAI publishes no tokens per picture for GPT Image 2 and later (its table is for the models before "
                    "them), so a picture's cost can't be priced. Kept off.")
NO_TOKENS_MAI = ("Microsoft publishes no tokens per picture for its MAI image models (only about $35 per 1,000 pictures "
                 "for MAI-Image-2.7, at no stated size), so a picture's cost can't be priced. Kept off.")
NO_PRICE_PANORAMA = "Billed by tokens, and Tencent publishes no tokens per panorama, so its cost can't be priced. Kept off."

_ALL = SHAPES
_GOOGLE = "Google Nano Banana"
_RECRAFT = "Recraft"


def key(resolution="", quality=""):
    """A price's key: "<resolution>|<quality>", "" where the model has no such choice."""
    return "{}|{}".format(resolution or "", quality or "")


def _tokens(counts, usd_per_token):
    """{resolution: tokens} at a price a token -> {key: dollars}."""
    return {key(r): round(n * usd_per_token, 8) for r, n in counts.items()}


def _flat(price, resolutions=()):
    return {key(r): price for r in resolutions} if resolutions else {key(): price}


# The allow-list, as OpenRouter listed it on 24 Dec 2026. Studio ids have no slash. A name that is the same as, or near,
# one of Studio's ComfyUI models has "Cloud" added, so nobody pays for a cloud picture by mistake.
IMAGES = {
    # ---- Google: billed by output tokens; tokens per picture from Google's own pages (24 Dec 2026): AI Studio's model
    # pages for Nano Banana 3 and 2.1 (1,120 / 1,680 / 3,780 at 1K / 2K / 4K), Google Cloud's pricing for Nano Banana 2
    # (1,120 / 1,680 / 2,520), 2 Lite (1,120 at 1K), Pro (1,120 at 1K and 2K, 2,000 at 4K; 560 a picture given) and
    # Nano Banana (1,290). OpenRouter lists no input line for most of them: a picture given costs nothing there.
    "nano_banana_3": {"id": "google/gemini-nano-banana-3", "name": "Nano Banana 3", "family": _GOOGLE, "best_for": "Google's newest picture model: makes and edits pictures with sharp text and true detail, from words and up to 14 pictures. Paid per picture.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 14), "transparent": True, "n": True, "usd": _tokens({"1K": 1120, "2K": 1680, "4K": 3780}, 0.00003), "typical_seconds": 40},
    "nano_banana_2_1": {"id": "google/gemini-nano-banana-2.1", "name": "Nano Banana 2.1", "family": _GOOGLE, "best_for": "Google's Flash-tier picture model after Nano Banana 2 and Pro: strong at putting a product into a new scene, from words and up to 14 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 14), "n": True, "usd": _tokens({"1K": 1120, "2K": 1680, "4K": 3780}, 0.00003), "typical_seconds": 35},
    "nano_banana_2": {"id": "google/gemini-3.1-flash-image", "name": "Nano Banana 2", "family": _GOOGLE, "best_for": "Gemini 3.1 Flash Image: near Pro quality at Flash speed, making and editing pictures from words and up to 14 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 14), "n": True, "usd": _tokens({"1K": 1120, "2K": 1680, "4K": 2520}, 0.00006), "typical_seconds": 35},
    "nano_banana_2_lite": {"id": "google/gemini-3.1-flash-lite-image", "name": "Nano Banana 2 Lite", "family": _GOOGLE, "best_for": "Google's fastest, lowest-cost Gemini picture model, for many quick tries at 1K.", "resolutions": ("1K",), "shapes": _ALL, "refs": (0, 14), "n": True, "usd": _tokens({"1K": 1120}, 0.00003), "typical_seconds": 20},
    "nano_banana_pro": {"id": "google/gemini-3-pro-image", "name": "Nano Banana Pro", "family": _GOOGLE, "best_for": "Gemini 3 Pro Image: Google's most careful picture model, with strong reasoning about the scene and readable text.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 14), "n": True, "usd": _tokens({"1K": 1120, "2K": 1120, "4K": 2000}, 0.00012), "per_ref": round(560 * 0.000002, 8), "typical_seconds": 60},
    # Nano Banana (2.5): 1,290 tokens a 1024x1024 picture; a picture given is read in 768x768 tiles of 258 tokens
    # (Google's image understanding docs): at most 3 x 3 tiles for Studio's pictures (2,048 on the long side).
    "nano_banana": {"id": "google/gemini-2.5-flash-image", "name": "Nano Banana", "family": _GOOGLE, "best_for": "The original Nano Banana (Gemini 2.5 Flash Image): quick picture making and editing, from words and up to 3 pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 3), "n": True, "usd": _flat(round(1290 * 0.00003, 8)), "per_ref": round(9 * 258 * 0.0000003, 8), "typical_seconds": 25},
    # ---- OpenAI: billed by tokens, with no published tokens per picture for these models: kept off.
    "gpt_image_2_6_sunburst": {"id": "openai/gpt-image-2.6-sunburst", "name": "GPT Image 2.6 Sunburst", "family": "OpenAI GPT Image", "best_for": "OpenAI's detail tier of GPT Image 2.6: dense compositions and text-heavy layouts.", "off": NO_TOKENS_OPENAI},
    "gpt_image_2_6_flare": {"id": "openai/gpt-image-2.6-flare", "name": "GPT Image 2.6 Flare", "family": "OpenAI GPT Image", "best_for": "OpenAI's fast tier of GPT Image 2.6.", "off": NO_TOKENS_OPENAI},
    "gpt_image_2_5_sunburst": {"id": "openai/gpt-image-2.5-sunburst", "name": "GPT Image 2.5 Sunburst", "family": "OpenAI GPT Image", "best_for": "OpenAI's precision tier of GPT Image 2.5.", "off": NO_TOKENS_OPENAI},
    "gpt_image_2_5_flare": {"id": "openai/gpt-image-2.5-flare", "name": "GPT Image 2.5 Flare", "family": "OpenAI GPT Image", "best_for": "OpenAI's speed tier of GPT Image 2.5.", "off": NO_TOKENS_OPENAI},
    "gpt_image_2": {"id": "openai/gpt-image-2", "name": "GPT Image 2", "family": "OpenAI GPT Image", "best_for": "OpenAI's GPT Image 2.", "off": NO_TOKENS_OPENAI},
    "gpt_5_4_image_2": {"id": "openai/gpt-5.4-image-2", "name": "GPT-5.4 Image 2", "family": "OpenAI GPT Image", "best_for": "GPT-5.4 with GPT Image 2's picture making.", "off": NO_TOKENS_OPENAI},
    # ---- ByteDance Seedream: per picture. Where a price has variants (high_resolution, ultra_high_resolution) and
    # OpenRouter does not say which size each is, the larger size gets the dearer one (never below cost).
    "seedream_5_5": {"id": "bytedance-seed/seedream-5-5", "name": "Seedream 5.5", "family": "ByteDance Seedream", "best_for": "ByteDance's newest Seedream: lifelike pictures and edits from words and up to 10 pictures, transparent backgrounds too.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 10), "transparent": True, "png": True, "n": True, "usd": {key("1K"): 0.02, key("2K"): 0.079}, "per_ref": 0.008, "typical_seconds": 30},
    "seedream_5_0_pro": {"id": "bytedance-seed/seedream-5-0-pro", "name": "Seedream 5.0 Pro", "family": "ByteDance Seedream", "best_for": "Seedream 5.0's top tier: detailed pictures and edits from words and up to 14 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 14), "transparent": True, "png": True, "n": True, "usd": {key("1K"): 0.045, key("2K"): 0.09}, "per_ref": 0.003, "typical_seconds": 35},
    "seedream_5_0_flash": {"id": "bytedance-seed/seedream-5-0-flash", "name": "Seedream 5.0 Flash", "family": "ByteDance Seedream", "best_for": "The fast, low-cost Seedream 5.0, from words and up to 14 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 14), "transparent": True, "png": True, "n": True, "usd": _flat(0.018, ("1K", "2K")), "typical_seconds": 20},
    "seedream_5_0_lite": {"id": "bytedance-seed/seedream-5-0-lite", "name": "Seedream 5.0 Lite", "family": "ByteDance Seedream", "best_for": "Seedream 5.0 Lite: large 2K and 4K pictures at one low price.", "resolutions": ("2K", "4K"), "shapes": _ALL, "refs": (0, 14), "n": True, "usd": _flat(0.035, ("2K", "4K")), "typical_seconds": 30},
    "seedream_4_5": {"id": "bytedance-seed/seedream-4.5", "name": "Seedream 4.5", "family": "ByteDance Seedream", "best_for": "ByteDance's Seedream 4.5: pictures and edits at 1K, 2K or 4K at one price.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 14), "n": True, "usd": _flat(0.04, RESOLUTIONS), "typical_seconds": 30},
    # ---- Black Forest Labs: FLUX 3 per picture at each size (and quality for 3.1); FLUX.2 by the megapixel. FLUX.2 at
    # Studio's shapes is at most 1824x1024 (OpenRouter's size table): priced as 2 megapixels. A picture given to Flex is
    # billed by its megapixels: shrunk to 1 megapixel first.
    "flux_3_1_image": {"id": "black-forest-labs/flux-3-1-image", "name": "FLUX 3.1 Image", "family": "Black Forest Labs FLUX", "best_for": "Black Forest Labs' FLUX 3.1: fast (low) or careful (high) pictures and edits, from words and up to 10 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "quality": ("low", "high"), "quality_default": "high", "n": True, "usd": {key("1K", "low"): 0.01125, key("2K", "low"): 0.03, key("4K", "low"): 0.0825, key("1K", "high"): 0.0225, key("2K", "high"): 0.045, key("4K", "high"): 0.21}, "typical_seconds": 25},
    "flux_3_image": {"id": "black-forest-labs/flux-3-image", "name": "FLUX 3 Image", "family": "Black Forest Labs FLUX", "best_for": "Black Forest Labs' FLUX 3: high-fidelity pictures and edits, from words and up to 10 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "n": True, "usd": {key("1K"): 0.048, key("2K"): 0.1, key("4K"): 0.607}, "typical_seconds": 30},
    "flux_3_image_klein": {"id": "black-forest-labs/flux-3-image-klein", "name": "FLUX 3 Image Klein Cloud", "family": "Black Forest Labs FLUX", "best_for": "The small, fast FLUX 3 (Klein), made at OpenRouter: low-cost pictures and edits.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "png": True, "n": True, "usd": {key("1K"): 0.009, key("2K"): 0.014, key("4K"): 0.036}, "typical_seconds": 15},
    "flux_2_max": {"id": "black-forest-labs/flux.2-max", "name": "FLUX.2 Max", "family": "Black Forest Labs FLUX", "best_for": "FLUX.2's best quality, from words and up to 8 pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 8), "n": True, "usd": _flat(0.14), "typical_seconds": 40},
    "flux_2_pro": {"id": "black-forest-labs/flux.2-pro", "name": "FLUX.2 Pro", "family": "Black Forest Labs FLUX", "best_for": "FLUX.2 Pro: production pictures and edits, from words and up to 8 pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 8), "n": True, "usd": _flat(0.06), "typical_seconds": 30},
    "flux_2_flex": {"id": "black-forest-labs/flux.2-flex", "name": "FLUX.2 Flex", "family": "Black Forest Labs FLUX", "best_for": "FLUX.2 Flex: fine control of steps and guidance, strong at type and detail.", "resolutions": (), "shapes": _ALL, "refs": (0, 8), "n": True, "usd": _flat(0.12), "per_ref": 0.06, "ref_pixels": 1_000_000, "typical_seconds": 40},
    "flux_2_klein_4b": {"id": "black-forest-labs/flux.2-klein-4b", "name": "FLUX.2 Klein 4B Cloud", "family": "Black Forest Labs FLUX", "best_for": "The smallest FLUX.2 (Klein 4B), made at OpenRouter: very fast, very low cost.", "resolutions": (), "shapes": _ALL, "refs": (0, 4), "n": True, "usd": _flat(0.028), "per_ref": 0.001, "ref_pixels": 1_000_000, "typical_seconds": 10},
    # ---- Qwen: per picture at each size; a picture given costs 0.3 cents on Qwen Image 3.
    "qwen_image_3_pro": {"id": "qwen/qwen-image-3-pro", "name": "Qwen Image 3 Pro", "family": "Qwen Image", "best_for": "Alibaba's Qwen Image 3 Pro: careful pictures with clear text in many languages, from words and up to 3 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 3), "n": True, "usd": {key("1K"): 0.04, key("2K"): 0.075}, "per_ref": 0.003, "typical_seconds": 30},
    "qwen_image_3": {"id": "qwen/qwen-image-3", "name": "Qwen Image 3", "family": "Qwen Image", "best_for": "Alibaba's Qwen Image 3: pictures with clear text, from words and up to 3 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 3), "n": True, "usd": _flat(0.03, ("1K", "2K")), "per_ref": 0.003, "typical_seconds": 25},
    "qwen_image_2_1_pro": {"id": "qwen/qwen-image-2.1-pro", "name": "Qwen Image 2.1 Pro Cloud", "family": "Qwen Image", "best_for": "Qwen Image 2.1 Pro, made at OpenRouter: pictures and edits from words and up to 10 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 10), "n": True, "usd": _flat(0.046, ("1K", "2K")), "typical_seconds": 30},
    "qwen_image_2_1_turbo": {"id": "qwen/qwen-image-2.1-turbo", "name": "Qwen Image 2.1 Turbo Cloud", "family": "Qwen Image", "best_for": "Qwen Image 2.1 Turbo, made at OpenRouter: quick, low-cost pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 10), "n": True, "usd": _flat(0.0184, ("1K", "2K")), "typical_seconds": 15},
    # ---- MiniMax: billed by tokens. MiniMax's pricing page gives its own cost of a picture at each size (text to
    # picture, and with 1 and 3 pictures of 1K given), not tokens: those costs plus 10%, the 4K at its full price (the
    # launch half price ended), the prompt's bytes at the text rate on top, pictures given shrunk to 1K first.
    "minimax_h3_image": {"id": "minimax/minimax-h3-image", "name": "MiniMax H3 Image Cloud", "family": "MiniMax H3 Image", "best_for": "MiniMax H3 Image made at OpenRouter (not on Studio's own server): pictures and edits from words and up to 16 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 16), "png": False, "n": True, "usd": {key("1K"): round(0.02179 * 1.1, 6), key("2K"): round(0.02333 * 1.1, 6), key("4K"): round(0.06879 * 1.1, 6)}, "per_ref": round(0.00475 * 1.1, 6), "per_byte": 0.0000023, "ref_pixels": 1024 * 1024, "typical_seconds": 40},
    "minimax_h3_image_highspeed": {"id": "minimax/minimax-h3-image-highspeed", "name": "MiniMax H3 Image Highspeed Cloud", "family": "MiniMax H3 Image", "best_for": "The faster MiniMax H3 Image, made at OpenRouter: pictures and edits from words and up to 16 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 16), "n": True, "usd": {key("1K"): round(0.03529 * 1.1, 6), key("2K"): round(0.03622 * 1.1, 6), key("4K"): round(0.13001 * 1.1, 6)}, "per_ref": round(0.00996 * 1.1, 6), "per_byte": 0.0000023, "ref_pixels": 1024 * 1024, "typical_seconds": 25},
    # ---- Microsoft MAI: billed by tokens, no tokens per picture published: kept off.
    "mai_image_2_7": {"id": "microsoft/mai-image-2.7", "name": "MAI-Image-2.7", "family": "Microsoft MAI-Image", "best_for": "Microsoft's MAI-Image-2.7.", "off": NO_TOKENS_MAI},
    "mai_image_2_7_flash": {"id": "microsoft/mai-image-2.7-flash", "name": "MAI-Image-2.7 Flash", "family": "Microsoft MAI-Image", "best_for": "Microsoft's fast MAI-Image-2.7 Flash.", "off": NO_TOKENS_MAI},
    "mai_image_2_6": {"id": "microsoft/mai-image-2.6", "name": "MAI-Image-2.6", "family": "Microsoft MAI-Image", "best_for": "Microsoft's MAI-Image-2.6.", "off": NO_TOKENS_MAI},
    "mai_image_2_6_flash": {"id": "microsoft/mai-image-2.6-flash", "name": "MAI-Image-2.6 Flash", "family": "Microsoft MAI-Image", "best_for": "Microsoft's fast MAI-Image-2.6 Flash.", "off": NO_TOKENS_MAI},
    # ---- Meta Muse: one price whatever the size.
    "muse_image_2": {"id": "meta/muse-image-2", "name": "Muse Image 2", "family": "Meta Muse Image", "best_for": "Meta's Muse Image 2: pictures and edits at up to 4K at one low price, from words and up to 10 pictures.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "n": True, "usd": _flat(0.01, RESOLUTIONS), "typical_seconds": 25},
    "muse_image": {"id": "meta/muse-image", "name": "Muse Image", "family": "Meta Muse Image", "best_for": "Meta's Muse Image: low-cost pictures and edits, from words and up to 10 pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 10), "n": True, "usd": _flat(0.01), "typical_seconds": 25},
    # ---- xAI: per picture by size and quality; each picture given 1 cent. "auto" quality is left out (its cost is xAI's).
    "grok_imagine_image_2": {"id": "x-ai/grok-imagine-image-2.0", "name": "Grok Imagine Image 2.0", "family": "xAI Grok Imagine", "best_for": "xAI's Grok Imagine Image 2.0: quick pictures and edits from words and up to 5 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 5), "quality": ("low", "medium"), "quality_default": "medium", "n": True, "usd": {key("1K", "low"): 0.04, key("2K", "low"): 0.06, key("1K", "medium"): 0.06, key("2K", "medium"): 0.08}, "per_ref": 0.01, "typical_seconds": 20},
    # ---- Krea: K3 Edit bills each picture given by the size made, and a 2-cent thinking surcharge (its default thinking
    # is not documented, so it is always counted). Krea 2: a picture given may bill as a style reference: the dearest
    # variant's difference is counted for it.
    "krea_k3_edit": {"id": "krea/k3-edit", "name": "Krea K3 Edit", "family": "Krea", "best_for": "Krea's K3 Edit: changes pictures you give it (1 to 8) by words.", "resolutions": ("1K", "2K"), "shapes": ("16:9", "9:16", "1:1", "4:3"), "refs": (1, 8), "usd": {key("1K"): 0.03, key("2K"): 0.06}, "per_ref": {"1K": 0.02, "2K": 0.07}, "per_job": 0.02, "typical_seconds": 30},
    "krea_2_large": {"id": "krea/krea-2-large", "name": "Krea 2 Large", "family": "Krea", "best_for": "Krea 2 Large: Krea's most detailed, aesthetic pictures at 1K.", "resolutions": ("1K",), "shapes": _ALL, "refs": (0, 1), "usd": _flat(0.06, ("1K",)), "per_ref": 0.01, "typical_seconds": 25},
    "krea_2_medium": {"id": "krea/krea-2-medium", "name": "Krea 2 Medium", "family": "Krea", "best_for": "Krea 2 Medium: aesthetic pictures at 1K for less.", "resolutions": ("1K",), "shapes": _ALL, "refs": (0, 1), "usd": _flat(0.03, ("1K",)), "per_ref": 0.01, "typical_seconds": 20},
    "krea_2_medium_turbo": {"id": "krea/krea-2-medium-turbo", "name": "Krea 2 Medium Turbo Cloud", "family": "Krea", "best_for": "Krea 2 Medium Turbo, made at OpenRouter: fast, low-cost pictures at 1K.", "resolutions": ("1K",), "shapes": _ALL, "refs": (0, 1), "usd": _flat(0.015, ("1K",)), "per_ref": 0.005, "typical_seconds": 10},
    # ---- Tencent: billed by tokens. Tencent's price of a 2K picture (RMB 0.20 at RMB 10 a million tokens: 20,000
    # tokens) is used for 1K and 2K, plus 10%; 4K has no published figure and is left out. Pictures given are free.
    "hy_image_3_5": {"id": "tencent/hy-image-v3.5-preview", "name": "Hy Image 3.5 Preview", "family": "Tencent Hy Image", "best_for": "Tencent's Hy Image 3.5 Preview: pictures and edits from words and up to 20 pictures.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 20), "n": True, "usd": _flat(round(20000 * 0.0000016 * 1.1, 6), ("1K", "2K")), "typical_seconds": 45},
    "hy_world_2_1_panorama": {"id": "tencent/hy-world-2.1-panorama", "name": "HY-World 2.1 Panorama", "family": "Tencent Hy Image", "best_for": "Tencent's 360-degree panorama from words.", "off": NO_PRICE_PANORAMA},
    # ---- Sourceful Riverflow: per picture at each size. V2's pictures given cost 20 cents each; V2 Fast lists no 4K
    # price, so its 4K is left out.
    "riverflow_2_7_pro": {"id": "sourceful/riverflow-v2.7-pro", "name": "Riverflow V2.7 Pro", "family": "Sourceful Riverflow", "best_for": "Sourceful's Riverflow 2.7 Pro: plans each picture like a design job, strong at products, packaging and brand work.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "transparent": True, "png": True, "n": True, "usd": {key("1K"): 0.13, key("2K"): 0.15, key("4K"): 0.17}, "typical_seconds": 60},
    "riverflow_2_6_pro": {"id": "sourceful/riverflow-v2.6-pro", "name": "Riverflow V2.6 Pro", "family": "Sourceful Riverflow", "best_for": "Sourceful's Riverflow 2.6 Pro: design-grade pictures and edits.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "transparent": True, "png": True, "n": True, "usd": {key("1K"): 0.13, key("2K"): 0.15, key("4K"): 0.17}, "typical_seconds": 60},
    "riverflow_2_5_pro": {"id": "sourceful/riverflow-v2.5-pro", "name": "Riverflow V2.5 Pro", "family": "Sourceful Riverflow", "best_for": "Sourceful's Riverflow 2.5 Pro: design-grade pictures and edits.", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "transparent": True, "png": True, "n": True, "usd": {key("1K"): 0.13, key("2K"): 0.15, key("4K"): 0.17}, "typical_seconds": 60},
    "riverflow_2_5_fast": {"id": "sourceful/riverflow-v2.5-fast", "name": "Riverflow V2.5 Fast", "family": "Sourceful Riverflow", "best_for": "Sourceful's quick, low-cost Riverflow 2.5 Fast, at 1K or 2K.", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 4), "transparent": True, "n": True, "usd": {key("1K"): 0.019, key("2K"): 0.021}, "typical_seconds": 25},
    "riverflow_2_pro": {"id": "sourceful/riverflow-v2-pro", "name": "Riverflow V2 Pro", "family": "Sourceful Riverflow", "best_for": "Sourceful's Riverflow V2 Pro (each picture given costs 20 cents more).", "resolutions": RESOLUTIONS, "shapes": _ALL, "refs": (0, 10), "n": True, "usd": {key("1K"): 0.15, key("2K"): 0.15, key("4K"): 0.33}, "per_ref": 0.2, "typical_seconds": 60},
    "riverflow_2_fast": {"id": "sourceful/riverflow-v2-fast", "name": "Riverflow V2 Fast", "family": "Sourceful Riverflow", "best_for": "Sourceful's Riverflow V2 Fast, at 1K or 2K (each picture given costs 20 cents more).", "resolutions": ("1K", "2K"), "shapes": _ALL, "refs": (0, 4), "n": True, "usd": {key("1K"): 0.02, key("2K"): 0.04}, "per_ref": 0.2, "typical_seconds": 30},
    # ---- Recraft: one price a picture. Styles models take 1 to 10 style pictures (half a cent a job). Vector models
    # answer with SVG: kept off (VECTOR_OFF). Remove Background takes one picture and no words.
    "recraft_v4_1": {"id": "recraft/recraft-v4.1", "name": "Recraft V4.1", "family": _RECRAFT, "best_for": "Recraft V4.1: design-minded pictures, illustrations and layouts.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.035), "typical_seconds": 20},
    "recraft_v4_1_pro": {"id": "recraft/recraft-v4.1-pro", "name": "Recraft V4.1 Pro", "family": _RECRAFT, "best_for": "Recraft V4.1 Pro: large, detailed design pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.21), "typical_seconds": 30},
    "recraft_v4_1_utility": {"id": "recraft/recraft-v4.1-utility", "name": "Recraft V4.1 Utility", "family": _RECRAFT, "best_for": "Recraft V4.1 Utility: icons, product shots and practical design pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.035), "typical_seconds": 20},
    "recraft_v4_1_utility_pro": {"id": "recraft/recraft-v4.1-utility-pro", "name": "Recraft V4.1 Utility Pro", "family": _RECRAFT, "best_for": "Recraft V4.1 Utility Pro: practical design pictures at Pro size.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.21), "typical_seconds": 30},
    "recraft_v4_1_flash": {"id": "recraft/recraft-v4.1-flash", "name": "Recraft V4.1 Flash", "family": _RECRAFT, "best_for": "Recraft V4.1 Flash: very fast, very low-cost pictures from words.", "resolutions": (), "shapes": _ALL, "refs": (0, 0), "n": True, "usd": _flat(0.007), "typical_seconds": 10},
    "recraft_v4_1_flash_v2": {"id": "recraft/recraft-v4.1-flash-v2", "name": "Recraft V4.1 Flash V2", "family": _RECRAFT, "best_for": "Recraft V4.1 Flash V2: very fast, very low-cost pictures from words.", "resolutions": (), "shapes": _ALL, "refs": (0, 0), "n": True, "usd": _flat(0.007), "typical_seconds": 10},
    "recraft_v4_1_vector": {"id": "recraft/recraft-v4.1-vector", "name": "Recraft V4.1 Vector", "family": _RECRAFT, "best_for": "Recraft V4.1 Vector: SVG drawings.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.08), "vector": True, "off": VECTOR_OFF, "typical_seconds": 20},
    "recraft_v4_1_pro_vector": {"id": "recraft/recraft-v4.1-pro-vector", "name": "Recraft V4.1 Pro Vector", "family": _RECRAFT, "best_for": "Recraft V4.1 Pro Vector: detailed SVG drawings.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.3), "vector": True, "off": VECTOR_OFF, "typical_seconds": 30},
    "recraft_v4": {"id": "recraft/recraft-v4", "name": "Recraft V4", "family": _RECRAFT, "best_for": "Recraft V4: design-minded pictures and illustrations.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.04), "typical_seconds": 20},
    "recraft_v4_pro": {"id": "recraft/recraft-v4-pro", "name": "Recraft V4 Pro", "family": _RECRAFT, "best_for": "Recraft V4 Pro: large, detailed design pictures.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.25), "typical_seconds": 30},
    "recraft_v4_vector": {"id": "recraft/recraft-v4-vector", "name": "Recraft V4 Vector", "family": _RECRAFT, "best_for": "Recraft V4 Vector: SVG drawings.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.08), "vector": True, "off": VECTOR_OFF, "typical_seconds": 20},
    "recraft_v4_pro_vector": {"id": "recraft/recraft-v4-pro-vector", "name": "Recraft V4 Pro Vector", "family": _RECRAFT, "best_for": "Recraft V4 Pro Vector: detailed SVG drawings.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.3), "vector": True, "off": VECTOR_OFF, "typical_seconds": 30},
    "recraft_v4_styles": {"id": "recraft/recraft-v4-styles", "name": "Recraft V4 Styles", "family": _RECRAFT, "best_for": "Recraft V4 Styles: new pictures in the style of 1 to 10 pictures you give it.", "resolutions": (), "shapes": _ALL, "refs": (1, 10), "n": True, "usd": _flat(0.035), "per_job": 0.005, "typical_seconds": 25},
    "recraft_v4_styles_pro": {"id": "recraft/recraft-v4-styles-pro", "name": "Recraft V4 Styles Pro", "family": _RECRAFT, "best_for": "Recraft V4 Styles Pro: detailed pictures in the style of 1 to 10 pictures you give it.", "resolutions": (), "shapes": _ALL, "refs": (1, 10), "n": True, "usd": _flat(0.1), "per_job": 0.005, "typical_seconds": 35},
    "recraft_v4_styles_vector": {"id": "recraft/recraft-v4-styles-vector", "name": "Recraft V4 Styles Vector", "family": _RECRAFT, "best_for": "Recraft V4 Styles Vector: SVG drawings in a given style.", "resolutions": (), "shapes": _ALL, "refs": (1, 10), "n": True, "usd": _flat(0.05), "per_job": 0.005, "vector": True, "off": VECTOR_OFF, "typical_seconds": 25},
    "recraft_v4_styles_pro_vector": {"id": "recraft/recraft-v4-styles-pro-vector", "name": "Recraft V4 Styles Pro Vector", "family": _RECRAFT, "best_for": "Recraft V4 Styles Pro Vector: detailed SVG drawings in a given style.", "resolutions": (), "shapes": _ALL, "refs": (1, 10), "n": True, "usd": _flat(0.12), "per_job": 0.005, "vector": True, "off": VECTOR_OFF, "typical_seconds": 35},
    "recraft_v3": {"id": "recraft/recraft-v3", "name": "Recraft V3", "family": _RECRAFT, "best_for": "Recraft V3: pictures with text placed where you want it.", "resolutions": (), "shapes": _ALL, "refs": (0, 1), "n": True, "usd": _flat(0.04), "typical_seconds": 20},
    "recraft_v2": {"id": "recraft/recraft-v2", "name": "Recraft V2", "family": _RECRAFT, "best_for": "Recraft V2: low-cost illustrations from words.", "resolutions": (), "shapes": _ALL, "refs": (0, 0), "n": True, "usd": _flat(0.022), "typical_seconds": 15},
    "recraft_remove_background": {"id": "recraft/remove-background", "name": "Recraft Remove Background", "family": _RECRAFT, "best_for": "Takes the background out of one picture you give it (no words needed).", "resolutions": (), "shapes": (), "refs": (1, 1), "prompt": False, "n": True, "usd": _flat(0.01), "typical_seconds": 10},
}

LISTED = json.loads((Path(__file__).with_name("openrouter_image_prices.json")).read_text(encoding="utf-8"))

# ---------------------------------------------------------------- SVG: made safe, then a PNG

SVG_MOST = 10 * 1024 * 1024        # bytes of an SVG taken at most
SVG_SIDE = 2048                    # the PNG's long side, at most
_UNSAFE_TAGS = {"script", "foreignobject", "iframe", "object", "embed", "audio", "video", "handler", "listener"}
_LINKS = {"href", "{http://www.w3.org/1999/xlink}href"}


def _svg_ready():
    """Whether a converter that runs no script is installed: resvg (resvg-py, requirements.txt)."""
    try:
        import resvg_py  # noqa: F401
    except Exception:
        return False
    return True


SVG_READY = _svg_ready()
for _entry in IMAGES.values():   # the vector models are offered only while the converter is there
    if _entry.get("vector") and not SVG_READY:
        _entry["off"] = VECTOR_OFF
    elif _entry.get("vector"):
        _entry.pop("off", None)


def is_svg(data, media_type):
    """Whether an answer is an SVG drawing (by its type, or its first bytes)."""
    head = bytes(data[:512]).lstrip().lower()
    return "svg" in str(media_type or "").lower() or head.startswith(b"<?xml") or head.startswith(b"<svg") or b"<svg" in head


def clean_svg(data):
    """An SVG's text with nothing that runs or reaches out: no DOCTYPE or entities (refused), no script, foreign content
    or event handler, no link except to its own parts (#id) or an inline picture (data:image/). Raises ValueError."""
    import xml.etree.ElementTree as ET
    ET.register_namespace("", "http://www.w3.org/2000/svg")   # written back as plain <svg>, <rect>, not ns0:
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    if len(data) > SVG_MOST:
        raise ValueError(TOO_LARGE.format(SVG_MOST // (1024 * 1024)))
    text = bytes(data).decode("utf-8", errors="strict")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError(SVG_REFUSED)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise ValueError(NOT_A_PICTURE)
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        raise ValueError(NOT_A_PICTURE)
    for parent in list(root.iter()):
        for child in list(parent):
            if not isinstance(child.tag, str) or child.tag.rsplit("}", 1)[-1].lower() in _UNSAFE_TAGS:
                parent.remove(child)
    for element in root.iter():
        for name in list(element.attrib):
            local = name.rsplit("}", 1)[-1].lower()
            value = str(element.attrib[name]).strip()
            link = name in _LINKS or local == "href"
            if local.startswith("on") or (link and not (value.startswith("#") or value.lower().startswith("data:image/"))):
                del element.attrib[name]
            elif any(not u.strip().startswith("#") for u in re.findall(r"url\(\s*['\"]?([^)'\"]*)", value, re.I)):
                del element.attrib[name]   # a style or paint that points outside the drawing
    for style in root.iter("{http://www.w3.org/2000/svg}style"):
        style.text = re.sub(r"@import[^;]*;?|url\((?!\s*['\"]?#)[^)]*\)", "", style.text or "", flags=re.I)
    return ET.tostring(root, encoding="unicode")


def svg_to_png(data):
    """(the PNG for the library, the cleaned SVG for the download) of a vector model's answer. Rendered by resvg, which
    runs no script and fetches nothing, with an empty folder for any file reference. Raises ValueError."""
    import tempfile
    import resvg_py
    cleaned = clean_svg(data)
    with tempfile.TemporaryDirectory() as empty:
        try:
            rendered = resvg_py.svg_to_bytes(svg_string=cleaned, resources_dir=empty, skip_system_fonts=False)
        except Exception:
            raise ValueError(NOT_A_PICTURE)
    png = bytes(rendered)
    from PIL import Image
    try:
        picture = Image.open(io.BytesIO(png))
        picture.load()
    except Exception:
        raise ValueError(NOT_A_PICTURE)
    if max(picture.size) > SVG_SIDE:
        picture.thumbnail((SVG_SIDE, SVG_SIDE), Image.LANCZOS)
        out = io.BytesIO()
        picture.save(out, "PNG")
        png = out.getvalue()
    return png, cleaned.encode("utf-8")


def offered_ids():
    """The Studio ids of the picture models that may be offered (those not kept off)."""
    return [m for m, e in IMAGES.items() if not e.get("off")]


def priced_ids():
    """Those with a price table (offered or kept off for another reason than their price: the vector ones)."""
    return [m for m, e in IMAGES.items() if e.get("usd")]


def lines_now(row):
    """Every pricing line of an endpoints answer, as LISTED keeps them: sorted [billable, unit, variant, cost]."""
    found = set()
    for endpoint in (row or {}).get("endpoints") or []:
        for line in (endpoint or {}).get("pricing") or []:
            if isinstance(line, dict) and isinstance(line.get("cost_usd"), (int, float)):
                found.add((str(line.get("billable") or ""), str(line.get("unit") or ""), str(line.get("variant") or ""),
                           float(line["cost_usd"])))
    return sorted([list(line) for line in found])


def changed(model_id, lines):
    """Whether OpenRouter's pricing lines for this model are no longer those we priced it from."""
    ours = sorted([[str(a), str(b), str(c), float(d)] for a, b, c, d in LISTED.get(IMAGES[model_id]["id"]) or []])
    return lines != ours


# ---------------------------------------------------------------- prices

def per_ref(entry, resolution):
    value = entry.get("per_ref") or 0
    if isinstance(value, dict):
        return float(value.get(resolution) or max(value.values()))
    return float(value)


def usd_cost(model_id, resolution="", quality="", references=0, prompt_bytes=0):
    """What one picture costs us in US dollars, or None for a size or quality with no price of its own."""
    entry = IMAGES[model_id]
    picture = (entry.get("usd") or {}).get(key(resolution, quality))
    if picture is None:
        return None
    return (float(picture) + per_ref(entry, resolution) * max(0, int(references)) + float(entry.get("per_job") or 0)
            + float(entry.get("per_byte") or 0) * max(0, int(prompt_bytes)))


def credits_of(usd, credits_per_usd, margin=1.3):
    """Studio credits for a cost in dollars: cost + about 30%, rounded up to a whole credit."""
    return math.ceil(round(usd * credits_per_usd * margin, 6))


def price_table(model_id, credits_per_usd=880, margin=1.3):
    """The price row's factors of a picture model (migration 0034, credits.costs): each picture's credits at each size
    and quality, and in credits what each picture given, each job and each byte of the prompt add."""
    entry = IMAGES[model_id]
    table = {"prices": {k: credits_of(v, credits_per_usd, margin) for k, v in entry["usd"].items()},
             "default": default_key(entry)}
    if isinstance(entry.get("per_ref"), dict):
        table["per_reference"] = {r: credits_of(v, credits_per_usd, margin) for r, v in entry["per_ref"].items()}
    elif entry.get("per_ref"):
        table["per_reference"] = credits_of(entry["per_ref"], credits_per_usd, margin)
    if entry.get("per_job"):
        table["per_job"] = credits_of(entry["per_job"], credits_per_usd, margin)
    if entry.get("per_byte"):
        table["per_prompt_byte"] = round(entry["per_byte"] * credits_per_usd * margin, 8)
    return table


def default_resolution(entry):
    resolutions = list(entry.get("resolutions") or ())
    return "1K" if "1K" in resolutions else resolutions[0] if resolutions else ""


def default_quality(entry):
    return entry.get("quality_default") or (entry.get("quality") or ("",))[0]


def default_key(entry):
    return key(default_resolution(entry), default_quality(entry))


# ---------------------------------------------------------------- the model as Studio offers it

def model(studio_id, row):
    """A picture model with what both the allow-list and OpenRouter's listing allow (row: its GET /images/models entry),
    or None when nothing is left of it."""
    entry = IMAGES[studio_id]
    listed = row.get("supported_parameters") or {}
    enum = lambda name: list((listed.get(name) or {}).get("values") or [])   # noqa: E731
    resolutions = [r for r in entry.get("resolutions") or () if r in enum("resolution")]
    if entry.get("resolutions") and not resolutions:
        return None
    shapes = [s for s in entry.get("shapes") or () if s in enum("aspect_ratio")]
    if entry.get("shapes") and not shapes:
        return None
    qualities = [q for q in entry.get("quality") or () if q in enum("quality")]
    if entry.get("quality") and not qualities:
        return None
    refs_listed = listed.get("input_references") or {}
    low, high = entry["refs"]
    high = min(high, int(refs_listed.get("max") or 0)) if refs_listed else 0
    low = max(low, int(refs_listed.get("min") or 0)) if refs_listed else low
    if low > high:
        return None
    transparent = bool(entry.get("transparent")) and "transparent" in enum("background")
    properties, order = {}, []
    if entry.get("prompt", True):
        properties["prompt"] = {"type": "string", "title": "Prompt"}
    if len(resolutions) > 1:
        properties["resolution"] = {"type": "string", "enum": resolutions,
                                    "default": default_resolution(dict(entry, resolutions=resolutions))}
    if shapes:
        properties["aspect_ratio"] = {"type": "string", "enum": shapes, "default": "1:1" if "1:1" in shapes else shapes[0]}
    if qualities:
        properties["quality"] = {"type": "string", "enum": qualities,
                                 "default": entry.get("quality_default") if entry.get("quality_default") in qualities else qualities[0]}
    if transparent:
        properties["transparent"] = {"type": "boolean", "default": False, "title": "Transparent background"}
    if high:
        properties["reference_images"] = {"type": "array", "items": {"type": "string", "x-file": "image"}, "maxItems": high,
                                          "title": "Pictures"}
    required = (["prompt"] if "prompt" in properties else []) + (["reference_images"] if low else [])
    order = [n for n in ("prompt", "reference_images", "resolution", "aspect_ratio", "quality", "transparent") if n in properties]
    usd = {k: v for k, v in entry["usd"].items()
           if (not resolutions or k.split("|")[0] in resolutions) and (not qualities or k.split("|")[1] in qualities)}
    return {"id": studio_id, "name": entry["name"], "capability": "image", "best_for": entry["best_for"],
            "input_schema": {"type": "object", "properties": properties, "required": required, "x-order": order},
            "limits": {"resolutions": resolutions, "aspect_ratios": shapes, "max_reference_images": high,
                       "min_reference_images": low, "paid": True, "once": True, "no_chain": True,
                       "picture": True},
            "pricing": {"unit": "image", "usd": usd},
            "typical_seconds": entry.get("typical_seconds") or 30, "can_cancel": False}


def fit_pixels(url, most):
    """A picture's data URL shrunk to at most `most` pixels (on a copy, the same way every time), for a model billed
    by the megapixels of what it is given. Not a picture: as it was."""
    found = re.match(r"data:image/[\w.+-]+;base64,(.*)$", str(url or ""), re.S)
    if not found or not most:
        return url
    from PIL import Image
    try:
        picture = Image.open(io.BytesIO(base64.b64decode(found.group(1))))
        picture.load()
    except Exception:
        return url
    width, height = picture.size
    if width * height <= most:
        return url
    scale = math.sqrt(most / float(width * height))
    size = (max(1, int(width * scale)), max(1, int(height * scale)))
    while size[0] * size[1] > most:
        size = (size[0] - 1, size[1])
    picture = picture.convert("RGB").resize(size, Image.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def body(studio_id, input, problem):
    """The POST /images body of one picture, checked against the model's own choices. `problem(words, code)` makes the
    error to raise."""
    entry = IMAGES.get(str(studio_id))
    if entry is None or entry.get("off"):
        raise problem("{} is not one of the studio's OpenRouter picture models.".format(studio_id), "unknown_model")
    input = dict(input or {})
    out = {"model": entry["id"]}
    if entry.get("prompt", True):
        prompt = str(input.get("prompt") or "").strip()
        if not prompt:
            raise problem("Write what the picture shows.", "no_prompt")
        out["prompt"] = prompt
    if entry.get("n"):
        out["n"] = 1
    resolutions = list(entry.get("resolutions") or ())
    if resolutions:
        resolution = str(input.get("resolution") or default_resolution(entry))
        if resolution not in resolutions:
            raise problem("{} makes {}.".format(entry["name"], " or ".join(resolutions)), "resolution")
        out["resolution"] = resolution
    if entry.get("shapes"):
        shape = str(input.get("aspect_ratio") or ("1:1" if "1:1" in entry["shapes"] else entry["shapes"][0]))
        if shape not in entry["shapes"]:
            raise problem("{} makes {}.".format(entry["name"], ", ".join(entry["shapes"])), "aspect_ratio")
        out["aspect_ratio"] = shape
    if entry.get("quality"):
        quality = str(input.get("quality") or default_quality(entry))
        if quality not in entry["quality"]:
            raise problem("{} takes the quality {}.".format(entry["name"], " or ".join(entry["quality"])), "quality")
        out["quality"] = quality
    if input.get("transparent") is True:
        if not entry.get("transparent"):
            raise problem("{} can't make a transparent background.".format(entry["name"]), "transparent")
        out["background"] = "transparent"
        if entry.get("png"):
            out["output_format"] = "png"
    refs = [r for r in input.get("reference_images") or [] if r]
    low, high = entry["refs"]
    if len(refs) < low:
        raise problem(NEEDS_PICTURE.format(entry["name"]), "needs_picture")
    if len(refs) > high:
        raise problem("{} takes {} pictures; this job gives {}.".format(
            entry["name"], "no" if not high else "at most {}".format(high), len(refs)), "too_many_pictures")
    if refs:
        out["input_references"] = [{"type": "image_url", "image_url": {"url": fit_pixels(r, entry.get("ref_pixels"))}}
                                   for r in refs]
    return out


def picture_of(data, media_type):
    """(file ending, media type) of a picture's bytes when they are a picture of the type it says; else raises
    ValueError with the words to show. An SVG (which can carry scripts) is never one."""
    said = str(media_type or "").split(";")[0].strip().lower()
    head = bytes(data[:512]).lstrip().lower()
    if "svg" in said or head.startswith(b"<?xml") or head.startswith(b"<svg") or b"<svg" in head:
        raise ValueError(SVG_REFUSED)
    if len(data) > PICTURE_MOST:
        raise ValueError(TOO_LARGE.format(PICTURE_MOST // (1024 * 1024)))
    from PIL import Image
    try:
        picture = Image.open(io.BytesIO(data))
        picture.verify()
    except Exception:
        raise ValueError(NOT_A_PICTURE)
    kind = (picture.format or "").upper()
    if said:
        if said not in TYPES or TYPES[said][0] != kind:
            raise ValueError(NOT_A_PICTURE)
    else:
        said = next((m for m, (k, _) in TYPES.items() if k == kind), "")
        if not said:
            raise ValueError(NOT_A_PICTURE)
    return TYPES[said][1], said


def family_line(titles):
    """The paid picture models held back, by maker and family ("Google Nano Banana (6)"), for the agent's one line."""
    by_name = {e["name"]: e.get("family") or e["name"] for e in IMAGES.values()}
    counts = {}
    for title in titles:
        family = by_name.get(title)
        if family:
            counts[family] = counts.get(family, 0) + 1
    return ", ".join("{} ({})".format(f, n) for f, n in counts.items())

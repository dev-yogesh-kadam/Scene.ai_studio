"""OpenRouter (kind 'openrouter'): paid video models through OpenRouter's video API (https://openrouter.ai/api/v1, read
24 Dec 2026): every one of the 37 it listed that day, each in the allow-list (MODELS) with its own prices and limits.
Every clip costs real money, so this adapter is built around never paying twice and never selling below cost
(docs/servers.md, "OpenRouter").

- The allow-list (MODELS) is the one place a model is named: its Studio id (no slash: workflows.model_id_of splits a
  workflow id at the last "/"), OpenRouter's id, its name, what it is best for, our price table and its own limits (the
  lengths, resolutions, shapes and frames OpenRouter listed). A model is offered only while OpenRouter still lists it
  (GET /videos/models), with what both allow; a model kept off (its "off" says why, shown in the console) never is.
- Prices come in two units: dollars a video token (Seedance: width × height × 24 × seconds / 1024, at the largest size
  of that resolution in the shapes the studio offers) and dollars a second (the others; OpenRouter's SKUs in cents a
  second are divided by 100). usd_per_image is what OpenRouter adds for each picture given; least_usd the least a job
  costs. The studio's own price is its workflow_pricing row (migration 0032), checked against cost_of() in the console.
- Lengths: only those the model makes (Veo: 4, 6 or 8 s, limits.seconds.allowed); the length priced is the length sent.
  Resolutions: 480p, 720p, 768p (the 720 tier) and 1080p where the model has them; 360p, 2K and 4K left out, as the credit
  tiers stop at 1080p, except MiniMax H3 2K, which makes only 2K (sent as "2K", no choice shown, factor 1). Shapes: 16:9,
  9:16, 1:1, 4:3, 3:4 where the model has them.
- Sound: a switch only where OpenRouter takes generate_audio; "always" models make sound and are sent no switch; "none"
  models make none. Veo and Gemini Omni are priced with sound, also when it is off.
- Models made from a picture and a voice track (HeyGen Avatar 6, its Turbo) bill the voice track's length, measured on the
  server (limits.bill_by), rounded up to a whole second, at most 30 s; the person confirms the right to use the face and
  the voice first. Video edits (FLUX Video Edit, Runway Aleph 2.0) are as long as their source video and billed by its
  length the same way. OpenRouter takes a video, and a voice track on any model but HeyGen Video and Avatar 6, only from
  a public https address: those files get a short-lived link the job makes (needs_link, provider_links.py), open only
  while the job runs. FLUX Video Upscale stays off (its "off" says why).
- whoami() asks the free GET /key: the dollars left on the key's own limit (US dollars, never put where the console
  shows studio credits), and alerts for no spending limit, less than $5 left, or OpenRouter's listed price no longer
  being our table's. A management (provisioning) key is refused.
- start() sends POST /videos with Studio's idempotency key in the Idempotency-Key header (OpenRouter keeps it 24 hours:
  the same key and body give back the first job, unpaid twice). A timeout, dropped connection, 5xx or "still in
  progress" 409 is sent again with the same key and the identical body for SUBMIT_FOR seconds; still unresolved, it
  fails as a RequestProblem (never sent to another key or provider): "The provider may have started this job".
- First and last frames go in frame_images; reference pictures (Seedance only, up to its "refs", in slot order: the
  prompt's @Image1 is the first sent) and a talking video's voice track in input_references. OpenRouter uses only the
  frames when both frames and references are sent, so that mix is refused (before credits are taken:
  workflows.limits_problem). Reference pictures that together would make the request larger than REQUEST_BYTES are
  shrunk on copies, the same way every time (a resend's body stays identical).
- upload() turns a picture or a voice track into a base64 data URL; a very large picture is shrunk first, on a copy. A
  video, or a voice track a model takes only by address, is never uploaded: the job gives it a link (needs_link). A video
  model's pictures (reference pictures, frames) go by link too when the studio has a public https address (link_mode
  "prefer"), so many sharp pictures fit: OpenRouter refuses a request over 31 MiB. Without one they go inside the
  request, shrunk to fit (fit_pictures).
- Polling and download addresses are accepted only on https://openrouter.ai, so the key never goes to another host.
  OpenRouter gives no percentage: the job shows "Rendering" and the time since it started.
- There is no cancel call: cancel() says the clip is still made and charged.
- Nothing here logs or returns the key, a data URL or a signed URL; the provider's words are cleaned of them.

Picture models (since 24 Dec 2026): OpenRouter's Image API on the same key and card, their allow-list and prices in
openrouter_images.py. A picture is made in one call (POST /images) with no idempotency key: start() writes it to a file
of its own and returns a finished job; follow() and status() answer at once; fetch_output() moves the file into place.
A call whose answer was lost is never sent again (openrouter_images.MAY_HAVE_MADE; jobs.py marks it paid and "once", so
a restart fails it with a refund). The prices OpenRouter lists for them (GET /images/models/{id}/endpoints, one call a
model) are read at most once a day, and on Test."""

import asyncio
import base64
import binascii
import contextvars
import io
import json
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from . import openrouter_images as images
from .base import Adapter, KeyProblem, ProviderProblem, RequestProblem

KIND = "openrouter"
NAME = "OpenRouter"
BASE = "https://openrouter.ai/api/v1"
HOST = "openrouter.ai"
TIMEOUT = httpx.Timeout(60, connect=10)
DOWNLOAD_TIMEOUT = httpx.Timeout(600, connect=10)
PICTURE_TIMEOUT = httpx.Timeout(900, connect=10)   # GPT-class models at high quality take minutes; the call waits
PRICES_FRESH = 24 * 3600   # seconds the picture models' endpoint prices are kept (one call a model): once a day
# Set by the console's Test (and a key being added): the picture prices are read again now, not from the day's copy.
FRESH_PRICES = contextvars.ContextVar("openrouter_fresh_prices", default=False)

RESOLUTIONS = ("480p", "720p", "768p", "1080p")   # what the studio offers at most: its credit tiers stop at 1080p
SHAPES = ("16:9", "9:16", "1:1", "4:3", "3:4")    # 21:9 and the others left out: more pixels, and more cost
FPS = 24
DEFAULT_SECONDS = 5
FIXED = "2K"   # the one resolution above 1080p offered: MiniMax H3 2K makes nothing else
FRAMES = ("first_frame", "last_frame")
_BOTH = ("first_frame", "last_frame")
_SEEDANCE_26 = tuple(range(4, 31))
PROMPT_CHARS_SEEDANCE = 10000   # the most characters a Seedance prompt is sent (the module's words)
_ALL_SHAPES = ("16:9", "9:16", "1:1", "4:3", "3:4")

# The allow-list, as OpenRouter listed it on 24 Dec 2026 (whoami warns when a listed price changes). usd: OpenRouter's
# price at each resolution, a video token's or a second's (unit), with sound; skus: the pricing_skus names they were read
# from (a "cents_…" one is in cents). sizes: a video token model's largest size at each resolution in the shapes offered.
# lengths, resolutions, shapes, frames: what the model makes, as listed (Grok's from 4 s: a 1 s clip with a picture would
# sell below cost). refs: the most reference pictures (input_references) a model takes; only Seedance has it (30 for 2.6
# and 2.5, 9 for 2.0, read on runware.ai, atlascloud.ai and fal.ai on 24 Dec 2026: GET /videos/models lists no count),
# every other model takes none. A job gives frames or reference pictures, never both (OpenRouter would use only the
# frames). prompt_chars: the most characters a prompt is sent (Seedance: 10,000, for the craft prompters' labelled
# blocks; the others state none, so the agent keeps to its own 4,000).
MODELS = {
    "seedance_2_6_flash": {"id": "bytedance/seedance-2.6-flash", "name": "Seedance 2.6 Flash", "best_for": "Fast, lower-cost Seedance clips with sound, 4 to 30 seconds, from words, a first and last frame, or up to 30 reference pictures. Paid per clip.", "unit": "video_token", "usd": {"720p": 0.0000047, "1080p": 0.0000042}, "skus": {"720p": "video_tokens", "1080p": "video_tokens_1080p"}, "lengths": _SEEDANCE_26, "resolutions": ("720p", "1080p"), "shapes": _ALL_SHAPES, "frames": _BOTH, "refs": 30, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 120, "sizes": {"720p": (1112, 834), "1080p": (1920, 1080)}},
    "seedance_2_6": {"id": "bytedance/seedance-2.6", "name": "Seedance 2.6", "best_for": "ByteDance's best Seedance: richest motion and detail, with sound, 4 to 30 seconds, from words, a first and last frame, or up to 30 reference pictures. Paid per clip.", "unit": "video_token", "usd": {"720p": 0.0000117, "1080p": 0.0000128}, "skus": {"720p": "video_tokens", "1080p": "video_tokens_1080p"}, "lengths": _SEEDANCE_26, "resolutions": ("720p", "1080p"), "shapes": _ALL_SHAPES, "frames": _BOTH, "refs": 30, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 240, "sizes": {"720p": (1112, 834), "1080p": (1920, 1080)}},
    "seedance_2_5": {"id": "bytedance/seedance-2.5", "name": "Seedance 2.5", "best_for": "ByteDance's Seedance 2.5, made for long-form storytelling: clips with sound, 4 to 30 seconds, from words, a first and last frame, or up to 30 reference pictures.", "unit": "video_token", "usd": {"480p": 1.07e-05, "720p": 1.07e-05, "1080p": 1.17e-05}, "skus": {"480p": "video_tokens", "720p": "video_tokens", "1080p": "video_tokens_1080p"}, "lengths": tuple(range(4, 31)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "refs": 30, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 240, "sizes": {"480p": (752, 560), "720p": (1112, 834), "1080p": (1920, 1080)}},
    "seedance_2_5_flash": {"id": "bytedance/seedance-2.5-flash", "name": "Seedance 2.5 Flash", "best_for": "The faster, lower-cost tier of Seedance 2.5: clips with sound, 4 to 30 seconds, at 480p or 720p, from words, a first and last frame, or up to 30 reference pictures.", "unit": "video_token", "usd": {"480p": 7e-06, "720p": 7e-06}, "skus": {"480p": "video_tokens", "720p": "video_tokens"}, "lengths": tuple(range(4, 31)), "resolutions": ("480p", "720p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "refs": 30, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 120, "sizes": {"480p": (752, 560), "720p": (1112, 834)}},
    "seedance_2_0": {"id": "bytedance/seedance-2.0", "name": "Seedance 2.0", "best_for": "ByteDance's Seedance 2.0, strong at keeping characters the same from shot to shot: clips with sound, 4 to 15 seconds, from words, a first and last frame, or up to 9 reference pictures.", "unit": "video_token", "usd": {"480p": 7e-06, "720p": 7e-06, "1080p": 7.7e-06}, "skus": {"480p": "video_tokens", "720p": "video_tokens", "1080p": "video_tokens_1080p"}, "lengths": tuple(range(4, 16)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "refs": 9, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 180, "sizes": {"480p": (480, 854), "720p": (720, 1280), "1080p": (1080, 1920)}},
    "seedance_2_0_fast": {"id": "bytedance/seedance-2.0-fast", "name": "Seedance 2.0 Fast", "best_for": "Seedance 2.0 for speed and a lower cost: clips with sound, 4 to 15 seconds, at 480p or 720p, from words, a first and last frame, or up to 9 reference pictures.", "unit": "video_token", "usd": {"480p": 5.6e-06, "720p": 5.6e-06}, "skus": {"480p": "video_tokens", "720p": "video_tokens"}, "lengths": tuple(range(4, 16)), "resolutions": ("480p", "720p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "refs": 9, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 120, "sizes": {"480p": (480, 854), "720p": (720, 1280)}},
    "seedance_2_0_mini": {"id": "bytedance/seedance-2.0-mini", "name": "Seedance 2.0 Mini", "best_for": "The smallest Seedance 2.0: clips with sound, 4 to 15 seconds, at 480p or 720p, from words, a first and last frame, or up to 9 reference pictures.", "unit": "video_token", "usd": {"480p": 3.5e-06, "720p": 3.5e-06}, "skus": {"480p": "video_tokens", "720p": "video_tokens"}, "lengths": tuple(range(4, 16)), "resolutions": ("480p", "720p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "refs": 9, "prompt_chars": PROMPT_CHARS_SEEDANCE, "sound": "switch", "typical_seconds": 120, "sizes": {"480p": (480, 854), "720p": (720, 1280)}},
    "happywan_prime": {"id": "alibaba/happywan-prime", "name": "HappyWan Prime", "best_for": "The fast version of Alibaba's HappyWan, with the same abilities: clips with sound, 2 to 45 seconds.", "unit": "second", "usd": {"480p": 0.068, "720p": 0.14, "1080p": 0.28}, "skus": {"480p": "duration_seconds_480p", "720p": "duration_seconds_720p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(2, 46)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 150},
    "happywan": {"id": "alibaba/happywan", "name": "HappyWan", "best_for": "Alibaba's all-in-one video model: clips with sound, 2 to 45 seconds, from words or a first and last frame.", "unit": "second", "usd": {"480p": 0.05, "720p": 0.1, "1080p": 0.2}, "skus": {"480p": "duration_seconds_480p", "720p": "duration_seconds_720p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(2, 46)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 180},
    "wan_3_0_prime": {"id": "alibaba/wan-3.0-prime", "name": "Wan 3.0 Prime", "best_for": "The fast mode of Alibaba's Wan 3.0: clips with sound, 2 to 30 seconds.", "unit": "second", "usd": {"480p": 0.068, "720p": 0.14, "1080p": 0.28}, "skus": {"480p": "duration_seconds_480p", "720p": "duration_seconds_720p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(2, 31)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 150},
    "wan_3_0": {"id": "alibaba/wan-3.0", "name": "Wan 3.0", "best_for": "Alibaba's Wan 3.0: clips with sound at 480p, 720p or 1080p, 2 to 30 seconds.", "unit": "second", "usd": {"480p": 0.05, "720p": 0.1, "1080p": 0.2}, "skus": {"480p": "duration_seconds_480p", "720p": "duration_seconds_720p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(2, 31)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 180},
    "happyhorse_1_1": {"id": "alibaba/happyhorse-1.1", "name": "HappyHorse 1.1", "best_for": "Alibaba's HappyHorse 1.1: short clips with sound, 3 to 15 seconds, from words or a first frame.", "unit": "second", "usd": {"720p": 0.0988, "1080p": 0.1278}, "skus": {"720p": "duration_seconds_720p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(3, 16)), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame",), "sound": "always", "typical_seconds": 150},
    "happyhorse_1_0": {"id": "alibaba/happyhorse-1.0", "name": "HappyHorse 1.0", "best_for": "Alibaba's HappyHorse 1.0: short clips with sound, 3 to 15 seconds, from words or a first frame.", "unit": "second", "usd": {"720p": 0.0988, "1080p": 0.1694}, "skus": {"720p": "duration_seconds_720p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(3, 16)), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame",), "sound": "always", "typical_seconds": 150},
    "veo_3_1": {"id": "google/veo-3.1", "name": "Veo 3.1", "best_for": "Google's Veo 3.1, built for the most visual fidelity in final cuts: 4, 6 or 8 second clips with native sound.", "unit": "second", "usd": {"720p": 0.4, "1080p": 0.4}, "skus": {"720p": "duration_seconds_with_audio", "1080p": "duration_seconds_with_audio"}, "lengths": (4, 6, 8), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 240},
    "veo_3_1_fast": {"id": "google/veo-3.1-fast", "name": "Veo 3.1 Fast", "best_for": "Google's mid-tier Veo, between speed and quality: 4, 6 or 8 second clips with native sound.", "unit": "second", "usd": {"720p": 0.1, "1080p": 0.12}, "skus": {"720p": "duration_seconds_with_audio_720p", "1080p": "duration_seconds_with_audio"}, "lengths": (4, 6, 8), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 150},
    "veo_3_1_lite": {"id": "google/veo-3.1-lite", "name": "Veo 3.1 Lite", "best_for": "Google's most cost-effective Veo, for many quick tries: 4, 6 or 8 second clips with native sound.", "unit": "second", "usd": {"720p": 0.05, "1080p": 0.08}, "skus": {"720p": "duration_seconds_with_audio_720p", "1080p": "duration_seconds_with_audio"}, "lengths": (4, 6, 8), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 120},
    "gemini_omni_1_2_flash": {"id": "google/gemini-omni-1.2-flash", "name": "Gemini Omni 1.2 Flash", "best_for": "Google's multimodal video model, successor to 1.1 Flash: clips with native sound, 3 to 15 seconds, 16:9 or 9:16.", "unit": "second", "usd": {"720p": 0.069504, "1080p": 0.104256}, "skus": {"720p": "duration_seconds_with_audio_720p", "1080p": "duration_seconds_with_audio"}, "lengths": tuple(range(3, 16)), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16"), "frames": ("first_frame", "last_frame"), "sound": "always", "typical_seconds": 150},
    "gemini_omni_1_1_flash": {"id": "google/gemini-omni-1.1-flash", "name": "Gemini Omni 1.1 Flash", "best_for": "Google's Gemini Omni 1.1 Flash: clips with native sound, 3 to 10 seconds, 16:9 or 9:16.", "unit": "second", "usd": {"720p": 0.069504, "1080p": 0.104256}, "skus": {"720p": "duration_seconds_with_audio_720p", "1080p": "duration_seconds_with_audio"}, "lengths": tuple(range(3, 11)), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16"), "frames": ("first_frame", "last_frame"), "sound": "always", "typical_seconds": 150},
    "grok_imagine_1_5": {"id": "x-ai/grok-imagine-video-1.5", "name": "Grok Imagine Video 1.5", "best_for": "SpaceXSI's Grok Imagine Video 1.5: clips with sound from words or a starting picture, 4 to 15 seconds.", "unit": "second", "usd": {"480p": 0.08, "720p": 0.14, "1080p": 0.25}, "skus": {"480p": "cents_per_video_output_second_480p", "720p": "cents_per_video_output_second_720p", "1080p": "cents_per_video_output_second_1080p"}, "lengths": tuple(range(4, 16)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 150, "usd_per_image": 0.01},
    "grok_imagine_1_5_lite": {"id": "x-ai/grok-imagine-video-1.5-lite", "name": "Grok Imagine Video 1.5 Lite", "best_for": "A faster, lower-cost Grok Imagine Video 1.5 that trades some quality for speed: 4 to 15 seconds.", "unit": "second", "usd": {"480p": 0.02, "720p": 0.03, "1080p": 0.14}, "skus": {"480p": "cents_per_video_output_second_480p", "720p": "cents_per_video_output_second_720p", "1080p": "cents_per_video_output_second_1080p"}, "lengths": tuple(range(4, 16)), "resolutions": ("480p", "720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame",), "sound": "switch", "typical_seconds": 90, "usd_per_image": 0.01},
    "grok_imagine": {"id": "x-ai/grok-imagine-video", "name": "Grok Imagine Video", "best_for": "SpaceXSI's fast Grok Imagine Video: short clips with sound at 480p or 720p, 4 to 15 seconds.", "unit": "second", "usd": {"480p": 0.05, "720p": 0.07}, "skus": {"480p": "cents_per_video_output_second_480p", "720p": "cents_per_video_output_second_720p"}, "lengths": tuple(range(4, 16)), "resolutions": ("480p", "720p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame",), "sound": "switch", "typical_seconds": 90, "usd_per_image": 0.002},
    "flux_3_1_video": {"id": "black-forest-labs/flux-3-1-video", "name": "FLUX 3.1 Video", "best_for": "Black Forest Labs' FLUX 3.1 Video, from words or a first frame: clips with sound, 5 to 20 seconds.", "unit": "second", "usd": {"720p": 0.12, "1080p": 0.22}, "skus": {"720p": "cents_per_second_output_high_720p", "1080p": "cents_per_second_output_high_1080p"}, "lengths": tuple(range(5, 21)), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame",), "sound": "always", "typical_seconds": 180},
    "flux_3_video": {"id": "black-forest-labs/flux-3-video", "name": "FLUX 3 Video", "best_for": "Black Forest Labs' FLUX 3 Video, with opening and closing keyframes for controlled shots: 5 to 20 seconds.", "unit": "second", "usd": {"720p": 0.15, "1080p": 0.24}, "skus": {"720p": "cents_per_second_output_720p", "1080p": "cents_per_second_output_1080p"}, "lengths": tuple(range(5, 21)), "resolutions": ("720p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 180},
    "minimax_h3_2k": {"id": "minimax/hailuo-3", "name": "MiniMax H3 2K", "best_for": "MiniMax H3 made at 2K, through OpenRouter: clips with sound, 5 to 15 seconds.", "unit": "second", "usd": {"2K": 0.13}, "skus": {"2K": "duration_seconds"}, "lengths": tuple(range(5, 16)), "resolutions": ("2K",), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 180, "usd_per_image": 0.04},
    "minimax_h3_max": {"id": "minimax/hailuo-3-max", "name": "MiniMax H3 Max", "best_for": "A faster MiniMax H3, trained further from it: 5 to 15 second clips at 480p or 768p, no sound.", "unit": "second", "usd": {"480p": 0.05, "768p": 0.08}, "skus": {"480p": "duration_seconds_480p", "768p": "duration_seconds_768p"}, "lengths": tuple(range(5, 16)), "resolutions": ("480p", "768p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": ("first_frame", "last_frame"), "sound": "none", "typical_seconds": 120},
    "hailuo_2_3": {"id": "minimax/hailuo-2.3", "name": "Hailuo 2.3", "best_for": "MiniMax's Hailuo 2.3: 6 or 10 second clips at 1080p in 16:9, from words or a first frame, no sound.", "unit": "second", "usd": {"1080p": 0.0817}, "skus": {"1080p": "duration_seconds"}, "lengths": (6, 10), "resolutions": ("1080p",), "shapes": ("16:9",), "frames": ("first_frame",), "sound": "none", "typical_seconds": 150},
    "muse_video_2": {"id": "meta/muse-video-2", "name": "Muse Video 2", "best_for": "Meta's Muse Video 2, for short-form video, ads and storyboards: 720p clips with sound, 4 to 30 seconds, from words.", "unit": "second", "usd": {"720p": 0.08}, "skus": {"720p": "video_output_seconds_720p"}, "lengths": tuple(range(4, 31)), "resolutions": ("720p",), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": (), "sound": "always", "typical_seconds": 150},
    "runway_gen_4_5": {"id": "runway/gen-4.5", "name": "Runway Gen-4.5", "best_for": "Runway's Gen-4.5 for cinematic scenes with strong motion: 2 to 10 second 720p clips, from words or a first frame, no sound.", "unit": "second", "usd": {"720p": 0.12}, "skus": {"720p": "cents_per_second_output"}, "lengths": tuple(range(2, 11)), "resolutions": ("720p",), "shapes": ("16:9", "9:16"), "frames": ("first_frame",), "sound": "none", "typical_seconds": 150},
    "heygen_video": {"id": "heygen/heygen-video-1", "name": "HeyGen Video", "best_for": "HeyGen's general video model: clips with dialogue, ambience and sound effects in one go, 5 to 30 seconds, from words.", "unit": "second", "usd": {"480p": 0.02, "768p": 0.035, "1080p": 0.075}, "skus": {"480p": "duration_seconds_480p", "768p": "duration_seconds_768p", "1080p": "duration_seconds_1080p"}, "lengths": tuple(range(5, 31)), "resolutions": ("480p", "768p", "1080p"), "shapes": ("16:9", "9:16", "1:1", "4:3", "3:4"), "frames": (), "sound": "always", "typical_seconds": 150, "usd_per_image": 0.04},
    "mischief_2": {"id": "tbc/mischief-2", "name": "Mischief 2", "best_for": "TBC's faster, more affordable variant of MiniMax H3: 5, 10 or 15 second 768p clips.", "unit": "second", "usd": {"768p": 0.02}, "skus": {"768p": "cents_per_video_output_second_768p"}, "lengths": (5, 10, 15), "resolutions": ("768p",), "shapes": ("16:9", "9:16"), "frames": ("first_frame", "last_frame"), "sound": "switch", "typical_seconds": 90},
    "mischief_1": {"id": "tbc/mischief-1", "name": "Mischief 1", "best_for": "TBC's low-cost model that brings a picture to life: 3 or 5 second clips from a first frame, no sound.", "unit": "second", "usd": {"480p": 0.005, "720p": 0.01}, "skus": {"480p": "cents_per_video_output_second_480p", "720p": "cents_per_video_output_second_720p"}, "lengths": (3, 5), "resolutions": ("480p", "720p"), "shapes": ("16:9",), "frames": ("first_frame",), "sound": "none", "typical_seconds": 60, "first_frame_required": True},
    # Made from a picture and a voice track: billed by the voice track's length, measured on the server.
    "heygen_avatar_6": {"id": "heygen/heygen-avatar-6", "name": "HeyGen Avatar 6", "best_for": "HeyGen's avatar model: one photo and a voice track become an expressive, lip-synced talking video at 1080p, as long as the voice (up to 30 seconds).", "unit": "second", "usd": {"1080p": 0.10}, "skus": {"1080p": "duration_seconds_1080p"}, "resolutions": ("1080p",), "capability": "talking_head", "needs": ("image", "audio"), "typical_seconds": 180},
    "heygen_avatar_6_turbo": {"id": "heygen/heygen-avatar-6-turbo", "name": "HeyGen Avatar 6 Turbo", "best_for": "The faster, lower-cost HeyGen Avatar 6: one photo and a voice track become a lip-synced talking video at 1080p, as long as the voice (up to 30 seconds).", "unit": "second", "usd": {"1080p": 0.05}, "skus": {"1080p": "duration_seconds_1080p"}, "resolutions": ("1080p",), "capability": "talking_head", "needs": ("image", "audio"), "typical_seconds": 120},
    # Given their video or voice track by a short-lived link (provider_links.py): OpenRouter takes those only from a
    # public https address (its "Reference URLs" of 24 Dec 2026: base64 video only for Gemini Omni, base64 audio only
    # for HeyGen Video and Avatar 6). Video edits are as long as their source video and billed by its length.
    "heygen_avatar_iv": {"id": "heygen/avatar-iv", "name": "HeyGen Avatar IV", "best_for": "HeyGen's Avatar IV: one photo and a voice track become a lip-synced talking-head video.", "unit": "second", "usd": {"1080p": 0.05}, "skus": {"1080p": "duration_seconds"}, "resolutions": ("1080p",), "capability": "talking_head", "needs": ("image", "audio"), "typical_seconds": 120},
    "flux_video_edit": {"id": "black-forest-labs/flux-video-edit", "name": "FLUX Video Edit", "best_for": "Black Forest Labs' FLUX Video Edit: changes a video by words (add, remove or replace things, rebuild the setting).", "unit": "second", "usd": {"": 0.03}, "skus": {"": "cents_per_second_output"}, "resolutions": (), "capability": "video_to_video", "needs": ("video",), "task": "edit", "typical_seconds": 180},
    "runway_aleph_2": {"id": "runway/aleph-2", "name": "Runway Aleph 2.0", "best_for": "Runway's Aleph 2.0: edits existing footage by words while keeping what is not meant to change.", "unit": "second", "usd": {"": 0.28}, "skus": {"": "cents_per_second_output"}, "least_usd": 0.56, "resolutions": (), "capability": "video_to_video", "needs": ("video",), "typical_seconds": 240},
    "flux_video_upscale": {"id": "black-forest-labs/flux-video-upscale", "name": "FLUX Video Upscale", "best_for": "Black Forest Labs' FLUX Video Upscale V2: a video made sharper and larger, up to 1080p here.", "unit": "megapixel_second", "usd": {"": 0.035}, "skus": {"": "cents_per_megapixel_second_precise"}, "resolutions": (), "capability": "upscale_video", "needs": ("video",), "typical_seconds": 300, "off": "It makes a video up to 5 times larger and is paid by the output's megapixels, but the studio can't yet hold its output to the 1080p its price is set for."},
}
# The models OpenRouter takes a video or a voice track from as base64 (its "Reference URLs" of 24 Dec 2026); every other
# model fetches them from a public https address (needs_link).
BASE64_VIDEO = ("gemini_omni_1_2_flash", "gemini_omni_1_1_flash")
BASE64_AUDIO = ("heygen_video", "heygen_avatar_6", "heygen_avatar_6_turbo")
LONGEST_SOURCE = 30   # seconds: the longest voice track (or video) a model billed by its source takes
UPSCALE_MOST = (1920, 1080)   # FLUX Upscale's output, at most: priced on the output's megapixels (the larger one)
LOW_DOLLARS = 5
MOST_AT_ONCE = 2   # jobs at once when the console sets no "Max at once"
AUDIO_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg",
               ".flac": "audio/flac", ".opus": "audio/ogg"}
AUDIO_BYTES = 10 * 1024 * 1024   # a voice track larger than this is refused (OpenRouter states no limit for base64)

# Sending a job again after a timeout, a dropped connection, a 5xx or OpenRouter's "still in progress" 409.
SUBMIT_FOR = 180       # seconds of retries before the job fails as "may have started"
SUBMIT_FIRST_WAIT = 5  # seconds before the first retry, doubling up to SUBMIT_MOST_WAIT
SUBMIT_MOST_WAIT = 30
DOWNLOAD_WAITS = (5, 15, 45)   # seconds before each new try of a download (the job is never sent again)
LISTED_FRESH = 60      # seconds OpenRouter's model list is kept
PICTURE_SIDE = 2048    # a picture larger than this on its long side, or than PICTURE_BYTES, is shrunk on a copy
PICTURE_BYTES = 4 * 1024 * 1024

# A job's request at most: its reference pictures are shrunk on copies to fit. OpenRouter refuses a body over 32,505,856
# bytes (31 MiB, its answer of 25 Dec 2026: "Pass large media as URLs"); 28 MiB leaves room for the rest of the request.
REQUEST_BYTES = 28 * 1024 * 1024
OPENROUTER_MOST_BYTES = 32505856
REFS_SIDES = (1536, 1024, 768, 512)   # the long sides a reference picture is tried at, each until it fits its share
BIG_REQUEST = 8 * 1024 * 1024   # a request larger than this waits longer for its answer (BIG_TIMEOUT)
BIG_TIMEOUT = httpx.Timeout(180, connect=10)

MIX = "{} takes either a first/last frame or reference pictures, not both."
MAY_HAVE_STARTED = ("The provider may have started this job: it did not answer in time, so it was not sent again "
                    "(that could charge twice). An admin can look it up by the provider's job id in the console's Jobs.")
NO_LIMIT = "This OpenRouter key has no spending limit: set one on openrouter.ai (Settings → API keys) as a brake."
LOW = "Less than ${} is left on this OpenRouter key's limit."
MANAGEMENT = "This is an OpenRouter management key: it can't make videos. Paste an inference API key (sk-or-v1-…)."
ZDR = ("OpenRouter refused the video because Zero Data Retention is on for this OpenRouter account or key: video "
       "models are not available with it. An admin can switch it off in OpenRouter's privacy settings.")
BLOCKED = "The video model's content filter refused this. Nothing more is tried: change what happens in it and make it again."
RIGHTS = ("Only go on if you have the right to use this person's face and voice: the model makes them speak the words "
          "of the voice track.")

_listed = {"at": 0.0, "models": None}   # OpenRouter's model list, kept LISTED_FRESH seconds (shared by every adapter)
_listed_images = {"at": 0.0, "models": None}   # its picture models (GET /images/models), the same
_image_prices = {"at": 0.0, "lines": {}}   # its picture models' pricing lines, {OpenRouter id: lines}, kept a day
_made = {}   # a picture's job ref -> {"outputs" (each with its file's path), "cost_usd", "left"}: what start() wrote, until fetch_output moves it
FOLDER = Path(tempfile.gettempdir()) / "scene-openrouter"
_since = {}   # the provider's job id -> when it was first seen rendering, for the time shown


def offered_ids():
    """The Studio ids of the models that may be offered (those not kept off)."""
    return [m for m, e in MODELS.items() if not e.get("off")]


def tier(resolution):
    """The credit tier a resolution is priced at: "480", "720" (also 768p) or "1080"; "" for 2K or none."""
    return {"480p": "480", "720p": "720", "768p": "720", "1080p": "1080"}.get(str(resolution), "")


def lengths_words(lengths):
    """A model's lengths in words: "4 to 30" or "4, 6 or 8"."""
    lengths = list(lengths)
    if len(lengths) > 2 and lengths == list(range(lengths[0], lengths[-1] + 1)):
        return "{} to {}".format(lengths[0], lengths[-1])
    return ", ".join(str(n) for n in lengths[:-1]) + " or {}".format(lengths[-1]) if len(lengths) > 1 else str(lengths[0])


# ---------------------------------------------------------------- prices

def video_tokens(model_id, resolution, seconds):
    """OpenRouter's video tokens of one clip (inferred: width × height × 24 × seconds / 1024, at the model's largest size
    of that resolution; checked on the first live run against usage.cost)."""
    width, height = MODELS[model_id]["sizes"][resolution]
    return width * height * FPS * float(seconds) / 1024


def usd_per_second(model_id, resolution, prices=None):
    """What one second costs us in US dollars at a resolution, at our table's price (or `prices`: {resolution: the
    listed price in our unit})."""
    entry = MODELS[model_id]
    rate = float((prices or entry["usd"])[resolution if resolution in entry["usd"] else next(iter(entry["usd"]))])
    if entry["unit"] == "video_token":
        return video_tokens(model_id, resolution, 1) * rate
    if entry["unit"] == "megapixel_second":
        return UPSCALE_MOST[0] * UPSCALE_MOST[1] / 1e6 * rate
    return rate


def usd_cost(model_id, resolution, seconds, prices=None, pictures=0):
    """What one clip costs us in US dollars: its seconds, each picture given (usd_per_image) and at least least_usd."""
    entry = MODELS[model_id]
    cost = usd_per_second(model_id, resolution, prices) * float(seconds) + float(entry.get("usd_per_image") or 0) * pictures
    return max(cost, float(entry.get("least_usd") or 0))


def credits_per_second_cost(model_id, resolution, inr_per_usd, inr_per_1000_credits, prices=None):
    """What one second costs us, in studio credits."""
    if not inr_per_1000_credits:
        return 0.0
    return usd_per_second(model_id, resolution, prices) * inr_per_usd * 1000 / inr_per_1000_credits


def listed_price(entry, resolution, skus):
    """OpenRouter's listed price of a model at a resolution in our unit (cents divided by 100), or None."""
    sku = entry["skus"].get(resolution)
    try:
        value = float(skus.get(sku)) if sku else None
    except (TypeError, ValueError):
        return None
    return value / 100 if value is not None and sku.startswith("cents") else value


# ---------------------------------------------------------------- words and addresses

_SECRETS = re.compile(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]+|sk-or-[\w-]+|https?://\S*/videos/media/\S+|Bearer\s+\S+")


def clean(text):
    """The provider's words with no key, data URL or signed address in them, at most 500 characters."""
    return _SECRETS.sub("[…]", str(text or "")).strip()[:500]


def safe(url):
    """Whether an address is OpenRouter's own (https, openrouter.ai): the only host the key is ever sent to."""
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return False
    return parsed.scheme == "https" and parsed.hostname == HOST and not parsed.username and not parsed.password


def _retry_after(response):
    try:
        value = float(response.headers.get("retry-after") or "")
    except ValueError:
        return None
    return value if value >= 0 else None


def _error(response):
    """(message, metadata) of an OpenRouter error answer."""
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return clean(error.get("message") or ""), error.get("metadata") if isinstance(error.get("metadata"), dict) else {}
    return clean(error or (body.get("message") if isinstance(body, dict) else "") or response.text[:300]), {}


def _is_zdr(message, metadata):
    said = "{} {}".format(message, metadata).lower()
    return "zdr" in said or "data retention" in said or "data_retention" in said


def _flagged(message, metadata):
    said = "{} {}".format(message, metadata).lower()
    return bool(metadata.get("reasons") or metadata.get("flagged_input")) or any(
        w in said for w in ("moderation", "flagged", "content policy", "content_policy", "refusal", "safety"))


def problem(response):
    """An OpenRouter error answer as base.py's kinds (docs/servers.md, "OpenRouter", the table)."""
    status = response.status_code
    message, metadata = _error(response)
    source = str(metadata.get("limit_source") or metadata.get("reason") or "")
    said = message or "OpenRouter answered {}.".format(status)
    if status == 401:
        return KeyProblem("OpenRouter says this key is missing or invalid.", "invalid", code="invalid")
    if status == 402:
        if "in_flight" in source:
            return KeyProblem("OpenRouter: too many jobs running on this key's budget at once. " + said, "rate_limited",
                              _retry_after(response), code="in_flight_budget_exhausted")
        return KeyProblem("OpenRouter: no credit left for this key. " + said, "no_credit", code="no_credit")
    if status == 403:
        if _flagged(message, metadata) and "limit" not in source and "budget" not in source:
            return RequestProblem(BLOCKED, code="content_filter")
        if "limit" in source or "budget" in source or "limit" in said.lower() or "budget" in said.lower():
            return KeyProblem("OpenRouter: this key's spending limit is reached. " + said, "no_credit", code="spending_limit")
        return RequestProblem("OpenRouter refused the job: " + said, code="forbidden")
    if status == 429:
        return KeyProblem("OpenRouter: rate limited. " + said, "rate_limited", _retry_after(response), code="rate_limited")
    if status in (400, 413, 422):
        if _is_zdr(message, metadata):
            return RequestProblem(ZDR, code="zdr")
        return RequestProblem("OpenRouter refused the job: " + said, code="invalid_request")
    if status == 404:
        if _is_zdr(message, metadata):
            return ProviderProblem(ZDR, code="zdr")
        return ProviderProblem("OpenRouter has no endpoint for this model now: " + said, code="no_endpoint")
    return ProviderProblem("OpenRouter answered {}: {}".format(status, said), code="provider_error")


def dollars(value):
    """A price as OpenRouter writes it: 0.0000047, never 4.7e-06."""
    return "{:.10f}".format(float(value)).rstrip("0").rstrip(".")


def _elapsed(seconds):
    seconds = int(max(0, seconds))
    return "{} min {} s".format(seconds // 60, seconds % 60) if seconds >= 60 else "{} s".format(seconds)


def data_url(data, name=""):
    """A picture or a voice track as a base64 data URL. A picture larger than PICTURE_SIDE or PICTURE_BYTES is shrunk
    first, on a copy (the user's file is never changed), the same way every time: the same file gives the same URL, so a
    job sent again after a restart has the identical body its idempotency key needs. A voice track is sent as it is."""
    shown = Path(str(name or "The file")).name
    audio = AUDIO_TYPES.get(Path(str(name or "")).suffix.lower())
    if audio:
        if len(data) > AUDIO_BYTES:
            raise RequestProblem("{} is larger than {} MB: shorten it or save it as an MP3.".format(shown, AUDIO_BYTES // (1024 * 1024)))
        return "data:{};base64,{}".format(audio, base64.b64encode(data).decode("ascii"))
    from PIL import Image
    try:
        picture = Image.open(io.BytesIO(data))
        picture.load()
    except Exception:
        raise RequestProblem("{} is not a picture or a voice track this video model can take.".format(shown))
    kind = (picture.format or "").upper()
    if kind in ("PNG", "JPEG", "WEBP") and len(data) <= PICTURE_BYTES and max(picture.size) <= PICTURE_SIDE:
        return "data:image/{};base64,{}".format(kind.lower(), base64.b64encode(data).decode("ascii"))
    picture = picture.convert("RGB")
    picture.thumbnail((PICTURE_SIDE, PICTURE_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def fit_pictures(urls, room):
    """Reference pictures (data URLs) that together fit in `room` bytes, in the same order: when they are larger, each
    larger than its even share is shrunk on a copy (JPEG at the first of REFS_SIDES that fits), the same way every time,
    so a job sent again has the identical body its idempotency key needs. A picture that can't be made small enough, or
    pictures that still don't fit, are refused before anything is sent."""
    urls = [str(u) for u in urls]
    if sum(len(u) for u in urls) <= room:
        return urls
    share = max(0, room // max(1, len(urls)) - 1024)   # a little left for the JSON around each
    out = []
    for url in urls:
        if len(url) <= share:
            out.append(url)
            continue
        out.append(_shrunk(url, share))
    if sum(len(u) for u in out) > room:
        raise RequestProblem("These reference pictures are too large to send together: use fewer of them.")
    return out


def _shrunk(url, most):
    """A data URL picture as a JPEG data URL of at most `most` characters (see fit_pictures)."""
    from PIL import Image
    try:
        head, _, data = url.partition(",")
        if not head.startswith("data:image/") or ";base64" not in head:
            raise ValueError
        picture = Image.open(io.BytesIO(base64.b64decode(data, validate=True)))
        picture.load()
    except (ValueError, binascii.Error, OSError):
        raise RequestProblem("A reference picture is too large to send and could not be made smaller.")
    picture = picture.convert("RGB")
    for side in REFS_SIDES:
        copy = picture.copy()
        copy.thumbnail((side, side), Image.LANCZOS)
        out = io.BytesIO()
        copy.save(out, "JPEG", quality=85)
        smaller = "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
        if len(smaller) <= most:
            return smaller
    raise RequestProblem("These reference pictures are too large to send together: use fewer of them.")


def _whole(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and int(value) == value


def default_length(lengths):
    """The length a new job starts on: 5 seconds, else the nearest the model makes (the shorter on a tie)."""
    return min(lengths, key=lambda n: (abs(n - DEFAULT_SECONDS), n))


def catalog(listed, offered, listed_images=None):
    """Every model of the allow-list for the console's card: {"id", "name", "kind", "offered", "why"}, the video models
    first. listed, listed_images: OpenRouter's ids listed now (None: not read); offered: the Studio ids a key offers."""
    found = []
    every = [(m, e, "video", listed) for m, e in MODELS.items()] + \
        [(m, e, "image", listed_images) for m, e in images.IMAGES.items()]
    for studio_id, entry, kind, now in every:
        if entry.get("off"):
            why = entry["off"]
        elif studio_id in offered:
            why = ""
        elif now is not None and entry["id"] not in now:
            why = "OpenRouter does not list it now."
        else:
            why = "Not offered by a key now."
        found.append({"id": studio_id, "name": entry["name"], "kind": kind,
                      "offered": studio_id in offered and not entry.get("off"), "why": why})
    return found


class OpenRouter(Adapter):
    kind = KIND
    paid_api = True    # a paid API: every send needs a saved payer (payer.py, asked in jobs.py's attempt)
    paid = True        # every job costs money: jobs.py never retries it on its own, follows it after a restart
    POLL_FIRST, POLL_MOST, POLL_GROWTH = 10, 30, 1.5

    def __init__(self, base_url="", http=None):
        super().__init__(BASE)   # the address is fixed: never the console's
        self.http = http         # tests pass an httpx.AsyncClient on a fake OpenRouter

    # ------------------------------------------------------------ calls

    async def _send(self, method, url, key, timeout=TIMEOUT, **kwargs):
        if not safe(url):
            raise ProviderProblem("Refused to send the key to an address that is not OpenRouter's.", code="unsafe_address")
        headers = dict(kwargs.pop("headers", None) or {}, Authorization="Bearer " + str(key or ""))
        if self.http is not None:
            return await self.http.request(method, url, headers=headers, timeout=timeout, **kwargs)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            return await client.request(method, url, headers=headers, **kwargs)

    async def _json(self, method, path, key, **kwargs):
        try:
            response = await self._send(method, BASE + path, key, **kwargs)
        except httpx.HTTPError as error:
            raise ProviderProblem("OpenRouter did not answer ({}).".format(type(error).__name__), code="unreachable")
        if response.status_code >= 400:
            raise problem(response)
        try:
            return response.json()
        except ValueError:
            raise ProviderProblem("OpenRouter sent an answer that is not JSON.", code="provider_error")

    async def listed(self, key, fresh=False):
        """OpenRouter's video models, {its id: entry}, kept LISTED_FRESH seconds."""
        if not fresh and _listed["models"] is not None and time.time() - _listed["at"] < LISTED_FRESH:
            return _listed["models"]
        body = await self._json("GET", "/videos/models", key)
        rows = body.get("data") if isinstance(body, dict) else None
        found = {str(r.get("id")): r for r in rows or [] if isinstance(r, dict) and r.get("id")}
        _listed.update(at=time.time(), models=found)
        return found

    async def listed_images(self, key, fresh=False):
        """OpenRouter's picture models (GET /images/models), {its id: entry}, kept LISTED_FRESH seconds."""
        if not fresh and _listed_images["models"] is not None and time.time() - _listed_images["at"] < LISTED_FRESH:
            return _listed_images["models"]
        body = await self._json("GET", images.ENDPOINT + "/models", key)
        rows = body.get("data") if isinstance(body, dict) else None
        found = {str(r.get("id")): r for r in rows or [] if isinstance(r, dict) and r.get("id")}
        _listed_images.update(at=time.time(), models=found)
        return found

    async def image_prices(self, key, listed):
        """Each offered picture model's pricing lines as OpenRouter lists them now ({OpenRouter id: lines}), read one call a
        model at most once a day (PRICES_FRESH), or now when the console's Test asks (FRESH_PRICES). A model whose call
        fails keeps the lines read before."""
        if not FRESH_PRICES.get() and _image_prices["lines"] and time.time() - _image_prices["at"] < PRICES_FRESH:
            return _image_prices["lines"]
        found = dict(_image_prices["lines"])
        for studio_id in images.offered_ids():
            ours = images.IMAGES[studio_id]["id"]
            if ours not in listed:
                continue
            try:
                row = await self._json("GET", "{}/models/{}/endpoints".format(images.ENDPOINT, quote(ours, safe="/")), key)
            except ProviderProblem:
                continue
            found[ours] = images.lines_now(row.get("data") if isinstance(row.get("data"), dict) else row)
        _image_prices.update(at=time.time(), lines=found)
        return found

    @staticmethod
    def image_price_changes(lines):
        """Alerts for each offered picture model whose prices OpenRouter lists differently from those it was priced from."""
        return ["OpenRouter's prices for {} have changed since 24 Dec 2026: check its price in Pricing.".format(e["name"])
                for m, e in images.IMAGES.items()
                if not e.get("off") and e["id"] in lines and images.changed(m, lines[e["id"]])]

    # ------------------------------------------------------------ the key

    async def whoami(self, key):
        body = await self._json("GET", "/key", key)
        data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else {}
        if data.get("is_management_key") or data.get("is_provisioning_key"):
            raise KeyProblem(MANAGEMENT, "invalid", code="management_key")
        number = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None   # noqa: E731
        limit, left = number(data.get("limit")), number(data.get("limit_remaining"))
        alerts = []
        if limit is None:
            alerts.append(NO_LIMIT)
        elif left is not None and left < LOW_DOLLARS:
            alerts.append(LOW.format(LOW_DOLLARS))
        try:
            alerts += self.price_changes(await self.listed(key))
        except ProviderProblem:
            pass   # the price check is a help: the key itself was answered
        try:
            alerts += self.image_price_changes(await self.image_prices(key, await self.listed_images(key)))
        except ProviderProblem:
            pass
        return {"key": {"label": clean(data.get("label") or ""), "mode": "live", "max_concurrent": MOST_AT_ONCE,
                        "scopes": ["video", "image"]},
                "provider": {"name": NAME, "version": ""},
                "credits": {},   # studio credits: OpenRouter's are dollars, kept apart in "usd"
                "usd": {"limit": limit, "left": left, "used": number(data.get("usage")),
                        "resets": str(data.get("limit_reset") or "")},
                "alerts": alerts}

    @staticmethod
    def price_changes(listed):
        """Alerts for each model offered whose price OpenRouter lists differently from our table (MODELS), in either unit."""
        found = []
        for entry in MODELS.values():
            if entry.get("off"):
                continue
            skus = (listed.get(entry["id"]) or {}).get("pricing_skus") or {}
            for resolution, ours in entry["usd"].items():
                now = listed_price(entry, resolution, skus)
                if now is None:
                    continue
                if abs(now - ours) > ours * 1e-6:
                    unit = "a video token" if entry["unit"] == "video_token" else "a second"
                    found.append("OpenRouter's price for {}{} is now ${} {} (our table: ${}): check its price in "
                                 "Pricing.".format(entry["name"], " at " + resolution if resolution else "", dollars(now),
                                                   unit, dollars(ours)))
        return found

    # ------------------------------------------------------------ the models

    async def models(self, key):
        listed = await self.listed(key)
        found = []
        for studio_id, entry in MODELS.items():
            row = listed.get(entry["id"])
            if not row or entry.get("off"):   # not listed by OpenRouter now, or kept off: not offered
                continue
            made = self._source_model(studio_id, entry, row) if entry.get("needs") else self._clip_model(studio_id, entry, row)
            if made:
                found.append(made)
        try:
            pictures = await self.listed_images(key)
        except ProviderProblem:
            pictures = {}   # the video models stay offered when the picture list can't be read
        for studio_id in images.offered_ids():
            row = pictures.get(images.IMAGES[studio_id]["id"])
            made = images.model(studio_id, row) if row else None   # not listed by OpenRouter now: not offered
            if made:
                found.append(made)
        return found

    @staticmethod
    def _prices(entry, row, resolutions):
        """{resolution: OpenRouter's price now in our unit} (our table's where it lists none)."""
        skus = row.get("pricing_skus") or {}
        return {r: listed_price(entry, r, skus) if listed_price(entry, r, skus) is not None else entry["usd"][r] for r in resolutions}

    def _clip_model(self, studio_id, entry, row):
        """A model made from words and pictures, with what both the allow-list and OpenRouter's listing allow."""
        listed_lengths = {d for d in row.get("supported_durations") or [] if _whole(d)}
        lengths = [d for d in entry["lengths"] if d in listed_lengths]
        listed_resolutions = row.get("supported_resolutions") or []
        fixed = entry["resolutions"] == (FIXED,)
        resolutions = [r for r in entry["resolutions"] if r in listed_resolutions]
        shapes = [s for s in entry["shapes"] if s in (row.get("supported_aspect_ratios") or [])]
        if not lengths or not resolutions or not shapes:
            return None
        frames = [f for f in entry["frames"] if f in (row.get("supported_frame_images") or [])]
        sound = entry["sound"] if row.get("generate_audio") else "none"
        low, high = min(lengths), max(lengths)
        seconds = {"min": low, "max": high}
        if lengths != list(range(low, high + 1)):
            seconds["allowed"] = lengths   # only these: Veo's 4, 6 or 8
        prompt = {"type": "string", "title": "Prompt"}
        if entry.get("prompt_chars"):
            prompt["maxLength"] = entry["prompt_chars"]   # agent.prompt_chars reads it (else its own 4,000)
        properties = {
            "prompt": prompt,
            "duration": {"type": "integer", "minimum": low, "maximum": high, "default": default_length(lengths)},
        }
        if not fixed:
            properties["resolution"] = {"type": "string", "enum": resolutions, "default": "720p" if "720p" in resolutions else resolutions[0]}
        properties["aspect_ratio"] = {"type": "string", "enum": shapes, "default": shapes[0]}
        if sound == "switch":
            properties["sound"] = {"type": "boolean", "default": True}
        for frame in frames:
            properties[frame] = {"type": "string", "x-file": "image"}
        most_refs = int(entry.get("refs") or 0)
        if most_refs:   # in slot order: the prompt's @Image1 is the first sent
            properties["reference_images"] = {"type": "array", "maxItems": most_refs, "title": "Reference pictures",
                                              "x-tag": "@Image{n}", "items": {"type": "string", "x-file": "image"}}
        required = ["prompt"] + (["first_frame"] if entry.get("first_frame_required") and "first_frame" in frames else [])
        return {"id": studio_id, "name": entry["name"], "capability": "text_to_video", "best_for": entry["best_for"],
                "input_schema": {"type": "object", "properties": properties, "required": required},
                "limits": {"seconds": seconds, "resolutions": resolutions, "aspect_ratios": shapes,
                           "frames": [f.split("_")[0] for f in frames], "max_reference_images": most_refs,
                           "sound": "none" if sound == "none" else "yes", "paid": True, "no_chain": True,
                           "frames_or_refs": True},
                "pricing": {"unit": entry["unit"], "usd": self._prices(entry, row, resolutions)},
                "typical_seconds": entry["typical_seconds"], "can_cancel": False}

    def _source_model(self, studio_id, entry, row):
        """A model made from a picture and a voice track (as long as the voice track), or from a video (a video edit, as
        long as its source video): billed by that source's length, measured on the server."""
        if entry["needs"] == ("video",):
            properties = {"prompt": {"type": "string", "title": "Prompt"},
                          "video": {"type": "string", "x-file": "video", "title": "Video"}}
            return {"id": studio_id, "name": entry["name"], "capability": entry["capability"], "best_for": entry["best_for"],
                    "input_schema": {"type": "object", "properties": properties, "required": ["prompt", "video"]},
                    "limits": {"max_reference_images": 0, "sound": "none", "paid": True, "no_chain": True,
                               "bill_by": "video", "max_source_seconds": LONGEST_SOURCE},
                    "pricing": {"unit": entry["unit"], "usd": self._prices(entry, row, list(entry["usd"]))},
                    "typical_seconds": entry["typical_seconds"], "can_cancel": False}
        resolutions = [r for r in entry["resolutions"] if r in (row.get("supported_resolutions") or [])]
        if not resolutions:
            return None
        properties = {"prompt": {"type": "string", "title": "Prompt"},
                      "image": {"type": "string", "x-file": "image", "title": "Picture"},
                      "audio": {"type": "string", "x-file": "audio", "title": "Voice track"}}
        return {"id": studio_id, "name": entry["name"], "capability": entry["capability"], "best_for": entry["best_for"],
                "input_schema": {"type": "object", "properties": properties, "required": ["prompt", "image", "audio"]},
                "limits": {"resolutions": resolutions, "max_reference_images": 1, "sound": "yes", "paid": True,   # its picture
                           "no_chain": True, "bill_by": "audio", "max_source_seconds": LONGEST_SOURCE, "rights": RIGHTS},
                "pricing": {"unit": entry["unit"], "usd": self._prices(entry, row, resolutions)},
                "typical_seconds": entry["typical_seconds"], "can_cancel": False}

    # ------------------------------------------------------------ a job

    def body(self, model, input):
        """The POST /videos body of one job: OpenRouter's names for the studio's inputs, checked against the model's own
        lengths, resolutions and shapes. Refuses what it can't send."""
        entry = MODELS.get(str(model))
        if entry is None or entry.get("off"):
            raise RequestProblem("{} is not one of the studio's OpenRouter models.".format(model))
        input = dict(input or {})
        prompt = str(input.get("prompt") or "").strip()
        if not prompt:
            raise RequestProblem("Write what the clip shows.")
        if entry.get("needs"):
            return self._source_body(entry, input, prompt)
        frames = [(f, input.get(f)) for f in FRAMES if input.get(f)]
        if any(f not in entry["frames"] for f, _ in frames):
            raise RequestProblem("{} can't take a {}.".format(entry["name"], next(f for f, _ in frames if f not in entry["frames"]).replace("_", " ")))
        if entry.get("first_frame_required") and not input.get("first_frame"):
            raise RequestProblem("{} makes a clip from a first frame: add one.".format(entry["name"]))
        refs = [r for r in input.get("reference_images") or [] if r]
        if frames and refs:
            raise RequestProblem(MIX.format(entry["name"]), code="frames_and_references")
        most_refs = int(entry.get("refs") or 0)
        if len(refs) > most_refs:
            raise RequestProblem("{} takes {} reference pictures; this job gives {}.".format(
                entry["name"], "at most {}".format(most_refs) if most_refs else "no", len(refs)), code="too_many_references")
        if entry.get("prompt_chars") and len(prompt) > entry["prompt_chars"]:
            raise RequestProblem("{} takes prompts of up to {:,} characters; this one is {:,}.".format(
                entry["name"], entry["prompt_chars"], len(prompt)))
        duration = input.get("duration", default_length(entry["lengths"]))
        if not _whole(duration) or int(duration) not in entry["lengths"]:
            raise RequestProblem("{} makes clips of {} seconds.".format(entry["name"], lengths_words(entry["lengths"])))
        fixed = entry["resolutions"] == (FIXED,)
        if fixed and input.get("resolution") not in (None, "", FIXED):
            raise RequestProblem("{} makes {} only.".format(entry["name"], FIXED))
        resolution = FIXED if fixed else str(input.get("resolution") or ("720p" if "720p" in entry["resolutions"] else entry["resolutions"][0]))
        shape = str(input.get("aspect_ratio") or entry["shapes"][0])
        if resolution not in entry["resolutions"] or shape not in entry["shapes"]:
            raise RequestProblem("{} makes {} in {}.".format(entry["name"], " or ".join(entry["resolutions"]), ", ".join(entry["shapes"])))
        body = {"model": entry["id"], "prompt": prompt, "duration": int(duration), "resolution": resolution,
                "aspect_ratio": shape}
        if entry["sound"] == "switch":
            body["generate_audio"] = input.get("sound", True) is not False
        if frames:
            body["frame_images"] = [{"type": "image_url", "image_url": {"url": url}, "frame_type": f} for f, url in frames]
        if refs:
            room = REQUEST_BYTES - len(json.dumps(body))
            body["input_references"] = [{"type": "image_url", "image_url": {"url": url}} for url in fit_pictures(refs, room)]
        return body

    @staticmethod
    def _source_body(entry, input, prompt):
        """A talking video's body: the picture and the voice track in input_references; no length (it is the voice's). A
        video edit's: the prompt and the source video (its link); as long as the video."""
        if entry["needs"] == ("video",):
            video = str(input.get("video") or "")
            if not video.startswith("https://"):
                raise RequestProblem("{} needs the video to change.".format(entry["name"]))
            body = {"model": entry["id"], "prompt": prompt,
                    "input_references": [{"type": "video_url", "video_url": {"url": video}}]}
            if entry.get("task"):
                body["task"] = entry["task"]
            return body
        picture, voice = input.get("image"), input.get("audio")
        if not picture or not voice:
            raise RequestProblem("{} needs a picture and a voice track.".format(entry["name"]))
        # as data on the models OpenRouter takes base64 audio from (HeyGen Avatar 6), else a link to it (Avatar IV)
        if not str(voice).startswith("https://" if entry["id"] == MODELS["heygen_avatar_iv"]["id"] else "data:audio/"):
            raise RequestProblem("{} takes the voice track as a sound file (MP3, WAV, M4A).".format(entry["name"]))
        resolution = str(input.get("resolution") or entry["resolutions"][0])
        if resolution not in entry["resolutions"]:
            raise RequestProblem("{} makes {}.".format(entry["name"], " or ".join(entry["resolutions"])))
        return {"model": entry["id"], "prompt": prompt, "resolution": resolution,
                "input_references": [{"type": "image_url", "image_url": {"url": picture}},
                                     {"type": "audio_url", "audio_url": {"url": voice}}]}

    async def start(self, key, model, input, metadata, idempotency_key):
        """Send one job (metadata is not sent: no name, email or project leaves the studio). Retries a job whose answer
        was lost with the same key and body; see the module's words. A picture model is made in one call (_picture)."""
        if str(model) in images.IMAGES:
            return await self._picture(key, str(model), input)
        body = self.body(model, input)
        headers = {"Idempotency-Key": str(idempotency_key)[:255]}
        # httpx's write timeout is per chunk sent, so a large body on a slow upload is not cut off; its answer comes
        # after OpenRouter has read every picture, so a large one waits longer (a lost answer is resent, never paid twice)
        timeout = BIG_TIMEOUT if len(json.dumps(body)) > BIG_REQUEST else TIMEOUT
        deadline, wait, maybe_sent = time.monotonic() + SUBMIT_FOR, SUBMIT_FIRST_WAIT, False
        while True:
            response = None
            try:
                response = await self._send("POST", BASE + "/videos", key, json=body, headers=headers, timeout=timeout)
            except httpx.ConnectError:
                if not maybe_sent:   # it never reached OpenRouter: not started, another key or provider may take it
                    raise ProviderProblem("OpenRouter could not be reached.", code="unreachable")
            except httpx.HTTPError:
                pass   # a timeout or a dropped connection: it may have been taken
            if response is not None and response.status_code in (200, 201, 202):
                return self._started(response)
            if response is not None and response.status_code == 422:
                _, metadata = _error(response)
                if "idempotency" in str(metadata.get("reason") or "").lower():
                    raise RequestProblem(MAY_HAVE_STARTED, code="may_have_started")
            if response is not None and response.status_code < 500 and response.status_code != 409:
                raise problem(response)
            maybe_sent = True
            pause = (_retry_after(response) if response is not None else None) or wait
            if time.monotonic() + pause > deadline:
                raise RequestProblem(MAY_HAVE_STARTED, code="may_have_started")
            await asyncio.sleep(pause)
            wait = min(SUBMIT_MOST_WAIT, wait * 2)

    def _started(self, response):
        try:
            said = response.json()
        except ValueError:
            said = {}
        job = str(said.get("id") or "")
        if not re.fullmatch(r"[\w.-]{1,200}", job):
            raise RequestProblem(MAY_HAVE_STARTED, code="may_have_started")
        if said.get("polling_url") and not safe(said["polling_url"]):
            raise RequestProblem("OpenRouter answered with a polling address on another host: refused, the key is not "
                                 "sent there. The provider's job id is " + job + ".", code="unsafe_address")
        return {"id": job, "status": "queued", "quote": None, "request_id": clean(said.get("generation_id") or "")}

    # ------------------------------------------------------------ a picture, made in one call

    async def _picture(self, key, model, input):
        """One picture: POST /images, answered with the picture itself, written to a file of its own at once (never kept
        in memory longer, in the database or a log) and checked. Never sent twice: only a call whose connection was
        never made is a ProviderProblem (another key may take it); a timeout, a dropped connection, a 5xx or an answer
        that can't be read is images.MAY_HAVE_MADE (a RequestProblem: the job fails and its credits come back)."""
        body = images.body(model, input, lambda words, code: RequestProblem(words, code=code))
        url = BASE + images.ENDPOINT
        if not safe(url):
            raise ProviderProblem("Refused to send the key to an address that is not OpenRouter's.", code="unsafe_address")
        headers = {"Authorization": "Bearer " + str(key or "")}
        status, raw = 0, b""
        try:
            if self.http is not None:
                status, raw = await self._read_capped(self.http, url, body, headers)
            else:
                async with httpx.AsyncClient(timeout=PICTURE_TIMEOUT, follow_redirects=False) as client:
                    status, raw = await self._read_capped(client, url, body, headers)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise ProviderProblem("OpenRouter could not be reached ({}).".format(type(error).__name__), code="unreachable")
        except httpx.HTTPError:
            raise RequestProblem(images.MAY_HAVE_MADE, code="may_have_made")   # it may have been made: never again
        if status >= 500:
            raise RequestProblem(images.MAY_HAVE_MADE, code="may_have_made")
        if status >= 400:
            said = problem(httpx.Response(status, content=raw))
            if getattr(said, "code", "") == "content_filter":
                raise RequestProblem(images.BLOCKED, code="content_filter")
            raise said
        try:
            answer = json.loads(raw.decode("utf-8"))
            item = (answer.get("data") or [None])[0]
            if not isinstance(item, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError, AttributeError, TypeError):
            raise RequestProblem(images.MAY_HAVE_MADE, code="may_have_made")
        raw = None   # the answer is not kept: only the picture's bytes, until they are written
        usage = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
        cost = usage.get("cost") if isinstance(usage.get("cost"), (int, float)) and not isinstance(usage.get("cost"), bool) else None
        if item.get("b64_json"):
            try:
                data = base64.b64decode(str(item["b64_json"]), validate=True)
            except (binascii.Error, ValueError):
                raise RequestProblem(images.NOT_A_PICTURE, code="not_a_picture")
        elif item.get("url"):
            data = await self._signed_picture(str(item["url"]))
        else:
            raise RequestProblem(images.MAY_HAVE_MADE, code="may_have_made")
        drawing = None
        try:
            if images.IMAGES[model].get("vector") and images.SVG_READY and images.is_svg(data, item.get("media_type")):
                # a vector model: its SVG made safe and turned into the library's PNG; the SVG kept as a download only
                data, drawing = images.svg_to_png(data)
                suffix, mime = ".png", "image/png"
            else:
                suffix, mime = images.picture_of(data, item.get("media_type"))
        except ValueError as said:
            raise RequestProblem(str(said), code="not_a_picture")
        ref = images.REF_PREFIX + uuid.uuid4().hex
        FOLDER.mkdir(parents=True, exist_ok=True)
        files = [(FOLDER / (ref + suffix), data)] + ([(FOLDER / (ref + ".svg"), drawing)] if drawing else [])
        try:
            for target, content in files:
                part = target.with_name(target.name + ".part")
                part.write_bytes(content)
                part.replace(target)
        except OSError as error:
            for target, _ in files:
                target.with_name(target.name + ".part").unlink(missing_ok=True)
                target.unlink(missing_ok=True)
            raise RequestProblem("OpenRouter made the picture, but the studio could not write it ({}). It was not asked "
                                 "again.".format(type(error).__name__), code="write_failed")
        outputs = [{"name": "picture" + suffix, "type": "image", "mime": mime, "path": str(files[0][0])}]
        if drawing:   # filed as a file to download (kind text), never as a picture: Studio never shows an SVG
            outputs.append({"name": "drawing.svg", "type": "text", "mime": "application/octet-stream", "path": str(files[1][0])})
        _made[ref] = {"outputs": outputs, "cost_usd": cost, "left": len(outputs)}
        return {"id": ref, "status": "succeeded", "quote": None, "request_id": "", "cost_usd": cost}

    @staticmethod
    async def _read_capped(client, url, body, headers):
        """(status, the answer's bytes), read up to images.ANSWER_MOST: past it, nothing is kept."""
        async with client.stream("POST", url, json=body, headers=headers, timeout=PICTURE_TIMEOUT) as response:
            chunks, size = [], 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > images.ANSWER_MOST:
                    raise RequestProblem(images.TOO_LARGE.format(images.ANSWER_MOST // (1024 * 1024)), code="too_large")
                chunks.append(chunk)
            return response.status_code, b"".join(chunks)

    async def _signed_picture(self, url):
        """A picture OpenRouter answered with as a signed link (it keeps no base64 then): fetched with NO key, only over
        https from its own storage (images.MEDIA_HOSTS), up to images.PICTURE_MOST."""
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in images.MEDIA_HOSTS or parsed.username or parsed.password:
            raise RequestProblem("OpenRouter answered with a picture link on another host: not fetched. " + images.MAY_HAVE_MADE,
                                 code="unsafe_address")
        try:
            client = self.http if self.http is not None else httpx.AsyncClient(timeout=DOWNLOAD_TIMEOUT, follow_redirects=False)
            try:
                async with client.stream("GET", url, timeout=DOWNLOAD_TIMEOUT) as response:
                    if response.status_code != 200:
                        raise RequestProblem("The picture is made, but its link answered {}. ".format(response.status_code)
                                             + images.MAY_HAVE_MADE, code="download_failed")
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > images.PICTURE_MOST:
                            raise RequestProblem(images.TOO_LARGE.format(images.PICTURE_MOST // (1024 * 1024)), code="too_large")
                        chunks.append(chunk)
                    return b"".join(chunks)
            finally:
                if client is not self.http:
                    await client.aclose()
        except httpx.HTTPError:
            raise RequestProblem("The picture is made, but it could not be fetched. " + images.MAY_HAVE_MADE, code="download_failed")

    async def follow(self, key, job_ref, on_change=None, cancelled=None, most=None):
        if str(job_ref).startswith(images.REF_PREFIX):   # a picture: made already, answered at once
            answer = await self.status(key, job_ref)
            if on_change is not None:
                on_change(answer)
            return answer
        return await super().follow(key, job_ref, on_change, cancelled, most)

    async def status(self, key, job_ref):
        if str(job_ref).startswith(images.REF_PREFIX):
            made = _made.get(str(job_ref))
            if made is None:   # Studio restarted after the call, or the file is gone: never asked again
                return {"status": "failed", "error": {"code": "may_have_made", "message": images.MAY_HAVE_MADE}}
            return {"status": "succeeded", "progress": 1.0, "cost_usd": made["cost_usd"],
                    "outputs": [{k: v for k, v in out.items() if k != "path"} for out in made["outputs"]]}
        said = await self._json("GET", "/videos/" + quote(str(job_ref), safe=""), key)
        state = str(said.get("status") or "")
        since = _since.setdefault(str(job_ref), time.time())
        if state in ("pending", "in_progress", ""):
            words = "Rendering" if state == "in_progress" else "Waiting to start"
            return {"status": "running" if state == "in_progress" else "queued",
                    "message": "{} · {}".format(words, _elapsed(time.time() - since))}
        _since.pop(str(job_ref), None)
        usage = said.get("usage") if isinstance(said.get("usage"), dict) else {}
        cost = usage.get("cost") if isinstance(usage.get("cost"), (int, float)) and not isinstance(usage.get("cost"), bool) else None
        if state == "completed":
            urls = [u for u in said.get("unsigned_urls") or [] if isinstance(u, str)]
            if any(not safe(u) for u in urls):
                return {"status": "failed", "cost_usd": cost, "error": {"code": "provider_error", "message":
                        "OpenRouter's download address is not on openrouter.ai: refused, the key is not sent there."}}
            return {"status": "succeeded", "progress": 1.0, "cost_usd": cost,
                    "outputs": [{"name": "video.mp4" if i == 0 else "video_{}.mp4".format(i + 1), "type": "video", "url": u}
                                for i, u in enumerate(urls)]}
        message = clean(said.get("error") or said.get("status_detail") or "")
        if state == "cancelled":
            return {"status": "cancelled", "cost_usd": cost, "message": message or "OpenRouter cancelled it."}
        if state == "expired":
            return {"status": "failed", "cost_usd": cost, "error": {"code": "expired", "message": "The job expired at OpenRouter before it was made."}}
        if _flagged(message, {}):
            return {"status": "failed", "cost_usd": cost, "error": {"code": "content_filter", "message": BLOCKED}}
        return {"status": "failed", "cost_usd": cost, "error": {"code": "failed", "message": message or "The video model could not make it."}}

    async def cancel(self, key, job_ref):
        # OpenRouter has no cancel call: the clip is still made and charged.
        return {"status": "cancelled", "charged": True, "message": "OpenRouter has no cancel: the clip is still made and charged."}

    async def fetch_output(self, key, job_ref, n, target, outputs=None):
        """Download one finished video with the key, to our own storage. A download that fails is tried again
        (DOWNLOAD_WAITS); the job is never sent again. Its OpenRouter id stays in the job's note. A picture: the file
        start() wrote, moved into place."""
        if str(job_ref).startswith(images.REF_PREFIX):
            made = _made.get(str(job_ref))
            source = made and n < len(made["outputs"]) and Path(made["outputs"][n]["path"])
            if not source or not source.exists():
                raise RequestProblem(images.MAY_HAVE_MADE, code="may_have_made")
            target = Path(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(source), str(target))
            except OSError as error:
                raise RequestProblem("OpenRouter made the picture, but the studio could not save it ({}). It was not "
                                     "asked again.".format(type(error).__name__), code="write_failed")
            made["left"] -= 1
            if made["left"] <= 0:
                _made.pop(str(job_ref), None)
            return (outputs or [{}])[n] if outputs else {"type": "image"}
        if outputs is None:
            outputs = (await self.status(key, job_ref)).get("outputs") or []
        out = outputs[n]
        url = str(out.get("url") or "")
        if not safe(url):
            raise ProviderProblem("Refused to download from an address that is not OpenRouter's.", code="unsafe_address")
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        why = ""
        for wait in (0,) + DOWNLOAD_WAITS:
            if wait:
                await asyncio.sleep(wait)
            try:
                response = await self._send("GET", url, key, timeout=DOWNLOAD_TIMEOUT)
                if response.status_code == 200 and response.content:
                    part.write_bytes(response.content)
                    part.replace(target)
                    return out
                why = "it answered {}".format(response.status_code)
                if response.status_code in (401, 403, 404, 410):
                    break   # not a passing problem
            except httpx.HTTPError as error:
                why = type(error).__name__
        part.unlink(missing_ok=True)
        raise ProviderProblem("The video is made, but it could not be downloaded ({}). Its provider job id {} is kept in "
                              "the job: an admin can fetch it later.".format(why, job_ref), code="download_failed")

    async def upload(self, key, path=None, name=None, data=None):
        if data is None:
            data = Path(path).read_bytes()
        return data_url(data, name or (path and Path(path).name) or "")

    def needs_link(self, model, kind):
        """A video, and a voice track on every model but those OpenRouter takes base64 audio from, go by link."""
        if kind == "video":
            return str(model) not in BASE64_VIDEO
        if kind == "audio":
            return str(model) not in BASE64_AUDIO
        return False

    def link_mode(self, model, kind):
        """Pictures for a video model (reference pictures, frames) go by link when the studio has a public address:
        OpenRouter refuses a request over 31 MiB ("Pass large media as URLs"), and a link keeps each picture sharp."""
        if self.needs_link(model, kind):
            return "must"
        entry = MODELS.get(str(model)) or {}
        return "prefer" if kind == "image" and entry and not entry.get("off") and not entry.get("needs") else None

    def linked_copy(self, name, data):
        """A picture larger than PICTURE_SIDE or PICTURE_BYTES, or not PNG, JPEG or WebP, as the JPEG data_url would
        send (the same way every time); None when it goes as it is."""
        url = data_url(data, name)
        if not url.startswith("data:image/jpeg;base64,"):   # a PNG or WebP small enough: as it is
            return None
        made = base64.b64decode(url.split(",", 1)[1])
        return None if made == data else made

    def model_name(self, model):
        entry = MODELS.get(str(model)) or images.IMAGES.get(str(model)) or {}
        return entry.get("name") or "This model"

    async def close(self):
        pass

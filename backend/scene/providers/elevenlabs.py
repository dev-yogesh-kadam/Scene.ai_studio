"""ElevenLabs (kind 'elevenlabs'): voiceovers (Eleven v4, Studio id "speech") and sound effects (Eleven Sound
Effects, Studio id "eleven_sound_effects"), through ElevenLabs' API (https://api.elevenlabs.io, read 24 Dec 2026).
Offered to every Studio user while a working key exists (docs/servers.md, "ElevenLabs").

- The key goes in the xi-api-key header, to https://api.elevenlabs.io only. It is never logged or returned; the
  provider's words are cleaned of it.
- whoami() asks three free calls: GET /v1/user/subscription (the plan, ElevenLabs credits used and left, the reset
  date), GET /v1/models and the voice list (GET /v2/voices). A 403 on one of them names what the key may not do. A
  plan below Scale gets a note for admins (PLAN_NOTE); less than LOW_SHARE of the credits left, an alert.
- The voiceover model is offered only while GET /v1/models lists eleven_v4 for this key; else eleven_v3 as "Eleven v3"
  (said in an alert). The sound effect model is always offered with a working key.
- These calls answer with the audio itself, not a job to poll: start() streams it to a file of its own in a temporary
  folder and returns a finished job; status() and follow() answer at once; fetch_output() moves the file into place.
  The queue for other providers is unchanged.
- There is no idempotency key at ElevenLabs. A call whose answer was lost (a timeout, a dropped connection, a body cut
  short) is never sent again: it fails with MAY_HAVE_MADE. A job that was sent when Studio restarted fails the same way
  (jobs.py, the "once" mark). A write that fails after the audio came never asks for it again (a RequestProblem).
- No content filter retries and no other model: an error is the job's end, in ElevenLabs' words."""

import hashlib
import re
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .base import Adapter, KeyProblem, ProviderProblem, RequestProblem

KIND = "elevenlabs"
NAME = "ElevenLabs"
BASE = "https://api.elevenlabs.io"
HOST = "api.elevenlabs.io"
TIMEOUT = httpx.Timeout(120, connect=10)
CHECK_TIMEOUT = httpx.Timeout(30, connect=10)

SPEECH = "speech"                   # router.SPEECH: the voices are found through the model with this id
SOUND = "eleven_sound_effects"
# The voiceover's ElevenLabs model, in the order wanted: the first that GET /v1/models lists for the key is offered.
SPEECH_MODELS = (("eleven_v4", "Eleven v4"), ("eleven_v3", "Eleven v3"))
SOUND_MODEL = "eleven_text_to_sound_v2"
SOUND_NAME = "Eleven Sound Effects"
FORMAT = "mp3_44100_128"            # the one place the audio's format is named (raise it here)
FORMAT_MIME, FORMAT_SUFFIX = "audio/mpeg", ".mp3"
MOST_CHARACTERS = 5000              # Studio's own most a voiceover job, checked before credits are taken
SOUND_SECONDS = (0.5, 30.0)
SOUND_DEFAULT_SECONDS = 5.0
MOST_AT_ONCE = 3                    # jobs at once when the console sets no "Max at once": fits every paid plan
LOW_SHARE = 0.10                    # an alert below this share of the plan's ElevenLabs credits left
# What a job takes of ElevenLabs credits, for the check before Studio credits are taken: a character of a voiceover
# (times the model's character_cost_multiplier), and a second of a sound effect (ElevenLabs' price page: checked
# against the character-cost header on the first live run).
SOUND_CREDITS_PER_SECOND = 40
# What ElevenLabs costs the studio, in US dollars, on the plan prices read 24 Dec 2026 (recheck for the key's plan;
# docs/pricing.md, "ElevenLabs"): 1,000 characters of a voiceover, and one sound effect.
USD_PER_1000_CHARACTERS = 0.08
USD_PER_SOUND = 0.04
# The plans that don't cover customer use (ElevenLabs' tier names; Scale and above do).
SMALL_PLANS = ("free", "starter", "creator", "pro", "go")
PLAN_NOTE = "This plan doesn't cover customer use. Use a Scale or Business key."

UNAVAILABLE = "Voiceovers are unavailable right now. Try again later."
SOUND_UNAVAILABLE = "Sound effects are unavailable right now. Try again later."
MAY_HAVE_MADE = "ElevenLabs may have made this and counted it. Check before you try again."
TOO_LONG = "A voiceover takes at most {most:,} characters; this one has {n:,}. Split it into shorter parts."
VOICE_REFUSED = "This voice isn't available on our plan. Pick another."
V3_ONLY = "ElevenLabs doesn't list Eleven v4 for this key: the voiceover model offered is Eleven v3."
NO_VOICE_LIST = "This key may not read the voice list (Voices: Read): voiceovers can't pick a voice."
# What each check call needs, for a 403 that names no permission of its own.
NEEDS = {"/v1/user/subscription": "read the subscription (User: Read)", "/v1/models": "read the models (Models: Read)",
         "/v2/voices": "read the voices (Voices: Read)", "/v1/text-to-speech": "make voiceovers (Text to Speech)",
         "/v1/sound-generation": "make sound effects (Sound Effects)"}

_speech_of = {}  # a hash of the key (never the key) -> the ElevenLabs voiceover model last listed for it
_made = {}      # the job ref -> {"path", "character_cost", "kind"}: what start() wrote, until fetch_output moves it
FOLDER = Path(tempfile.gettempdir()) / "scene-elevenlabs"


# ---------------------------------------------------------------- words

_SECRETS = re.compile(r"(sk_[A-Za-z0-9]{8,}|[A-Fa-f0-9]{32,})")


def clean(text):
    """The provider's words with nothing that looks like a key in them, at most 500 characters."""
    return _SECRETS.sub("[…]", str(text or "")).strip()[:500]


def safe(url):
    """Whether an address is ElevenLabs' API (https, api.elevenlabs.io): the only host the key is ever sent to."""
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return False
    return parsed.scheme == "https" and parsed.hostname == HOST and not parsed.username and not parsed.password


def language(tag):
    """Studio's language tag as ElevenLabs takes it: "hi-IN" -> "hi", "en-IN" -> "en", "auto" or "" -> "" (left out).
    A three-letter code (fil, yue) stays as it is."""
    text = str(tag or "").strip().replace("_", "-").lower()
    if not text or text == "auto":
        return ""
    head = text.split("-")[0]
    return head if head.isalpha() and len(head) in (2, 3) else ""


def characters(text):
    return len(str(text or ""))


def plan_words(tier):
    """ElevenLabs' tier as a plan's name: "scale_2024_08_10" -> "Scale", "growing_business" -> "Business"."""
    text = str(tier or "").strip().lower()
    if not text:
        return ""
    if "business" in text:
        return "Business"
    head = re.split(r"[_\d]", text)[0] or text
    return head.capitalize()


def small_plan(tier):
    return str(tier or "").strip().lower().split("_")[0] in SMALL_PLANS


def _retry_after(response):
    try:
        value = float(response.headers.get("retry-after") or "")
    except ValueError:
        return None
    return value if value >= 0 else None


def _error(response):
    """(code, message) of an ElevenLabs error answer: {"detail": {"code"|"status", "message"}}, or a 422's list."""
    try:
        body = response.json()
    except ValueError:
        return "", clean(response.text[:300])
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict):
        return str(detail.get("code") or detail.get("status") or ""), clean(detail.get("message") or "")
    if isinstance(detail, list):   # a 422: [{"loc", "msg", "type"}]
        said = "; ".join("{}: {}".format(".".join(str(p) for p in d.get("loc") or [] if p != "body"), d.get("msg"))
                         for d in detail if isinstance(d, dict))
        return "validation_error", clean(said)
    return "", clean(detail or "")


def problem(response, path=""):
    """An ElevenLabs error answer as base.py's kinds (docs/servers.md, "ElevenLabs", the table)."""
    status = response.status_code
    code, message = _error(response)
    said = message or "ElevenLabs answered {}.".format(status)
    if status == 401:
        return KeyProblem("ElevenLabs says this key is invalid. " + said, "invalid", code="invalid")
    if status == 402:
        return KeyProblem("ElevenLabs: no ElevenLabs credits left on this plan until it resets. " + said, "no_credit",
                          code=code or "insufficient_credits")
    if status == 429:
        return KeyProblem("ElevenLabs: rate limited. " + said, "rate_limited", _retry_after(response),
                          code=code or "rate_limited")
    if status == 403:
        if code == "voice_access_denied" or "voice_access" in said.lower():
            return RequestProblem(VOICE_REFUSED, code="voice_access_denied")
        if code in ("insufficient_permissions", "missing_permissions", "forbidden") or "permission" in said.lower():
            need = next((v for p, v in NEEDS.items() if path.startswith(p)), "do this")
            return KeyProblem("This ElevenLabs key may not {}. Give it that permission in ElevenLabs (Developers → "
                              "API keys), then Test. {}".format(need, said).strip(), "", code="insufficient_permissions")
        return RequestProblem("ElevenLabs refused it: " + said, code=code or "forbidden")
    if status in (400, 404, 413, 422):
        return RequestProblem("ElevenLabs refused it: " + said, code=code or "invalid_request")
    return ProviderProblem("ElevenLabs answered {}: {}".format(status, said), code=code or "provider_error")


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _date(unix):
    if not _number(unix):
        return ""
    return datetime.fromtimestamp(float(unix), tz=timezone.utc).strftime("%d %b %Y")


class ElevenLabs(Adapter):
    kind = KIND
    once = True        # one call makes it: never sent again by itself (jobs.py: the "once" mark, no content ladder)
    paid_api = True    # a paid API: every send needs a saved payer (payer.py, asked in jobs.py's attempt)

    def __init__(self, base_url="", http=None, folder=None):
        super().__init__(BASE)   # the address is fixed: never the console's
        self.http = http         # tests pass an httpx.AsyncClient on a fake ElevenLabs
        self.folder = Path(folder) if folder else FOLDER

    # ------------------------------------------------------------ calls

    def _client(self, timeout):
        if self.http is not None:
            return _Borrowed(self.http)
        return httpx.AsyncClient(timeout=timeout, follow_redirects=False)

    async def _get(self, path, key, params=None):
        url = BASE + path
        if not safe(url):
            raise ProviderProblem("Refused to send the key to an address that is not ElevenLabs'.", code="unsafe_address")
        try:
            async with self._client(CHECK_TIMEOUT) as client:
                response = await client.request("GET", url, params=params, headers={"xi-api-key": str(key or "")},
                                                timeout=CHECK_TIMEOUT)
        except httpx.HTTPError as error:
            raise ProviderProblem("ElevenLabs did not answer ({}).".format(type(error).__name__), code="unreachable")
        if response.status_code >= 400:
            raise problem(response, path)
        try:
            return response.json()
        except ValueError:
            raise ProviderProblem("ElevenLabs sent an answer that is not JSON.", code="provider_error")

    # ------------------------------------------------------------ the key

    async def whoami(self, key):
        said = await self._get("/v1/user/subscription", key)
        said = said if isinstance(said, dict) else {}
        used, limit = _number(said.get("character_count")), _number(said.get("character_limit"))
        left = max(0, limit - used) if used is not None and limit is not None else None
        tier = str(said.get("tier") or "")
        resets = _number(said.get("next_character_count_reset_unix"))
        alerts = []
        if small_plan(tier):
            alerts.append(PLAN_NOTE)
        if left is not None and limit and left < limit * LOW_SHARE:
            alerts.append("Less than {:.0%} of this plan's ElevenLabs credits is left ({:,} of {:,}){}.".format(
                LOW_SHARE, int(left), int(limit), ", until " + _date(resets) if resets else ""))
        listed = await self.listed(key)
        if listed and self.speech_model(listed)[0] == "eleven_v3":
            alerts.append(V3_ONLY)
        try:
            await self._get("/v2/voices", key, {"page_size": 1})
        except KeyProblem as refused:
            if refused.code != "insufficient_permissions":
                raise
            alerts.append(NO_VOICE_LIST)
        return {"key": {"label": "", "mode": "live", "max_concurrent": MOST_AT_ONCE, "scopes": ["speech", "sound_effect"]},
                "provider": {"name": NAME, "version": ""},
                "credits": {},   # Studio credits: ElevenLabs credits are kept apart, in "eleven"
                "eleven": {"tier": clean(tier)[:60], "plan": plan_words(tier), "used": used, "limit": limit, "left": left,
                           "resets_at": resets, "resets": _date(resets), "checked_at": time.time()},
                "alerts": alerts}

    async def listed(self, key):
        """ElevenLabs' models for this key: {model_id: row}."""
        rows = await self._get("/v1/models", key)
        found = {str(r.get("model_id")): r for r in rows or [] if isinstance(r, dict) and r.get("model_id")} \
            if isinstance(rows, list) else {}
        model_id = self.speech_model(found)[0]
        if model_id:
            _speech_of[_hashed(key)] = model_id
        else:
            _speech_of.pop(_hashed(key), None)
        return found

    @staticmethod
    def speech_model(listed):
        """(ElevenLabs model id, name, row) of the voiceover model to offer, or (None, None, None)."""
        for model_id, name in SPEECH_MODELS:
            row = listed.get(model_id)
            if row and row.get("can_do_text_to_speech", True) is not False:
                return model_id, name, row
        return None, None, None

    # ------------------------------------------------------------ the models

    async def models(self, key):
        listed = await self.listed(key)
        found = []
        model_id, name, row = self.speech_model(listed)
        if model_id:
            rates = row.get("model_rates") if isinstance(row.get("model_rates"), dict) else {}
            multiplier = _number(rates.get("character_cost_multiplier")) or 1.0
            found.append({
                "id": SPEECH, "name": name, "capability": "speech",
                "best_for": "A voiceover or a narrator's lines from text, in 70+ languages (English, Hindi, Marathi, "
                            "Tamil ...), up to {:,} characters a job, in a voice picked by name.".format(MOST_CHARACTERS),
                "input_schema": {"type": "object", "required": ["text", "voice_id"], "x-order": ["text", "voice_id", "language_code"],
                                 "properties": {
                                     "text": {"type": "string", "maxLength": MOST_CHARACTERS, "title": "The words to speak"},
                                     "voice_id": {"type": "string", "default": "", "title": "Voice"},
                                     "language_code": {"type": "string", "default": "", "title": "Language"}}},
                "limits": {"characters": MOST_CHARACTERS, "once": True, "per_character": True,
                           "eleven_model": model_id, "eleven_per_character": multiplier},
                "pricing": {"unit": "character"}, "typical_seconds": 15, "can_cancel": False})
        found.append({
            "id": SOUND, "name": SOUND_NAME, "capability": "sound_effect",
            "best_for": "A sound effect or an ambience from words, 0.5 to 30 seconds, looping or not.",
            "input_schema": {"type": "object", "required": ["prompt"], "x-order": ["prompt", "duration", "loop"],
                             "properties": {
                                 "prompt": {"type": "string", "title": "Prompt"},
                                 "duration": {"type": "number", "minimum": SOUND_SECONDS[0], "maximum": SOUND_SECONDS[1],
                                              "default": SOUND_DEFAULT_SECONDS},
                                 "loop": {"type": "boolean", "default": False, "title": "Loop"}}},
            "limits": {"seconds": {"min": SOUND_SECONDS[0], "max": SOUND_SECONDS[1]}, "once": True, "sound": "yes",
                       "eleven_model": SOUND_MODEL, "eleven_per_second": SOUND_CREDITS_PER_SECOND},
            "pricing": {"unit": "job"}, "typical_seconds": 10, "can_cancel": False})
        return found

    # ------------------------------------------------------------ the voices

    async def voices(self, key, q="", language_code=""):
        """The voice library (GET /v2/voices, up to 500): [{"id", "name", "language", "gender", "engine", "preview_url"}].
        The preview is ElevenLabs' own sample file: playing it makes nothing."""
        found, token = [], None
        for _ in range(5):
            params = {"page_size": 100, "include_total_count": "false"}
            if str(q or "").strip():
                params["search"] = str(q).strip()[:100]
            if token:
                params["next_page_token"] = token
            said = await self._get("/v2/voices", key, params)
            for v in (said or {}).get("voices") or []:
                if isinstance(v, dict) and v.get("voice_id"):
                    found.append(self.voice_row(v))
            token = (said or {}).get("next_page_token")
            if not (said or {}).get("has_more") or not token:
                break
        from .router import language_tag   # "Tamil" -> "ta-IN" (the router imports this module: read here)
        wanted = language(language_tag(language_code))
        if wanted:
            fits = [v for v in found if v["language"].split("-")[0] == wanted or wanted in v.get("languages", [])]
            found = fits or found
        return found

    @staticmethod
    def voice_row(v):
        labels = v.get("labels") if isinstance(v.get("labels"), dict) else {}
        verified = [x for x in v.get("verified_languages") or [] if isinstance(x, dict)]
        spoken = [language(x.get("language")) for x in verified if language(x.get("language"))]
        first = language(labels.get("language")) or (spoken[0] if spoken else "")
        accent = str(labels.get("accent") or "").strip()
        return {"id": str(v["voice_id"]), "name": str(v.get("name") or v["voice_id"]) + (" · " + accent if accent else ""),
                "language": first, "languages": sorted(set(spoken + ([first] if first else []))),
                "gender": str(labels.get("gender") or ""), "engine": KIND,
                "preview_url": str(v.get("preview_url") or "")}

    # ------------------------------------------------------------ a job

    def request(self, model, input):
        """(path, query, body) of one job, in ElevenLabs' names. Refuses what it can't send."""
        input = dict(input or {})
        if str(model) == SPEECH:
            text = str(input.get("text") or "").strip()
            if not text:
                raise RequestProblem("Write the words to speak.")
            if characters(text) > MOST_CHARACTERS:
                raise RequestProblem(TOO_LONG.format(most=MOST_CHARACTERS, n=characters(text)), code="text_too_long")
            voice = str(input.get("voice_id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", voice):
                raise RequestProblem("Pick a voice for this voiceover.", code="no_voice")
            body = {"text": text, "model_id": str(input.get("_eleven_model") or SPEECH_MODELS[0][0])}   # start() sets it
            code = language(input.get("language_code"))
            if code:
                body["language_code"] = code
            return "/v1/text-to-speech/" + voice, {"output_format": FORMAT}, body
        if str(model) == SOUND:
            prompt = str(input.get("prompt") or "").strip()
            if not prompt:
                raise RequestProblem("Write the sound to make.")
            seconds = input.get("duration", SOUND_DEFAULT_SECONDS)
            if not _number(seconds) or not SOUND_SECONDS[0] <= float(seconds) <= SOUND_SECONDS[1]:
                raise RequestProblem("A sound effect is {:g} to {:g} seconds long.".format(*SOUND_SECONDS))
            return "/v1/sound-generation", {"output_format": FORMAT}, {
                "text": prompt, "model_id": SOUND_MODEL, "duration_seconds": float(seconds),
                "loop": input.get("loop") is True}
        raise RequestProblem("{} is not one of the studio's ElevenLabs models.".format(model))

    async def start(self, key, model, input, metadata, idempotency_key):
        """One call, answered with the audio: streamed into a file of its own, and a finished job returned. Nothing of
        metadata is sent (no name, email or project leaves the studio). A lost answer is never sent again."""
        if str(model) == SPEECH:   # the model GET /v1/models listed for this key (eleven_v4, else eleven_v3)
            if _hashed(key) not in _speech_of:   # not read since Studio started: asked once (a free call)
                await self.listed(key)
            if _hashed(key) not in _speech_of:
                raise ProviderProblem("ElevenLabs lists no voiceover model for this key now.", code="no_model")
            input = dict(input or {}, _eleven_model=_speech_of[_hashed(key)])
        path, query, body = self.request(model, input)
        url = BASE + path
        if not safe(url):
            raise ProviderProblem("Refused to send the key to an address that is not ElevenLabs'.", code="unsafe_address")
        ref = "el-{}".format(uuid.uuid4().hex)
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / (ref + FORMAT_SUFFIX)
        part = target.with_name(target.name + ".part")
        try:
            async with self._client(TIMEOUT) as client:
                async with client.stream("POST", url, params=query, json=body, timeout=TIMEOUT,
                                         headers={"xi-api-key": str(key or ""), "accept": FORMAT_MIME}) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        raise problem(response, path)
                    cost = _header_number(response.headers.get("character-cost"))
                    request_id = clean(response.headers.get("request-id") or "")[:120]
                    try:
                        out = part.open("wb")
                    except OSError as error:
                        raise RequestProblem("ElevenLabs made it, but the studio could not write the file ({}). It was not "
                                             "asked again. {}".format(type(error).__name__, MAY_HAVE_MADE), code="write_failed")
                    with out:
                        async for chunk in response.aiter_bytes():
                            try:
                                out.write(chunk)
                            except OSError as error:
                                raise RequestProblem("ElevenLabs made it, but the studio could not write the file ({}). It "
                                                     "was not asked again.".format(type(error).__name__), code="write_failed")
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            part.unlink(missing_ok=True)
            raise ProviderProblem("ElevenLabs could not be reached ({}).".format(type(error).__name__), code="unreachable")
        except httpx.HTTPError:
            part.unlink(missing_ok=True)   # a timeout, a dropped connection, a body cut short: it may have been made
            raise RequestProblem(MAY_HAVE_MADE, code="may_have_made")
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if not part.exists() or part.stat().st_size == 0:
            part.unlink(missing_ok=True)
            raise RequestProblem("ElevenLabs answered with no audio. " + MAY_HAVE_MADE, code="may_have_made")
        part.replace(target)
        _made[ref] = {"path": str(target), "character_cost": cost, "kind": "voice" if model == SPEECH else "sound"}
        return {"id": ref, "status": "succeeded", "quote": None, "request_id": request_id, "character_cost": cost}

    async def status(self, key, job_ref):
        made = _made.get(str(job_ref))
        if made is None:   # Studio restarted after the call, or the file is gone: never asked again
            return {"status": "failed", "error": {"code": "may_have_made", "message": MAY_HAVE_MADE}}
        return {"status": "succeeded", "progress": 1.0, "character_cost": made["character_cost"],
                "outputs": [{"name": made["kind"] + FORMAT_SUFFIX, "type": "audio", "mime": FORMAT_MIME}]}

    async def follow(self, key, job_ref, on_change=None, cancelled=None, most=None):
        answer = await self.status(key, job_ref)
        if on_change is not None:
            on_change(answer)
        return answer

    async def cancel(self, key, job_ref):
        return {"status": "cancelled", "charged": True, "message": "ElevenLabs made it in one call: it is counted."}

    async def fetch_output(self, key, job_ref, n, target, outputs=None):
        """Move the file start() wrote into its place in the library. Never asks ElevenLabs again."""
        made = _made.get(str(job_ref))
        if made is None or not Path(made["path"]).exists():
            raise RequestProblem(MAY_HAVE_MADE, code="may_have_made")
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(made["path"], str(target))
        except OSError as error:
            raise RequestProblem("ElevenLabs made it, but the studio could not save the file ({}). It was not asked "
                                 "again.".format(type(error).__name__), code="write_failed")
        _made.pop(str(job_ref), None)
        return (outputs or [{}])[n] if outputs else {"type": "audio"}

    async def upload(self, key, path=None, name=None, data=None):
        raise RequestProblem("ElevenLabs' voiceovers and sound effects take no files.")


def _hashed(key):
    return hashlib.sha256(str(key or "").encode("utf-8")).hexdigest()[:24]


def _header_number(value):
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return int(number) if number == int(number) else number


class _Borrowed:
    """A test's client used as `async with` without closing it."""

    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, *exc):
        return False


def eleven_credits(model, input, limits):
    """The ElevenLabs credits a job is expected to take, for the check before Studio credits are taken: a voiceover's
    characters times its model's multiplier, a sound effect's seconds times SOUND_CREDITS_PER_SECOND."""
    limits = limits or {}
    if str(model) == SPEECH:
        return int(round(characters((input or {}).get("text")) * float(limits.get("eleven_per_character") or 1.0)))
    seconds = (input or {}).get("duration", SOUND_DEFAULT_SECONDS)
    return int(round(float(seconds if _number(seconds) else SOUND_DEFAULT_SECONDS) * float(limits.get("eleven_per_second")
                                                                                       or SOUND_CREDITS_PER_SECOND)))

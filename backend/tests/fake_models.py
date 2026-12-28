"""A fake model provider for the tests, in-process (no port, no HTTP): an Adapter (scene/providers/base.py) that
answers as contract.py reads, of the kind KIND, which only the tests know.

Importing this module makes KIND a model provider kind (base.KINDS, base.MODEL_KINDS); conftest also lets the test
database store it (allow_kind). Keys: those in `live` work; a key in `revoked` is refused as invalid, `no_credit` as
out of credit, `limited` as rate limited (retry after 30 s). A model in `unavailable` is a ProviderProblem at start;
`refuse` makes the next start a RequestProblem. Each job is running for `polls` looks, then succeeded with one output
of its model's kind (two for transcribe and separate_voice). What was asked is kept in `calls`
({"op", "last4", "idempotency", "model", "input", "metadata"}), uploads in `files` (file id -> bytes)."""

import asyncio
from pathlib import Path

from scene.providers import base
from scene.providers.base import Adapter, KeyProblem, ProviderProblem, RequestProblem

KIND = "test_models"
base.KINDS.setdefault(KIND, "Test models")
if KIND not in base.MODEL_KINDS:
    base.MODEL_KINDS.append(KIND)


def allowed_kinds():
    """The kinds the tests' database allows, as SQL: the newest migration's (Claude's) and KIND."""
    return "({})".format(", ".join("'{}'".format(k) for k in base.KINDS))


def allow_kind(conn):
    """Let the test database (at the newest migration, which allows Claude's kinds alone) store KIND too. `conn` is a
    psycopg connection, or a scene Database, with the owner's rights."""
    run = getattr(conn, "run", None) or conn.execute
    run("ALTER TABLE providers DROP CONSTRAINT IF EXISTS providers_kind_known")
    run("ALTER TABLE providers ADD CONSTRAINT providers_kind_known CHECK (kind IN {})".format(allowed_kinds()))


SEEDANCE = {
    "id": "seedance_2_5", "name": "Seedance 2.5", "capability": "text_to_video", "best_for": "Cinematic multi-shot scenes.",
    "input_schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "additionalProperties": False,
                     "required": ["prompt"], "properties": {
                         "prompt": {"type": "string"},
                         "duration": {"type": "integer", "minimum": 4, "maximum": 15, "default": 5},
                         "resolution": {"type": "string", "enum": ["480p", "720p"], "default": "480p"},
                         "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16"], "default": "16:9"},
                         "sound": {"type": "boolean", "default": False},
                         "first_frame": {"type": "string", "x-file": "image"},
                         "reference_images": {"type": "array", "maxItems": 9, "items": {"type": "string", "x-file": "image"}}}},
    "limits": {"seconds": {"min": 4, "max": 15}, "resolutions": ["480p", "720p"], "aspect_ratios": ["16:9", "9:16"],
               "max_reference_images": 9, "frames": ["first", "last"], "sound": "choice"},
    "pricing": {"unit": "second", "by": "resolution", "credits": {"480p": 13, "720p": 28}, "credits_with_sound": {"480p": 13, "720p": 28}},
    "typical_seconds": 120, "can_cancel": False}
SPEECH = {"id": "speech", "name": "Speech", "capability": "speech", "best_for": "A voiceover.",
          "input_schema": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"},
                                                                                   "voice_id": {"type": "string", "default": ""}}},
          "limits": {}, "pricing": {"unit": "job", "by": None, "credits": None}, "typical_seconds": 20, "can_cancel": False}
LANGUAGE = {"type": "string", "enum": ["auto", "en", "hi"], "default": "auto", "title": "Language"}
SPEAKERS = {"type": "boolean", "default": False, "title": "Speaker labels", "description": "Every line is SPEAKER_00."}
TRANSCRIPT = ("A transcript with each line's and each word's times (transcript.json, and subtitles as transcript.srt): "
              "for subtitles, timing shots to a voice-over, and finding what is said where.")
TRANSCRIBE = {
    "id": "transcribe", "name": "Transcribe audio", "capability": "transcribe", "best_for": TRANSCRIPT,
    "input_schema": {"type": "object", "x-order": ["audio", "language", "speakers"], "required": ["audio"], "properties": {
        "audio": {"type": "string", "x-file": "audio", "title": "Audio", "description": "The sound to transcribe."},
        "language": LANGUAGE, "speakers": SPEAKERS}},
    "limits": {}, "pricing": {"unit": "job", "by": None, "credits": None}, "typical_seconds": 60, "can_cancel": True}
TRANSCRIBE_VIDEO = {
    "id": "transcribe_video", "name": "Transcribe a video", "capability": "transcribe", "best_for": TRANSCRIPT,
    "input_schema": {"type": "object", "x-order": ["video", "language", "speakers"], "required": ["video"], "properties": {
        "video": {"type": "string", "x-file": "video", "title": "Video", "description": "A video: its sound is transcribed."},
        "language": LANGUAGE, "speakers": SPEAKERS}},
    "limits": {}, "pricing": {"unit": "job", "by": None, "credits": None}, "typical_seconds": 60, "can_cancel": True}
SEPARATE_VOICE = {
    "id": "separate_voice", "name": "Separate voice", "capability": "separate_voice",
    "best_for": "The voice taken out of music and effects (voice.wav), and the music and effects without it "
                "(music_fx.wav), each the input's exact length.",
    "input_schema": {"type": "object", "x-order": ["audio"], "required": ["audio"], "properties": {
        "audio": {"type": "string", "x-file": "audio", "title": "Audio (voice + music + effects)"}}},
    "limits": {}, "pricing": {"unit": "job", "by": None, "credits": None}, "typical_seconds": 30, "can_cancel": True}

# Each capability's one output: (type, mime, file ending).
KINDS = {"text_to_video": ("video", "video/mp4", ".mp4"), "speech": ("audio", "audio/mpeg", ".mp3"),
         "image": ("image", "image/png", ".png")}
TRANSCRIPT_JSON = (b'{"language": "en", "segments": [{"start": 0.0, "end": 1.2, "speaker": "SPEAKER_00", "text": "Hello there",'
                   b' "words": [{"start": 0.0, "end": 0.5, "word": "Hello"}, {"start": 0.6, "end": 1.2, "word": "there"}]}]}')
TRANSCRIPT_SRT = b"1\n00:00:00,000 --> 00:00:01,200\nHello there\n"
# The outputs of a job by its capability, when it has several: (type, mime, name, the file).
SEVERAL = {"transcribe": [("text", "application/json", "transcript.json", TRANSCRIPT_JSON),
                          ("text", "application/x-subrip", "transcript.srt", TRANSCRIPT_SRT)],
           "separate_voice": [("audio", "audio/wav", "voice.wav", b"just the voice"),
                              ("audio", "audio/wav", "music_fx.wav", b"just the music")]}
# One frame of a real MP4 is not needed: the studio probes it, and an unreadable file reads as 0 seconds.
OUTPUT = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
LIVE_KEY = "fk_live_alpha1234"


class FakeModels(Adapter):
    kind = KIND

    def __init__(self, models=(SEEDANCE, SPEECH), live=(LIVE_KEY,), polls=1):
        super().__init__("")
        self.offered = list(models)
        self.live = set(live)
        self.revoked, self.no_credit, self.limited, self.unavailable = set(), set(), set(), set()
        self.refuse = False
        self.polls = polls
        self.voice_list = None   # voices(): None when the provider has no voice list, else this list
        self.labels = {}         # key -> the label its whoami says (else "fake")
        self.jobs, self.files, self.calls, self.seen = {}, {}, [], {}   # seen: idempotency key -> job id
        self.number = 0
        self.output = OUTPUT     # what every job's single output file is (a test that cuts frames from it gives a real MP4)

    # ------------------------------------------------------------ keys

    def _call(self, op, key, **more):
        self.calls.append(dict({"op": op, "last4": str(key or "")[-4:]}, **more))
        if key in self.revoked:
            raise KeyProblem("This key was revoked.", "invalid", None, "", "key_invalid")
        if key not in self.live:
            raise KeyProblem("This key is not known.", "invalid", None, "", "key_invalid")
        if key in self.no_credit:
            raise KeyProblem("The account is out of credit.", "no_credit", None, "", "insufficient_credit")
        if key in self.limited:
            raise KeyProblem("Too many jobs at once.", "rate_limited", 30, "", "rate_limited")

    async def whoami(self, key):
        self._call("whoami", key)
        return {"key": {"id": "key_" + key[-4:], "label": self.labels.get(key, "fake"), "mode": "live", "last4": key[-4:],
                        "scopes": ["*"], "max_concurrent": 2},
                "provider": {"name": "Fake models", "version": "1"},
                "credits": {"available": 91296, "used_today": 0}, "alerts": []}

    async def models(self, key):
        self._call("models", key)
        return [dict(m) for m in self.offered]

    async def voices(self, key, q="", language=""):
        self._call("voices", key)
        if self.voice_list is None:
            return None
        return [v for v in self.voice_list if str(q or "").lower() in v.get("name", "").lower()]

    # ------------------------------------------------------------ jobs

    async def upload(self, key, path=None, name=None, data=None):
        self._call("upload", key, name=name)
        self.number += 1
        file_id = "file_{}".format(self.number)
        self.files[file_id] = Path(path).read_bytes() if data is None else data
        return file_id

    async def start(self, key, model, input, metadata, idempotency_key):
        self._call("start", key, model=model, input=input, metadata=metadata, idempotency=idempotency_key)
        if idempotency_key in self.seen:
            return dict(self._public(self.jobs[self.seen[idempotency_key]]), replayed=True)
        if self.refuse:
            raise RequestProblem("The input is not valid: duration must be at most 15", "", "invalid_request")
        found = next((m for m in self.offered if m["id"] == model), None)
        if found is None:
            raise RequestProblem("No such model.", "", "invalid_request")
        if found["id"] in self.unavailable:
            raise ProviderProblem("The model is down.", "", "model_unavailable")
        self.number += 1
        job_id = "job_{}".format(self.number)
        self.seen[idempotency_key] = job_id
        prices = found["pricing"].get("credits")
        price = prices.get((input or {}).get("resolution", "480p")) if isinstance(prices, dict) else None
        self.jobs[job_id] = {"id": job_id, "model": found["id"], "status": "queued", "looks": 0, "input": input,
                             "metadata": metadata, "quote": {"credits": price, "source": "price_list"}, "cost": None,
                             "request_id": "req_" + job_id}
        return self._public(self.jobs[job_id])

    async def status(self, key, job_ref):
        self._call("status", key, job=job_ref)
        job = self.jobs.get(job_ref)
        if job is None:
            raise RequestProblem("No such job.", "", "not_found")
        self._advance(job)
        return self._public(job)

    async def cancel(self, key, job_ref):
        self._call("cancel", key, job=job_ref)
        job = self.jobs[job_ref]
        charged = job["status"] != "queued"
        job["status"] = "cancelled"
        return {"id": job_ref, "status": "cancelled", "charged": charged,
                "message": "" if not charged else "The provider still finishes and charges it."}

    async def follow(self, key, job_ref, on_change=None, cancelled=None, most=None):
        while True:
            await asyncio.sleep(0)
            if cancelled is not None and cancelled():
                return dict(await self.cancel(key, job_ref), status="cancelled", studio_cancelled=True)
            answer = await self.status(key, job_ref)
            if on_change is not None:
                on_change(answer)
            if answer["status"] in ("succeeded", "failed", "cancelled"):
                return answer

    async def fetch_output(self, key, job_ref, n, target, outputs=None):
        self._call("fetch", key, job=job_ref, n=n)
        job = self.jobs[job_ref]
        several = SEVERAL.get(self._capability(job))
        if several:
            if n >= len(several):
                raise RequestProblem("No such output.", "", "not_found")
            data = several[n][3]
        else:
            data = self.output
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(data)
        return (job.get("outputs") or [{}])[min(n, len(job.get("outputs") or [{}]) - 1)]

    def _capability(self, job):
        return next(m["capability"] for m in self.offered if m["id"] == job["model"])

    def _advance(self, job):
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return
        job["looks"] += 1
        if job["looks"] < self.polls:
            job["status"] = "running"
            return
        several = SEVERAL.get(self._capability(job))
        if several:
            job.update(status="succeeded", quote={"credits": 2, "source": "provider"}, cost=2,
                       outputs=[{"type": kind, "mime": mime, "name": name, "bytes": len(data)}
                                for kind, mime, name, data in several])
            return
        kind, mime, suffix = KINDS[self._capability(job)]
        job.update(status="succeeded", quote={"credits": 65, "source": "provider"}, cost=65,
                   outputs=[{"type": kind, "mime": mime, "name": "out" + suffix, "bytes": len(self.output), "seconds": 5.0}])

    def _public(self, job):
        return {k: v for k, v in job.items() if k not in ("looks", "input", "metadata")}

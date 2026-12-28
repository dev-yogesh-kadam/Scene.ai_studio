"""What every provider adapter is: one small async interface, and the three kinds of problem a call can have.

A provider is a service the studio calls, with one address and one adapter (its `kind`); a key is a credential for one
provider, and a provider can have many. The router (router.py) picks a key for each call and decides what a problem
means from its kind alone:

- KeyProblem: this key can't do it now (bad key, no credit, rate limited, not in its scope). The key is cooled down and
  the next key is tried, once.
- ProviderProblem: the provider can't do it now (down, 5xx, the model unavailable). The next provider offering the same
  model is tried, once.
- RequestProblem: the request itself is refused (invalid, content refused). Never retried: the job fails with the
  provider's own words.

Nothing here knows a provider or Claude: each adapter (anthropic_api.py, and any model provider's) maps its own answers
onto these, in the shape contract.py reads. Claude on this PC (claude_local) has no adapter: it has no key to check,
and its status is claude_connection.status's. Keys are passed in, never kept by an adapter, and never logged."""

import asyncio

KINDS = {
    "claude_local": "Claude on this PC",
    "anthropic": "Anthropic",
    "comfyui": "ComfyUI",
    "openrouter": "OpenRouter",
    "elevenlabs": "ElevenLabs",
}
# The providers whose models are offered as workflows (providers/workflows.py) and run by the queue: ComfyUI since
# migration 0023 (its saved workflows, providers/comfyui.py), and OpenRouter's paid video models since 0029
# (providers/openrouter.py), and ElevenLabs' voiceovers and sound effects since 0031 (providers/elevenlabs.py). A
# list, so a kind added to it is seen by every module that imported it.
MODEL_KINDS = ["comfyui", "openrouter", "elevenlabs"]
BUILT_IN = ()   # made by the studio, one only: not added, given keys or removed in the console
CLAUDE_KINDS = ("claude_local", "anthropic")   # the providers the agent's model can come from
KEYLESS = ("claude_local",)   # no key and no address: Claude on this PC uses the account Claude Code is signed in with
SELF_HOSTED = ["comfyui"]   # the kinds asked for an address once (a list, as MODEL_KINDS); Anthropic's is known
NO_SECRET = ("comfyui",)   # a key row with no secret, made with the provider: the router counts its jobs at once
# One provider of the kind, made by its migration with no key, always listed: its card is switched off, never removed
# (OpenRouter, 0029; ElevenLabs, 0031). The general Add key offers its keys to that one, never a second "New: …".
ONE_ONLY = ("openrouter", "elevenlabs")

# The capabilities a model may have and the folder of workflows/ each one's models are offered in. agent_llm is the
# agent's model (Claude on this PC, Anthropic): never a workflow. One the studio doesn't know is ignored.
CAPABILITY_FOLDERS = {
    "text_to_video": "video", "lip_sync": "video", "upscale_video": "upscaler",
    "video_to_video": "video", "outpaint": "video", "animate": "video", "talking_head": "video",
    "image": "image", "upscale_image": "image", "control_map": "image",
    "speech": "audio", "music": "audio", "sound_effect": "audio", "transcribe": "audio", "separate_voice": "audio",
}
# Each capability in words, in the order the console lists them ("What makes what", registry.coverage).
CAPABILITY_WORDS = {
    "text_to_video": "Video", "image": "Pictures", "speech": "Voiceover", "music": "Music", "sound_effect": "Sound effects",
    "lip_sync": "Lip sync", "upscale_video": "Video upscale", "upscale_image": "Picture upscale",
    "control_map": "Control maps", "transcribe": "Transcription", "separate_voice": "Voice separation",
    "talking_head": "Talking head", "video_to_video": "Video to video", "outpaint": "Outpaint", "animate": "Character animation",
}
AGENT_LLM = "agent_llm"
STATUSES = ("ok", "invalid", "no_credit", "rate_limited", "unknown")


class ProviderError(Exception):
    """A provider call that didn't work. `request_id` is the provider's X-Request-Id when it sent one."""

    def __init__(self, message, request_id="", code=""):
        super().__init__(message)
        self.request_id = request_id or ""
        self.code = code or ""


class KeyProblem(ProviderError):
    """The key can't do it now. `status` is what the key is marked (invalid, no_credit, rate_limited, or "" when the key
    is fine but lacks this model: not_allowed), `retry_after` the seconds the provider asked to wait, or None."""

    def __init__(self, message, status="", retry_after=None, request_id="", code=""):
        super().__init__(message, request_id, code)
        self.status = status
        self.retry_after = retry_after


class ProviderProblem(ProviderError):
    """The provider can't do it now: down, a 5xx, the model unavailable."""


class RequestProblem(ProviderError):
    """The request is refused as it is: never retried."""


class Adapter:
    """One provider kind. `base_url` is the provider's address ("" for Anthropic's, which the adapter knows)."""

    kind = ""

    def __init__(self, base_url=""):
        self.base_url = str(base_url or "").rstrip("/")

    async def whoami(self, key):
        """What this key is: {"key": {"label", "mode", "max_concurrent", "scopes", ...}, "provider": {"name", "version"},
        "credits": {...}, "alerts": [...]}, as much as the provider says."""
        raise NotImplementedError

    async def models(self, key):
        """The models this key may use: [{"id", "name", "capability", "input_schema", "limits", "pricing",
        "typical_seconds", "can_cancel", "best_for"}]."""
        raise NotImplementedError

    async def start(self, key, model, input, metadata, idempotency_key):
        """Start one job. Returns {"id" (the provider's job ref), "status", "quote", "request_id"}."""
        raise NotImplementedError

    async def status(self, key, job_ref):
        """Where a job is: {"status": queued|running|succeeded|failed|cancelled, "progress", "message", "outputs",
        "error"}."""
        raise NotImplementedError

    async def cancel(self, key, job_ref):
        """Stop following (and, where the provider can, stop) a job: {"status", "charged", "message"}."""
        raise NotImplementedError

    async def fetch_output(self, key, job_ref, n, target, outputs=None):
        """Write the job's output number `n` to the path `target`. Returns the output's description. `outputs`: the
        job's list when the caller has it."""
        raise NotImplementedError

    async def upload(self, key, path=None, name=None, data=None):
        """Send one input file (a path, or `data` with its `name`) to the provider; returns what start() takes for it."""
        raise NotImplementedError

    def needs_link(self, model, kind):
        """Whether this model takes a file of this kind ("image", "video", "audio") only from a public https address:
        the job then gives it a short-lived link (provider_links.py) instead of uploading it."""
        return False

    def link_mode(self, model, kind):
        """How a file of this kind goes to this model: "must" (only by a public link: needs_link), "prefer" (by a link
        when the studio has a public https address, else inside the request) or None (always inside the request)."""
        return "must" if self.needs_link(model, kind) else None

    def linked_copy(self, name, data):
        """A smaller copy of a picture to link instead of the file itself, or None to link the file as it is."""
        return None

    def model_name(self, model):
        """A model's name as people know it, for the words of a refusal."""
        return "This model"

    # How follow() polls a job: the first look after POLL_FIRST seconds, then each wait POLL_GROWTH times longer, up
    # to POLL_MOST.
    POLL_FIRST, POLL_MOST, POLL_GROWTH = 3, 15, 1.5

    async def follow(self, key, job_ref, on_change=None, cancelled=None, most=None):
        """Poll a job until it ends; returns its last answer. `on_change(answer)` is told each answer; `cancelled()`
        says when the studio's job was cancelled (then the provider is asked to cancel, and the answer is
        {"status": "cancelled", "studio_cancelled": True, "charged"}). A provider that stops answering for long is a
        ProviderProblem. `most`: seconds after which it is given up."""
        wait, failures, waited = self.POLL_FIRST, 0, 0.0
        while True:
            await asyncio.sleep(wait)
            waited += wait
            if cancelled is not None and cancelled():
                try:
                    said = await self.cancel(key, job_ref)
                except ProviderError:
                    said = {"charged": True}   # the job was sent: the provider may well charge it
                return dict(said, status="cancelled", studio_cancelled=True)
            if most is not None and waited > most:
                raise ProviderProblem("The provider had not finished this job after {:g} hours.".format(most / 3600))
            try:
                answer = await self.status(key, job_ref)
                failures = 0
            except ProviderProblem:
                failures += 1
                if failures > 30:
                    raise
                continue
            if on_change is not None:
                on_change(answer)
            if answer.get("status") in ("succeeded", "failed", "cancelled"):
                return answer
            wait = min(self.POLL_MOST, wait * self.POLL_GROWTH)

    async def close(self):
        pass


def last4(secret):
    """The last 4 characters of a key, the one part of it ever shown again."""
    secret = str(secret or "")
    return secret[-4:] if len(secret) >= 8 else ""

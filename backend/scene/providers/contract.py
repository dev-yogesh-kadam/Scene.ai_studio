"""The shape every model adapter answers in, whatever its provider: how a model's file inputs are marked, what a failed
job's `error` means, and the key a studio job is sent under. The queue (jobs.py) and the model workflows (workflows.py)
read answers through these, never through an adapter.

- File inputs are marked "x-file": "image" | "audio" | "video" in a model's `input_schema` (file_fields), alone or as
  the items of a list (reference_images[]); the adapter's upload() turns each into what its provider takes.
- A job that ended `failed` carries `error` {code, message}; job_problem maps the code onto base.py's three kinds.
- A job is started with an idempotency key made from the studio's job id (idempotency_key), so a retry never runs (or
  pays for) the same job twice."""

from .base import KeyProblem, ProviderProblem, RequestProblem

FILE_KINDS = ("image", "audio", "video")
# Error codes -> (kind, the key's status). Codes not named here are request problems.
KEY_CODES = {"key_invalid": "invalid", "key_not_allowed": "", "insufficient_credit": "no_credit",
             "rate_limited": "rate_limited", "limit_reached": "rate_limited"}
PROVIDER_CODES = ("model_unavailable", "provider_error")


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def file_fields(input_schema):
    """{input name: (kind, a list?, its most files or None)} of the inputs that take a file: those marked "x-file" (a
    list's items marked so)."""
    found = {}
    properties = (input_schema or {}).get("properties") if isinstance(input_schema, dict) else None
    for name, spec in (properties or {}).items():
        if not isinstance(spec, dict):
            continue
        if spec.get("x-file") in FILE_KINDS:
            found[name] = (spec["x-file"], False, 1)
        elif spec.get("type") == "array" and isinstance(spec.get("items"), dict) and spec["items"].get("x-file") in FILE_KINDS:
            most = spec.get("maxItems")
            found[name] = (spec["items"]["x-file"], True, most if isinstance(most, int) and not isinstance(most, bool) else None)
    return found


def job_problem(body):
    """The problem a job that ended `failed` is, from its `error` ({code, message}): by the codes above, a
    RequestProblem when the code is none of them. A job that started is never sent again, so this says why it failed
    rather than where to retry."""
    error = body.get("error") if isinstance(body.get("error"), dict) else {}
    code = str(error.get("code") or "")
    message = str(error.get("message") or "").strip() or "The provider could not make it."
    request_id = str(body.get("request_id") or "")
    if code in KEY_CODES:
        return KeyProblem(message, KEY_CODES[code], _number(error.get("retry_after")), request_id, code)
    if code in PROVIDER_CODES:
        return ProviderProblem(message, request_id, code)
    return RequestProblem(message, request_id, code or "failed")


def idempotency_key(job_id, clip=None, attempt=0):
    """The idempotency key of one studio job (one clip of a long video): the same on every retry of one send of it.
    `attempt` is how many times the job was queued again because the provider was not ready (jobs._not_ready): that
    send is a new request, with a key of its own."""
    return "scene-job-{}".format(job_id) + ("-clip-{}".format(clip) if clip else "") + ("-try-{}".format(attempt) if attempt else "")

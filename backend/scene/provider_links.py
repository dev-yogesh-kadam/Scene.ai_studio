"""Short-lived links to one input file of one job, for a provider that fetches a file only from a public https address
(OpenRouter takes a video, and most voice tracks, only that way: its "Reference URLs" of 24 Dec 2026).

- A link names one file of one job: https://<public_url>/p/<token>/<name>. The token is the job's id, the file's name
  and when the job was first sent, signed with a key derived from the studio's secret key (vault.derived). Nothing is
  stored: a link made again for the same job and file is the same link, so a job sent again after a restart has the
  identical body its idempotency key needs.
- It opens the file only while its job is queued or running, and never after LIFE seconds from when the job was first
  sent. A job that ended (made, failed, cancelled) or was deleted closes its links at once.
- It opens that file only (a name the studio gave a job's input, references.UPLOAD_NAME), read-only, never a list.
- Only the inputs the provider can't take any other way get one (the adapter's needs_link): a picture, and the voice
  tracks OpenRouter takes as data, still go inside the request.
- Each link made is written in the job's provider note ("links"), shown to admins in the console's Jobs; each time a
  file is fetched the server's log says so.
- A studio with no public https address (settings public_url) makes no links: the job fails before it is sent, with
  nothing charged."""

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import time
from urllib.parse import quote, urlparse

from . import vault
from .providers.base import RequestProblem
from .references import UPLOAD_NAME

PATH = "/p/"
LIFE = 2 * 3600   # seconds a link may open its file at most, from when its job was first sent
OPEN_STATES = ("queued", "running")
NO_ADDRESS = ("{} fetches this file from a link, and this studio has no public https address: an admin sets "
              "public_url in config.json (the studio's address on the internet, https://…) and starts it again. "
              "Nothing was charged.")


def _sign(payload):
    return base64.urlsafe_b64encode(hmac.new(vault.derived("provider-links"), payload.encode("ascii"), hashlib.sha256)
                                    .digest()).decode("ascii").rstrip("=")


def public_base(public_url):
    """The studio's public https address with no slash at its end, or "" when it has none a provider could reach (no
    https, or a name or address that is this machine or a private network's)."""
    url = str(public_url or "").strip().rstrip("/")
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or host == "localhost" or host.endswith(".local") or host.endswith(".localhost"):
        return ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url
    return "" if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip in ipaddress.ip_network("100.64.0.0/10")) else url


def token(job_id, name, made_at):
    """The signed token of one job's file, the same every time for the same job, file and time first sent."""
    payload = base64.urlsafe_b64encode(json.dumps({"j": str(job_id), "f": str(name), "t": int(made_at)},
                                                  separators=(",", ":"), sort_keys=True).encode("utf-8")).decode("ascii").rstrip("=")
    return payload + "." + _sign(payload)


def link(public_url, job_id, name, made_at, who="This model"):
    """The public link to one job's file. Refuses (RequestProblem) when the studio has no public https address."""
    base = public_base(public_url)
    if not base:
        raise RequestProblem(NO_ADDRESS.format(who), code="no_public_address")
    if not UPLOAD_NAME.match(str(name or "")):
        raise RequestProblem("The file {} can't be given a link.".format(name))
    return "{}{}{}/{}".format(base, PATH, token(job_id, name, made_at), quote(_shown(name)))


def _shown(name):
    """The last part of the link: the file's own name without the studio's prefix (a provider may read its type from it)."""
    return re.sub(r"^scene_[0-9a-f]{10}_", "", str(name)) or "file"


def read(text, now=None):
    """(job id, file name) a token opens, or None when its signature is wrong or it has run out."""
    payload, _, signature = str(text or "").partition(".")
    if not payload or not signature or len(text) > 2000 or not hmac.compare_digest(signature, _sign(payload)):
        return None
    try:
        said = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        job_id, name, made_at = str(said["j"]), str(said["f"]), int(said["t"])
    except (ValueError, KeyError, TypeError):
        return None
    now = time.time() if now is None else now
    if not (made_at - 60 <= now <= made_at + LIFE) or not UPLOAD_NAME.match(name) or not re.fullmatch(r"[\w-]{1,64}", job_id):
        return None
    return job_id, name

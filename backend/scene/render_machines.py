"""The studio's second render machine (Zoro, ComfyUI's machine), as the studio's side sees it (docs/motion.md, "A second
render machine"). Off until an admin adds it and switches it on in the console (Servers & APIs → Render machine).

- **Its setting**: one row of `settings` (SETTING): the render service's address on the local network (never the
  tunnel), its per-machine token kept encrypted like the provider keys (vault.seal, the secret.key), and on/off.
- **Picking a machine** (jobs.JobManager's edit lane): an edit job runs on this machine (LUFI) whenever its slot is
  free. While it is busy, a second job that is an ordinary render (a project film, a scene of one again, an export)
  may start with Zoro (MACHINE, set in that job's own task), only when Zoro is switched on, answers its health check
  with the same HyperFrames and library, its ComfyUI's queue is empty, and the balancer runs no ComfyUI job there now
  (`balancer_busy`). A waiting render otherwise stays on LUFI.
- **The render** (`offload`, from motion._run): only the HyperFrames render step goes; its check and review sheets stay
  here. When LUFI's queue is free by then, it renders here after all (LUFI first). WebGPU items never go (motion._run).
  The staged project goes as one ZIP (render_wire.pack), the service checks and renders it, and its result is checked
  here: signed, its SHA-256, then probed for the size and length asked. If Zoro doesn't answer, refuses or fails, or
  its result doesn't pass, the render runs here as it always did. A cancelled job's render is cancelled there too.
- The token is never logged, shown again or put in a URL or a message.
"""

import asyncio
import contextvars
import hashlib
import hmac
import json
import os
import secrets
import time
from ipaddress import ip_address, ip_network
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import hfqueue, media, render_wire, vault
from .db import as_everyone, offload as db_offload

SETTING = "render_machine"
NAME = "Zoro"
HEALTH_KEEP = 10          # seconds a health answer is kept
POLL = 1.0                # seconds between two looks at a render there
CALL_TIMEOUT = 10         # seconds for one small call
UPLOAD_TIMEOUT = 600      # seconds to send one project
# The local network only: private IPv4 and this machine (a test's stand-in). Tailscale's 100.64.0.0/10 (shared address
# space, also a carrier's) only when the admin says the address is Tailscale's (the setting's "tailscale", the
# service's "tailscale": true): networks().
NETWORKS = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")))
TAILSCALE = ip_network("100.64.0.0/10")


def networks(tailscale=False):
    return NETWORKS + ((TAILSCALE,) if tailscale else ())
# The machine an edit job was given, in that job's own task (jobs.JobManager): None is this machine.
MACHINE = contextvars.ContextVar("render_machine", default=None)
_health = {}              # (url, the token's hash) -> (when, answer)


class RemoteError(RuntimeError):
    pass


def address(raw, tailscale=False):
    """The render service's address: http://<an address on the local network>:<port> (a Tailscale address only with
    `tailscale`). Raises ValueError."""
    message = ("Enter the render service's address on the local network, for example http://192.168.1.50:8790 (a "
               "Tailscale address such as http://100.64.0.7:8790 once \"On Tailscale\" is ticked).")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(message)
    try:
        url = urlsplit(raw.strip())
        ip = ip_address(url.hostname or "")
        port = url.port
    except ValueError:
        raise ValueError(message) from None
    if url.scheme != "http" or url.username is not None or url.password is not None or url.query or url.fragment or \
            url.path not in ("", "/") or ip.version != 4 or not any(ip in n for n in networks(tailscale)) or not port:
        raise ValueError(message)
    return "http://{}:{}".format(ip, port)


# ---------------------------------------------------------------------------------------------- the setting

def read(db):
    """{"url", "on", "token" (sealed)} as saved; off and empty when nothing is."""
    try:
        found = json.loads(db.setting(SETTING, "") or "{}")
    except ValueError:
        found = {}
    found = found if isinstance(found, dict) else {}
    return {"url": str(found.get("url") or ""), "on": bool(found.get("on")), "token": str(found.get("token") or ""),
            "tailscale": bool(found.get("tailscale"))}


def public(db):
    """What the console shows: the address, on or off, and whether a token is kept (never the token)."""
    saved = read(db)
    return {"name": NAME, "url": saved["url"], "on": saved["on"], "has_token": bool(saved["token"]),
            "tailscale": saved["tailscale"]}


def save(db, url=None, token=None, on=None, tailscale=None):
    """Change the setting: an address (checked), a new token (kept sealed), on/off, whether the address is Tailscale's.
    Switched on only with an address and a token. Raises ValueError."""
    saved = read(db)
    if tailscale is not None:
        saved["tailscale"] = bool(tailscale)
    if url is not None:
        saved["url"] = address(url, saved["tailscale"]) if url else ""
    elif saved["url"]:
        address(saved["url"], saved["tailscale"])   # "On Tailscale" unticked: a Tailscale address no longer passes
    if token is not None:
        token = str(token).strip()
        if token and not render_wire.TOKEN.match(token):
            raise ValueError("The token is the 43 characters the render service showed once when it was set up.")
        saved["token"] = vault.seal(token) if token else ""
    if on is not None:
        saved["on"] = bool(on)
    if saved["on"] and not (saved["url"] and saved["token"]):
        raise ValueError("Add the render service's address and its token before switching it on.")
    db.set_setting(SETTING, json.dumps(saved))
    _health.clear()
    return public(db)


def switched_on(db):
    saved = read(db)
    return saved["on"] and bool(saved["url"] and saved["token"])


def secret(db):
    return vault.reveal(read(db)["token"])


def balancer_busy(db, router, url):
    """Whether the balancer runs a ComfyUI job on that machine now (a key of a ComfyUI provider at its address)."""
    if router is None:
        return False
    host = urlsplit(url).hostname
    with as_everyone():
        rows = db.all("SELECT k.id, p.base_url FROM provider_keys k JOIN providers p ON p.id = k.provider_id "
                      "WHERE p.kind = 'comfyui'")
    return any(router.busy(r["id"]) for r in rows if urlsplit(r["base_url"] or "").hostname == host)


# ---------------------------------------------------------------------------------------------- the service

class Machine:
    """The render service at `url`, reached with its token. lufi_busy(): whether this machine's own edit slot is busy
    (the job worker's), so a render goes there only while this one is."""

    def __init__(self, url, token, lufi_busy=lambda: True, name=NAME, transport=None):
        self.url, self._token, self.lufi_busy, self.name = url.rstrip("/"), token, lufi_busy, name
        self._transport = transport   # a test's stand-in for the network
        self._kept = (self.url, hashlib.sha256(str(token).encode("utf-8")).hexdigest()[:16])   # its health's place in _health

    def __repr__(self):   # never the token
        return "Machine({!r})".format(self.url)

    def _client(self, timeout):
        return httpx.AsyncClient(base_url=self.url, timeout=timeout, follow_redirects=False, trust_env=False,
                                 **({"transport": self._transport} if self._transport is not None else {}))

    def _signed(self, method, path, digest):
        return render_wire.headers(self._token, method, path, digest)

    async def _call(self, method, path, timeout=CALL_TIMEOUT):
        async with self._client(timeout) as client:
            response = await client.request(method, path, headers=self._signed(method, path, render_wire.digest_bytes(b"")))
        if response.status_code >= 400:
            raise RemoteError(_said(response))
        return response.json() if response.content else {}

    async def health(self, fresh=False):
        kept = _health.get(self._kept)
        if kept and not fresh and time.monotonic() - kept[0] < HEALTH_KEEP:
            return kept[1]
        try:
            answer = await self._call("GET", "/v1/health", timeout=4)
        except (httpx.HTTPError, RemoteError, ValueError) as error:
            answer = {"ok": False, "said": _reason(error)}
        _health[self._kept] = (time.monotonic(), answer)
        return answer

    async def ready(self, fresh=False):
        """Whether a render may go there now: it answers, its install is this one's, its ComfyUI is idle, it renders
        nothing else."""
        answer = await self.health(fresh)
        return bool(answer.get("ok")) and not answer.get("comfy_busy") and not answer.get("rendering") and \
            answer.get("install") == await asyncio.to_thread(render_wire.install_stamp)

    def lufi_free(self):
        """LUFI first: this machine's queue holds no HyperFrames step, none waits, and its edit slot is free."""
        if self.lufi_busy():
            return False
        now = hfqueue.status()
        return now["running"] is None and not now["waiting"]

    async def submit(self, zip_path, rid):
        """Send a render under the id the studio chose (`rid`), so it can be cancelled there even when this answer is
        never heard."""
        size = Path(zip_path).stat().st_size
        digest = await asyncio.to_thread(render_wire.digest_file, zip_path)

        async def chunks():
            with open(zip_path, "rb") as f:
                while True:
                    chunk = await asyncio.to_thread(f.read, 1 << 20)
                    if not chunk:
                        return
                    yield chunk
        async with self._client(httpx.Timeout(UPLOAD_TIMEOUT, connect=5)) as client:
            path = "/v1/renders/" + rid
            response = await client.post(path, content=chunks(),
                                         headers={**self._signed("POST", path, digest), "Content-Length": str(size),
                                                  "Content-Type": "application/zip"})
        if response.status_code != 202:
            raise RemoteError(_said(response))
        if response.json().get("id") != rid:
            raise RemoteError("another render id came back")
        return rid

    async def status(self, rid):
        return await self._call("GET", "/v1/renders/" + rid)

    async def fetch(self, rid, target, most, seconds=render_wire.RESULT_SECONDS):
        """The result, written to `target`: at most `most` bytes (render_wire.result_most) and `seconds` in all; past
        either it is given up (RemoteError) and rendered here. Its SHA-256 and the service's signature of it checked."""
        path = "/v1/renders/{}/result".format(rid)
        try:
            async with asyncio.timeout(seconds):
                async with self._client(httpx.Timeout(min(UPLOAD_TIMEOUT, seconds), connect=5)) as client:
                    async with client.stream("GET", path, headers=self._signed("GET", path, render_wire.digest_bytes(b""))) as response:
                        if response.status_code != 200:
                            await response.aread()
                            raise RemoteError(_said(response))
                        said = response.headers.get("x-scene-result", "")
                        signed = response.headers.get("x-scene-result-signature", "")
                        length = response.headers.get("content-length", "")
                        if length and (not length.isdigit() or int(length) > most):
                            raise RemoteError("its result is bigger than it can be ({} bytes at most)".format(most))
                        h, got = hashlib.sha256(), 0
                        with open(target, "wb") as out:
                            async for chunk in response.aiter_bytes(1 << 20):
                                got += len(chunk)
                                if got > most:
                                    raise RemoteError("its result is bigger than it can be ({} bytes at most)".format(most))
                                h.update(chunk)
                                await asyncio.to_thread(out.write, chunk)
        except TimeoutError:
            raise RemoteError("its result took longer than {} s to come".format(seconds)) from None
        if h.hexdigest() != said or not hmac.compare_digest(render_wire.result_signature(self._token, rid, said), signed):
            raise RemoteError("its result's SHA-256 or signature doesn't match")

    async def forget(self, rid):
        """Cancel the render there (if it still runs) and remove everything of it."""
        await self._call("DELETE", "/v1/renders/" + rid)


def _said(response):
    try:
        found = response.json().get("error")
    except ValueError:
        found = None
    return "HTTP {}{}".format(response.status_code, ": " + str(found)[:200] if found else "")


def _reason(error):
    return "{}: {}".format(type(error).__name__, str(error)[:200]) if str(error) else type(error).__name__


async def usable(db, router, lufi_busy):
    """A Machine a waiting render may start with now, or None (off, not set, the balancer busy there, not healthy)."""
    saved = await db_offload(read, db)
    if not saved["on"] or not saved["url"] or not saved["token"]:
        return None
    if await db_offload(balancer_busy, db, router, saved["url"]):
        return None
    token = await db_offload(vault.reveal, saved["token"])
    if not token:
        return None
    try:
        address(saved["url"], saved["tailscale"])
    except ValueError:
        return None
    machine = Machine(saved["url"], token, lufi_busy)
    return machine if await machine.ready() else None


async def offload(command, folder, timeout, scratch, approved):
    """A HyperFrames render (motion._run's command) made on the job's render machine: None when it renders here
    instead (no machine given, LUFI's queue free, an option the wire doesn't carry, the machine not ready, or anything
    that went wrong there: said in the log, never the token), else a line saying where it was made."""
    from . import motion
    machine = MACHINE.get()
    if machine is None:
        return None
    parsed = render_wire.fields_from_command(command)
    if parsed is None or machine.lufi_free():
        return None
    fields, output, variables = parsed
    project = Path(str(command[3]))
    try:
        expect = render_wire.expected(fields, *motion.root_size(project))
    except (ValueError, OSError):
        return None
    if not await machine.ready():
        return None
    work = Path(scratch or folder) / "to-{}".format(machine.name.lower())
    part = output.with_name(output.name + ".from-" + machine.name.lower())
    rid, sent, started = secrets.token_hex(16), False, time.monotonic()   # the id is ours: cancelled there whatever happens
    try:
        work.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(render_wire.pack, project, work / "request.zip", fields, approved, variables, expect)
        sent = True
        await machine.submit(work / "request.zip", rid)
        render_wire.remove(work / "request.zip")
        while True:
            now = await machine.status(rid)
            if now.get("state") == "done":
                break
            if now.get("state") != "rendering":
                raise RemoteError(str(now.get("error") or now.get("state") or "it failed")[:300])
            if time.monotonic() - started > timeout + 120:
                raise RemoteError("it took longer than {} minutes".format(timeout // 60))
            await asyncio.sleep(POLL)
        await machine.fetch(rid, part, render_wire.result_most(expect, fields))
        render_wire.check_result(await media.probe(part), expect, fields)
        os.replace(part, output)
        return "Rendered on {} in {:.1f} s.".format(machine.name, time.monotonic() - started)
    except asyncio.CancelledError:
        raise
    except Exception as error:   # whatever it was, this machine renders it as it always did
        _health.pop(machine._kept, None)
        print("Render machine {}: {}; rendering it here.".format(machine.name, _reason(error)))
        return None
    finally:
        if sent:   # cancelled, failed, timed out (its answer lost: it may have been taken) or fetched: nothing is left there
            try:
                await asyncio.shield(asyncio.wait_for(machine.forget(rid), CALL_TIMEOUT))
            except (Exception, asyncio.TimeoutError):
                pass
        render_wire.remove(work)
        render_wire.remove(part)

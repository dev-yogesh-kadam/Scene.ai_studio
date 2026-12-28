"""Zoro's render service: renders the studio's HyperFrames films on Zoro while its ComfyUI is idle (docs/motion.md,
"A second render machine"; set up with docs/zoro-render-setup.md).

- Listens on one address of the local network (never 0.0.0.0, never the tunnel) and answers only the studio's
  address (`allow`); forwarded-for headers are not read.
- Every request is signed with the per-machine token (render_wire: HMAC over the method, path, time, a nonce and the
  body's SHA-256), within a minute of now, and taken once.
- A render is asked for by fields only (format, fps, size, span); the command is built here from the fixed list in
  render_wire.command. It comes as one ZIP of the staged project's files, each with its SHA-256; the files the
  install has (the same scripts and lock as the studio's) are taken from this machine's own copies.
- It is checked again with the studio's own code (motion.check_project, then motion._run's offline_check, PRIVATE_ENV,
  the dead proxy and the Job Object), renders in this machine's own HyperFrames queue at below-normal priority with a
  capped worker count, and only starts while ComfyUI's queue (asked on localhost) is empty.
- It keeps no keys of the studio's, no database and no outputs folder: a render's files live in its own work folder
  until the studio fetches the result or cancels, and at most RESULT_KEEP seconds.
"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402

from scene import hfqueue, media, motion, render_wire  # noqa: E402   (the studio's own code, never a copy)

ZIP_MOST = 4 * 1024 ** 3        # bytes of one request's ZIP
RESULT_KEEP = 3600              # seconds a finished render waits to be fetched
WORKERS_MOST = 16
PORT = 8790
WORK_DIR_MOST = 60              # characters of work_dir: + a render's 12 + "/project/" + PATH_MOST stays under 260


def log(line):
    """One line to the service's log: what happened, never a header, a body or the token."""
    print("{} {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), line), flush=True)


# ---------------------------------------------------------------------------------------------- the setting

def load_config(path):
    """The service's setting (render_service.json). Raises ValueError with what is wrong."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("the setting is a JSON object")
    known = {"bind", "port", "allow", "token_file", "work_dir", "comfy_url", "workers", "node", "queue_dir", "tailscale"}
    if set(raw) - known:
        raise ValueError("unknown settings: {}".format(", ".join(sorted(set(raw) - known))))
    tailscale = raw.get("tailscale", False)
    if not isinstance(tailscale, bool):
        raise ValueError("tailscale is true (the addresses are Tailscale's, 100.64.0.0/10) or false")
    from scene.render_machines import networks
    allowed = networks(tailscale)
    try:
        bind = ip_address(str(raw.get("bind", "")))
    except ValueError:
        raise ValueError("bind is this machine's address on the local network") from None
    if bind.version != 4 or bind.is_unspecified or not any(bind in n for n in allowed):
        raise ValueError("bind is this machine's address on the local network (never 0.0.0.0 or a public address; a "
                         "Tailscale address only with \"tailscale\": true)")
    allow = raw.get("allow")
    if not isinstance(allow, list) or not allow:
        raise ValueError("allow lists the studio's address (LUFI's)")
    allow = [ip_address(str(a)) for a in allow]
    if any(a.version != 4 or not any(a in n for n in allowed) for a in allow):
        raise ValueError("allow lists the studio's address on the local network")
    allow = [str(a) for a in allow]
    port = raw.get("port", PORT)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("port is 1024 to 65535")
    comfy = urlsplit(str(raw.get("comfy_url", "http://127.0.0.1:8188")))
    if comfy.scheme != "http" or comfy.hostname not in ("127.0.0.1", "localhost") or comfy.path not in ("", "/"):
        raise ValueError("comfy_url is ComfyUI on this machine, http://127.0.0.1:<port>")
    workers = raw.get("workers", 4)
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= WORKERS_MOST:
        raise ValueError("workers is 1 to {}".format(WORKERS_MOST))
    token_file, work_dir = Path(str(raw.get("token_file", ""))), Path(str(raw.get("work_dir", "")))
    if not token_file.is_absolute() or not work_dir.is_absolute():
        raise ValueError("token_file and work_dir are full paths")
    if len(str(work_dir)) > WORK_DIR_MOST:   # its renders' paths stay under Windows' 260 characters (render_wire.PATH_MOST)
        raise ValueError("work_dir is a short path, at most {} characters (C:\\SceneRender\\work)".format(WORK_DIR_MOST))
    return {"bind": str(bind), "port": port, "allow": allow, "token_file": token_file, "work_dir": work_dir,
            "comfy_url": "http://{}:{}".format(comfy.hostname, comfy.port or 80), "workers": workers,
            "node": str(raw.get("node") or ""), "queue_dir": str(raw.get("queue_dir") or "")}


def read_token(path):
    token = Path(path).read_text(encoding="ascii").strip()
    if not render_wire.TOKEN.match(token):
        raise ValueError("the token file doesn't hold a token: run --new-token")
    return token


def below_normal():
    """This process (and so what it starts) at below-normal priority; each step's programs are put there by their Job
    Object too (hfqueue.BELOW_NORMAL)."""
    hfqueue.BELOW_NORMAL = True
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL_PRIORITY_CLASS
    else:
        try:
            os.nice(10)
        except OSError:
            pass


# ---------------------------------------------------------------------------------------------- the service

class Render:
    def __init__(self, rid, folder):
        self.id, self.folder = rid, folder
        self.state, self.error, self.task = "rendering", "", None
        self.result, self.digest, self.ended = None, "", None


def make_app(config, token):
    """The service's app. `token`: the per-machine token, read from its file at the start."""
    replay = render_wire.Replay()
    renders = {}
    forgotten = {}   # render id -> when the studio cancelled it (also one not taken in yet: it never starts)
    accepting = asyncio.Lock()   # one request taken in at a time: a second one is told busy
    work = Path(config["work_dir"])
    stamp = {}

    @contextlib.asynccontextmanager
    async def lifespan(app):
        work.mkdir(parents=True, exist_ok=True)
        for left in work.iterdir():   # what a stopped service left: nothing is kept
            render_wire.remove(left)
        stamp.update(await asyncio.to_thread(render_wire.install_stamp))
        await asyncio.to_thread(render_wire.installed_index)
        log("listening on {}:{} for {}".format(config["bind"], config["port"], ", ".join(config["allow"])))
        yield
        for render in list(renders.values()):   # stopping: what runs is ended, and nothing is left
            if render.task is not None and not render.task.done():
                render.task.cancel()
                await asyncio.gather(render.task, return_exceptions=True)
            render_wire.remove(render.folder)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def refuse(status, reason, rid=""):
        log("refused{} ({}): {}".format(" " + rid if rid else "", status, reason))
        return JSONResponse({"error": reason}, status_code=status)

    def from_studio(request):
        return request.client is not None and request.client.host in config["allow"]

    def signed(request, digest, timed=True):
        render_wire.verify(token, request.method, request.url.path, {k.lower(): v for k, v in request.headers.items()},
                           digest, replay, timed=timed)

    async def comfy_busy():
        """Whether ComfyUI here has a job running or waiting (asked on localhost). One that doesn't answer has none."""
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                found = (await client.get(config["comfy_url"] + "/queue")).json()
            return bool(found.get("queue_running") or found.get("queue_pending"))
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    def sweep():
        now = time.time()
        for rid, at in list(forgotten.items()):
            if now - at > 2 * RESULT_KEEP:
                forgotten.pop(rid, None)
        for rid, render in list(renders.items()):
            if render.ended and now - render.ended > RESULT_KEEP:
                renders.pop(rid, None)
                render_wire.remove(render.folder)

    def rendering():
        return any(r.state == "rendering" for r in renders.values())

    @app.get("/v1/health")
    async def health(request: Request):
        if not from_studio(request):
            return refuse(403, "not the studio's address")
        try:
            signed(request, render_wire.digest_bytes(b""))
        except render_wire.WireError as error:
            return refuse(401, str(error))
        sweep()
        ready = motion.status(config["node"])
        return {"ok": bool(ready["ready"]), "said": ready.get("detail", ""), "comfy_busy": await comfy_busy(),
                "rendering": rendering(), "install": stamp, "workers": config["workers"]}

    @app.post("/v1/renders/{rid}")
    async def submit(rid: str, request: Request):
        """A render the studio names itself (its id), so it can cancel it even when it never heard this answer."""
        if not from_studio(request):
            return refuse(403, "not the studio's address")
        try:   # the time, before a byte of the body is read
            render_wire.fresh({k.lower(): v for k, v in request.headers.items()})
        except render_wire.WireError as error:
            return refuse(401, str(error))
        if not render_wire.NONCE.match(rid):
            return refuse(400, "a render id is 32 hex characters")
        try:
            size = int(request.headers.get("content-length", ""))
        except ValueError:
            return refuse(411, "a request says its length")
        if not 0 < size <= ZIP_MOST:
            return refuse(413, "too big")
        sweep()
        if rid in renders or rid in forgotten:
            return refuse(409, "that render id was used", rid)
        if accepting.locked() or rendering():
            return refuse(409, "busy: rendering")
        async with accepting:
            return await take(rid, request, size)

    async def receive(request, size, out):
        """The body, written to `out` and hashed: within UPLOAD_MOST seconds in all, never UPLOAD_IDLE seconds without a
        byte, and at UPLOAD_RATE bytes a second at least past UPLOAD_GRACE seconds; so a sender that trickles (or
        forges a signature) holds the service at most that long. Returns its SHA-256. Raises WireError."""
        h, got, started = hashlib.sha256(), 0, time.monotonic()
        chunks = request.stream().__aiter__()
        deadline = started + min(render_wire.UPLOAD_MOST, render_wire.UPLOAD_GRACE + size / render_wire.UPLOAD_RATE)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise render_wire.WireError("the upload was too slow")
            try:
                chunk = await asyncio.wait_for(chunks.__anext__(), min(left, render_wire.UPLOAD_IDLE))
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                raise render_wire.WireError("the upload was too slow") from None
            got += len(chunk)
            if got > size:
                raise render_wire.WireError("longer than it said")
            elapsed = time.monotonic() - started
            if elapsed > render_wire.UPLOAD_GRACE and got < render_wire.UPLOAD_RATE * (elapsed - render_wire.UPLOAD_GRACE):
                raise render_wire.WireError("the upload was too slow")
            h.update(chunk)
            out.write(chunk)
        if got != size:
            raise render_wire.WireError("shorter than it said")
        return h.hexdigest()

    async def take(rid, request, size):
        if await comfy_busy():
            return refuse(409, "busy: ComfyUI has work")
        folder = work / rid[:12]   # short: Windows' paths stay under 260 characters
        try:
            folder.mkdir(parents=True)
        except FileExistsError:
            return refuse(409, "that render id was used", rid)
        zip_path = folder / "request.zip"
        try:
            with open(zip_path, "wb") as out:
                digest = await receive(request, size, out)
            signed(request, digest, timed=False)   # its time was checked before the upload
        except render_wire.WireError as error:
            render_wire.remove(folder)
            return refuse(408 if "slow" in str(error) else 401, str(error), rid)
        except BaseException:
            render_wire.remove(folder)
            raise
        try:   # unpacked and checked again, as the studio checks it (the same code)
            asked, project, variables = await asyncio.to_thread(render_wire.unpack, zip_path, folder)
            render_wire.remove(zip_path)
            width, height, seconds = await asyncio.to_thread(motion.check_project, project, set(asked["approved"]))
            await asyncio.to_thread(motion.offline_check, project)
            expect = render_wire.expected(asked["fields"], width, height, seconds)
            if asked["expect"] and any(abs(float(asked["expect"].get(k, -1)) - expect[k]) > 0.001 for k in expect):
                raise render_wire.WireError("the project isn't the size or length the studio said")
            await asyncio.to_thread(render_wire.seal_all, project)   # every page, whatever the request said
        except (render_wire.WireError, motion.MotionError, OSError) as error:
            render_wire.remove(folder)
            return refuse(422, str(error)[:600], rid)
        if rid in forgotten:   # the studio gave up on it while it came in (its answer timed out): never started
            render_wire.remove(folder)
            return refuse(409, "cancelled", rid)
        render = Render(rid, folder)
        renders[rid] = render
        render.task = asyncio.ensure_future(run(render, asked, project, variables, expect))
        log("render {} accepted: {} {} fps{}".format(rid, asked["fields"]["format"], asked["fields"]["fps"],
                                                     " span" if asked["fields"]["start"] is not None else ""))
        return JSONResponse({"id": rid}, status_code=202)

    async def run(render, asked, project, variables, expect):
        fields = asked["fields"]
        out = render.folder / ("result" + {"mp4": ".mp4", "webm": ".webm", "mov": ".mov", "gif": ".gif"}[fields["format"]])
        started = time.monotonic()
        try:
            node = motion.node_path(config["node"])
            if not node:
                raise motion.MotionError("Node.js isn't installed here")
            command = render_wire.command(fields, node, motion.CLI, project, out, variables, config["workers"])
            await motion._run(command, project.parent, timeout=motion.PROJECT_TIMEOUT, scratch=render.folder)
            render_wire.check_result(await media.probe(out), expect, fields)
            render.digest = await asyncio.to_thread(render_wire.digest_file, out)
            render.result, render.state = out, "done"
            log("render {} done in {:.1f} s".format(render.id, time.monotonic() - started))
        except asyncio.CancelledError:
            render.state = "cancelled"
            raise
        except Exception as error:
            render.state, render.error = "failed", str(error)[:600]
            log("render {} failed: {}".format(render.id, render.error[:200]))
        finally:
            render.ended = time.time()

    def found(request, rid):
        if not from_studio(request):
            return None, refuse(403, "not the studio's address")
        try:
            signed(request, render_wire.digest_bytes(b""))
        except render_wire.WireError as error:
            return None, refuse(401, str(error))
        render = renders.get(rid)
        if render is None:
            return None, refuse(404, "no such render")
        return render, None

    def signed_only(request):
        if not from_studio(request):
            return refuse(403, "not the studio's address")
        try:
            signed(request, render_wire.digest_bytes(b""))
        except render_wire.WireError as error:
            return refuse(401, str(error))
        return None

    @app.get("/v1/renders/{rid}")
    async def status(rid: str, request: Request):
        render, problem = found(request, rid)
        if problem:
            return problem
        return {"state": render.state, **({"error": render.error} if render.error else {})}

    @app.get("/v1/renders/{rid}/result")
    async def result(rid: str, request: Request):
        render, problem = found(request, rid)
        if problem:
            return problem
        if render.state != "done":
            return refuse(409, "not done", rid)
        return FileResponse(render.result, media_type="application/octet-stream",
                            headers={"X-Scene-Result": render.digest,
                                     "X-Scene-Result-Signature": render_wire.result_signature(token, rid, render.digest)})

    @app.delete("/v1/renders/{rid}")
    async def forget(rid: str, request: Request):
        """Cancel a render and remove everything of it. One not (yet) taken in is remembered, so it never starts."""
        problem = signed_only(request)
        if problem:
            return problem
        if not render_wire.NONCE.match(rid):
            return refuse(400, "a render id is 32 hex characters")
        forgotten[rid] = time.time()
        render = renders.pop(rid, None)
        if render is None:
            return {}
        if render.task is not None and not render.task.done():
            render.task.cancel()   # motion._run stops node, Chrome and ffmpeg (stop(), the Job Object)
            await asyncio.gather(render.task, return_exceptions=True)
            log("render {} cancelled".format(rid))
        await asyncio.to_thread(render_wire.remove, render.folder)
        return {}

    return app


# ---------------------------------------------------------------------------------------------- the command line

def _lock_down(path):
    """The file readable by this account (by its SID), SYSTEM and Administrators only (inheritance removed). Returns
    what went wrong, or ""."""
    if sys.platform != "win32":
        try:
            path.chmod(0o600)
            return ""
        except OSError as error:
            return str(error)
    who = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True)
    sid = who.stdout.strip().rsplit(",", 1)[-1].strip('"') if who.returncode == 0 and who.stdout.strip() else ""
    if not sid.startswith("S-1-"):
        return "whoami didn't say this account's SID"
    acl = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", "*{}:F".format(sid), "/grant:r", "*S-1-5-18:R",
                          "/grant:r", "*S-1-5-32-544:F"], capture_output=True, text=True)
    if acl.returncode != 0:
        return "icacls refused ({})".format(acl.returncode)
    shown = subprocess.run(["icacls", str(path)], capture_output=True, text=True)
    if shown.returncode != 0 or "(I)" in shown.stdout:   # an inherited entry left: others may read it
        return "icacls still shows inherited access"
    return ""


def new_token(config):
    """A new token in token_file (the old one stops working), shown once, only once the file is locked down to this
    account. Returns the exit code."""
    path = Path(config["token_file"])
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.unlink()   # a fresh file: no access entries left from before
    except FileNotFoundError:
        pass
    path.write_bytes(b"")   # locked down before the token goes in
    problem = _lock_down(path)
    token = render_wire.new_token()
    if not problem:
        try:
            path.write_text(token, encoding="ascii")
            if read_token(path) != token:
                problem = "the token file doesn't read back"
        except (OSError, ValueError) as error:
            problem = str(error)
    if problem:
        try:
            path.unlink()
        except OSError:
            pass
        print("No token was made: {}. The token file was removed; fix this and run --new-token again.".format(problem))
        return 1
    print("The render machine's token (shown this once; paste it into the console: Servers & APIs, Render machine):")
    print()
    print("    " + token)
    print()
    print("It is kept in {}, readable by this account only. Running --new-token again replaces it.".format(path))
    return 0


def check(config):
    """Everything the service needs, each said as OK or what is wrong; the exit code says if all were OK."""
    problems = 0

    def say(ok, what):
        nonlocal problems
        problems += 0 if ok else 1
        print("{} {}".format("OK  " if ok else "FAIL", what))
    try:
        read_token(config["token_file"])
        say(True, "the token file is there (not shown)")
    except (OSError, ValueError) as error:
        say(False, "the token file: {}".format(error))
    ready = motion.status(config["node"])
    say(ready["ready"], "Node.js and HyperFrames: {}".format(ready.get("detail") or "ready"))
    stamp = render_wire.install_stamp()
    say(stamp["hyperframes"] == "0.9.22", "HyperFrames {}".format(stamp["hyperframes"] or "is missing"))
    fetched = subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch_motion_library.py"), "--check"], capture_output=True, text=True)
    last = ((fetched.stdout or "") + (fetched.stderr or "")).strip().splitlines()[-1:]
    say(fetched.returncode == 0, "fetch_motion_library.py --check{}".format("" if fetched.returncode == 0 or not last else ": " + last[0][:200]))
    say(motion._headless_shell() is not None, "HyperFrames' Chrome (chrome-headless-shell)")
    try:
        found = httpx.get(config["comfy_url"] + "/queue", timeout=3, trust_env=False).json()
        say(True, "ComfyUI answers on {} ({} running, {} waiting)".format(config["comfy_url"], len(found.get("queue_running") or []),
                                                                        len(found.get("queue_pending") or [])))
    except (httpx.HTTPError, ValueError, AttributeError):
        say(False, "ComfyUI doesn't answer on {}".format(config["comfy_url"]))
    import socket
    try:
        with socket.socket() as s:
            s.bind((config["bind"], 0))
        say(True, "{} is an address of this machine".format(config["bind"]))
    except OSError:
        say(False, "{} is not an address of this machine".format(config["bind"]))
    print("Library lock {}".format(stamp["library_lock"][:16]))
    return 0 if not problems else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="render_service", description="Zoro's render service for the Scene.ai studio")
    parser.add_argument("--config", required=True, help="render_service.json")
    parser.add_argument("--new-token", action="store_true", help="make a new token and show it once")
    parser.add_argument("--check", action="store_true", help="check the setup and exit")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if config["queue_dir"]:
        os.environ["SCENE_HF_QUEUE_DIR"] = config["queue_dir"]
    if args.new_token:
        return new_token(config)
    if args.check:
        return check(config)
    token = read_token(config["token_file"])
    below_normal()
    import uvicorn
    uvicorn.run(make_app(config, token), host=config["bind"], port=config["port"], proxy_headers=False, server_header=False,
                access_log=False, log_level="warning", limit_concurrency=16, timeout_keep_alive=10)
    return 0

"""The second render machine (docs/motion.md, "A second render machine"): Zoro's render service (zoro/render_service/)
run here on 127.0.0.1 as Zoro's stand-in, with a fake ComfyUI /queue, and the studio's side (render_machines.py,
render_wire.py, the edit lane in jobs.py, the console's setting). No paid call, nothing reaches Zoro."""

import asyncio
import io
import json
import os
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from scene import hfqueue, media, motion, render_machines, render_wire
from scene.config import ROOT

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from zoro.render_service import service  # noqa: E402

ready = motion.status()["ready"]
needs_hyperframes = pytest.mark.skipif(not ready, reason="HyperFrames is not installed here")
TOKEN = render_wire.new_token()
BASE = int(os.environ.get("SCENE_TEST_PORT_BASE", "20300"))
SERVICE_PORT, COMFY_PORT, DEAD_PORT = BASE + 71, BASE + 72, BASE + 73
PAGE = ('<!doctype html><html><head><script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script></head>'
        '<body><div id="root" data-composition-id="main" data-start="0" data-width="{w}" data-height="{h}" data-duration="{s}" '
        'style="width:{w}px;height:{h}px;background:#123">'
        '<div id="t" class="clip" data-start="0" data-duration="{s}" data-track-index="1" style="color:#fff;font-size:40px">'
        'Zoro or LUFI</div></div><script>window.__timelines={{}};window.__timelines["main"]=gsap.timeline({{paused:true}})'
        '.from("#t",{{x:-200,opacity:0,duration:{s}}},0);</script></body></html>')


def run(coro):
    return asyncio.run(coro)


def project(folder, w=320, h=180, s=1, extra=""):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(PAGE.format(w=w, h=h, s=s).replace("</div></div>", "</div>{}</div>".format(extra), 1),
                                       encoding="utf-8")
    return folder


# ---------------------------------------------------------------------------------------------- a fake ComfyUI

class Comfy:
    """ComfyUI's /queue, as Zoro's localhost answers it: `running` and `pending` set by the test."""

    def __init__(self, port):
        self.running, self.pending, self.asked = [], [], 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked += 1
                body = json.dumps({"queue_running": outer.running, "queue_pending": outer.pending}).encode()
                self.send_response(200 if self.path == "/queue" else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(scope="module")
def comfy():
    fake = Comfy(COMFY_PORT)
    yield fake
    fake.close()


@pytest.fixture(scope="module")
def zoro(tmp_path_factory, comfy):
    """The render service, run as Zoro runs it (python -m zoro.render_service), on 127.0.0.1, with a HyperFrames queue
    of its own (it is another machine), its log kept to read."""
    home = tmp_path_factory.mktemp("zoro")
    import tempfile
    work = Path(tempfile.mkdtemp(prefix="zr")) / "w"   # short, as on Zoro: its paths stay under 260 characters
    (home / "token.txt").write_text(TOKEN, encoding="ascii")
    config = {"bind": "127.0.0.1", "port": SERVICE_PORT, "allow": ["127.0.0.1"], "token_file": str(home / "token.txt"),
              "work_dir": str(work), "comfy_url": "http://127.0.0.1:{}".format(COMFY_PORT), "workers": 2,
              "queue_dir": str(home / "queue")}
    (home / "render_service.json").write_text(json.dumps(config), encoding="utf-8")
    log = open(home / "service.log", "w", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "SCENE_TEST_DATABASE_URL"}
    process = subprocess.Popen([sys.executable, "-m", "zoro.render_service", "--config", str(home / "render_service.json")],
                               cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    machine = render_machines.Machine("http://127.0.0.1:{}".format(SERVICE_PORT), TOKEN)
    until = time.time() + 120
    while time.time() < until:
        if process.poll() is not None:
            raise AssertionError("the service stopped: " + (home / "service.log").read_text(encoding="utf-8")[-2000:])
        if run(machine.health(fresh=True)).get("install"):
            break
        time.sleep(0.5)
    else:
        raise AssertionError("the service didn't answer")
    yield {"home": home, "work": work, "log": home / "service.log", "url": machine.url}
    process.terminate()
    process.wait(30)
    log.close()
    render_wire.remove(work.parent)


def zoro_machine(zoro, lufi_busy=True):
    return render_machines.Machine(zoro["url"], TOKEN, lambda: lufi_busy)


class Spy:
    """render_machines.offload, watched: what each render came back with (None: it rendered here)."""

    def __init__(self, monkeypatch):
        self.said = []
        real = render_machines.offload

        async def offload(*args):
            said = await real(*args)
            self.said.append(said)
            return said
        monkeypatch.setattr(render_machines, "offload", offload)


async def with_machine(machine, coro):
    render_machines.MACHINE.set(machine)   # this task's own context, as the edit lane sets it
    return await coro


def frames_of(path):
    """Each decoded frame's MD5 (the pictures, not the container's bytes)."""
    found = subprocess.run([media.ffmpeg_path(), "-v", "error", "-i", str(path), "-map", "0:v", "-f", "framemd5", "-"],
                           capture_output=True, text=True, timeout=120)
    return [line.rsplit(",", 1)[-1].strip() for line in found.stdout.splitlines() if line and not line.startswith("#")]


# ---------------------------------------------------------------------------------------------- the wire, alone

def test_a_request_is_signed_in_time_and_taken_once():
    replay = render_wire.Replay()
    body = render_wire.digest_bytes(b"zip")
    given = {k.lower(): v for k, v in render_wire.headers(TOKEN, "POST", "/v1/renders", body).items()}
    render_wire.verify(TOKEN, "POST", "/v1/renders", given, body, replay)
    with pytest.raises(render_wire.WireError, match="replayed"):
        render_wire.verify(TOKEN, "POST", "/v1/renders", given, body, replay)
    fresh = {k.lower(): v for k, v in render_wire.headers(TOKEN, "POST", "/v1/renders", body).items()}
    for wrong in ({**fresh, "x-scene-signature": "0" * 64}, {**fresh, "x-scene-nonce": "zz"}, {}):
        with pytest.raises(render_wire.WireError):
            render_wire.verify(TOKEN, "POST", "/v1/renders", wrong, body, replay)
    with pytest.raises(render_wire.WireError, match="bad signature"):   # another body, path or token
        render_wire.verify(TOKEN, "POST", "/v1/renders", fresh, render_wire.digest_bytes(b"other"), replay)
    with pytest.raises(render_wire.WireError, match="bad signature"):
        render_wire.verify(render_wire.new_token(), "POST", "/v1/renders", fresh, body, replay)
    old = {k.lower(): v for k, v in render_wire.headers(TOKEN, "POST", "/v1/renders", body, now=time.time() - 300).items()}
    with pytest.raises(render_wire.WireError, match="too old"):
        render_wire.verify(TOKEN, "POST", "/v1/renders", old, body, replay)


def options(command):
    """{option: its value (True for a switch)} of a render command."""
    said, rest = {}, list(command[4:])
    while rest:
        option = rest.pop(0)
        said[option] = rest.pop(0) if option not in ("--quiet", "--strict-variables") else True
    return said


def test_the_studios_render_commands_become_fields_and_the_same_command_again():
    """A project film, a scene of one (a span) and an export go over as fields; the service's command is the studio's
    own (with its worker cap). An option the wire doesn't know keeps the render here."""
    node, cli, p, out = "node", "cli.mjs", "C:/w/project", "C:/w/out.mp4"
    film = [node, cli, "render", p, "--output", out, "--fps", "30", "--keyframe-interval", "1", "--quiet"]
    span = [node, cli, "render", p, "--output", out, "--fps", "30", "--start", "1.5", "--end", "3", "--quiet"]
    export = [node, cli, "render", p, "--output", out, "--fps", "25", "--format", "mov", "--resolution", "landscape-4k", "--quiet"]
    gif = [node, cli, "render", p, "--output", out, "--fps", "30", "--format", "gif", "--gif-loop", "0", "--quiet"]
    batch = [node, cli, "render", p, "--output", out, "--fps", "30", "--variables-file", str(Path("C:/w/v.json")), "--strict-variables",
             "--keyframe-interval", "1", "--quiet"]
    for studio in (film, span, export, gif, batch):
        fields, output, variables = render_wire.fields_from_command(studio)
        again = render_wire.command(fields, node, cli, p, out, variables, workers=3)
        assert again[:4] == studio[:4] and "--workers" in again and again[again.index("--workers") + 1] == "3"
        theirs, mine = options(studio), options(again)
        assert {k: v for k, v in mine.items() if k != "--workers" and (k, v) != ("--format", "mp4")} ==             {k: v for k, v in theirs.items() if (k, v) != ("--format", "mp4")}
    for kept_here in ([*film[:-1], "--gpu", "--quiet"], [*film[:-1], "--browser-gpu"], [node, cli, "render", p, "--fps", "30"],
                      [node, cli, "render", p, "--output", out, "--format", "png-sequence"], [node, cli, "snapshot", p, "--output", out]):
        assert render_wire.fields_from_command(kept_here) is None
    for wrong in ({"format": "mp4 --gpu"}, {"fps": "30"}, {"format": "mp4", "args": ["--gpu"]}, {"resolution": "../../x"},
                  {"start": 1}, {"start": 2, "end": 1}, {"gif_loop": "yes"}, {"command": "hyperframes render"}):
        with pytest.raises(render_wire.WireError):
            render_wire.clean_fields(wrong)


def test_a_result_is_checked_for_its_size_and_length():
    fields = render_wire.clean_fields({"fps": 30})
    expect = render_wire.expected(fields, 320, 180, 2)
    render_wire.check_result({"width": 320, "height": 180, "seconds": 2.03}, expect, fields)
    for wrong in ({"width": 640, "height": 360, "seconds": 2}, {"width": 320, "height": 180, "seconds": 1.5}, {}):
        with pytest.raises(render_wire.WireError):
            render_wire.check_result(wrong, expect, fields)
    span = render_wire.clean_fields({"start": 1, "end": 2.5})
    assert render_wire.expected(span, 320, 180, 6)["seconds"] == 1.5
    assert render_wire.expected(render_wire.clean_fields({"resolution": "landscape-4k", "format": "mov"}), 1920, 1080, 6)[
        "width"] == 3840


# ---------------------------------------------------------------------------------------------- the service refuses

def staged(tmp_path, extra="", name="p"):
    """A project staged as a render stages it, then sealed (motion.render_project's steps before HyperFrames)."""
    folder = project(tmp_path / name, extra=extra)
    approved = motion._stage(folder, {})
    for page in folder.rglob("*.html"):
        if page.relative_to(folder).parts[0] != "lib":
            page.write_text(motion.sealed(page.read_text(encoding="utf-8")), encoding="utf-8")
    return folder, approved


def asgi(tmp_path, allow=("127.0.0.1",), client=("127.0.0.1", 50000)):
    config = {"bind": "127.0.0.1", "port": SERVICE_PORT, "allow": list(allow), "token_file": tmp_path / "t",
              "work_dir": tmp_path / "work", "comfy_url": "http://127.0.0.1:{}".format(DEAD_PORT), "workers": 1, "node": "",
              "queue_dir": ""}
    (tmp_path / "work").mkdir(parents=True, exist_ok=True)
    app = service.make_app(config, TOKEN)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=client), base_url="http://zoro")


def new_rid():
    return render_wire.secrets.token_hex(16)


def signed_for(rid, body, token=TOKEN, method="POST", **kw):
    return render_wire.headers(token, method, "/v1/renders/" + rid, render_wire.digest_bytes(body), **kw)


async def post(client, body, token=TOKEN, extra_headers=None, headers=None, rid=None):
    rid = rid or new_rid()
    signed = headers if headers is not None else signed_for(rid, body, token)
    return await client.post("/v1/renders/" + rid, content=body, headers={**signed, **(extra_headers or {})})


async def delete(client, rid):
    return await client.delete("/v1/renders/" + rid, headers=signed_for(rid, b"", method="DELETE"))


def zipped(folder, approved=(), fields=None, change=None):
    target = folder.parent / (folder.name + ".zip")
    render_wire.pack(folder, target, fields or {"fps": 30}, approved, None,
                     render_wire.expected(render_wire.clean_fields(fields or {"fps": 30}), *motion.root_size(folder)))
    if change:
        data = io.BytesIO()
        with zipfile.ZipFile(target) as z, zipfile.ZipFile(data, "w") as out:
            request = json.loads(z.read("request.json"))
            entries = {i.filename: z.read(i) for i in z.infolist() if i.filename != "request.json"}
            change(request, entries)
            out.writestr("request.json", json.dumps(request))
            for name, raw in entries.items():
                out.writestr(name, raw)
        return data.getvalue()
    return target.read_bytes()


def test_the_service_refuses_what_isnt_the_studios_signed_request(tmp_path):
    folder, approved = staged(tmp_path)
    body = zipped(folder, approved)

    async def go():
        async with asgi(tmp_path / "a") as studio:
            assert (await post(studio, body, headers={})).status_code == 401                     # no signature
            assert (await post(studio, body, token=render_wire.new_token())).status_code == 401  # another token
            rid = new_rid()
            bad = signed_for(rid, b"another body")
            assert (await post(studio, body, headers=bad, rid=rid)).status_code == 401           # signed for another body
            other = new_rid()
            assert (await post(studio, body, headers=signed_for(other, body), rid=rid)).status_code == 401   # another id
            first = signed_for(rid, body)
            taken = await post(studio, body, headers=first, rid=rid)
            assert taken.status_code == 202 and taken.json()["id"] == rid, taken.text
            assert (await delete(studio, rid)).status_code == 200
            assert (await post(studio, body, headers=first, rid=rid)).status_code == 409         # the same request again
            web, approved_web = staged(tmp_path, extra='<img src="https://example.com/spy.png">', name="web")
            refused, rid2 = zipped(web, approved_web), new_rid()
            once = signed_for(rid2, refused)
            assert (await post(studio, refused, headers=once, rid=rid2)).status_code == 422
            replayed = await post(studio, refused, headers=once, rid=rid2)                     # its nonce was taken
            assert replayed.status_code == 401 and "replayed" in replayed.json()["error"]
        async with asgi(tmp_path / "b", client=("10.1.2.3", 50000)) as stranger:   # signed, from another address
            assert (await post(stranger, body)).status_code == 403
            forged = await post(stranger, body, extra_headers={"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"})
            assert forged.status_code == 403
            health = await stranger.get("/v1/health", headers=render_wire.headers(TOKEN, "GET", "/v1/health", render_wire.digest_bytes(b"")))
            assert health.status_code == 403
    run(go())


def test_the_service_refuses_a_command_line_a_path_out_a_wrong_sha_and_a_web_link(tmp_path):
    folder, approved = staged(tmp_path)

    def command_line(request, entries):
        request["fields"]["format"] = "mp4 --gpu"

    def extra_field(request, entries):
        request["fields"]["args"] = ["--browser-gpu"]

    def path_out(request, entries):
        page = entries.pop("project/index.html")
        entries["project/../evil.html"] = page
        next(f for f in request["files"] if f["path"] == "index.html")["path"] = "../evil.html"

    def unlisted(request, entries):
        entries["project/../../outside.txt"] = b"x"

    def wrong_sha(request, entries):
        entries["project/index.html"] = entries["project/index.html"].replace(b"Zoro or LUFI", b"Zoro or LUFl")

    async def go():
        async with asgi(tmp_path / "s") as studio:
            for change, said in ((command_line, "format"), (extra_field, "only the fields"), (path_out, "outside the project"),
                                 (unlisted, "not the files listed"), (wrong_sha, "SHA-256")):
                answer = await post(studio, zipped(folder, approved, change=change))
                assert answer.status_code == 422 and said in answer.json()["error"], (said, answer.text)
            web, approved_web = staged(tmp_path, extra='<img src="https://example.com/spy.png">', name="web")
            answer = await post(studio, zipped(web, approved_web))
            assert answer.status_code == 422 and "example.com" in answer.json()["error"], answer.text
            assert not any((tmp_path / "s" / "work").iterdir()), "a refused request leaves nothing behind"
    run(go())


# ---------------------------------------------------------------------------------------------- with the real service

@needs_hyperframes
def test_the_same_page_renders_the_same_on_both_machines(zoro, comfy, tmp_path, monkeypatch, capsys):
    spy = Spy(monkeypatch)
    source = project(tmp_path / "film", s=2)
    here = run(motion.render_project(source, tmp_path / "here.mp4", review=False, work_dir=tmp_path / "w1"))
    there = run(with_machine(zoro_machine(zoro), motion.render_project(source, tmp_path / "there.mp4", review=False,
                                                                        work_dir=tmp_path / "w2")))
    # without a machine the render never asks for one (motion.remote_render); with Zoro, it went there
    assert len(spy.said) == 1 and spy.said[0] and spy.said[0].startswith("Rendered on Zoro"), spy.said
    assert (here["width"], here["height"]) == (there["width"], there["height"]) == (320, 180)
    assert abs(here["seconds"] - there["seconds"]) < 0.05
    a, b = frames_of(here["files"][0]), frames_of(there["files"][0])
    assert len(a) == len(b) == 60 and a == b, "the frames differ between the machines"
    assert not any(zoro["work"].iterdir()), "the service keeps nothing once the studio has its result"
    assert TOKEN not in capsys.readouterr().out + zoro["log"].read_text(encoding="utf-8")


@needs_hyperframes
def test_an_export_and_a_scene_again_go_as_ordinary_renders(zoro, comfy, tmp_path, monkeypatch):
    """A span (one scene made again) and a WebM go over and come back checked."""
    spy = Spy(monkeypatch)
    source = project(tmp_path / "film", s=2)
    span = run(with_machine(zoro_machine(zoro), motion.render_project(source, tmp_path / "span.mp4", review=False,
                                                                       work_dir=tmp_path / "w", span=(0.5, 1.5))))
    webm = run(with_machine(zoro_machine(zoro), motion.render_project(source, tmp_path / "alpha.webm", fmt="webm", review=False,
                                                                       work_dir=tmp_path / "w")))
    assert all(s and s.startswith("Rendered on Zoro") for s in spy.said), spy.said
    assert abs(span["seconds"] - 1.0) < 0.1 and webm["files"][0].suffix == ".webm"


@needs_hyperframes
def test_a_busy_comfyui_keeps_the_render_on_lufi(zoro, comfy, tmp_path, monkeypatch):
    spy = Spy(monkeypatch)
    comfy.running = [["1", "prompt", {}]]
    try:
        machine = zoro_machine(zoro)
        assert run(machine.ready(fresh=True)) is False
        made = run(with_machine(machine, motion.render_project(project(tmp_path / "f"), tmp_path / "x.mp4", review=False,
                                                               work_dir=tmp_path / "w")))
        assert spy.said == [None] and made["files"][0].is_file()
        render_machines._health.clear()   # asked again: the service itself refuses while ComfyUI has work
        source, approved = staged(tmp_path)
        zip_path = tmp_path / "r.zip"
        render_wire.pack(source, zip_path, {"fps": 30}, approved, None, render_wire.expected(
            render_wire.clean_fields({}), *motion.root_size(source)))
        with pytest.raises(render_machines.RemoteError, match="409"):
            run(machine.submit(zip_path, new_rid()))
    finally:
        comfy.running = []
    assert run(zoro_machine(zoro).ready(fresh=True)) is True


def test_the_balancer_marks_zoro_busy_while_it_runs_a_comfyui_job():
    class Db:
        def all(self, sql, params=()):
            return [{"id": 7, "base_url": "http://100.64.0.7:8188"}, {"id": 8, "base_url": "http://10.0.0.9:8188"}]

    class Router:
        def __init__(self, running):
            self.running = running

        def busy(self, key_id):
            return len(self.running.get(key_id, ()))
    url = "http://100.64.0.7:8790"
    assert render_machines.balancer_busy(Db(), Router({7: {"job"}}), url) is True
    assert render_machines.balancer_busy(Db(), Router({8: {"job"}}), url) is False   # another ComfyUI machine
    assert render_machines.balancer_busy(Db(), Router({}), url) is False


@needs_hyperframes
def test_zoro_down_means_the_render_runs_on_lufi(tmp_path, monkeypatch, capsys):
    spy = Spy(monkeypatch)
    down = render_machines.Machine("http://127.0.0.1:{}".format(DEAD_PORT), TOKEN, lambda: True)
    made = run(with_machine(down, motion.render_project(project(tmp_path / "f"), tmp_path / "x.mp4", review=False,
                                                        work_dir=tmp_path / "w")))
    assert spy.said == [None] and made["files"][0].is_file() and made["width"] == 320
    assert TOKEN not in capsys.readouterr().out


@needs_hyperframes
def test_a_failure_there_renders_here(zoro, comfy, tmp_path, monkeypatch, capsys):
    """The service took it and failed (its result not what was asked): the studio renders it itself."""
    spy = Spy(monkeypatch)
    monkeypatch.setattr(render_wire, "check_result", lambda *a: (_ for _ in ()).throw(render_wire.WireError("not as asked")))
    made = run(with_machine(zoro_machine(zoro), motion.render_project(project(tmp_path / "f"), tmp_path / "x.mp4",
                                                                       review=False, work_dir=tmp_path / "w")))
    assert spy.said == [None] and made["files"][0].is_file()
    said = capsys.readouterr().out
    assert "Render machine Zoro" in said and "rendering it here" in said and TOKEN not in said
    assert not any(zoro["work"].iterdir())


@needs_hyperframes
def test_a_cancel_cleans_up_on_both_machines(zoro, comfy, tmp_path, monkeypatch):
    submitted = []
    real = render_machines.Machine.submit

    async def submit(self, zip_path, rid):
        await real(self, zip_path, rid)
        submitted.append(rid)
        return rid
    monkeypatch.setattr(render_machines.Machine, "submit", submit)
    work = tmp_path / "w"

    async def go():
        task = asyncio.ensure_future(with_machine(zoro_machine(zoro), motion.render_project(
            project(tmp_path / "long", w=1280, h=720, s=20), tmp_path / "long.mp4", review=False, work_dir=work)))
        until = time.monotonic() + 240
        while not submitted and time.monotonic() < until and not task.done():
            await asyncio.sleep(0.1)
        assert submitted, "it never went to the render machine"
        await asyncio.sleep(3)   # rendering there now
        assert any(zoro["work"].iterdir())
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    run(go())
    until = time.time() + 30
    while any(zoro["work"].iterdir()) and time.time() < until:
        time.sleep(0.2)
    assert not any(zoro["work"].iterdir()), "the cancelled render's files are still there"
    machine = zoro_machine(zoro)
    with pytest.raises(render_machines.RemoteError, match="404"):
        run(machine.status(submitted[0]))
    assert not (tmp_path / "long.mp4").exists() and not list(work.iterdir()), "the studio's side left files"
    assert run(machine.health(fresh=True))["rendering"] is False


def test_webgpu_stays_on_lufi(tmp_path, monkeypatch):
    """A render of a project that draws with the graphics card never goes to the render machine."""
    asked = []

    async def offload(*args):
        asked.append(args)
        return "Rendered on Zoro"
    monkeypatch.setattr(render_machines, "offload", offload)
    monkeypatch.setattr(motion, "wants_gpu", lambda project: True)

    async def ready(node=""):
        return True, "test adapter"
    monkeypatch.setattr(motion, "gpu_ready", ready)
    ran = []

    class Done:
        pid, returncode = 0, 0

        async def communicate(self):
            return b"", b""

    async def exec_(*command, **kw):
        ran.append(command)
        return Done()
    monkeypatch.setattr(motion.asyncio, "create_subprocess_exec", exec_)
    monkeypatch.setattr(hfqueue, "bind", lambda pid: type("Tied", (), {"close": lambda self: None})())   # no real process
    monkeypatch.setattr(motion, "offline_check", lambda project: None)
    folder = project(tmp_path / "gpu")
    command = ["node", "cli", "render", str(folder), "--output", str(tmp_path / "x.mp4"), "--fps", "30", "--quiet"]
    run(with_machine(render_machines.Machine("http://127.0.0.1:1", TOKEN), motion._run(command, tmp_path, remote={"approved": set()})))
    assert not asked and ran and "--browser-gpu" in ran[0]
    # ...and the edit lane offers the second machine only ordinary renders
    may = __import__("scene.jobs", fromlist=["JobManager"]).JobManager._machine_may_make
    assert may({"workflow": "edit/html", "settings": json.dumps({"project_dir": "p", "format": "mp4"})})
    assert not may({"workflow": "edit/html", "settings": json.dumps({"project_dir": "p", "format": "mp4", "frames": [1]})})
    assert not may({"workflow": "edit/html", "settings": json.dumps({"html": "<p>", "format": "mp4"})})
    assert may({"workflow": "edit/export", "settings": json.dumps({"format": "mov"})})
    assert not may({"workflow": "edit/export", "settings": json.dumps({"format": "frames"})})
    assert not may({"workflow": "edit/grade", "settings": "{}"})


@pytest.mark.skipif(sys.platform != "win32", reason="Job Objects are Windows'")
def test_the_services_steps_run_below_normal_priority(monkeypatch):
    import ctypes
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(hfqueue, "BELOW_NORMAL", True)
    tied = hfqueue.bind(child.pid)
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, child.pid)
        assert kernel.GetPriorityClass(ctypes.c_void_p(handle)) == 0x4000
        kernel.CloseHandle(ctypes.c_void_p(handle))
    finally:
        tied.close()   # the Job Object ends it
        child.wait(15)
    assert child.returncode is not None


# ---------------------------------------------------------------------------------------------- the console's setting

def test_the_console_adds_tests_and_switches_the_render_machine_with_the_token_kept_sealed(client):
    from test_api import ADMIN, console
    client.post("/api/auth/register", json=ADMIN)
    desk = console(client)
    db = client.app.state.db
    assert desk.get("/api/admin/render-machine").json() == {"name": "Zoro", "url": "", "on": False, "has_token": False,
                                                            "tailscale": False}
    assert desk.put("/api/admin/render-machine", json={"on": True}).status_code == 400   # nothing to switch on yet
    for wrong in ("http://8.8.8.8:8790", "https://100.64.0.5:8790", "http://100.64.0.5", "http://100.64.0.5:8790/x"):
        assert desk.put("/api/admin/render-machine", json={"url": wrong}).status_code == 400
    assert desk.put("/api/admin/render-machine", json={"token": "short"}).status_code == 400
    # a Tailscale address (100.64.0.0/10, also a carrier's) only once the admin says it is Tailscale's
    assert desk.put("/api/admin/render-machine", json={"url": "http://100.64.0.5:8790"}).status_code == 400
    on_tailscale = desk.put("/api/admin/render-machine", json={"url": "http://100.64.0.5:8790", "tailscale": True})
    assert on_tailscale.status_code == 200 and on_tailscale.json()["tailscale"] is True
    assert desk.put("/api/admin/render-machine", json={"tailscale": False}).status_code == 400   # its address no longer passes
    assert desk.put("/api/admin/render-machine", json={"url": "", "tailscale": False}).status_code == 200
    from scene import staff
    assert "render-machine" in staff.ADMIN_ONLY and not staff.may("support", "/api/admin/render-machine", "GET")
    saved = desk.put("/api/admin/render-machine", json={"url": "http://127.0.0.1:{}".format(DEAD_PORT), "token": TOKEN}).json()
    assert saved == {"name": "Zoro", "url": "http://127.0.0.1:{}".format(DEAD_PORT), "on": False, "has_token": True,
                     "tailscale": False}
    stored = db.setting(render_machines.SETTING)
    assert TOKEN not in stored and render_machines.secret(db) == TOKEN   # sealed with the secret key, read back whole
    assert desk.put("/api/admin/render-machine", json={"on": True}).json()["on"] is True
    tested = desk.post("/api/admin/render-machine/test", json={})
    assert tested.status_code == 502 and TOKEN not in tested.text
    assert desk.put("/api/admin/render-machine", json={"on": False}).json()["on"] is False
    everything = json.dumps(db.all("SELECT * FROM audit_log")) + json.dumps(desk.get("/api/admin/render-machine").json())
    assert "Changed the render machine" in everything and TOKEN not in everything
    assert client.get("/api/admin/render-machine").status_code in (401, 403, 404)   # the studio's own site: not there


def test_the_edit_lane_starts_a_second_render_with_zoro_only_when_it_is_on_and_lufi_is_busy(client, monkeypatch):
    """LUFI first: the oldest edit starts here. While it runs, a waiting ordinary render starts with Zoro (in a task
    of its own that knows its machine), only when Zoro is switched on and usable; an edit that isn't a render never
    goes; off (the default), nothing is asked of Zoro at all."""
    from test_api import ADMIN
    client.post("/api/auth/register", json=ADMIN)
    manager, db = client.app.state.jobs, client.app.state.db
    user = db.one("SELECT id FROM users ORDER BY id LIMIT 1")["id"]
    started, gate, asked = [], threading.Event(), []
    zoro = render_machines.Machine("http://127.0.0.1:1", TOKEN)

    async def start(job, server, local=False, problem=""):
        started.append((job["id"], render_machines.MACHINE.get()))
        while not gate.is_set():
            await asyncio.sleep(0.05)
        await db.arun("UPDATE jobs SET status = 'done' WHERE id = ?", (job["id"],))
    monkeypatch.setattr(manager, "_start", start)

    async def usable(*args):
        asked.append(args)
        return zoro
    monkeypatch.setattr(render_machines, "usable", usable)

    def queue(job_id, workflow, settings, at):
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) VALUES (?, ?, ?, ?, 'edit', ?, "
               "'queued', ?)", (job_id, user, job_id, workflow, json.dumps(settings), at))

    def wait_for(test, seconds=10):
        until = time.time() + seconds
        while not test() and time.time() < until:
            time.sleep(0.05)
        return test()
    now = time.time()
    queue("j-grade", "edit/grade", {}, now - 30)
    queue("j-grade2", "edit/grade", {}, now - 20)
    queue("j-film", "edit/html", {"project_dir": "p", "format": "mp4"}, now - 10)
    manager._wake()
    assert wait_for(lambda: started == [("j-grade", None)])
    time.sleep(1.5)
    assert started == [("j-grade", None)] and not asked, "off: nothing went to Zoro, nothing asked of it"
    db.set_setting(render_machines.SETTING, json.dumps({"url": "http://127.0.0.1:1", "token": "x", "on": True}))
    manager._wake()
    assert wait_for(lambda: len(started) == 2), started
    assert started[1] == ("j-film", zoro) and asked, "on: the waiting film went to Zoro, past the edit it can't make"
    gate.set()
    assert wait_for(lambda: [j for j, _ in started] == ["j-grade", "j-film", "j-grade2"])
    assert started[2][1] is None
    assert wait_for(lambda: manager.edit_slots == {"here": None, "machine": None})



# ---------------------------------------------------------------------------------------------- the review's findings

def test_every_page_is_sealed_by_the_service_whatever_the_request_says(tmp_path, monkeypatch):
    """The reviewer's probe: a request that drops `sealed` still renders pages that carry the policy; a page that can't
    be sealed is refused."""
    monkeypatch.setattr(motion, "node_path", lambda node="": None)   # no render: only what was taken in is looked at
    folder, approved = staged(tmp_path)
    (folder / "compositions").mkdir()
    (folder / "compositions" / "scene.html").write_text("<div>a scene</div>", encoding="utf-8")

    def unseal(request, entries):
        for f in request["files"]:
            f.pop("sealed", None)

    def not_utf8(request, entries):
        unseal(request, entries)
        raw = b"<html><head></head><body>\xff\xfe</body></html>"
        entries["project/compositions/scene.html"] = raw
        f = next(f for f in request["files"] if f["path"] == "compositions/scene.html")
        f.update(sha256=render_wire.digest_bytes(raw), size=len(raw))

    async def go():
        async with asgi(tmp_path / "a") as studio:
            answer = await post(studio, zipped(folder, approved, change=unseal))
            assert answer.status_code == 202, answer.text
            await asyncio.sleep(0.5)
            pages = [p for p in (tmp_path / "a" / "work").rglob("*.html") if "lib" not in p.parts]
            assert len(pages) == 2 and all(p.read_text(encoding="utf-8").count(motion.SEAL) == 1 for p in pages)
            await delete(studio, answer.json()["id"])
            refused = await post(studio, zipped(folder, approved, change=not_utf8))
            assert refused.status_code == 422 and "can't be sealed" in refused.json()["error"], refused.text
    run(go())


def test_an_upload_longer_than_the_time_window_is_still_taken(tmp_path, monkeypatch):
    monkeypatch.setattr(render_wire, "SKEW", 2)
    folder, approved = staged(tmp_path)
    body, rid = zipped(folder, approved), new_rid()
    headers = signed_for(rid, body)

    async def go():
        async with asgi(tmp_path / "a") as studio:
            async def slowly():
                yield body[:1000]
                await asyncio.sleep(4)   # longer than SKEW: its time was checked before the body
                yield body[1000:]
            answer = await studio.post("/v1/renders/" + rid, content=slowly(), headers={**headers, "Content-Length": str(len(body))})
            assert answer.status_code == 202, answer.text
            await delete(studio, rid)
            stale = signed_for(new_rid(), body, now=time.time() - 10)   # but a request that starts stale is refused
            assert (await post(studio, body, headers=stale)).status_code == 401
    run(go())


def test_a_forged_trickle_cannot_hold_the_service(tmp_path, monkeypatch):
    """A sender with a forged signature that trickles its body is cut off within the upload limits, and the next real
    request is taken; nothing it sent is kept."""
    monkeypatch.setattr(render_wire, "UPLOAD_GRACE", 1)
    monkeypatch.setattr(render_wire, "UPLOAD_IDLE", 1)
    folder, approved = staged(tmp_path)
    body = zipped(folder, approved)
    forged = {"X-Scene-Time": str(int(time.time())), "X-Scene-Nonce": "0" * 32, "X-Scene-Signature": "f" * 64}

    async def go():
        async with asgi(tmp_path / "a") as studio:
            async def trickle():
                yield body[:100]
                await asyncio.sleep(30)
                yield body[100:]
            started = time.monotonic()
            held = asyncio.ensure_future(studio.post("/v1/renders/" + new_rid(), content=trickle(),
                                                     headers={**forged, "Content-Length": str(len(body))}))
            await asyncio.sleep(0.3)
            assert (await post(studio, body)).status_code == 409   # busy while it is taken in...
            answer = await held
            assert answer.status_code == 408 and time.monotonic() - started < 5, answer.text
            assert not any((tmp_path / "a" / "work").iterdir())
            taken = await post(studio, body)                        # ...and free again at once
            assert taken.status_code == 202, taken.text
            await delete(studio, taken.json()["id"])
    run(go())


def test_more_refusals_of_the_service(tmp_path, monkeypatch):
    """A link, a duplicate or case-clashing entry, a size that isn't the listed one, an installed file this machine
    lacks, a body too big, a busy service, and a cancel that comes before its request."""
    import stat as stat_
    from zoro.render_service import service as svc
    folder, approved = staged(tmp_path)

    def raw_zip(build):
        data = io.BytesIO()
        with zipfile.ZipFile(zipped_path(folder, approved)) as z, zipfile.ZipFile(data, "w") as out:
            build(z, out)
        return data.getvalue()

    def with_link(z, out):
        for i in z.infolist():
            if i.filename == "project/index.html":
                info = zipfile.ZipInfo(i.filename)
                info.external_attr = (stat_.S_IFLNK | 0o777) << 16
                out.writestr(info, z.read(i))
            else:
                out.writestr(i, z.read(i))

    def with_duplicate(z, out):
        for i in z.infolist():
            out.writestr(i, z.read(i))
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out.writestr("project/index.html", z.read("project/index.html"))

    def case_clash(request, entries):
        entries["project/INDEX.html"] = entries["project/index.html"]
        f = dict(next(f for f in request["files"] if f["path"] == "index.html"), path="INDEX.html")
        request["files"].append(f)

    def wrong_size(request, entries):
        next(f for f in request["files"] if f["path"] == "index.html")["size"] += 1

    def unknown_installed(request, entries):
        request["files"].append({"path": "lib/missing.js", "sha256": "a" * 64, "size": 3, "installed": True})

    async def go():
        async with asgi(tmp_path / "a") as studio:
            for body, said in ((raw_zip(with_link), "link"), (raw_zip(with_duplicate), "once"),
                               (zipped(folder, approved, change=case_clash), "twice"),
                               (zipped(folder, approved, change=wrong_size), "size"),
                               (zipped(folder, approved, change=unknown_installed), "doesn't have")):
                answer = await post(studio, body)
                assert answer.status_code == 422 and said in answer.json()["error"], (said, answer.text)
            monkeypatch.setattr(svc, "ZIP_MOST", 100)
            assert (await post(studio, zipped(folder, approved))).status_code == 413
            monkeypatch.undo()
            rid = new_rid()   # cancelled before it came (its answer was lost): it never starts
            assert (await delete(studio, rid)).status_code == 200
            assert (await post(studio, zipped(folder, approved), rid=rid)).status_code == 409

            async def rendering(*args, **kwargs):
                await asyncio.sleep(30)
            monkeypatch.setattr(motion, "_run", rendering)
            first = await post(studio, zipped(folder, approved))
            assert first.status_code == 202
            busy = await post(studio, zipped(folder, approved))
            assert busy.status_code == 409 and "busy" in busy.json()["error"]
            await delete(studio, first.json()["id"])
            assert not any((tmp_path / "a" / "work").iterdir())
    run(go())


def zipped_path(folder, approved):
    target = folder.parent / (folder.name + "-raw.zip")
    render_wire.pack(folder, target, {"fps": 30}, approved, None,
                     render_wire.expected(render_wire.clean_fields({"fps": 30}), *motion.root_size(folder)))
    return target


@pytest.mark.parametrize("raw, said", [
    ({"bind": "0.0.0.0"}, "bind"), ({"bind": "8.8.8.8"}, "bind"), ({"bind": "100.100.1.1"}, "bind"),
    ({"allow": ["8.8.8.8"]}, "allow"), ({"allow": ["100.100.1.2"]}, "allow"), ({"allow": []}, "allow"),
    ({"work_dir": "C:/" + "w" * 80}, "work_dir"), ({"comfy_url": "http://10.0.0.5:8188"}, "comfy_url"),
    ({"extra": 1}, "unknown")])
def test_the_service_refuses_a_setting_off_the_local_network(tmp_path, raw, said):
    from zoro.render_service import service as svc
    base = {"bind": "192.168.1.20", "allow": ["192.168.1.10"], "token_file": "C:/SceneRender/token.txt",
            "work_dir": "C:/SceneRender/work"}
    (tmp_path / "c.json").write_text(json.dumps({**base, **raw}), encoding="utf-8")
    with pytest.raises(ValueError, match=said):
        svc.load_config(tmp_path / "c.json")
    ok = dict(base, bind="100.100.1.1", allow=["100.100.1.2"], tailscale=True)
    (tmp_path / "ok.json").write_text(json.dumps(ok), encoding="utf-8")
    assert svc.load_config(tmp_path / "ok.json")["bind"] == "100.100.1.1"   # Tailscale's, said so


class _Stream(httpx.AsyncByteStream):
    def __init__(self, body, slow):
        self.body, self.slow = body, slow

    async def __aiter__(self):
        for at in range(0, len(self.body), 4096):
            if self.slow:
                await asyncio.sleep(self.slow)
            yield self.body[at:at + 4096]


def _result_server(body, said=None, signature=None, length=True, slow=0.0, rid=None):
    """A stand-in render service that serves one result: its length said or not, slowly or not, signed as given."""
    def answer(request):
        digest = render_wire.digest_bytes(body) if said is None else said
        headers = {"X-Scene-Result": digest,
                   "X-Scene-Result-Signature": signature or render_wire.result_signature(TOKEN, rid, digest)}
        if length:
            headers["Content-Length"] = str(len(body))
        return httpx.Response(200, headers=headers, stream=_Stream(body, slow))
    return httpx.MockTransport(answer)


def test_the_studio_caps_checks_and_times_a_result(tmp_path):
    rid, body = new_rid(), os.urandom(50_000)

    def fetch(transport, most=100_000, seconds=30):
        machine = render_machines.Machine("http://127.0.0.1:1", TOKEN, transport=transport)
        return run(machine.fetch(rid, tmp_path / "r.mp4", most, seconds))
    fetch(_result_server(body, rid=rid))
    assert (tmp_path / "r.mp4").read_bytes() == body
    with pytest.raises(render_machines.RemoteError, match="bigger"):        # said bigger than it may be
        fetch(_result_server(body, rid=rid), most=10_000)
    with pytest.raises(render_machines.RemoteError, match="bigger"):        # not said, and bigger as it comes
        fetch(_result_server(body, rid=rid, length=False), most=10_000)
    with pytest.raises(render_machines.RemoteError, match="longer"):        # too slow in all
        fetch(_result_server(body, rid=rid, slow=0.2), seconds=1)
    with pytest.raises(render_machines.RemoteError, match="signature"):     # signed with another token
        fetch(_result_server(body, rid=rid, signature=render_wire.result_signature(render_wire.new_token(), rid, "x" * 64)))
    with pytest.raises(render_machines.RemoteError, match="SHA-256"):       # its digest isn't its bytes'
        fetch(_result_server(body, rid=rid, said="0" * 64, signature=render_wire.result_signature(TOKEN, rid, "0" * 64)))
    fields = render_wire.clean_fields({"fps": 30})
    assert render_wire.result_most(render_wire.expected(fields, 320, 180, 1), fields) < 70 * 1024 ** 2
    assert render_wire.result_most(render_wire.expected(fields, 3840, 2160, 180), fields) == render_wire.RESULT_MOST


@needs_hyperframes
def test_a_result_too_big_renders_here(zoro, comfy, tmp_path, monkeypatch):
    spy = Spy(monkeypatch)
    monkeypatch.setattr(render_wire, "result_most", lambda expect, fields: 100)
    made = run(with_machine(zoro_machine(zoro), motion.render_project(project(tmp_path / "f"), tmp_path / "x.mp4",
                                                                       review=False, work_dir=tmp_path / "w")))
    assert spy.said == [None] and made["files"][0].is_file() and made["width"] == 320
    assert not list(tmp_path.glob("x.mp4.from-*"))
    assert not any(zoro["work"].iterdir())


@needs_hyperframes
def test_a_lost_answer_never_renders_twice(zoro, comfy, tmp_path, monkeypatch):
    """Zoro took the render but its answer never came (a timeout): the studio renders it here and Zoro's copy is
    cancelled, by the id the studio chose."""
    spy = Spy(monkeypatch)
    real = render_machines.Machine.submit
    sent = []

    async def lost(self, zip_path, rid):
        await real(self, zip_path, rid)
        sent.append(rid)
        raise httpx.ReadTimeout("the answer never came")
    monkeypatch.setattr(render_machines.Machine, "submit", lost)
    made = run(with_machine(zoro_machine(zoro), motion.render_project(project(tmp_path / "f", s=4), tmp_path / "x.mp4",
                                                                       review=False, work_dir=tmp_path / "w")))
    assert sent and spy.said == [None] and made["files"][0].is_file()
    machine = zoro_machine(zoro)
    with pytest.raises(render_machines.RemoteError, match="404"):
        run(machine.status(sent[0]))
    assert run(machine.health(fresh=True))["rendering"] is False and not any(zoro["work"].iterdir())


def test_the_fallback_takes_this_machines_one_render_lock(tmp_path, monkeypatch):
    held = []

    async def offload(*args):
        return None   # Zoro said no: rendered here

    class Done:
        pid, returncode = 0, 0

        async def communicate(self):
            return b"", b""

    async def exec_(*command, **kw):
        held.append(motion._one_at_a_time.locked())
        return Done()
    monkeypatch.setattr(render_machines, "offload", offload)
    monkeypatch.setattr(motion.asyncio, "create_subprocess_exec", exec_)
    monkeypatch.setattr(motion, "offline_check", lambda project: None)
    monkeypatch.setattr(hfqueue, "bind", lambda pid: type("Tied", (), {"close": lambda self: None})())
    folder = project(tmp_path / "p")
    command = ["node", "cli", "render", str(folder), "--output", str(tmp_path / "x.mp4"), "--fps", "30", "--quiet"]
    run(with_machine(render_machines.Machine("http://127.0.0.1:1", TOKEN), motion._run(command, tmp_path, remote={"approved": set()})))
    assert held == [True]


@pytest.mark.skipif(sys.platform != "win32", reason="icacls is Windows'")
def test_a_token_is_made_only_into_a_locked_down_file(tmp_path, monkeypatch, capsys):
    from zoro.render_service import service as svc
    config = {"token_file": tmp_path / "t" / "token.txt"}
    assert svc.new_token(config) == 0
    said = capsys.readouterr().out
    token = (tmp_path / "t" / "token.txt").read_text(encoding="ascii")
    assert token in said and "(I)" not in subprocess.run(["icacls", str(tmp_path / "t" / "token.txt")], capture_output=True,
                                                         text=True).stdout
    real = subprocess.run

    def failing(args, **kw):
        if args[0] == "icacls" and "/inheritance:r" in args:
            return subprocess.CompletedProcess(args, 5, "", "denied")
        return real(args, **kw)
    monkeypatch.setattr(svc.subprocess, "run", failing)
    assert svc.new_token(config) == 1
    said = capsys.readouterr().out
    assert "No token was made" in said and not (tmp_path / "t" / "token.txt").exists()
    import re
    assert not re.search(r"[A-Za-z0-9_-]{43}", said)   # no token shown
    subprocess.run(["icacls", str(tmp_path / "t"), "/reset", "/T"], capture_output=True)

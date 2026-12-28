"""One queue for every HyperFrames step on the machine (hfqueue.py, held in motion._run): an OS lock on one file that is
never deleted. Two processes never run a step at once, a killed holder lets go at once, a cancel lets go, readers never
hold anyone up, older copies' files are tidied, a waiter gives up after its limit."""

import asyncio
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from scene import hfqueue, library, motion

BACKEND = Path(__file__).resolve().parents[1]
ready = motion.status()["ready"]
fetched = (library.REGISTRY_DIR / "registry.json").is_file()

STEP = textwrap.dedent("""
    import asyncio, sys
    sys.path.insert(0, {backend!r})
    from scene import motion
    async def main():
        for _ in range({count}):
            await motion._run([sys.executable, "-c", "import time; time.sleep({seconds})"], ".")
    asyncio.run(main())
""")


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENE_HF_QUEUE_DIR", str(tmp_path / "queue"))
    monkeypatch.setenv("SCENE_HF_QUEUE_LOG", str(tmp_path / "queue.log"))
    return tmp_path


def _spans(log):
    """[(pid, start, end)] of every step in the log."""
    starts, spans = {}, []
    for line in Path(log).read_text(encoding="utf-8").splitlines():
        event, pid, at = line.split()[:3]
        if event == "start":
            starts[pid] = float(at)
        else:
            spans.append((pid, starts.pop(pid), float(at)))
    return sorted(spans, key=lambda s: s[1])


def _child(code, env):
    return subprocess.Popen([sys.executable, "-c", code], env=env, cwd=str(BACKEND))


def test_two_processes_never_run_a_step_at_once(queue):
    env = dict(os.environ)
    children = [_child(STEP.format(backend=str(BACKEND), count=3, seconds=0.4), env) for _ in range(2)]
    for child in children:
        assert child.wait(timeout=120) == 0
    spans = _spans(queue / "queue.log")
    assert len(spans) == 6 and len({pid for pid, _, _ in spans}) == 2
    for (_, _, end), (_, start, _) in zip(spans, spans[1:]):
        assert start >= end, "two HyperFrames steps overlapped"
    assert hfqueue.status()["running"] is None
    assert (queue / "queue" / hfqueue.LOCK).is_file()   # never deleted


def _holder(queue, seconds=600):
    holder = _child(STEP.format(backend=str(BACKEND), count=1, seconds=seconds), dict(os.environ))
    for _ in range(200):
        if hfqueue.status()["running"]:
            break
        time.sleep(0.1)
    return holder


def _kill(holder, owner):
    # outright (on Windows a venv's python.exe is a launcher: its interpreter is another pid)
    for pid in {holder.pid, (owner or {}).get("pid")} - {None}:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)] if sys.platform == "win32" else ["kill", "-9", str(pid)],
                       capture_output=True)
    holder.wait()


def test_a_killed_holder_lets_go_at_once(queue):
    holder = _holder(queue)
    owner = hfqueue.status()["running"]
    try:
        assert owner and owner["pid"] != os.getpid()
    finally:
        _kill(holder, owner)
    started = time.time()
    asyncio.run(motion._run([sys.executable, "-c", "pass"], "."))   # the system let go of the dead holder's lock
    assert time.time() - started < 3


def test_a_cancelled_step_lets_go_and_a_cancelled_waiter_holds_nothing(queue):
    async def main():
        running = asyncio.ensure_future(motion._run([sys.executable, "-c", "import time; time.sleep(30)"], "."))
        await asyncio.sleep(1.5)
        assert hfqueue.status()["running"]["pid"] == os.getpid()
        waiting = asyncio.ensure_future(motion._run([sys.executable, "-c", "pass"], "."))
        await asyncio.sleep(0.6)
        assert not waiting.done()
        waiting.cancel()
        running.cancel()
        for task in (running, waiting):
            with pytest.raises(asyncio.CancelledError):
                await task
        assert hfqueue.status()["running"] is None
        started = time.monotonic()
        await motion._run([sys.executable, "-c", "pass"], ".")
        assert time.monotonic() - started < 3
    asyncio.run(main())


def test_readers_of_the_holders_note_and_of_the_lock_never_hold_anyone_up(queue):
    """A reader opening holder.json and hf.lock as fast as it can (Python opens files without FILE_SHARE_DELETE: with
    the old turn.json that blocked deletes, WinError 32): the steps of two processes still take turns, none fails."""
    import threading
    stop = threading.Event()
    reads = [0]

    def hammer():
        base = queue / "queue"
        while not stop.is_set():
            for name in (hfqueue.INFO, hfqueue.LOCK):
                try:
                    with open(base / name, "rb") as f:
                        f.read()
                    reads[0] += 1
                except OSError:
                    pass
    (queue / "queue").mkdir(parents=True, exist_ok=True)
    reader = threading.Thread(target=hammer, daemon=True)
    reader.start()
    try:
        children = [_child(STEP.format(backend=str(BACKEND), count=4, seconds=0.2), dict(os.environ)) for _ in range(2)]
        for child in children:
            assert child.wait(timeout=120) == 0
    finally:
        stop.set()
        reader.join()
    spans = _spans(queue / "queue.log")
    assert len(spans) == 8 and reads[0] > 100
    for (_, _, end), (_, start, _) in zip(spans, spans[1:]):
        assert start >= end


def test_files_of_older_copies_are_tidied_and_a_live_ones_turn_is_waited_for(queue):
    base = queue / "queue"
    (base / "tickets").mkdir(parents=True)
    (base / "turn.json").write_text('{"pid": 999999, "started": 1, "since": 1}', encoding="utf-8")
    (base / "tickets" / "0001-999999-x.json").write_text('{"pid": 999999, "started": 1}', encoding="utf-8")
    (base / "stale-x.json").write_text("{}", encoding="utf-8")
    asyncio.run(motion._run([sys.executable, "-c", "pass"], "."))
    assert not (base / "turn.json").exists() and not list(base.glob("stale-*")) and not list((base / "tickets").glob("*"))

    async def main():   # an older copy's live turn (this process stands in for it): the new turn waits until it's gone
        (base / "turn.json").write_text(json.dumps(hfqueue._me("old copy")), encoding="utf-8")
        step = asyncio.ensure_future(motion._run([sys.executable, "-c", "pass"], "."))
        await asyncio.sleep(1.0)
        assert not step.done()
        (base / "turn.json").unlink()
        await asyncio.wait_for(step, 10)
    asyncio.run(main())


def test_the_holders_note_says_when_the_turn_was_taken(queue):
    async def held():
        async with hfqueue.turn("held"):
            return json.loads((queue / "queue" / hfqueue.INFO).read_text(encoding="utf-8"))
    before = time.time()
    note = asyncio.run(held())
    assert note["since"] >= before and note["pid"] == os.getpid() and note["what"] == "held"


def test_a_queue_that_cant_be_opened_says_so(queue, monkeypatch):
    monkeypatch.setattr(hfqueue, "_Lock", lambda path: (_ for _ in ()).throw(PermissionError("denied")))

    async def step():
        async with hfqueue.turn("x"):
            return "ran"
    with pytest.raises(hfqueue.QueueBusy, match="can't be opened"):
        asyncio.run(step())


def test_a_waiter_gives_up_after_its_limit(queue, monkeypatch):
    holder = _holder(queue, seconds=30)
    owner = hfqueue.status()["running"]
    try:
        monkeypatch.setattr(hfqueue, "WAIT_MOST", 1)
        with pytest.raises(motion.MotionError, match="busy"):   # motion._run says the queue's words
            asyncio.run(motion._run([sys.executable, "-c", "pass"], "."))
    finally:
        _kill(holder, owner)


@pytest.mark.skipif(sys.platform != "win32", reason="Job Objects are Windows'")
def test_a_steps_programs_end_with_its_turn(queue, tmp_path):
    """A step's program and what it starts after it was tied to the turn (as node starts Chrome) end when the step's job
    closes: nothing of a step goes on beside the next turn."""
    pid_file = tmp_path / "grandchild.txt"
    script = ("import subprocess, sys, time; time.sleep(1.5); "
              "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
              "open(sys.argv[1], 'w').write(str(g.pid)); time.sleep(60)")
    child = subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-I", "-c", script, str(pid_file)])
    job = hfqueue.bind(child.pid)    # at once, as motion._run does
    try:
        assert job.handle
        for _ in range(100):
            if pid_file.is_file() and pid_file.read_text():
                break
            time.sleep(0.1)
        grandchild = int(pid_file.read_text())
        assert hfqueue._started(grandchild) is not None
        job.close()
        assert child.wait(timeout=10) is not None
        for _ in range(50):
            if hfqueue._started(grandchild) is None:
                break
            time.sleep(0.1)
        assert hfqueue._started(grandchild) is None, "the program the step started is still running"
    finally:
        job.close()
        if child.poll() is None:
            child.kill()


@pytest.mark.skipif(not (ready and fetched), reason="HyperFrames is not installed here")
def test_two_processes_checking_and_rendering_at_once_take_turns(queue):
    """Two renders (each: HyperFrames' check, then its render) started together in two processes: their steps never
    overlap, and both make their video."""
    page = ('<!doctype html><html><head><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script></head>'
            '<body><div id="root" data-composition-id="main" data-start="0" data-width="320" data-height="180" data-duration="1" '
            'style="width:320px;height:180px;background:#123"><div id="t" class="clip" data-start="0" data-duration="1" '
            'data-track-index="1" style="color:#fff;font-size:40px">Hi</div></div><script>window.__timelines={};'
            'window.__timelines["main"]=gsap.timeline({paused:true}).from("#t",{opacity:0,duration:0.5},0);</script></body></html>')
    code = textwrap.dedent("""
        import asyncio, sys
        from pathlib import Path
        sys.path.insert(0, {backend!r})
        from scene import motion
        out = Path({out!r})
        (out / "src").mkdir(parents=True)
        (out / "src" / "index.html").write_text({page!r}, encoding="utf-8")
        asyncio.run(motion.render_project(out / "src", out / "film.mp4", review=False, work_dir=out / "w"))
    """)
    children = [_child(code.format(backend=str(BACKEND), out=str(queue / "r{}".format(n)), page=page), dict(os.environ)) for n in range(2)]
    for child in children:
        assert child.wait(timeout=600) == 0
    spans = _spans(queue / "queue.log")
    assert len(spans) >= 4   # a check and a render in each
    for (_, _, end), (_, start, _) in zip(spans, spans[1:]):
        assert start >= end
    assert all((queue / "r{}".format(n) / "film.mp4").is_file() for n in range(2))


def test_a_ticket_dropped_while_it_is_counted_is_not_waiting(queue, monkeypatch):
    """A waiting step drops its ticket when its turn comes; another counting the tickets at that moment found the file
    by its name and then not at all: it isn't waiting (once a FileNotFoundError failed the render, review 27 Dec)."""
    base = queue / "queue"
    ticket = hfqueue._ticket(base, "a step")
    read = hfqueue._read

    def gone_meanwhile(path):
        Path(path).unlink()   # its owner drops it between the folder's listing and the read
        return read(path)

    monkeypatch.setattr(hfqueue, "_read", gone_meanwhile)
    assert ticket.is_file() and hfqueue.others_waiting(base) == 0

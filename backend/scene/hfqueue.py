"""One queue for every HyperFrames step on this machine (render, check, snapshot, timeline...), shared by the live
studio and every test copy of it, so no two run at once: two at once clash ("Conversion failed" when one's check or
snapshot runs beside another's render and Windows Defender holds the frame files).

Every HyperFrames call goes through motion._run, which holds the machine's turn for the whole step (`turn()`): an
operating-system lock on byte 0 of one file, `hf.lock`, in a folder every copy on the machine shares,
%LOCALAPPDATA%\\scene\\hyperframes-queue (SCENE_HF_QUEUE_DIR names another; HyperFrames' own ~/.cache/hyperframes is
HyperFrames'). On Windows the lock is msvcrt.locking (LockFile) on that byte, elsewhere fcntl.flock. The file is never
deleted, so nothing can fail on a file another process has open (WinError 32), and the system releases the lock the
moment its handle closes or its process dies: there is nothing stale to find or clear. A waiter tries again with a
short, growing pause (no strict order: first come is mostly first served), and gives up with QueueBusy after
WAIT_MOST. A step that runs long is ended by its own time limit in motion._run, which gives the turn back; a cancelled
step lets go at once (the `finally` of `turn()`).

`holder.json` beside it says, best-effort, who holds the turn and since when, for the console and tests; it never takes
part in the locking, and reading it can never hold anyone up.

Fairness (Task 21 Part 5): the lock itself is not fair, and a batch of fifty renders would take it again the moment it let
go, ahead of anyone who waits with a pause. So a step that waits writes a ticket in `waiting/` (its process, the step,
since when) and takes it away once it has the turn, and a step of background work (a batch row: `polite`, or POLITE set
in its task) never tries the lock while a live ticket of an ordinary step is there: whoever waits gets the turn between
two rows. A ticket of a process that is gone is tidied away and never holds a batch up. Older copies of the studio (before 27 Dec 2026) kept a
turn.json and tickets/ here: while such a copy's turn.json names a live process the new turn waits for it too, and the
files of gone processes are tidied away best-effort.
"""

import asyncio
import contextlib
import contextvars
import json
import os
import sys
import time
import uuid
from pathlib import Path

POLL_FIRST, POLL_MOST = 0.05, 0.5   # seconds between tries, growing from the first to the most
WAIT_MOST = 3 * 3600                # seconds a step waits for its turn before it gives up
LOCK = "hf.lock"                    # the one lock file: never deleted
INFO = "holder.json"                # who holds the turn, best-effort
WAITING = "waiting"                 # a ticket per ordinary step waiting for its turn (fairness, see above)
# Background work (a batch row's steps): set in its own task, so every HyperFrames step it makes lets waiting steps go first.
POLITE = contextvars.ContextVar("hf_polite", default=False)
# A machine whose own work comes first (Zoro's render service, zoro/render_service/): every step's programs run at
# below-normal priority (set by the service at its start; the studio leaves it off).
BELOW_NORMAL = False


class QueueBusy(RuntimeError):
    pass


def folder():
    said = os.environ.get("SCENE_HF_QUEUE_DIR")
    if said:
        return Path(said)
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "scene" / "hyperframes-queue"


# ---------------------------------------------------------------------------------------------- is a process still there

def _started(pid):
    """When a process started (a number that differs between two processes that had the same pid), or None when no
    process has that pid now."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:   # 259: STILL_ACTIVE
                return None
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                return 0
            return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    try:
        return int(Path("/proc/{}/stat".format(int(pid))).read_text().rsplit(")", 1)[1].split()[19])
    except (OSError, IndexError, ValueError):
        return 0


def _alive(owner):
    """Whether the process that wrote this owner record still runs (the same process, not a later one with its pid)."""
    if not isinstance(owner, dict) or not isinstance(owner.get("pid"), int):
        return False
    now = _started(owner["pid"])
    return now is not None and (not owner.get("started") or not now or now == owner["started"])


ME = {"pid": os.getpid(), "started": None}


def _me(what):
    if ME["started"] is None or ME["pid"] != os.getpid():
        ME.update(pid=os.getpid(), started=_started(os.getpid()) or 0)
    return {"pid": ME["pid"], "started": ME["started"], "what": str(what)[:120], "since": time.time()}


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- the lock

class _Lock:
    """An open handle on hf.lock and the lock on its byte 0 (try() takes it if it is free, never waits)."""

    def __init__(self, path):
        self.fd = os.open(str(path), os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0))
        self.held = False

    def try_(self):
        try:
            if sys.platform == "win32":
                import msvcrt
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        self.held = True
        return True

    def close(self):
        """Lets go of the lock (if held) and the handle; closing alone would release it too."""
        try:
            if self.held:
                if sys.platform == "win32":
                    import msvcrt
                    os.lseek(self.fd, 0, os.SEEK_SET)
                    msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self.held = False
            try:
                os.close(self.fd)
            except OSError:
                pass


def _write_info(base, record):
    """holder.json, best-effort: a failure (a reader has it open, the disk) changes nothing."""
    try:
        with open(base / INFO, "w", encoding="utf-8") as f:
            f.write(json.dumps(record))
    except OSError:
        pass


def _older_turn(base):
    """A turn.json of an older copy of the studio whose process still runs (it knows only that file): wait for it too.
    Files of such copies whose processes are gone are tidied away, best-effort."""
    turn = base / "turn.json"
    owner = _read(turn) if turn.is_file() else None
    if owner is not None and _alive(owner):
        return True
    for old in ([turn] if turn.is_file() else []) + sorted(base.glob("stale-*.json")) + sorted((base / "tickets").glob("*.json")):
        record = _read(old)
        if record is None or not _alive(record):
            try:
                old.unlink()
            except OSError:
                pass
    return False


def _log(event, what):
    """A line for each step that starts or ends, when SCENE_HF_QUEUE_LOG names a file (the tests' proof of turns)."""
    log = os.environ.get("SCENE_HF_QUEUE_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write("{} {} {:.6f} {}\n".format(event, os.getpid(), time.time(), what))


def _ticket(base, what):
    """An ordinary step's ticket in waiting/ while it waits (best-effort: without one it only loses its edge over a batch)."""
    path = base / WAITING / "{}-{}.json".format(os.getpid(), uuid.uuid4().hex[:12])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_me(what)), encoding="utf-8")
        return path
    except OSError:
        return None


def _drop(path):
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass


def others_waiting(base=None):
    """How many ordinary steps wait for the turn now (live tickets). A ticket of a process that is gone, or one older
    than the longest wait, is tidied away and not counted."""
    base = Path(base) if base is not None else folder()
    count = 0
    for path in sorted((base / WAITING).glob("*.json")) if (base / WAITING).is_dir() else []:
        record = _read(path)
        if record is None or not _alive(record) or time.time() - float(record.get("since") or 0) > WAIT_MOST + 600:
            try:
                fresh = record is None and time.time() - path.stat().st_mtime < 5   # being written just now
            except OSError:   # dropped by its owner since the glob (its step got the turn): not waiting
                continue
            if fresh:
                count += 1
                continue
            _drop(path)
            continue
        count += 1
    return count


@contextlib.asynccontextmanager
async def turn(what="hyperframes", polite=None):
    """Wait for this machine's HyperFrames turn, hold it for the block, let go after (also when cancelled or failed).
    polite: background work (a batch row; POLITE by default): it waits while an ordinary step waits, so that step goes
    first. Raises QueueBusy when the turn doesn't come within WAIT_MOST, or when the lock file can't be opened."""
    polite = POLITE.get() if polite is None else polite
    base = folder()
    try:
        base.mkdir(parents=True, exist_ok=True)
        lock = _Lock(base / LOCK)
    except OSError as error:
        raise QueueBusy("HyperFrames' queue on this machine can't be opened ({}): {}".format(base, error))
    ticket = None if polite else _ticket(base, what)
    try:
        waited, pause = 0.0, POLL_FIRST
        while _older_turn(base) or (polite and others_waiting(base)) or not lock.try_():
            if waited > WAIT_MOST:
                raise QueueBusy("HyperFrames' queue on this machine has been busy for {:g} minutes: try again later."
                                .format(round(WAIT_MOST / 60, 1)))
            await asyncio.sleep(pause)
            waited += pause
            pause = min(POLL_MOST, pause * 1.5)
        _drop(ticket)
        ticket = None
        _write_info(base, dict(_me(what), since=time.time(), **({"polite": True} if polite else {})))
        _log("start", what)
        try:
            yield
        finally:
            _log("end", what)
            _write_info(base, {})
    finally:
        _drop(ticket)
        lock.close()


def status():
    """Who holds the turn: {"running": the holder's record or None, "waiting": how many ordinary steps wait (a batch's
    steps are not counted)}. Asked of the lock itself (a try that lets go at once), so it is right even when holder.json
    is out of date."""
    base = folder()
    if not (base / LOCK).is_file():
        return {"running": None, "waiting": None}
    try:
        probe = _Lock(base / LOCK)
    except OSError:
        return {"running": None, "waiting": None}
    try:
        free = probe.try_()
    finally:
        probe.close()
    return {"running": None if free else (_read(base / INFO) or {"pid": None}), "waiting": others_waiting(base)}


# ---------------------------------------------------------------------------------------------- the step's processes

class _Job:
    """On Windows, a Job Object that a step's program (HyperFrames' node) is put in, with everything it starts (Chrome,
    ffmpeg): when the job's handle closes (the step ends, or the studio's process dies) every process still in it is
    ended, so a render whose studio is gone never goes on beside the next turn. With BELOW_NORMAL, every process in it
    runs at below-normal priority. Elsewhere, nothing (stop() ends a process group; a niced service's children inherit
    its niceness)."""

    def __init__(self, pid):
        self.handle = None
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class Io(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", Io), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.OpenProcess.restype = wintypes.HANDLE
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return
        info = Extended()
        info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if BELOW_NORMAL:   # JOB_OBJECT_LIMIT_PRIORITY_CLASS: node, Chrome and ffmpeg all at BELOW_NORMAL_PRIORITY_CLASS
            info.Basic.LimitFlags |= 0x20
            info.Basic.PriorityClass = 0x4000
        process = kernel.OpenProcess(0x0101, False, int(pid))   # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        ok = bool(process) and kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and \
            kernel.AssignProcessToJobObject(job, process)
        if process:
            kernel.CloseHandle(process)
        if ok:
            self.handle, self._close = job, kernel.CloseHandle
        else:
            kernel.CloseHandle(job)

    def close(self):
        """Ends whatever of the step still runs, and lets the job go."""
        if self.handle:
            self._close(self.handle)
            self.handle = None


def bind(pid):
    """The step's program (by its pid), tied to the turn: see _Job. Close it (close()) when the step is over."""
    return _Job(pid)

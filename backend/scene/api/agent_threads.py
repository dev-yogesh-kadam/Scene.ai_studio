"""An agent tab's conversation with Claude: its thread (the Claude Code session it goes on in, kept in the run's
state), the session's row and story (sessions.py), compacting it, and forgetting it when the tab is deleted. Moved out
of api/workspace.py as it was; workspace imports these names back, so `workspace._thread` and the rest still work."""

import asyncio
import hashlib
import threading
import time

from fastapi import HTTPException

from .. import agent, claude, claude_accounts, claude_takeover, runs, sessions
from ..db import as_everyone, offload


def _said(reply):
    return hashlib.sha1(str(reply or "").encode("utf-8")).hexdigest()[:16]


def _thread_run(body):
    run = str(body.get("run") or "main")
    return run if runs.RUN.match(run) else None


def _hosted_claude(state):
    return (getattr(state.agent, "services", None) or {}).get("claude")


def _thread(state, user, project, body, model, system):
    """The thread of this conversation with Claude ({"id", "sent", "seen", "full", "system", "last", "size"}, see
    Agent.chat), or None for a model that does not keep one. A conversation is its run's (a tab of the agent panel),
    with one thread in each project whatever the Claude model, kept in the run's state so it goes on across days and
    restarts of the studio. A change of Claude model, or of the system prompt (a long skill came or went), goes on in
    the same session. Turns Claude's session did not answer are in "missed": they go to the session with the next
    message. It starts again (no session id) only when the
    conversation the browser sent does not hold the reply the thread gave last: a new chat, or one cleared. A session
    that grows near its context window is compacted, not let go (sessions.COMPACT)."""
    run = _thread_run(body)
    if not run or not state.agent.keeps_threads(model):
        return None
    history = [t for t in body.get("history") or [] if isinstance(t, dict)] if isinstance(body.get("history"), list) else []
    signature = hashlib.sha1(system.encode("utf-8")).hexdigest()[:16]
    thread = runs.kept_thread(state.db, user["id"], run, project)
    said = [_said(turn.get("reply")) for turn in history]
    missed = []
    if thread and thread.get("id") and thread.get("last") in said:
        missed = history[len(said) - said[::-1].index(thread["last"]):]   # the turns after Claude's last reply
    else:
        thread = {"id": None, "sent": 1, "seen": {}, "full": "", "last": None}
    thread.update(system=signature, missed=missed)
    thread["key"] = "{}:{}:{}".format(user["id"], run, project or 0)   # its live session (claude.converse)
    _on_account(thread, claude.ACCOUNT.get())
    return thread


def _on_account(thread, account):
    """The thread goes on the chat's account (chat_account): its id and folder kept in it. A session kept in another
    Claude Code folder can't be resumed there: the conversation starts a new session, carrying all of it (as a lost
    session does). One in the same folder (the first account and every API key share Claude Code's own) goes on."""
    if not account or account.get("id") is None:
        return
    folder = account.get("config_dir") or ""
    if thread.get("id") and (thread.get("folder") or "") != folder:
        thread["id"], thread["new_folder"] = None, True
    if account["kind"] != claude.KEY or str(thread.get("home")) == str(account["id"]):   # home again (a key took over: "home")
        thread.pop("home", None)
    thread["account"], thread["folder"] = account["id"], folder


def first_account(state):
    """The id of the first subscription, Claude Code's own folder ("Main account"): the account of threads kept before
    there were accounts (migration 0028), so their sessions resume."""
    found = next((a for a in claude_accounts.every(state.db, state.settings)
                  if a["kind"] == claude.SUBSCRIPTION and not a["config_dir"]), None)
    return found["id"] if found else None


def chat_account(state, user, project, body):
    """The account this message of a chat runs on: (account, what changed, its earlier account or None). What changed:
    "" (nothing), "picked" (body["account"]: the one the person picked in the model picker now; PermissionError when they
    may not use it), "moved" (its own can't be used now: their default), "returned" (a chat an API key took over goes
    back to its own account, which is there again: claude_takeover.RETURN), "took_over" (the person chose the API key
    a stopped message offered: body["takeover"]). Else the one its thread keeps; else their default
    (claude_accounts.for_chat)."""
    run = _thread_run(body)
    kept = runs.kept_thread(state.db, user["id"], run, project) if run else None
    kept_id = (kept or {}).get("account")
    if kept_id is None and kept and kept.get("id"):
        kept_id = first_account(state)
    home = (kept or {}).get("home")
    returning = home is not None and body.get("account") in (None, "") and str(home) != str(kept_id)
    if returning and claude_takeover.settings_of(state.db)["return_home"]:
        back = next((a for a in claude_accounts.usable(state.db, state.settings, user) if str(a["id"]) == str(home)), None)
        if back is not None and not claude_takeover.resting(back):
            before = claude_accounts.by_id(state.db, state.settings, kept_id) if kept_id is not None else None
            return back, "returned", before
    account, changed = claude_accounts.for_chat(state.db, state.settings, user, body.get("account"), kept_id)
    before = claude_accounts.by_id(state.db, state.settings, kept_id) if changed and kept_id is not None else None
    if changed == "picked" and body.get("takeover") is True and account["kind"] == claude.KEY and before is not None:
        changed = "took_over"
    return account, changed, before


def thread_account(state, user, thread):
    """The account a kept thread runs on, for work on it outside a message (compact): its own while the person may
    still use it, else None."""
    accounts = claude_accounts.usable(state.db, state.settings, user)
    wanted = (thread or {}).get("account")
    if wanted is None:
        wanted = first_account(state)
    return next((a for a in accounts if str(a["id"]) == str(wanted)), None)


def _keep_thread(state, user, project, body, model, thread, reply):
    """Remember the thread once its message is answered: the next one goes on with it while the conversation holds
    `reply`. When Claude did not give this answer (another model stood in for it), the thread stays as it was: the
    session does not hold this turn, and the next message sends it along as missed."""
    if thread.get("stood_in"):
        return
    kept = {k: v for k, v in thread.items() if k not in THREAD_NOT_KEPT}   # the whole message is made anew each time
    kept["last"] = _said(reply)
    if thread.get("skills"):   # a skill sent to a session that was new in this message: that session is the thread's now
        kept["skills"] = {k: [v[0] or thread.get("id"), v[1]] for k, v in thread["skills"].items()}
    runs.keep_thread(state.db, user["id"], _thread_run(body), project, kept)


THREAD_NOT_KEPT = ("full", "stood_in", "key", "record", "row", "missed", "new_folder")


def _skill_sent(thread, skill_id):
    """Whether this conversation's Claude session holds the skill already: read_skill sent it whole to this session,
    and the session has not been compacted since (a summary keeps no skill word for word)."""
    if not thread or not thread.get("id"):
        return False
    return (thread.get("skills") or {}).get(skill_id) == [thread["id"], thread.get("compacted") or 0]


def _skill_sending(thread, skill_id):
    """Note in the thread that read_skill sends the skill to its session. A new session has no id yet: _keep_thread
    fills it in."""
    if thread is not None:
        thread.setdefault("skills", {})[skill_id] = [thread.get("id"), thread.get("compacted") or 0]


def _session_of(state, user, project, body, model, thread):
    """The tab's session row (sessions.py), and the thread made to tell it what happens: thread["record"]."""
    hosted = _hosted_claude(state) or {}
    row = sessions.open_row(state.db, user["id"], project, _thread_run(body), model, hosted.get("window"))
    db, row_id = state.db, row["id"]
    waiting, writing = [], threading.Lock()   # the events not written yet, in the order they happened

    def write_waiting():
        with writing:   # one writer at a time, oldest first: the story stays in order
            while waiting:
                kind, text, data = waiting[0]
                sessions.record(db, row_id, kind, text, data)
                if kind == "compact":
                    sessions.update(db, row_id, compacts=1, context_tokens=(data or {}).get("post_tokens"))
                waiting.pop(0)

    def record(kind, text="", data=None):
        """Keep an event. Called on the event loop (Claude's stream, claude.py) it is written on the database's threads,
        never waiting there; called on a thread it is written at once, after every event that came before it."""
        waiting.append((kind, text, data))
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return write_waiting()
        asyncio.ensure_future(offload(write_waiting))
    thread.update(record=record, row=row_id)
    if thread.get("account") is not None and row.get("account_id") != thread["account"]:
        claude_accounts.note_session(db, row_id, thread["account"])
    return row


def _missed_text(missed):
    """The turns another model answered while the session was away, as the next message carries them."""
    turns = agent.past_turns(missed)
    if not turns:
        return ""
    return ("While you were away, another model answered these turns of this conversation (or the studio did itself: a "
            "stop is answered at once). They are not in your session; read them as part of it:\n" + "\n".join("[{}] {}".format(t["role"], t["content"]) for t in turns))


def row_model(state, user, project, run):
    """The Claude model a tab's session last used ("" when it has none yet)."""
    with as_everyone():
        row = state.db.one("SELECT model FROM claude_sessions WHERE user_id = ? AND run = ? AND project_id IS NOT DISTINCT FROM NULLIF(?, 0)", (user["id"], run, int(project or 0)))
    return row["model"] if row else ""


async def compact(state, user, body, project):
    """Compact the tab's Claude session now (POST /api/agent/session/compact): {"context"} as a plan gives it."""
    run, hosted = _thread_run(body), _hosted_claude(state)
    thread = await offload(runs.kept_thread, state.db, user["id"], run, project) if run else None
    if not hosted or not thread or not thread.get("id"):
        raise HTTPException(400, "This conversation has no Claude session to compact yet.")
    thread["key"] = "{}:{}:{}".format(user["id"], run, project or 0)
    account = await offload(thread_account, state, user, thread)
    if account is None or (account.get("config_dir") or "") != (thread.get("folder") or ""):
        raise HTTPException(400, "This conversation's Claude account changed: its next message starts a new session.")
    row = await offload(_session_of, state, user, project, body, await offload(row_model, state, user, project, run), thread)
    thread["record"]("note", "Compact asked by the user, at {}% full".format(
        round(100 * sessions.fullness(thread.get("size") or 0, hosted["window"]))))
    from .. import payer as payer_lock
    await payer_lock.use(state, user, project)   # a call to Claude: for the module's payer
    try:
        await claude.compact(hosted, thread, account, keep=sessions.COMPACT_KEEP)   # Task 39B: what the summary keeps
    except claude.Busy as error:
        raise HTTPException(429, str(error))
    except claude.Lost:
        raise HTTPException(400, "This conversation's Claude session is gone: the next message starts a new one.")
    except claude.Failed as error:
        thread["record"]("error", str(error))
        raise HTTPException(502, str(error))
    await offload(runs.keep_thread, state.db, user["id"], run, project, {k: v for k, v in thread.items() if k not in THREAD_NOT_KEPT})
    await offload(sessions.update, state.db, row["id"], context_tokens=thread.get("size") or 0)
    return {"context": sessions.context(thread.get("size") or 0, hosted["window"])}


async def forget_sessions(state, user, run):
    """An agent tab deleted (DELETE /api/boards/agent-...): its live Claude programs closed, its threads forgotten,
    and its sessions marked deleted. Their story stays, for admins."""
    await claude.close_all("{}:{}:".format(user["id"], run))
    hosted = _hosted_claude(state)
    for thread in await offload(runs.threads_of, state.db, user["id"], run):   # each in its account's Claude Code folder
        folder = {"kind": claude.SUBSCRIPTION, "config_dir": thread.get("folder") or ""}
        await asyncio.to_thread(claude.forget, hosted, thread.get("id"), folder)
    await offload(runs.delete, state.db, user["id"], run, runs.THREADS, trusted=True)
    with as_everyone():
        rows = await state.db.aall("SELECT id FROM claude_sessions WHERE user_id = ? AND run = ?", (user["id"], run))
    for row in rows:
        await offload(sessions.record, state.db, row["id"], "note", "The tab was deleted")
        await offload(sessions.update, state.db, row["id"], status="deleted")


# ---------------------------------------------------------------- takeover (claude_takeover.py)

OVERLOADED_WAITS = (5, 15)   # seconds waited before each try again when Anthropic is overloaded (the same account)
MAX_MOVES = 2                # API keys one message may move to


class AccountOut(agent.AgentError):
    """A chat's account can't answer and nothing takes over now (no key, none with budget or the model, or "ask me
    first"). `event`: what the chat is told besides the words, {"out": {"account", "resets_at", "offer"}}: the account
    that is out, when it is back, and the API key offered to go on (Ask me first)."""

    def __init__(self, said, event):
        super().__init__(said)
        self.event = event


async def _take_over(state, account, reason, resets_at, model, rest=True):
    """The API key a chat's message goes on when its account ran out for `reason` (claude_takeover.OUT, or "resting":
    it is still resting from before). The account is made to rest first (rest). Raises AccountOut when no key can take
    over, or the setting says to ask first: the words say which account is out and when it is back."""
    db, settings = state.db, state.settings
    until = await offload(claude_takeover.rest, db, settings, account, reason, resets_at) if rest else None
    until = until or account.get("rest_until")
    key, why = await offload(claude_takeover.successor, db, settings, account, reason, model)
    mode = (await offload(claude_takeover.settings_of, db))["mode"]
    if key is not None and mode == "auto":
        return key
    said = claude_takeover.out_words(account, reason, until, why, model.split("/")[-1] if model else "")
    if key is not None:   # ask me first
        said = claude_takeover.asking_words(account, reason, until, key)
    raise AccountOut(said, {"out": {"account": claude_accounts.public(account) if account.get("id") is not None else None,
                                    "resets_at": until, "offer": claude_accounts.public(key) if key is not None else None}})


def _keep_unanswered(state, user, project, body, thread):
    """A message stopped with its account out: the thread is kept as it is (its reply not changed, so the next message
    goes on with it), with what the cut-off turn had done ("interrupted") and the account to return to ("home")."""
    run = _thread_run(body)
    if run:
        runs.keep_thread(state.db, user["id"], run, project, {k: v for k, v in thread.items() if k not in THREAD_NOT_KEPT})


def _traced_takeover(state, gone, key, reason):
    """The move in Langfuse: on the turn (every call after it carries it) and as a span of its own. Names only."""
    from .. import traces
    turn = traces.TURN.get()
    said = "{} → {} ({})".format(gone.get("label") or "account", key.get("label") or "API key", reason)
    if isinstance(turn, dict):
        turn.setdefault("metadata", {})["takeover"] = said
        turn["tags"] = list(dict.fromkeys([*(turn.get("tags") or []), "takeover"]))
    sender = getattr(getattr(state, "traces", None), "langfuse", None)
    if sender is not None:
        now = time.time()
        try:
            sender.span("Account takeover", now, now, run=traces.RUN.get(), turn=turn, session=traces.SESSION.get(),
                        metadata={"from": gone.get("label") or "", "to": key.get("label") or "", "reason": reason})
        except Exception as error:   # a trace is a record: its loss never stops the message
            print("The takeover was not sent to Langfuse: {}".format(type(error).__name__))

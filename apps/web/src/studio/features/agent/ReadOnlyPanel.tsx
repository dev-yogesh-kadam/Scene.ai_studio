// Another project member's agent conversation, to read only: its turns as they were kept, looked at again every few
// seconds while it is shown, the message it is answering now followed as it happens (its steps and its clock, as the
// studio lets this reader see them), and a bar in place of the message box saying whose it is. Nothing here is saved,
// sent, approved, stopped or made again: the chat is read-only, and the buttons that would act are held.

import { useEffect, useState, useSyncExternalStore } from 'react';
import { followOthers, othersConversation } from '@scene/shared/api/agent';
import { cx } from '../../../common/cx';
import { AgentChat, type FocusHow } from './chat';
import { freshVerdicts } from './checks';
import { Conversation } from './Conversation';
import { pendingOf } from './turns';
import type { Activity, Part, Pending, Run } from './types';
import { stopRunning, upsert } from './workRows';
import s from './Conversation.module.css';

const EVERY = 8000; // ms between looks while the tab is shown
const KEPT_WAIT = 20000; // ms a finished turn stays shown live while its owner's page keeps it in the conversation
const ENDS = new Set(['plan', 'error', 'stopped', 'interrupted', 'closed']);
const HELD_AGAIN = 3000; // ms before a turn still running (elsewhere, or after a dropped connection) is asked about again

// What may still be pressed in someone else's conversation: folds, players, viewing, downloading, copying, links.
const LOOK_ONLY =
  /^(play|pause|position|open it large|show it on the canvas|at .*show the clip|download|copy|open in the studio)/i;

type Saved = { runs?: Run[]; direction?: string; folded?: number };

/** Put the conversation as kept into the chat, when it changed since `seen` (its turns as JSON); returns the new one. */
function show(chat: AgentChat, data: Saved, seen: string) {
  const runs = data.runs || [];
  const now = JSON.stringify(runs);
  if (now === seen) return seen;
  const grew = !seen || runs.length !== chat.runs.length;
  for (const run of runs) run.ui = run.ui || {};
  chat.runs = runs;
  chat.direction = data.direction || '';
  chat.folded = Math.min(data.folded || 0, runs.length);
  chat.changed(grew);
  return now;
}

function readOnlyChat(tab: string, who: string) {
  const made = new AgentChat(tab, async () => {});
  made.readOnly = true;
  made.owner = who;
  made.status = { text: '', hidden: true, error: false, title: '' };
  return made;
}

/** The turn a colleague's chat is answering, shown as the owner sees theirs: never stopped from here. */
function followed(chat: AgentChat, line: Record<string, unknown>): Pending {
  const pending = pendingOf(
    chat,
    String(line.id || 'followed'),
    { instruction: String(line.instruction || ''), parts: (line.parts as Part[]) || [], auto: !!line.auto },
    Number(line.started) * 1000 || Date.now(),
  );
  pending.stop = () => {};
  pending.confirmed = true;
  return pending;
}

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', () => (clearTimeout(timer), done()), { once: true });
  });

/** Read someone else's conversation along while it is shown: the kept turns every EVERY ms, and the message it is
 *  answering now followed as it happens. Returns the way to stop. */
function readAlong(chat: AgentChat, owner: number, tab: string, project: number, setProblem: (said: string) => void) {
  let live = true;
  let seen = '';
  let ended: { runs: number; at: number } | null = null; // a followed turn that ended, until it is in the kept turns
  const stop = new AbortController();
  const look = async () => {
    try {
      const data = ((await othersConversation<Saved>(owner, tab, project)).data || {}) as Saved;
      if (!live) return;
      setProblem('');
      seen = show(chat, data, seen);
      void freshVerdicts(chat); // a verdict the owner's page has not kept yet (Task 50): shown, never saved here
      if (ended && (chat.runs.length > ended.runs || Date.now() - ended.at > KEPT_WAIT)) {
        ended = null;
        chat.pending = null; // its answer is in the conversation now
        chat.changed(true);
      }
    } catch (e) {
      if (live) setProblem((e as Error).message || 'Could not load this conversation.');
    }
  };
  // The message being answered now, followed while the tab is shown: its steps as they happen, then its end. The same
  // turn seen again after a dropped connection keeps its rows (no flicker); its rows stop only when it really ended.
  let current: Pending | null = null;
  const follow = async () => {
    while (live) {
      const now = { end: '', seen: false };
      try {
        await followOthers(owner, tab, project, stop.signal, (line) => {
          if (line.type === 'turn') {
            const id = String(line.id || '');
            if (!current || current.turn !== id) current = followed(chat, line as Record<string, unknown>);
            now.seen = true;
            chat.pending = current;
            ended = null;
            chat.changed(true);
            return;
          }
          const pending = current;
          if (line.type === 'none' && pending) now.end = 'none'; // it ended while this page was not connected
          if (!pending || !now.seen || line.type === 'ping' || line.type === 'none' || line.type === 'held_elsewhere')
            return;
          if (ENDS.has(String(line.type))) now.end = String(line.type);
          else if (line.type === 'status') pending.status = String(line.text);
          else if (line.type === 'draft') pending.draft = String(line.text || '');
          else upsert(pending.events, line as unknown as Activity);
          chat.changed();
        });
      } catch {
        // the connection dropped, or the conversation is no longer theirs to read: looked at again below
      }
      if (!live) return;
      if (current && now.end) {
        current.events = stopRunning(current.events); // it ended: no row spins
        current.status = '';
        current = null;
        ended = { runs: chat.runs.length, at: Date.now() };
        chat.changed();
        if (now.end === 'closed') setProblem('You can no longer see this project.');
        void look();
      }
      if (now.end === 'closed') return;
      await pause(now.seen ? HELD_AGAIN : EVERY, stop.signal); // never asked again faster than every 3 seconds
    }
  };
  void look();
  void follow();
  const timer = setInterval(() => void look(), EVERY);
  return () => {
    live = false;
    stop.abort();
    clearInterval(timer);
    chat.pending = null;
  };
}

export function ReadOnlyPanel(props: {
  owner: number;
  who: string; // the owner's name
  tab: string;
  project: number;
  hidden: boolean;
  onFocus: (id: number, how?: FocusHow) => void;
  onFork: () => void; // a copy of it in a tab of the user's own, to go on in
}) {
  const { owner, who, tab, project, hidden, onFocus, onFork } = props;
  const [chat] = useState(() => readOnlyChat(tab, who));
  const [problem, setProblem] = useState('');
  useSyncExternalStore(chat.subscribe, chat.getVersion);
  useEffect(() => {
    chat.setEnv({ ...chat.env, project: () => project, onFocus });
  });

  useEffect(
    () => (hidden ? undefined : readAlong(chat, owner, tab, project, setProblem)),
    [chat, owner, tab, project, hidden],
  );

  return (
    <div
      className={cx(s['agent-panel'], hidden && 'hidden')}
      onClickCapture={(e) => {
        const press = (e.target as HTMLElement).closest('button, [role="button"], input, select, textarea');
        if (!press || press.hasAttribute('aria-expanded') || press.closest('[data-own]')) return;
        const label = press.getAttribute('aria-label') || press.getAttribute('title') || '';
        if (LOOK_ONLY.test(label)) return;
        e.preventDefault();
        e.stopPropagation();
        chat.say('Read only: this is someone else’s agent.');
      }}
    >
      <Conversation chat={chat} onStarter={() => {}} />
      <div className={s['agent-read-only-bar']} role="note">
        <b>Read only</b>
        <span>
          {problem ||
            `${who}’s agent. You can follow it here; only they can send messages to it.` +
              (chat.status.hidden ? '' : ` ${chat.status.text}`)}
        </span>
        <button
          type="button"
          data-own=""
          className="btn small"
          title="A copy of this conversation in a tab of your own, to go on in. Theirs stays as it is."
          onClick={onFork}
        >
          Fork to continue
        </button>
      </div>
    </div>
  );
}

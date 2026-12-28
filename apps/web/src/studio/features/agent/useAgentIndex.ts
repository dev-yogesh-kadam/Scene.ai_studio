// The agent's tabs in a project: the index kept on the "agent" board ({tabs, open, active}), the same shape as always.
// The single conversation kept before there were tabs becomes "Agent 1". A list that could not be read is never
// saved over: the page says so and tries again, and makes a first tab only when the studio answered with none.

import { useCallback, useEffect, useRef, useState } from 'react';
import { deleteBoard, forkConversation } from '@scene/shared/api/agent';
import { getBoard, putBoard } from '@scene/shared/api/canvas';
import type { Run, Spent } from './types';

const MAX_TABS = 30; // conversations kept per project; the oldest closed one goes when there are more
const AGENT = 'AGT'; // a tab's id in links: the canvas's address shows the tab open (?agent=AGT...), to keep or send

export type TabRow = { id: string; name: string; created: number; updated: number; spent: Spent | null };
export type Index = { tabs: TabRow[]; open: string[]; active: string | null };

const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

const tabInAddress = () => {
  const named = new URLSearchParams(location.search).get('agent') || '';
  return named.startsWith(AGENT) ? named.slice(AGENT.length) : null;
};
function showInAddress(id: string) {
  const query = new URLSearchParams(location.search);
  if (query.get('agent') === AGENT + id) return;
  query.set('agent', AGENT + id);
  history.replaceState(history.state, '', location.pathname + '?' + query);
}

type Saved = Partial<Index> & { runs?: Run[] };
const EMPTY_INDEX: Index = { tabs: [], open: [], active: null };

export function useAgentIndex(project: number) {
  const [index, setIndexState] = useState<Index>({ tabs: [], open: [], active: null });
  const [seen, setSeen] = useState<string[]>([]); // tabs shown at least once: their conversations are kept mounted
  const [loaded, setLoaded] = useState(false);
  const [problem, setProblem] = useState(''); // the list could not be read: said, with Try again
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(index);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const read = useRef(false); // the list was read from the studio: only then is it saved
  const waiting = useRef(false); // a save is waiting for its 0.6 s
  const save = useCallback(
    (keepalive = false) => {
      waiting.current = false;
      if (!read.current) return Promise.resolve();
      return putBoard('agent', project || null, latest.current, keepalive).catch(() => {});
    },
    [project],
  );
  const setIndex = useCallback(
    (next: Index) => {
      latest.current = next;
      setIndexState(next);
      clearTimeout(timer.current);
      waiting.current = true;
      timer.current = setTimeout(() => void save(), 600);
    },
    [save],
  );
  // A change in the last 0.6 s before the page is closed or left is still sent (keepalive: the request outlives it).
  useEffect(() => {
    const flush = () => {
      if (!waiting.current) return;
      clearTimeout(timer.current);
      void save(true);
    };
    window.addEventListener('pagehide', flush);
    return () => {
      window.removeEventListener('pagehide', flush);
      flush(); // another project, or the panel closed: sent now, not dropped
    };
  }, [save]);

  const show = useCallback(
    (id: string, from: Index = latest.current) => {
      if (!from.tabs.some((t) => t.id === id)) return;
      setIndex({ ...from, open: from.open.includes(id) ? from.open : [...from.open, id], active: id });
      setSeen((was) => (was.includes(id) ? was : [...was, id]));
      showInAddress(id);
    },
    [setIndex],
  );

  useEffect(() => {
    let live = true;
    let again: ReturnType<typeof setTimeout> | undefined;
    read.current = false;
    if (latest.current.tabs.length) {
      // another project: its own list, or its own Try again, never the last project's tabs
      latest.current = EMPTY_INDEX;
      setIndexState(EMPTY_INDEX);
      setLoaded(false);
      setProblem('');
    }
    void (async () => {
      let saved: Saved;
      try {
        saved = (await getBoard<Saved>('agent', project || 0)).data || {};
      } catch (e) {
        // Not read: nothing is made or saved (that would hide every conversation), and it is tried again.
        if (!live) return;
        setProblem((e as Error).message || 'The studio did not answer.');
        again = setTimeout(() => setAttempt((n) => n + 1), Math.min(30_000, 2000 * 2 ** Math.min(attempt, 4)));
        return;
      }
      if (!live) return;
      read.current = true;
      setProblem('');
      let next: Index = {
        tabs: Array.isArray(saved.tabs) ? saved.tabs : [],
        open: Array.isArray(saved.open) ? saved.open : [],
        active: saved.active || null,
      };
      if (!next.tabs.length) {
        const first: TabRow = { id: newId(), name: 'Agent 1', created: Date.now(), updated: Date.now(), spent: null };
        if (Array.isArray(saved.runs) && saved.runs.length) {
          await putBoard('agent-' + first.id, project || null, { runs: saved.runs }).catch(() => {});
          first.updated = Math.max(...saved.runs.map((r) => r.at || 0), 0) || Date.now();
        }
        next = { tabs: [first], open: [first.id], active: first.id };
        latest.current = next;
        await save();
      }
      const known = (id: string | null) => !!id && next.tabs.some((t) => t.id === id);
      next = { ...next, open: next.open.filter(known) };
      if (!next.open.length) next = { ...next, open: [next.tabs[0].id] };
      const named = tabInAddress(); // a link to one tab (?agent=AGT...) opens on it
      show(known(named) ? (named as string) : known(next.active) ? (next.active as string) : next.open[0], next);
      setLoaded(true);
    })();
    return () => {
      live = false;
      clearTimeout(again);
    };
  }, [project, save, show, attempt]);

  const addTab = useCallback(() => {
    const now = latest.current;
    const used = new Set(now.tabs.map((t) => t.name));
    let n = now.tabs.length + 1;
    while (used.has(`Agent ${n}`)) n += 1;
    const made: TabRow = { id: newId(), name: `Agent ${n}`, created: Date.now(), updated: Date.now(), spent: null };
    let tabs = [...now.tabs, made];
    // Past the limit, the oldest conversation that is not open goes.
    while (tabs.length > MAX_TABS) {
      const old = [...tabs]
        .filter((t) => !now.open.includes(t.id) && t.id !== made.id)
        .sort((a, b) => a.updated - b.updated)[0];
      if (!old) break;
      tabs = tabs.filter((t) => t.id !== old.id);
      void deleteBoard(`agent-${old.id}`, project || 0).catch(() => {});
    }
    show(made.id, { ...now, tabs });
  }, [project, show]);

  /** A copy of a conversation, to go on in by itself: a new tab "Fork of: <name>" beside it, shown. The studio copies
   *  its turns, run state and Claude session (forked on the copy's first message); the original stays as it was. */
  const fork = useCallback(
    async (id: string, other?: { owner: number; name: string }) => {
      // `other`: someone else's conversation in this shared project (read only to the user); the copy is the user's.
      const from = other ? { name: other.name } : latest.current.tabs.find((t) => t.id === id);
      if (!from) return;
      const made: TabRow = {
        id: newId(),
        name: `Fork of: ${from.name}`.slice(0, 40),
        created: Date.now(),
        updated: Date.now(),
        spent: null,
      };
      await forkConversation(project || 0, id, made.id, other?.owner);
      const now = latest.current;
      show(made.id, { ...now, tabs: [...now.tabs, made] });
    },
    [project, show],
  );

  const close = useCallback(
    (id: string) => {
      const now = latest.current;
      const open = now.open.filter((o) => o !== id);
      if (!open.length) {
        latest.current = { ...now, open };
        return addTab(); // there is always a conversation to type into
      }
      if (now.active === id) show(open[open.length - 1], { ...now, open });
      else setIndex({ ...now, open });
    },
    [addTab, setIndex, show],
  );

  const remove = useCallback(
    (id: string) => {
      const now = latest.current;
      const next = { ...now, tabs: now.tabs.filter((t) => t.id !== id), open: now.open.filter((o) => o !== id) };
      setSeen((was) => was.filter((x) => x !== id));
      void deleteBoard(`agent-${id}`, project || 0).catch(() => {});
      latest.current = next;
      if (!next.tabs.length || !next.open.length) return addTab();
      if (now.active === id) show(next.open[next.open.length - 1], next);
      else setIndex(next);
    },
    [addTab, project, setIndex, show],
  );

  const change = useCallback(
    (id: string, what: Partial<TabRow>) => {
      const now = latest.current;
      setIndex({ ...now, tabs: now.tabs.map((t) => (t.id === id ? { ...t, ...what } : t)) });
    },
    [setIndex],
  );

  const saved = useCallback(
    (id: string, { spent, updated }: { spent: Spent; updated: number | null }) => {
      const t = latest.current.tabs.find((x) => x.id === id);
      if (!t || (JSON.stringify(t.spent) === JSON.stringify(spent) && !updated)) return;
      change(id, { spent, ...(updated ? { updated } : {}) });
    },
    [change],
  );

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  return { index, seen, loaded, problem, retry, show, addTab, fork, close, remove, change, saved };
}

// The live connection (packages/shared/live) for the signed-in studio: what it hears goes into the Query cache (the jobs,
// the page files' version) and the session (the credits). Items made or changed are fetched alone and put into the lists
// held (liveItems.ts, Task 47); "the library changed" (an access change) makes the library's queries stale. liveItems
// and liveJobs.ts are loaded apart (fetched as the studio starts), so they cost nothing on the first load; what is
// heard before they are here waits for them, in order.
// A busy queue says where its jobs stand several times a second: what is heard before the next frame is put in at once,
// and only what changed is written, so a page is drawn again only for a change it shows.

import { notifyManager, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef } from 'react';
import { useLocation } from 'react-router';
import { startLive, type Live, type LiveMessage } from '@scene/shared/live';
import { batcher, mergeById } from '@scene/shared/live/merge';
import { pageShown, startMonitoring } from '@scene/shared/monitor';
import type { Job } from '@scene/shared/types/api';
import { api } from '../common/api';
import type { ItemEvent } from './liveItems';
import { useSession } from './session';
import type { InviteAsk } from './pages/organization/InviteAskNotice';

export type StudioStatus = { page?: number };

export const JOBS = ['jobs'] as const;
export const STATUS = ['status'] as const;
export const PLANS = ['plans'] as const; // the plans the studio carries out, as the live connection last said them
export const LIBRARY_CHANGED = ['library-changed'] as const; // when the library last changed (a verdict kept, Task 50)
export const RECONNECTED = ['live-reconnected'] as const; // when the live connection last came back (a studio restart)
/** The build this page runs: its entry file's name, which carries the hash of its content. */
export const BUILD = new URL(import.meta.url).pathname.split('/').pop() || 'dev';

let sayPageNow = () => {};
/** Tell the studio again which page this tab shows: after the address was changed without the router (the canvas
 *  writes its project's ids into it), so who's here counts the tab there. */
export const sayPage = () => sayPageNow();

/** The newest request to invite told to me (Task 33, part 4): a quiet notice in the corner (InviteAskNotice), never a
 *  window over the page; the request also waits on the organization's settings page. */
export const INVITE_ASK_NOTICE = ['invite-ask-notice'] as const;

const fetchJobs = () => api<{ jobs: Job[] }>('/api/jobs').then((answer) => answer.jobs);

const NO_JOBS: Job[] = [];

/** liveItems.ts, loaded once, when first wanted (bundle-budget.json): the item events wait for it in their chain. */
let itemsCode: Promise<typeof import('./liveItems')> | null = null;
const loadItems = () => {
  itemsCode ??= import('./liveItems').catch((error: unknown) => {
    itemsCode = null; // tried again next time
    throw error;
  });
  return itemsCode;
};

/** liveJobs.ts, once loaded: until then the jobs heard (and fetched) wait in order. */
let jobsCode: typeof import('./liveJobs') | null = null;
let jobsLoading: Promise<void> | null = null;
const loadJobs = () =>
  (jobsLoading ??= import('./liveJobs').then(
    (found) => {
      jobsCode = found;
    },
    () => {
      jobsLoading = null; // tried again when the next jobs are heard
    },
  ));

/** This user's jobs, as the live connection last said (or as fetched). */
export function useJobs() {
  return useQuery({ queryKey: JOBS, queryFn: fetchJobs, staleTime: Infinity }).data ?? NO_JOBS;
}

/** What `select` makes of the jobs: drawn again only when that changes (the query keeps the very same object while
 *  it is equal), not for every progress message. `select` must be the same function from one drawing to the next. */
export function useJobsWith<T>(select: (jobs: Job[]) => T): T | undefined {
  return useQuery({ queryKey: JOBS, queryFn: fetchJobs, staleTime: Infinity, select }).data;
}

/** One job as the live connection last said it: its frame follows its progress, nothing else is drawn again. */
export function useJob(id: string) {
  return useJobsWith(useCallback((jobs: Job[]) => jobs.find((job) => job.id === id), [id]));
}

/** How many jobs wait or run: drawn again only when that number changes. */
const busyCount = (jobs: Job[]) => jobs.filter((j) => j.status === 'queued' || j.status === 'running').length;
export const useBusyJobs = () => useJobsWith(busyCount) ?? 0;

/** The version of the page files on the server (none until known). */
export function useStatus(): StudioStatus {
  return (
    useQuery<StudioStatus>({ queryKey: STATUS, queryFn: () => ({}), staleTime: Infinity, enabled: false }).data ?? {}
  );
}

/** Runs while the studio is open for a signed-in user. */
export function useStudioLive() {
  const client = useQueryClient();
  const { setUser } = useSession();
  const location = useLocation();
  const live = useRef<Live | null>(null);

  useEffect(() => {
    let stopped = false;
    let jobsHeld: LiveMessage[] = []; // what said the jobs before liveJobs.ts was here, in the order heard
    /** Task 47: a whole list, or one job, a progress step, the waiting jobs' places: only what changed is written. */
    const putJobs = (messages: LiveMessage[]) => {
      if (stopped || (!messages.length && !jobsHeld.length)) return;
      jobsHeld.push(...messages);
      if (!jobsCode) {
        // once here, what waits is put in (a failed load is tried again when the next jobs are heard, not in a loop)
        void loadJobs().then(() => jobsCode && notifyManager.batch(() => putJobs([])));
        return;
      }
      if (!jobsHeld.length) return;
      const held = jobsHeld;
      jobsHeld = [];
      const was = client.getQueryData<Job[]>(JOBS);
      const jobs = jobsCode.applyJobMessages(was, held);
      if (jobs && jobs !== was) client.setQueryData(JOBS, jobs);
    };
    /** The jobs as fetched: the whole list, after what was heard before it. */
    const setJobs = (jobs: Job[]) => putJobs([{ jobs }]);
    /** Every Library list marked old (liveItems.ts), once its code is here. If it could not be loaded, the lists are
     *  marked old as soon as it is (the events it missed are not lost). */
    let listsBehind = false;
    const listsOld = () =>
      loadItems()
        .then((found) => {
          listsBehind = false;
          found.libraryListsOld(client);
        })
        .catch(() => {
          listsBehind = true;
        });
    let itemsDone: Promise<void> = Promise.resolve();
    let connection = 0; // a reconnect starts a new chain: what the old one still waits for is not put in after it
    const heard = (batch: LiveMessage[]) =>
      notifyManager.batch(() => {
        putJobs(batch); // the jobs' messages in it (liveJobs.ts passes over the rest)
        // items made, changed, moved or deleted: fetched alone and put into the lists held here (liveItems.ts)
        const items = batch.flatMap((m) => (Array.isArray(m.items) ? (m.items as ItemEvent[]) : []));
        // one batch after another: an older fetch never lands after a newer delete or move
        if (items.length) {
          const mine = connection;
          itemsDone = itemsDone
            .then(() => (mine === connection ? loadItems() : undefined))
            .then((found) => {
              if (!found || mine !== connection) return;
              if (listsBehind) {
                listsBehind = false;
                found.libraryListsOld(client); // what was missed while liveItems.ts could not be loaded
              }
              return found.applyItemEvents(client, items);
            })
            .catch(listsOld); // failed or took too long (FETCH_MOST_MS): the lists are read again
        }
        const plans = batch.flatMap((m) => (Array.isArray(m.plans) ? (m.plans as { id: number }[]) : []));
        if (plans.length) {
          const was = client.getQueryData<Map<number, { id: number }>>(PLANS);
          const next = mergeById(was, plans);
          if (next !== was) client.setQueryData(PLANS, next);
        }
        // each organization's balance and what is left of my own limits there (never another member's use)
        const standings = batch.findLast((m) => m.orgs_credits != null)?.orgs_credits as
          Record<string, Record<string, unknown>> | undefined;
        if (standings) {
          let moved = false;
          for (const [ref, standing] of Object.entries(standings)) {
            const was = client.getQueryData<{ balance?: number }>(['org-credits', ref]);
            if (was && was.balance !== standing.balance) moved = true;
            client.setQueryData(['org-credits', ref], { ...standing, ref });
          }
          if (moved) void client.invalidateQueries({ queryKey: ['org'] }); // the settings page's balance and use
        }
        const credits = batch.findLast((m) => m.credits != null)?.credits;
        if (credits != null) {
          const balance = Number(credits);
          setUser((user) => (user.credits === balance ? user : { ...user, credits: balance }));
        }
        // an admin published, declined or turned off one of my skills: the Skills page and the picker load them again
        if (batch.some((m) => m.skills_changed)) void client.invalidateQueries({ queryKey: ['skills'] });
        // someone saved a canvas of a project the user is in: the canvas, if open, loads it (useCanvasLayout);
        // canvas_marks_changed: the frames moved freely, which have a version of their own (useCanvasMarks)
        for (const m of batch) {
          if (typeof m.rev !== 'number') continue;
          const project =
            typeof m.canvas_changed === 'number'
              ? m.canvas_changed
              : typeof m.canvas_marks_changed === 'number'
                ? m.canvas_marks_changed
                : null;
          if (project === null) continue;
          const key = [typeof m.canvas_changed === 'number' ? 'canvas-rev' : 'canvas-marks-rev', project];
          if ((client.getQueryData<number>(key) ?? 0) < m.rev) client.setQueryData(key, m.rev);
        }
        // who has a project's canvas open now (who's here): the newest list replaces the last
        for (const m of batch) {
          const said = m.presence as { project?: number; people?: unknown[] } | undefined;
          if (said && typeof said.project === 'number' && Array.isArray(said.people))
            client.setQueryData(['presence', said.project], said.people);
        }
        // a project's requests for access changed (its owner and managers are told): Share's count and the dialog's list
        if (batch.some((m) => m.access_requests != null)) {
          void client.invalidateQueries({ queryKey: ['members'] });
          void client.invalidateQueries({ queryKey: ['access-requests'] });
          void client.invalidateQueries({ queryKey: ['library', 'project'] });
        }
        // Task 33: a bug report card was offered, sent or put away (in this window or another): the chat's cards
        if (batch.some((m) => m.bug_offers != null)) void client.invalidateQueries({ queryKey: ['bug-offers'] });
        // an organization's people, roles or settings changed, or the person left one: the switcher and its settings
        // someone added me to an organization by email (Task 32): "{name} added you to {organization} as {role}"
        for (const m of batch) {
          const added = m.org_added as { text?: string; org?: string } | undefined;
          if (added && typeof added.text === 'string')
            void import('../common/components/Dialog').then(({ tell }) =>
              tell('Added to ' + (added.org ?? 'an organization'), added.text),
            );
        }
        // a Creator asks me to invite someone into the organization and their project (Task 33, part 4): Add people
        // opens with the email, the role and the project filled in
        for (const m of batch) {
          const asked = m.invite_ask as InviteAsk | undefined;
          if (asked && typeof asked.text === 'string' && asked.ref && asked.email && asked.project_id)
            client.setQueryData(INVITE_ASK_NOTICE, asked);
        }
        // my request to invite was answered: the share window's list and my projects load again
        if (batch.some((m) => m.invite_ask_done != null)) void client.invalidateQueries({ queryKey: ['members'] });
        if (batch.some((m) => m.org_changed != null)) {
          void client.invalidateQueries({ queryKey: ['orgs'] });
          void client.invalidateQueries({ queryKey: ['org'] });
          void client.invalidateQueries({ queryKey: ['projects'] });
          client.setQueryData(['models-rev'], Date.now()); // its model choice may have changed: pickers ask again (Task 34)
        }
        // a project's credit limits changed (Task 14): its bars, Analytics, and any price shown before generating
        if (batch.some((m) => m.limits_changed != null)) {
          client.setQueryData(['limits-rev'], Date.now());
          void client.invalidateQueries({ queryKey: ['analytics'] });
          void client.invalidateQueries({ queryKey: ['library', 'project'] });
        }
        if (batch.some((m) => m.library_changed)) {
          client.setQueryData(LIBRARY_CHANGED, Date.now()); // an agent tab looks for the verdicts of its new shots
          void client.invalidateQueries({ queryKey: ['library'] });
          void client.invalidateQueries({ queryKey: ['projects'] });
          // a link that could not be opened is asked again: the user may just have been added to its project. A place
          // already open is left as it is (asking again would not change it, and must not close it on a slow answer).
          void client.invalidateQueries({ queryKey: ['ref'], predicate: (q) => q.state.status === 'error' });
          // a shared video's page asks again whatever it showed: access to one video can be given or taken away
          void client.invalidateQueries({ queryKey: ['ref', 'v'] });
        }
      });
    const batch = batcher(heard);
    live.current = startLive({
      onMessage: batch.add,
      small: true, // only what changed, numbered (Task 47)
      // a message was lost: the whole one is asked for (socket.ts), and the library's lists may be behind
      onGap: () => void listsOld(),
      pollJobs: () => fetchJobs().then(setJobs),
      pollStatus: () =>
        api<{ page?: number }>('/api/status').then((found) => {
          client.setQueryData<StudioStatus>(STATUS, { page: found.page });
        }),
      page: () => window.location.pathname.replace(/\/+$/, '') || '/',
      // Back after a restart: a plan may have ended while no one could be told (its job failed with the restart), so
      // the jobs are fetched and the agent tabs ask again about the plans they still think are running.
      onReconnect: () => {
        connection += 1;
        itemsDone = Promise.resolve();
        void fetchJobs()
          .then(setJobs)
          .catch(() => {});
        void listsOld(); // what was made meanwhile was told to no one (each list: its first page again)
        client.setQueryData(RECONNECTED, Date.now());
      },
    });
    sayPageNow = () => live.current?.sayPage();
    void loadJobs();
    void loadItems().catch(() => {}); // fetched now, while nothing is told yet, so the first item event need not wait
    void fetchJobs()
      .then(setJobs)
      .catch(() => {});
    // what goes wrong in the page, and for some pages how fast it is, told to the studio while someone is signed in
    const stopMonitoring = startMonitoring({ app: 'studio', build: BUILD });
    return () => {
      stopped = true;
      jobsHeld = [];
      live.current?.stop();
      sayPageNow = () => {};
      batch.drop();
      stopMonitoring();
    };
  }, [client, setUser]);

  useEffect(() => {
    live.current?.sayPage();
    pageShown(); // page_change (Task 45): from the menu click before it to the page drawn
  }, [location.pathname]);
}

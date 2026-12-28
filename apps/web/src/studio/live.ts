// The live connection (packages/shared/live) for the signed-in studio: what it hears goes into the Query cache (the jobs,
// the page files' version) and the session (the credits); "the library changed" makes the library's queries stale.
// A busy queue says where its jobs stand several times a second: what is heard before the next frame is put in at once,
// and only what changed is written, so a page is drawn again only for a change it shows.

import { notifyManager, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router';
import { startLive, type Live, type LiveMessage } from '@scene/shared/live';
import { batcher, mergeById, mergeList } from '@scene/shared/live/merge';
import { startMonitoring } from '@scene/shared/monitor';
import type { Job } from '@scene/shared/types/api';
import { api } from '../common/api';
import { useSession } from './session';

export type StudioStatus = { page?: number };

export const JOBS = ['jobs'] as const;
export const STATUS = ['status'] as const;
export const PLANS = ['plans'] as const; // the plans the studio carries out, as the live connection last said them
export const RECONNECTED = ['live-reconnected'] as const; // when the live connection last came back (a studio restart)
/** The build this page runs: its entry file's name, which carries the hash of its content. */
export const BUILD = new URL(import.meta.url).pathname.split('/').pop() || 'dev';

let sayPageNow = () => {};
/** Tell the studio again which page this tab shows: after the address was changed without the router (the canvas
 *  writes its project's ids into it), so who's here counts the tab there. */
export const sayPage = () => sayPageNow();

const fetchJobs = () => api<{ jobs: Job[] }>('/api/jobs').then((answer) => answer.jobs);

/** This user's jobs, as the live connection last said (or as fetched). */
export function useJobs() {
  return useQuery({ queryKey: JOBS, queryFn: fetchJobs, staleTime: Infinity }).data ?? [];
}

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
    const setJobs = (jobs: Job[]) => {
      const was = client.getQueryData<Job[]>(JOBS);
      const next = mergeList(was, jobs);
      if (next !== was) client.setQueryData(JOBS, next);
    };
    const heard = (batch: LiveMessage[]) =>
      notifyManager.batch(() => {
        const jobs = batch.findLast((m) => Array.isArray(m.jobs))?.jobs; // each says every job: the last one is enough
        if (jobs) setJobs(jobs as Job[]);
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
        // an organization's people, roles or settings changed, or the person left one: the switcher and its settings
        if (batch.some((m) => m.org_changed != null)) {
          void client.invalidateQueries({ queryKey: ['orgs'] });
          void client.invalidateQueries({ queryKey: ['org'] });
          void client.invalidateQueries({ queryKey: ['projects'] });
        }
        // a project's credit limits changed (Task 14): its bars, Analytics, and any price shown before generating
        if (batch.some((m) => m.limits_changed != null)) {
          client.setQueryData(['limits-rev'], Date.now());
          void client.invalidateQueries({ queryKey: ['analytics'] });
          void client.invalidateQueries({ queryKey: ['library', 'project'] });
        }
        if (batch.some((m) => m.library_changed)) {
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
      pollJobs: () => fetchJobs().then(setJobs),
      pollStatus: () =>
        api<{ page?: number }>('/api/status').then((found) => {
          client.setQueryData<StudioStatus>(STATUS, { page: found.page });
        }),
      page: () => window.location.pathname.replace(/\/+$/, '') || '/',
      // Back after a restart: a plan may have ended while no one could be told (its job failed with the restart), so
      // the jobs are fetched and the agent tabs ask again about the plans they still think are running.
      onReconnect: () => {
        void fetchJobs()
          .then(setJobs)
          .catch(() => {});
        client.setQueryData(RECONNECTED, Date.now());
      },
    });
    sayPageNow = () => live.current?.sayPage();
    void fetchJobs()
      .then(setJobs)
      .catch(() => {});
    // what goes wrong in the page, and for some pages how fast it is, told to the studio while someone is signed in
    const stopMonitoring = startMonitoring({ app: 'studio', build: BUILD });
    return () => {
      live.current?.stop();
      sayPageNow = () => {};
      batch.drop();
      stopMonitoring();
    };
  }, [client, setUser]);

  useEffect(() => {
    live.current?.sayPage();
  }, [location.pathname]);
}

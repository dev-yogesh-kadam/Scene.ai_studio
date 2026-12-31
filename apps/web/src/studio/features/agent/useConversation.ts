// One conversation for a tab of the panel: made once, loaded from its board, kept current with the live connection
// (the jobs and the balance), and drawn again whenever it changes.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react';
import { agentStatus } from '@scene/shared/api/agent';
import { getBoard } from '@scene/shared/api/canvas';
import type { Item } from '../../../common/media/item';
import { saveBeforeSignOut } from '../../idle';
import { userPrefs } from '../../userPrefs';
import { JOBS, LIBRARY_CHANGED, useJobs } from '../../live';
import { useSession } from '../../session';
import { followPlans } from './actions';
import { followStops } from './stop';
import { AgentChat, type FocusHow } from './chat';
import { carryOn, collectResults, freshVerdicts } from './checks';
import { spentBy } from './shots';
import type { Job, Run, Spent } from './types';
import { rejoin } from './turns';
import { sendMessage } from './useAgentStream';
import { usePlanProgress } from './usePlanProgress';
import { claudeLabel, offeredModel } from './claudeModels';
import { loadCatalog } from '../jobs/jobForm';
import { livePins, pinTabs } from './pins';
import { usePayerRef, useStanding, type Standing } from '../credits/credits';

/** What I may spend in the organization that pays here (Task 5: never my own credits): its balance, within what is
 *  left of my limits today and this month. 0 where nobody may pay (no organization, or one I am not in). */
export function spendable(standing: Standing | undefined) {
  if (!standing) return 0;
  const room = [standing.balance, standing.left_today, standing.left_month].filter((v): v is number => v != null);
  return Math.max(0, Math.min(...room.map(Number)));
}

export type ConversationProps = {
  project: number;
  session: string;
  tabName: () => string;
  selection: () => Item[];
  onJobs: (ids: string[]) => void;
  onSaved: (saved: { spent: Spent; updated: number | null }) => void;
  onFocus: (id: number, how?: FocusHow) => void;
  locate: (id: number) => { shot: string; take: number } | null;
  onUploaded: () => void;
};

const DAY = 24 * 3600 * 1000;
const VERDICT_DEBOUNCE = 2000; // ms: the library changes in bursts; its verdicts are looked for once after

type Saved = { runs?: Run[]; direction?: string; folded?: number; workflows?: unknown[]; rev?: number };

/** The saved conversation, then the tab's turn the studio may still be answering (turns.ts), then a run that goes on.
 *  The model's status is read beside it: one failing never blanks the other. A conversation that could not be read is
 *  said, with Try again, and never shown as a new one. */
async function load(chat: AgentChat) {
  const project = chat.env.project();
  void loadStatus(chat);
  chat.loading = true;
  chat.changed();
  let saved: { data: Saved | null };
  try {
    saved = await getBoard<Saved>(chat.talk, project);
  } catch (e) {
    chat.loading = false;
    chat.loadProblem = (e as Error).message || 'The studio did not answer.';
    chat.changed(true);
    return;
  }
  chat.loading = false;
  chat.loadProblem = '';
  const data = saved.data ?? {};
  chat.runs = data.runs || [];
  chat.rev = Number(data.rev) || 0; // the next save is one newer than the copy kept
  chat.direction = data.direction || '';
  chat.folded = Math.min(data.folded || 0, chat.runs.length);
  chat.chatWorkflows = Array.isArray(data.workflows)
    ? data.workflows.filter((w): w is string => typeof w === 'string')
    : [];
  dropLockedPins(chat);
  followPlans(chat);
  followStops(chat); // a Stop's summary still open: read again (corrected) once after a refresh
  chat.env.onSaved({ spent: spentBy(chat.runs, chat.jobs), updated: null }); // what it spent, without counting as use
  for (const run of chat.runs) {
    run.ui = run.ui || {};
    for (const step of run.steps) {
      // nothing is under way after a reload
      step.waiting = false;
      step.rendering = false;
      step.updating = false;
      step.editing = false;
    }
  }
  chat.env.onJobs(chat.startedJobs());
  chat.changed(true);
  void collectResults(chat);
  // A message the agent is still answering (the page was refreshed or closed), or one it finished meanwhile.
  // A turn that just ended here and that another window kept first is carried on there, not here.
  const mine = chat.readOnly ? true : await rejoin(chat);
  if (mine) carryOn(chat); // a run whose newest turn only saved its work goes on, also after a reload
}

/** The models there are, and what a message to each costs; offline, just why. */
async function loadStatus(chat: AgentChat) {
  try {
    const state = await agentStatus();
    const names = (state.online ? state.models || [] : []).filter(offeredModel); // never a Fable model
    const picked = userPrefs.agent().model ?? '';
    const current = names.includes(picked) ? picked : state.model;
    // A hosted model is named "<service>/<name>"; it is shown as its name and the service it is asked of.
    const services = Object.fromEntries((state.hosted || []).map((s) => [s.id, s.name]));
    const shown = (name: string) => {
      const [sid, ...rest] = name.split('/');
      if (sid === 'claude' && rest.length) return claudeLabel(name); // "Opus 5.5"
      if (sid === 'chatgpt' && rest.length) return rest.join('/'); // "gpt-6.3-astra": the picker's OpenAI section says whose
      return rest.length && services[sid] ? `${rest.join('/')} · ${services[sid]}` : name;
    };
    chat.models = {
      list: names,
      current,
      prices: state.prices || {},
      byTokens: state.by_tokens || [],
      efforts: state.efforts || {},
      details: state.details || {},
      shown,
    };
    chat.status = {
      text: state.online ? shown(state.model) : 'offline',
      hidden: state.online && names.length > 0,
      error: !state.online,
      title: state.online ? '' : state.detail || '',
    };
  } catch (e) {
    chat.status = { ...chat.status, text: (e as Error).message };
  }
  chat.changed();
}

/** Task 34: a pin to a model that isn't offered, or is locked now (a paid model of an organization on ComfyUI models
 *  only), is dropped when the chat loads, so "N chosen for this chat" never counts it. Only here, in this page: the
 *  next save keeps it so (the server leaves such a pin out anyway). */
function dropLockedPins(chat: AgentChat) {
  const had = chat.chatWorkflows;
  if (!had.length) return;
  loadCatalog(chat.env.project() || null).then(
    (list) => {
      if (chat.chatWorkflows !== had) return; // changed meanwhile
      const live = livePins(had, pinTabs(list.workflows, list.models));
      if (live.length === had.length) return;
      chat.chatWorkflows = live;
      chat.changed();
    },
    () => {}, // no catalog: the pins stay as they are
  );
}

export function useConversation(props: ConversationProps) {
  const client = useQueryClient();
  const { setUser } = useSession();
  const standing = useStanding(usePayerRef()).data;
  const jobs = useJobs() as Job[];
  const [chat] = useState(() => {
    const made = new AgentChat(props.session, sendMessage);
    made.loading = true; // read in the first effect: no welcome before
    made.retryLoad = () => void load(made);
    return made;
  });
  useLayoutEffect(() => {
    chat.setEnv({
      project: () => props.project,
      tabName: props.tabName,
      selection: props.selection,
      onJobs: props.onJobs,
      onSaved: props.onSaved,
      onFocus: props.onFocus,
      locate: props.locate,
      onUploaded: props.onUploaded,
      setBalance: (credits) => setUser((was) => ({ ...was, credits })),
      queued: () => void client.invalidateQueries({ queryKey: JOBS }),
      // A newer copy was kept by another window: it takes this one's place (once nothing is being answered here).
      onStale: () => {
        if (!chat.busy) void load(chat);
      },
    });
  });
  useSyncExternalStore(chat.subscribe, chat.getVersion);

  useEffect(() => {
    // a verdict the background check kept while the tab was closed (Task 50): looked for once, for a day's shots
    void load(chat).then(() => freshVerdicts(chat, DAY));
    return userPrefs.subscribe(() => chat.changed()); // the model, effort, permission or explain changed
  }, [chat]);
  // Signed out after being away (Task 36): the conversation's save on its way reaches the studio first.
  useEffect(() => saveBeforeSignOut(() => chat.settled()), [chat]);

  // The live connection: a shot the agent made has finished (it shows, and the agent looks at it); the balance moved.
  useEffect(() => {
    chat.setJobs(jobs);
    void collectResults(chat);
    carryOn(chat); // a long skill's plan has come to an end: the run goes on (a failed last step too)
    followStops(chat); // a stopped shot ended: its turn's summary is corrected
    chat.env.onSaved({ spent: spentBy(chat.runs, chat.jobs), updated: null }); // a job that failed gave its credits back
    chat.changed();
  }, [chat, jobs]);
  // The library changed (the server's background check kept a verdict, Task 50): it shows under its shot. Never waited on.
  const libraryAt = useQuery<number>({
    queryKey: LIBRARY_CHANGED,
    queryFn: () => 0,
    staleTime: Infinity,
    enabled: false,
  }).data;
  useEffect(() => {
    if (!libraryAt) return;
    const later = setTimeout(() => void freshVerdicts(chat), VERDICT_DEBOUNCE); // a burst of changes: one look
    return () => clearTimeout(later);
  }, [chat, libraryAt]);
  // the organization that pays for this project (the live connection keeps its standing current), never my own credits
  const credits = spendable(standing);
  useEffect(() => {
    chat.setCredits(credits);
  }, [chat, credits]);
  usePlanProgress(chat);
  return chat;
}

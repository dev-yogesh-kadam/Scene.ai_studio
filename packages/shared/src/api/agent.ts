// The agent's routes the studio's panel calls: its state, one conversation's board, a plan's steps, the checks and
// retakes of what it made, and the plans the studio carries out (backend/scene/api/agent.py, api/plans.py).
import { api } from './client';
import { requestLines, type Line } from './stream';

export type AgentStatus = {
  online: boolean;
  model: string;
  models?: string[];
  detail?: string;
  prices?: Record<string, number>;
  by_tokens?: string[];
  efforts?: Record<string, { levels: string[]; default: string | null }>;
  /** a ChatGPT model's card: its own words and context window ("272K") */
  details?: Record<string, { about?: string; context?: string }>;
  hosted?: { id: string; name: string }[];
};

export const agentStatus = () => api<AgentStatus>('/api/agent/status');
/** A Claude account a chat may run on, as any page may see it: never a key (backend/scene/claude_accounts.py). */
export type ClaudeAccountChoice = { id: number; kind: 'subscription' | 'api_key'; label: string };
/** A chat's account and the ones its person may switch it to (GET /api/agent/account). A member with no choice is told
 * no names: both empty. */
export type AgentAccount = {
  account: ClaudeAccountChoice | null;
  accounts: ClaudeAccountChoice[];
  default: number | null;
};
export const agentAccount = (run: string | null, project: number) =>
  api<AgentAccount>(`/api/agent/account?run=${encodeURIComponent(run || '')}&project_id=${project || 0}`);
/** The account the person's new chats take (Settings); null: the studio picks. */
export const setDefaultAccount = (account: number | null) =>
  api<{ default: number | null }>('/api/agent/account/default', { method: 'PUT', json: { account } });
/** The user's own settings of the agent, kept on the server (GET /api/agent/preferences). */
export type AgentPreferences = {
  retry_once: boolean;
  model: string | null; // null: the studio's default
  effort: Record<string, string>; // per model
  permission: 'all' | 'videos' | 'always'; // whether a plan runs without Approve
  explain: Record<string, boolean>; // per conversation
  /** The mode button's last choice; absent (or null to clear it): worked out from model and effort. */
  mode?: 'lite' | 'pro' | 'ultra' | 'custom' | null;
};
export const agentPreferences = () => api<AgentPreferences>('/api/agent/preferences');
export const setAgentPreferences = (json: Partial<AgentPreferences>) =>
  api<AgentPreferences>('/api/agent/preferences', { method: 'PUT', json });
export const compactDirection = (json: unknown) =>
  api<{ direction: string }>('/api/agent/compact', { method: 'POST', json });
export const compactSession = <T>(json: unknown) =>
  api<{ context: T }>('/api/agent/session/compact', { method: 'POST', json });
export const deleteBoard = (name: string, project: number) =>
  api<{ ok: true }>(`/api/boards/${name}?project=${project}`, { method: 'DELETE' });

/** The agent conversations other people in a shared project had in it, to read only (GET /api/agent/others). */
export type OtherTab = {
  id: string;
  name: string;
  spent: { total: number; [k: string]: unknown } | null;
  updated: number;
  turns: number;
  running?: boolean; // its owner's message is being answered now (a first one too: then it has no turns yet)
};
/** `email` is given to an admin only (empty for everyone else, who read the name). */
export type OtherPerson = { user_id: number; name: string; email: string; tabs: OtherTab[] };
export const othersConversations = (project: number) =>
  api<{ people: OtherPerson[] }>(`/api/agent/others?project=${project}`);
export const othersConversation = <T>(owner: number, tab: string, project: number) =>
  api<{ data: T }>(`/api/agent/others/${owner}/${tab}?project=${project}`);
/** The message someone else's chat is answering now, followed read only: {"type": "turn", ...} then its lines as
 *  watchTurn gives them, or the one line {"type": "none"} when nothing runs there. Ends on {"type": "closed"} once
 *  the reader may no longer see the project. */
export const followOthers = (
  owner: number,
  tab: string,
  project: number,
  signal: AbortSignal,
  onLine: (line: Line) => void,
) =>
  requestLines(
    `/api/agent/others/${owner}/${encodeURIComponent(tab)}/watch?project=${project}`,
    { signal, method: 'GET' },
    onLine,
  );

/** Fork one of the user's agent tabs: its conversation, run state and Claude session copied to the new tab `to`.
 *  `owner`: the tab is another member's in this shared project; the copy is the user's own (no Claude session). */
export const forkConversation = (project: number, from: string, to: string, owner?: number) =>
  api<{ ok: boolean; turns: number }>('/api/agent/fork', {
    method: 'POST',
    json: { project, from, to, ...(owner ? { owner } : {}) },
  });

/** One message to the agent, answered as lines of JSON (status, activity, thought, then the plan). Sent with a turn id
 *  (`turn`), it runs on the studio whether or not the page stays (backend/scene/turns.py); `onOpen`: it has arrived. */
export const planMessage = (json: unknown, signal: AbortSignal, onLine: (line: Line) => void, onOpen?: () => void) =>
  requestLines('/api/agent/plan', { signal, json, onOpen }, onLine);

/** A message to the agent as the studio runs it (GET /api/agent/turns): what the page showed of it, where it stands,
 *  and what came of it once it ended. */
export type AgentTurn = {
  id: string;
  tab: string;
  state: 'running' | 'done' | 'error' | 'stopped' | 'interrupted';
  instruction: string;
  parts: { text?: string; id?: number; name?: string; kind?: string }[];
  auto: boolean;
  changes: number | null; // the `at` of the plan it changes ("change this plan")
  started: number; // epoch seconds
  finished: number | null;
  kept: boolean;
  answer?: Line | null; // done: the plan line
  error?: string; // error: its words
  out?: unknown; // error: the account that ran out, when that was why
};
/** The tab's newest turn the page has not kept yet. */
export const openTurn = (project: number, run: string | null) =>
  api<{ turn: AgentTurn | null }>(`/api/agent/turns?project_id=${project || 0}&run=${encodeURIComponent(run || '')}`);
/** One turn; 404 when the studio never got it. */
export const getTurn = (id: string) => api<{ turn: AgentTurn }>(`/api/agent/turns/${encodeURIComponent(id)}`);
/** A turn's lines: every one so far, then the live ones, as planMessage answers them. */
export const watchTurn = (id: string, signal: AbortSignal, onLine: (line: Line) => void) =>
  requestLines(`/api/agent/turns/${encodeURIComponent(id)}/watch`, { signal, method: 'GET' }, onLine);
/** Stop a turn: "stopped", or what it had come to already (its answer then arrives). */
export const stopTurn = (id: string) =>
  api<{ state: AgentTurn['state'] }>(`/api/agent/turns/${encodeURIComponent(id)}/stop`, { method: 'POST' });
/** The turn is kept in the saved conversation: `first` only for the first window to say so. */
export const keepTurn = (id: string) =>
  api<{ first: boolean }>(`/api/agent/turns/${encodeURIComponent(id)}/kept`, { method: 'POST' });

export const changeStep = <T>(step: unknown, change: unknown) =>
  api<T>('/api/agent/step', { method: 'POST', json: { step, change } });
/** A card's model menu, opened: each model priced for the step as it is now, or why it can't make it. */
export const stepMenu = (step: unknown) =>
  api<{ models: Record<string, { credits?: number | null; why?: string }> }>('/api/agent/step/menu', {
    method: 'POST',
    json: { step },
  });
/** The verdict kept with a result and, for a clear problem, its retake priced but not queued (no new check is made
 *  for a verdict the server kept: Task 50). */
export const reviewItem = <T>(json: unknown) => api<T>('/api/agent/review', { method: 'POST', json });
/** The user's answer to a clear problem under a shot (Task 50): "keep" (the note goes away for good) or "retake". */
export const answerReview = <T>(item: number, answer: 'keep' | 'retake') =>
  api<{ verdict: T }>('/api/agent/review/answer', { method: 'POST', json: { item, answer } });
/** "Use as new reference" (Task 50), after the user's yes: the picture becomes the NeuralCore entry's picture; the old
 *  one is kept as an entry of its own. */
export const makeReference = <T>(item: number, asset: number) =>
  api<{ verdict: T }>('/api/agent/review/reference', { method: 'POST', json: { item, asset } });
export const reroll = <T>(item: number) => api<{ retake: T }>('/api/agent/reroll', { method: 'POST', json: { item } });
export const storyboard = <T>(json: unknown) => api<T>('/api/agent/storyboard', { method: 'POST', json });
export const animate = <T>(json: unknown) => api<T>('/api/agent/animate', { method: 'POST', json });

export const makePlan = (json: unknown) => api<{ id: number }>('/api/agent/plans', { method: 'POST', json });
/** `auto`: the page approves it by itself, under the user's permission (which the server holds it to). `shown`: the
 *  total the card showed; the server prices the plan again and refuses (409) to charge more than that. */
export const startPlan = <T>(id: number, again: boolean, auto = false, shown?: number) =>
  api<T>(`/api/agent/plans/${id}/${again ? 'resume' : 'approve'}`, {
    method: 'POST',
    ...(!again && (auto || shown !== undefined)
      ? { json: { ...(auto ? { auto: true } : {}), ...(shown !== undefined ? { shown } : {}) } }
      : {}),
  });
/** What resuming a stopped or failed plan makes again: each step, why it was not made, what is changed, the price. */
export type PlanRedo = {
  plan: number;
  steps: { step: number; name: string; kind: string; maker: string; reason: string; note: string }[];
  total: number;
};
export const planRedo = (id: number) => api<PlanRedo>(`/api/agent/plans/${id}/redo`);
export const stopPlan = (id: number) => api<unknown>(`/api/agent/plans/${id}/stop`, { method: 'POST' });
export const getPlan = <T>(id: number) => api<T>(`/api/agent/plans/${id}`);

export const rateItem = (id: number, rating: number) =>
  api<unknown>('/api/library/' + id, { method: 'PUT', json: { rating } });
export const skillsList = <T>() => api<{ skills: T[] }>('/api/skills').then((found) => found.skills || []);

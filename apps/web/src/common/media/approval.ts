// Shot approval (Task 57): the state of a picture, video or sound in a project, as the canvas, the viewer and Compare
// show and set it. The server decides who may set what (backend/scene/approval.py); the page only offers what the
// person's project role allows, and says what the server answered.
//
//   Creator                       Draft, Ready for review
//   Manager, Owner, Studio admin  every state, and unlock (another state on an approved item)
//   Viewer                        sees the state and the notes

import { api, ApiError } from '../api';
import { ask, askText, tell } from '../components/Dialog';
import type { Item } from './item';

export type State = 'draft' | 'review' | 'changes' | 'approved';
export const STATES: State[] = ['draft', 'review', 'changes', 'approved'];
export const LABEL: Record<State, string> = {
  draft: 'Draft',
  review: 'Ready for review',
  changes: 'Changes requested',
  approved: 'Approved',
};
/** What the menus say to set each state. */
export const ACTION: Record<State, string> = {
  draft: 'Set to Draft',
  review: 'Ready for review',
  changes: 'Request changes…',
  approved: 'Approve',
};
export const KINDS = ['image', 'video', 'audio'];
const RANK: Record<string, number> = { viewer: 1, creator: 2, manager: 3, owner: 4 };

export const stateOf = (item: Pick<Item, 'approval'> | undefined | null): State => {
  const s = item?.approval;
  return s === 'review' || s === 'changes' || s === 'approved' ? s : 'draft';
};
export const isApproved = (item: Pick<Item, 'approval'> | undefined | null) => stateOf(item) === 'approved';

/** Whether this project role may move an item from `now` to `to` (approval.may on the server). */
export function may(role: string | undefined | null, now: State, to: State) {
  const rank = RANK[role ?? ''] ?? 0;
  if (rank >= RANK.manager) return true;
  if (rank >= RANK.creator) return now !== 'approved' && (to === 'draft' || to === 'review');
  return false;
}

/** The states this role may set on items in these states: those allowed on at least one of them, not the one all are in. */
export function choices(role: string | undefined | null, items: Pick<Item, 'approval' | 'kind'>[]) {
  const usable = items.filter((i) => KINDS.includes(i.kind));
  if (!usable.length) return [];
  return STATES.filter((to) => usable.some((i) => stateOf(i) !== to && may(role, stateOf(i), to)));
}

/** The filter on the canvas: which state is shown at full strength (the others are dimmed, nothing moves). */
export type Filter = 'all' | 'review' | 'changes' | 'approved';
export const FILTERS: [Filter, string][] = [
  ['all', 'All'],
  ['review', 'Ready for review'],
  ['changes', 'Changes requested'],
  ['approved', 'Approved'],
];
/** The items the filter dims: a Set of ids (cheap to ask for each of 2,000 frames). */
export function dimmedBy(filter: Filter, items: Pick<Item, 'id' | 'approval'>[]) {
  const dim = new Set<number>();
  if (filter === 'all') return dim;
  for (const item of items) if (stateOf(item) !== filter) dim.add(item.id);
  return dim;
}

export type About = {
  state: State;
  label: string;
  note: string;
  by: string;
  at: number | null;
  role: string;
  may: State[];
  approved_take: { id: number; name: string } | null;
  also_approved?: boolean; // approved, and another take of its shot is too (its stack changed since)
  history: { state: State; label: string; note: string; why: string; at: number; by: string }[];
};

export const aboutState = (id: number) => api<About>(`/api/library/${id}/state`);

type Answer = { ok: boolean; moved: number | null };
const put = (id: number, state: State, note: string, replace: number | null) =>
  api<Answer>(`/api/library/${id}/state`, {
    method: 'PUT',
    json: { state, ...(note ? { note } : {}), ...(replace != null ? { replace } : {}) },
  });

/** Set `state` on each item, asking first where it must: a note for Changes requested (one for all of them), and,
 *  approving, "Approve this take instead?" when another take of its shot is approved. One item after another; what
 *  the server refused is told at the end. Returns how many changed. `ask*` can be swapped in tests. */
export async function setStates(
  items: Item[],
  state: State,
  {
    say = (text: string) => void tell(text),
    question = ask,
    noteOf = () => askText({ title: 'What should change?', confirm: 'Request changes', maxLength: 500 }),
  }: {
    say?: (text: string, error?: boolean) => void;
    question?: typeof ask;
    noteOf?: () => Promise<string | null>;
  } = {},
) {
  const usable = items.filter((i) => KINDS.includes(i.kind));
  if (!usable.length) return 0;
  let note = '';
  if (state === 'changes') {
    note = (await noteOf()) ?? '';
    if (!note) return 0;
  }
  if (state === 'approved' && usable.length > 1) {
    // two takes of one shot can't both be approved: the server refuses the second; say so before anything is sent
    const sure = await question({
      title: `Approve ${usable.length} items?`,
      message: 'Approved work is locked: it can’t be deleted or moved until a Manager unlocks it.',
      confirm: 'Approve',
    });
    if (!sure) return 0;
  }
  let done = 0;
  const refused: string[] = [];
  for (const item of usable) {
    if (stateOf(item) === state && state !== 'changes') continue;
    let replace: number | null = null;
    if (state === 'approved') {
      try {
        const found = await aboutState(item.id);
        if (found.approved_take && found.approved_take.id !== item.id) {
          const instead = await question({
            title: 'Approve this take instead?',
            message: `“${found.approved_take.name}” is the approved take of this shot. Approving “${item.name}” makes it Draft.`,
            confirm: 'Approve this one',
          });
          if (!instead) continue;
          replace = found.approved_take.id;
        }
      } catch (e) {
        refused.push(`${item.name}: ${(e as Error).message}`);
        continue;
      }
    }
    try {
      await put(item.id, state, note, replace);
      done++;
    } catch (e) {
      refused.push(`${item.name}: ${e instanceof ApiError ? e.message : 'the studio could not be reached.'}`);
    }
  }
  if (refused.length) say(`Not changed. ${refused.join(' ')}`, true);
  else if (done) say(done === 1 ? `${LABEL[state]}.` : `${done} items: ${LABEL[state]}.`);
  return done;
}

/** What deleting a whole project or module says about the approved work in it (it stays possible). */
export const approvedInIt = (n: number | undefined) =>
  n ? ` ${n} approved ${n === 1 ? 'item is' : 'items are'} in it and ${n === 1 ? 'goes' : 'go'} with it.` : '';

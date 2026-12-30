// A fake clock and a fake studio for the saver's tests (reliableSave.test.ts, canvasCopy.test.ts): time moves only when
// a test says so, and every save or load waits until the test answers it.

import type { Clock, Saved } from './reliableSave';

export type Board = Record<string, number>;

export class FakeClock implements Clock {
  at = 0;
  private timers: { id: number; at: number; run: () => void }[] = [];
  private next = 1;
  now = () => this.at;
  set = (run: () => void, ms: number) => {
    const id = this.next++;
    this.timers.push({ id, at: this.at + ms, run });
    return id;
  };
  clear = (handle: unknown) => {
    this.timers = this.timers.filter((t) => t.id !== handle);
  };
  /** Moves time on by `ms`, running each timer that comes due (in order), with the promises after each. */
  async pass(ms: number) {
    const end = this.at + ms;
    for (;;) {
      const due = this.timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0];
      if (!due) break;
      this.timers = this.timers.filter((t) => t !== due);
      this.at = due.at;
      due.run();
      await settle();
    }
    this.at = end;
    await settle();
  }
}

/** Lets every promise that can go on, go on. */
export async function settle() {
  for (let i = 0; i < 20; i++) await Promise.resolve();
}

type Call =
  | {
      kind: 'put';
      data: Board;
      rev: number;
      keepalive: boolean;
      ok: (v: { rev: number }) => void;
      no: (e: unknown) => void;
    }
  | { kind: 'load'; ok: (v: Saved<Board>) => void; no: (e: unknown) => void };

export const failure = (status: number, words = `failed (${status})`) => Object.assign(new Error(words), { status });

/** The studio's boards endpoint for one board: a version, and 409 for a save from an older one. */
export class FakeServer {
  rev = 1;
  data: Board = {};
  waiting: Call[] = [];
  /** Every save that went out, in order. */
  sent: { data: Board; rev: number; keepalive: boolean }[] = [];
  loads = 0;

  put = (data: Board, rev: number, keepalive: boolean) =>
    new Promise<{ rev?: number }>((ok, no) => {
      this.sent.push({ data, rev, keepalive });
      this.waiting.push({ kind: 'put', data, rev, keepalive, ok, no });
    });

  load = () =>
    new Promise<Saved<Board>>((ok, no) => {
      this.loads += 1;
      this.waiting.push({ kind: 'load', ok, no });
    });

  /** Someone else saved. */
  theirs(data: Board) {
    this.data = data;
    this.rev += 1;
  }

  /** Answers the oldest call as the studio would. */
  async answer() {
    const call = this.waiting.shift();
    if (!call) throw new Error('nothing is waiting');
    if (call.kind === 'load') call.ok({ data: { ...this.data }, rev: this.rev });
    else if (call.rev !== this.rev) call.no(failure(409, 'The canvas was changed by someone else. Load it again.'));
    else {
      this.data = call.data;
      this.rev += 1;
      call.ok({ rev: this.rev });
    }
    await settle();
  }

  /** The oldest call fails (no connection: 0; or a status). */
  async fail(status = 0, words?: string) {
    const call = this.waiting.shift();
    if (!call) throw new Error('nothing is waiting');
    call.no(failure(status, words));
    await settle();
  }
}

/** Three-way merge of boards: theirs, with each key this page changed (or deleted) since the base on top. */
export function mergeBoards(base: Board, mine: Board, theirs: Board): Board {
  const out = { ...theirs };
  for (const key of new Set([...Object.keys(base), ...Object.keys(mine)])) {
    if (base[key] === mine[key]) continue;
    if (key in mine) out[key] = mine[key];
    else delete out[key];
  }
  return out;
}

export const sameBoards = (a: Board, b: Board) => {
  const ka = Object.keys(a).sort();
  const kb = Object.keys(b).sort();
  return ka.length === kb.length && ka.every((k, i) => k === kb[i] && a[k] === b[k]);
};

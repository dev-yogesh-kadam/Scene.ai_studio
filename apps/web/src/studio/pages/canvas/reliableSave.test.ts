// Task 40A: the canvas's saver (reliableSave.ts) on a fake clock against a fake studio (reliableSave.fake.ts): one save
// at a time, always the newest state, tried again until the studio has it, merged on a refusal, never set back by a
// late answer, and stopped with the studio's words on 413.

import { expect, test } from 'vitest';
import { KEEPALIVE_MAX, ReliableSaver, RETRY_WAITS, together, utf8Bytes, type SaverSnapshot } from './reliableSave';
import { FakeClock, FakeServer, mergeBoards, sameBoards, settle, type Board } from './reliableSave.fake';

function setup(start: Board = {}) {
  const clock = new FakeClock();
  const server = new FakeServer();
  server.data = start;
  const shown: Board[] = [];
  let saved = 0;
  const saver = new ReliableSaver<Board>({
    put: server.put,
    load: server.load,
    merge: mergeBoards,
    same: sameBoards,
    clock,
    onRebased: (merged) => shown.push(merged),
    onSaved: () => (saved += 1),
  });
  saver.start({ data: start, rev: server.rev });
  const states: SaverSnapshot['state'][] = [];
  saver.subscribe(() => states.push(saver.snapshot().state));
  return { clock, server, saver, shown, states, savedCount: () => saved };
}

test("the audit's case: A fails, B is saved, and A's retry never goes out", async () => {
  const { clock, server, saver } = setup();
  const A = { a: 1 };
  const B = { a: 1, b: 2 };
  saver.change(A);
  await clock.pass(400);
  expect(server.sent.map((s) => s.data)).toEqual([A]);
  await server.fail(0);
  saver.change(B);
  await clock.pass(RETRY_WAITS[0]);
  expect(server.sent.map((s) => s.data)).toEqual([A, B]); // the retry takes the newest state
  await server.answer();
  expect(server.data).toEqual(B);
  await clock.pass(120_000);
  expect(server.sent.map((s) => s.data)).toEqual([A, B]); // A never again
  expect(saver.snapshot()).toEqual({ state: 'saved', problem: '', unsaved: false, canDiscard: false });
});

test('a failure followed by a change: shown as failing, then the change is what is saved', async () => {
  const { clock, server, saver } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  await server.fail(503);
  expect(saver.snapshot()).toMatchObject({ state: 'failing', unsaved: true });
  expect(saver.leaveQuestion).toBe(true); // "Leave site?" now: unsaved and the last try failed
  saver.change({ a: 2 });
  await clock.pass(400);
  expect(server.sent).toHaveLength(1); // no new save before the retry's time
  await clock.pass(RETRY_WAITS[0] - 400);
  expect(server.sent).toHaveLength(2);
  expect(server.sent[1]).toMatchObject({ data: { a: 2 }, rev: 1, keepalive: false });
  await server.answer();
  expect(server.data).toEqual({ a: 2 });
  expect(saver.snapshot()).toEqual({ state: 'saved', problem: '', unsaved: false, canDiscard: false });
  expect(saver.leaveQuestion).toBe(false);
});

test('10 failures then success: tried after 2, 5, 15, then every 30 seconds, never giving up', async () => {
  const { clock, server, saver } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  const waits = [2_000, 5_000, 15_000, 30_000, 30_000, 30_000, 30_000, 30_000, 30_000, 30_000];
  for (let i = 0; i < 10; i++) {
    await server.fail(i % 2 ? 502 : 0);
    expect(saver.snapshot().state).toBe('failing');
    await clock.pass(waits[i] - 1);
    expect(server.sent).toHaveLength(i + 1); // not yet
    await clock.pass(1);
    expect(server.sent).toHaveLength(i + 2);
  }
  await server.answer();
  expect(server.data).toEqual({ a: 1 });
  expect(saver.snapshot()).toEqual({ state: 'saved', problem: '', unsaved: false, canDiscard: false });
  await clock.pass(300_000);
  expect(server.sent).toHaveLength(11);
});

test('back online, or the tab shown again, a failing save is tried at once', async () => {
  const { clock, server, saver } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  await server.fail(0); // the next try is set for 2 seconds from now
  expect(server.waiting).toHaveLength(0);
  saver.wake(); // the browser is back online
  await settle();
  expect(server.sent).toHaveLength(2);
  await server.answer();
  expect(saver.snapshot().state).toBe('saved');
  await clock.pass(60_000);
  expect(server.sent).toHaveLength(2);
});

test('409 whose reload fails once: loaded again by the same rule, merged, and saved on top of theirs', async () => {
  const { clock, server, saver, shown } = setup({ a: 1 });
  server.theirs({ a: 1, theirs: 9 }); // someone else saved: version 2
  saver.change({ a: 1, mine: 5 });
  await clock.pass(400);
  await server.answer(); // refused: 409
  expect(server.loads).toBe(1);
  await server.fail(0); // the newest copy could not be loaded
  expect(saver.snapshot().state).toBe('failing');
  await clock.pass(RETRY_WAITS[0]);
  expect(server.loads).toBe(2);
  await server.answer(); // loaded: merged, and saved from version 2
  expect(shown.at(-1)).toEqual({ a: 1, theirs: 9, mine: 5 });
  expect(server.sent.at(-1)).toMatchObject({ data: { a: 1, theirs: 9, mine: 5 }, rev: 2 });
  await server.answer();
  expect(server.data).toEqual({ a: 1, theirs: 9, mine: 5 });
  expect(server.rev).toBe(3);
  expect(saver.snapshot()).toEqual({ state: 'saved', problem: '', unsaved: false, canDiscard: false });
});

test('a few refusals in a row: the user is told, and Try now starts again', async () => {
  const { clock, server, saver } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  for (let i = 0; i < 4; i++) {
    server.theirs({ other: i }); // someone else saves each time first
    await server.answer(); // 409
    if (i === 3) break;
    await server.answer(); // loaded and merged
  }
  expect(saver.snapshot().state).toBe('stopped');
  expect(saver.snapshot().problem).toMatch(/someone else keeps changing it/);
  const sent = server.sent.length;
  await clock.pass(120_000);
  expect(server.sent).toHaveLength(sent); // stopped: until Try now
  saver.tryNow();
  await settle();
  await server.answer(); // loaded
  await server.answer(); // saved
  expect(server.data).toEqual({ other: 3, a: 1 });
  expect(saver.snapshot().state).toBe('saved');
});

test('an answer that arrives late never sets the version back', async () => {
  const { clock, server, saver } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  const late = server.waiting.shift()!; // the studio keeps it as version 2 but answers late
  server.data = { a: 1 };
  server.rev = 2;
  server.theirs({ a: 1, b: 2 }); // meanwhile someone else saves version 3, and the live connection says so
  expect(saver.rebase({ data: { a: 1, b: 2 }, rev: 3 })).toBe(true);
  if (late.kind !== 'put') throw new Error('a save was expected');
  late.ok({ rev: 2 });
  await settle();
  expect(saver.kept?.rev).toBe(3);
  expect(saver.rebase({ data: { a: 1 }, rev: 2 })).toBe(false); // an older copy is never taken either
  saver.change({ a: 1, b: 2, c: 3 });
  await clock.pass(400);
  expect(server.sent.at(-1)).toMatchObject({ rev: 3 });
  await server.answer();
  expect(server.data).toEqual({ a: 1, b: 2, c: 3 });
});

test("413: the studio's words, and nothing more until the next change", async () => {
  const { clock, server, saver } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  await server.fail(413, 'This canvas is too large to save.');
  expect(saver.snapshot()).toEqual({
    state: 'stopped',
    problem: 'This canvas is too large to save.',
    unsaved: true,
    canDiscard: true,
  });
  await clock.pass(300_000);
  expect(server.sent).toHaveLength(1);
  saver.change({ b: 2 });
  expect(saver.snapshot().state).not.toBe('stopped');
  await clock.pass(400);
  expect(server.sent).toHaveLength(2);
  await server.answer();
  expect(saver.snapshot().state).toBe('saved');
});

test('two changes during one save: only the newest waits, and goes once the first is answered', async () => {
  const { clock, server, saver, states } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  saver.change({ a: 2 });
  await clock.pass(400);
  saver.change({ a: 3 });
  await clock.pass(400);
  await clock.pass(300);
  expect(server.sent).toHaveLength(1); // one on its way at a time
  expect(states).toContain('saving'); // over a second: "Saving…"
  await server.answer();
  expect(server.sent.map((s) => s.data)).toEqual([{ a: 1 }, { a: 3 }]);
  expect(server.sent[1].rev).toBe(2); // from the version just kept: not refused because of itself
  await server.answer();
  expect(server.data).toEqual({ a: 3 });
  expect(saver.snapshot()).toEqual({ state: 'saved', problem: '', unsaved: false, canDiscard: false });
});

test('"Saving…" only when a save takes over a second', async () => {
  const { clock, server, saver, states } = setup();
  saver.change({ a: 1 });
  await clock.pass(400);
  await clock.pass(900);
  await server.answer();
  expect(states).not.toContain('saving');
  saver.change({ a: 2 });
  await clock.pass(400);
  await clock.pass(1000);
  expect(saver.snapshot().state).toBe('saving');
  await server.answer();
  expect(saver.snapshot().state).toBe('saved');
});

test('leaving the page: keepalive up to 60,000 bytes; larger goes the usual way', async () => {
  const { server, saver } = setup();
  saver.change({ a: 1 });
  saver.leave();
  expect(server.sent.at(-1)).toMatchObject({ keepalive: true });
  await server.answer();
  expect(saver.snapshot().unsaved).toBe(false);
  const big: Board = {};
  for (let i = 0; utf8Bytes(JSON.stringify(big)) <= KEEPALIVE_MAX; i++) big['frame-' + i] = i;
  saver.change(big);
  saver.leave();
  expect(server.sent.at(-1)).toMatchObject({ keepalive: false });
  expect(utf8Bytes('हि')).toBe(6); // bytes, not letters
});

test('401 stops and keeps the change unsaved (the copy in the browser stays); 403 sends no more, and never deletes the copy', async () => {
  const a = setup();
  a.saver.change({ a: 1 });
  await a.clock.pass(400);
  await a.server.fail(401);
  expect(a.saver.snapshot()).toMatchObject({ state: 'stopped', unsaved: true });
  expect(a.savedCount()).toBe(0);
  await a.clock.pass(120_000);
  expect(a.server.sent).toHaveLength(1);

  const b = setup();
  b.saver.change({ a: 1 });
  await b.clock.pass(400);
  await b.server.fail(403);
  expect(b.saver.snapshot()).toEqual({ state: 'saved', problem: '', unsaved: false, canDiscard: false });
  expect(b.savedCount()).toBe(0); // a refusal is not a save: the copy in the browser stays
  await b.clock.pass(120_000);
  expect(b.server.sent).toHaveLength(1);
});

test('the one state shown for both boards is the worse of the two', () => {
  const ok: SaverSnapshot = { state: 'saved', problem: '', unsaved: false, canDiscard: false };
  const failing: SaverSnapshot = { state: 'failing', problem: '', unsaved: true, canDiscard: false };
  const stopped: SaverSnapshot = { state: 'stopped', problem: 'Too large', unsaved: true, canDiscard: false };
  expect(together([ok, ok])).toEqual(ok);
  expect(together([ok, failing])).toEqual(failing);
  expect(together([stopped, failing])).toEqual(stopped);
});

test('settle (before a sign-out) waits through a refusal: it resolves on the merged save, not on the reload', async () => {
  const { server, saver } = setup({ a: 1 });
  server.theirs({ a: 1, theirs: 9 });
  saver.change({ a: 1, mine: 5 });
  let settled = false;
  const done = saver.settle().then(() => (settled = true));
  await settle();
  await server.answer(); // 409
  expect(settled).toBe(false);
  await server.answer(); // the reload
  expect(settled).toBe(false); // the merged save is on its way
  await server.answer(); // saved
  await done;
  expect(server.data).toEqual({ a: 1, theirs: 9, mine: 5 });
  expect(saver.snapshot().unsaved).toBe(false);
});

test('"Leave site?" while unsaved and failing or stopped, never otherwise', async () => {
  const { clock, server, saver } = setup();
  expect(saver.leaveQuestion).toBe(false);
  saver.change({ a: 1 });
  expect(saver.leaveQuestion).toBe(false); // unsaved, but nothing failed
  await clock.pass(400);
  await server.fail(400, 'Wrong.');
  expect(saver.snapshot().state).toBe('stopped');
  expect(saver.leaveQuestion).toBe(true);
});

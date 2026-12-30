// Task 40A: the copy in the browser of canvas changes not saved yet (canvasCopy.ts), with the saver (reliableSave.ts)
// and its registry (useBoardSaver.ts) on a fake clock against a fake studio: put back and merged with someone else's
// newer canvas, never for another user or a viewer, a copy per tab, a later change by someone else never undone,
// deleted once the studio has it, a saver that lives on after the canvas closes, and Discard.

import { afterEach, expect, test } from 'vitest';
import {
  CopyKeeper,
  KEEP_MS,
  copyKey,
  forgetPutBack,
  memoryStore,
  purgeCopies,
  restoreCopies,
  type Copy,
} from './canvasCopy';
import { ReliableSaver } from './reliableSave';
import { FakeClock, FakeServer, mergeBoards, sameBoards, settle, type Board } from './reliableSave.fake';
import { saveAll } from '../../idle';
import { BEAT_KEY, openTabs, watchDuplicateTab } from '../../tabs';
import { anyUnsavedBoard, boardSaver, closeAllBoards, mountBoard, setBoardsUser, unmountBoard } from './useBoardSaver';

const KIND = 'canvas-marks';
const WHO = (user: number, viewer = false) => ({ user, project: 5, kind: KIND, viewer });
const FNS = { read: (d: unknown) => d as Board, merge: mergeBoards, same: sameBoards };

afterEach(() => closeAllBoards());

function page(server: FakeServer, store: ReturnType<typeof memoryStore>, user: number, tab = 'T1') {
  const clock = new FakeClock();
  clock.at = Date.now(); // the copies' times are real ones (7 days)
  const keeper = new CopyKeeper<Board>(store, { user, project: 5, kind: KIND }, clock, () => tab);
  const shown: Board[] = [];
  const saver = new ReliableSaver<Board>({
    put: server.put,
    load: server.load,
    merge: mergeBoards,
    same: sameBoards,
    clock,
    onRebased: (merged) => shown.push(merged),
    onUnsaved: (base, now) => keeper.write(base, now),
    onSaved: () => void keeper.clear(),
  });
  saver.start({ data: { ...server.data }, rev: server.rev });
  return { saver, keeper, clock, shown };
}

const copyOf = (user: number, now: Board, base: Board = { a: 1 }, at = Date.now(), tab = 'T0'): Copy<Board> => ({
  user,
  project: 5,
  kind: KIND,
  tab,
  baseRev: 1,
  base,
  now,
  at,
});

test("put back, merged with someone else's newer canvas, saved, and then deleted", async () => {
  const store = memoryStore();
  // this page moved b, but the tab was closed offline; meanwhile someone else moved c (version 2)
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 1, b: 2 }));
  const server = new FakeServer();
  server.data = { a: 1 };
  server.theirs({ a: 1, c: 3 });
  const { saver, clock, shown } = page(server, store, 7);
  const back = await restoreCopies<Board>(store, WHO(7), (b, n) => saver.restore(b, n));
  expect(back).toHaveLength(1); // "Your last canvas changes were put back."
  expect(shown.at(-1)).toEqual({ a: 1, b: 2, c: 3 });
  await clock.pass(0);
  expect(server.sent.at(-1)).toMatchObject({ data: { a: 1, b: 2, c: 3 }, rev: 2 });
  await clock.pass(300);
  expect(store.map.has(copyKey(7, 5, KIND, 'T0'))).toBe(true); // kept until the studio has it
  await server.answer();
  await forgetPutBack(store, back);
  expect(server.data).toEqual({ a: 1, b: 2, c: 3 });
  expect(store.map.size).toBe(0);
});

test('a later change by someone else is never undone by a copy put back; nothing to say when nothing was applied', async () => {
  const store = memoryStore();
  // the copy moved a from 1 to 2, and b from 1 to 5; the studio has a at 3 (someone else, later) and b still at 1
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 2, b: 5 }, { a: 1, b: 1 }));
  const server = new FakeServer();
  server.data = { a: 3, b: 1 };
  const { saver, shown } = page(server, store, 7);
  expect(await restoreCopies<Board>(store, WHO(7), (b, n) => saver.restore(b, n))).toHaveLength(1);
  expect(shown.at(-1)).toEqual({ a: 3, b: 5 }); // theirs kept for a, mine for b

  // a copy whose every change is already there, or was changed again since by someone else: nothing put back
  const quiet = memoryStore();
  await quiet.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 2, b: 5 }, { a: 1, b: 1 }));
  const server2 = new FakeServer();
  server2.data = { a: 3, b: 5 };
  const other = page(server2, quiet, 7);
  expect(await restoreCopies<Board>(quiet, WHO(7), (b, n) => other.saver.restore(b, n))).toEqual([]);
  expect(other.shown).toEqual([]);
  expect(quiet.map.size).toBe(0); // nothing in it to keep
});

test("each tab has its own copy: one tab's save never deletes another's; both are put back, newest first", async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const A = page(server, store, 7, 'A');
  const B = page(server, store, 7, 'B');
  A.saver.change({ a: 1, x: 1 });
  await A.clock.pass(400); // A's copy written; its save is on its way
  B.saver.change({ a: 1, y: 2 });
  await B.clock.pass(400);
  await settle();
  expect([...store.map.keys()].sort()).toEqual([copyKey(7, 5, KIND, 'A'), copyKey(7, 5, KIND, 'B')]);
  await server.fail(0); // A's save fails (offline)
  await server.answer(); // B's is saved: B's copy goes, A's stays
  await settle();
  expect([...store.map.keys()]).toEqual([copyKey(7, 5, KIND, 'A')]);

  // the canvas opens again: every copy of this board is put back
  await store.put(copyKey(7, 5, KIND, 'C'), copyOf(7, { a: 1, z: 3 }, { a: 1 }, Date.now() + 1000, 'C'));
  const server2 = new FakeServer();
  server2.data = { a: 1 };
  const order: Board[] = [];
  const reopened = page(server2, memoryStore(), 7, 'D');
  const back = await restoreCopies<Board>(store, WHO(7), (b, n) => {
    order.push(n);
    return reopened.saver.restore(b, n);
  });
  expect(order).toEqual([
    { a: 1, z: 3 },
    { a: 1, x: 1 },
  ]); // newest first
  expect(reopened.shown.at(-1)).toEqual({ a: 1, x: 1, z: 3 });
  // a copy its tab wrote again meanwhile is not deleted with the ones put back
  await store.put(copyKey(7, 5, KIND, 'C'), copyOf(7, { a: 1, z: 4 }, { a: 1 }, Date.now() + 5000, 'C'));
  await forgetPutBack(store, back);
  expect([...store.map.keys()]).toEqual([copyKey(7, 5, KIND, 'C')]);
});

test("never for another user: another person's copy is not put back, and goes at their sign-in", async () => {
  const store = memoryStore();
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 1, b: 2 }));
  const server = new FakeServer();
  server.data = { a: 1 };
  const { saver } = page(server, store, 8);
  expect(await restoreCopies<Board>(store, WHO(8), (b, n) => saver.restore(b, n))).toEqual([]);
  await settle();
  expect(server.sent).toHaveLength(0);
  // a copy kept under this user's key that is someone else's is deleted, not shown
  await store.put(copyKey(8, 5, KIND, 'T0'), copyOf(7, { a: 1, b: 2 }));
  expect(await restoreCopies<Board>(store, WHO(8), (b, n) => saver.restore(b, n))).toEqual([]);
  expect(store.map.has(copyKey(8, 5, KIND, 'T0'))).toBe(false);
  // 8 signs in: 7's copies go, and 8's own older than 7 days
  await store.put(copyKey(8, 6, KIND, 'T0'), copyOf(8, { x: 1 }, {}, Date.now() - KEEP_MS - 1000));
  await store.put(copyKey(8, 7, KIND, 'T0'), copyOf(8, { y: 1 }));
  await purgeCopies(store, 8);
  expect([...store.map.keys()]).toEqual([copyKey(8, 7, KIND, 'T0')]);
  await purgeCopies(store); // a sign-out chosen: all
  expect(store.map.size).toBe(0);
});

test('never for a viewer: nothing is read, put back or deleted', async () => {
  const store = memoryStore();
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 1, b: 2 }));
  let asked = 0;
  const back = await restoreCopies<Board>(store, WHO(7, true), () => {
    asked += 1;
    return true;
  });
  expect(back).toEqual([]);
  expect(asked).toBe(0);
  expect(store.map.size).toBe(1);
});

test('the canvas moved to another project while the copies were read: they are kept, not deleted unapplied', async () => {
  const store = memoryStore();
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 1, b: 2 }));
  await store.put(copyKey(7, 5, KIND, 'T1'), copyOf(7, { a: 1, c: 2 }, { a: 1 }, Date.now() + 1));
  expect(await restoreCopies<Board>(store, WHO(7), () => null)).toEqual([]);
  expect(store.map.size).toBe(2);
});

test('written a moment after a change, kept while saving fails, deleted once saved', async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const { saver, clock } = page(server, store, 7);
  saver.change({ a: 1, b: 2 });
  await clock.pass(300);
  await settle();
  const kept = (await store.get(copyKey(7, 5, KIND, 'T1'))) as Copy<Board>;
  expect(kept).toMatchObject({
    user: 7,
    project: 5,
    kind: KIND,
    tab: 'T1',
    baseRev: 1,
    base: { a: 1 },
    now: { a: 1, b: 2 },
  });
  await clock.pass(100);
  await server.fail(0); // offline
  saver.change({ a: 1, b: 3 });
  await clock.pass(300);
  await settle();
  expect(((await store.get(copyKey(7, 5, KIND, 'T1'))) as Copy<Board>).now).toEqual({ a: 1, b: 3 });
  await clock.pass(2_000); // tried again: the newest
  await server.answer();
  await settle();
  expect(server.data).toEqual({ a: 1, b: 3 });
  expect(store.map.size).toBe(0);
  // an old copy of this user is deleted, not put back
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { z: 1 }, { a: 1 }, Date.now() - KEEP_MS - 1));
  expect(await restoreCopies<Board>(store, WHO(7), (b, n) => saver.restore(b, n))).toEqual([]);
  expect(store.map.size).toBe(0);
});

test('the canvas closed with a save on its way and opened again: one saver, the newer change is never overwritten', async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  const io = { put: server.put, load: server.load, store, clock, tab: () => 'T1' };
  const first = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, io);
  mountBoard(first);
  first.saver.start({ data: { a: 1 }, rev: 1 });
  first.saver.change({ a: 2 }); // P1
  await clock.pass(400);
  expect(server.sent).toHaveLength(1); // P1 on its way
  unmountBoard(first); // the canvas closes

  const again = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, io);
  expect(again).toBe(first); // the same saver, taken again
  mountBoard(again);
  const shown: Board[] = [];
  again.saver.setOnRebased((merged) => shown.push(merged));
  expect(again.saver.reopen({ data: { a: 1 }, rev: 1 })).toBe(false);
  expect(shown.at(-1)).toEqual({ a: 2 }); // the page shows what is still to be saved, not the board as loaded
  again.saver.change({ a: 3 }); // P2
  await clock.pass(400);
  expect(server.sent).toHaveLength(1); // one at a time: P2 waits
  await server.answer(); // P1 kept
  expect(server.sent.at(-1)).toMatchObject({ data: { a: 3 }, rev: 2 });
  await settle();
  expect(((await store.get(copyKey(7, 5, KIND, 'T1'))) as Copy<Board>).now).toEqual({ a: 3 }); // P2's copy stays
  await server.answer();
  await clock.pass(60_000);
  expect(server.data).toEqual({ a: 3 });
  expect(server.sent).toHaveLength(2); // P1 never again
  expect(store.map.size).toBe(0);
});

test('after a sign-out a saver still answering changes nothing and deletes no copy', async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    clock,
    tab: () => 'T1',
  });
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  entry.saver.change({ a: 2 });
  await clock.pass(400);
  closeAllBoards();
  await store.put(copyKey(7, 5, KIND, 'T9'), copyOf(7, { a: 5 })); // a newer page's copy
  server.theirs({ b: 1 });
  await server.answer(); // 409 for the closed saver: no reload, no merge, no save
  await clock.pass(60_000);
  expect(server.loads).toBe(0);
  expect(server.sent).toHaveLength(1);
  expect(store.map.has(copyKey(7, 5, KIND, 'T9'))).toBe(true);
});

test('Discard on a refused change: the copies of every tab go and the kept board is shown again', async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    clock,
    tab: () => 'T1',
  });
  const shown: Board[] = [];
  entry.saver.setOnRebased((merged) => shown.push(merged));
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  await store.put(copyKey(7, 5, KIND, 'T2'), copyOf(7, { huge: 1 })); // another tab's copy of the same board
  entry.saver.change({ a: 1, huge: 9 });
  await clock.pass(400);
  await server.fail(413, 'This canvas is too large to save.');
  expect(entry.saver.snapshot()).toMatchObject({ state: 'stopped', canDiscard: true });
  expect(entry.saver.leaveQuestion).toBe(true); // stopped and unsaved: "Leave site?"
  const done = entry.saver.discard();
  await server.answer(); // the kept board, loaded
  expect(await done).toBe(true);
  await settle();
  expect(shown.at(-1)).toEqual({ a: 1 });
  expect(entry.saver.snapshot()).toMatchObject({ state: 'saved', unsaved: false, canDiscard: false });
  expect(entry.saver.leaveQuestion).toBe(false);
  expect(store.map.size).toBe(0); // this tab's and the other tab's copy of this board
});

test('two copies that changed the same thing: the newest wins', async () => {
  const store = memoryStore();
  await store.put(copyKey(7, 5, KIND, 'T0'), copyOf(7, { a: 2 }, { a: 1 }, Date.now() - 2000, 'T0'));
  await store.put(copyKey(7, 5, KIND, 'T1'), copyOf(7, { a: 3 }, { a: 1 }, Date.now() - 1000, 'T1'));
  await store.put(copyKey(7, 5, KIND, 'T2'), copyOf(7, { a: 1, b: 4 }, { a: 1 }, Date.now() - 3000, 'T2'));
  const server = new FakeServer();
  server.data = { a: 1 };
  const { saver, shown } = page(server, store, 7, 'T9');
  expect(await restoreCopies<Board>(store, WHO(7), (b, n) => saver.restore(b, n))).toHaveLength(2);
  expect(shown.at(-1)).toEqual({ a: 3, b: 4 }); // a from the newest copy; b from an older one nobody changed since
});

test("a tab still open keeps its copy: it is not put back elsewhere, and another tab's Discard leaves it", async () => {
  const store = memoryStore();
  await store.put(copyKey(7, 5, KIND, 'OPEN'), copyOf(7, { a: 1, b: 2 }, { a: 1 }, Date.now(), 'OPEN'));
  await store.put(copyKey(7, 5, KIND, 'GONE'), copyOf(7, { a: 1, c: 3 }, { a: 1 }, Date.now(), 'GONE'));
  await store.put(copyKey(7, 5, KIND, 'ME'), copyOf(7, { a: 1, d: 4 }, { a: 1 }, Date.now(), 'ME'));
  const tabs = {
    own: 'ME',
    open: async (list: string[]) => new Set(list.filter((tab) => tab === 'OPEN' || tab === 'ME')),
  };
  const server = new FakeServer();
  server.data = { a: 1 };
  const { saver, shown } = page(server, store, 7, 'ME');
  const back = await restoreCopies<Board>(
    store,
    WHO(7),
    (b, n) => saver.restore(b, n),
    Date.now(),
    () => false,
    tabs,
  );
  expect(back.map((b) => b.key).sort()).toEqual([copyKey(7, 5, KIND, 'GONE'), copyKey(7, 5, KIND, 'ME')]);
  expect(shown.at(-1)).toEqual({ a: 1, c: 3, d: 4 }); // not OPEN's b

  // Discard in this tab: its own copy and the gone tab's go; the open tab's stays
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    tab: () => 'ME',
    open: tabs.open,
  });
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  const done = entry.saver.discard();
  await server.answer();
  await done;
  await settle();
  expect([...store.map.keys()]).toEqual([copyKey(7, 5, KIND, 'OPEN')]);
});

test('Discard keeps an edit made while the kept board was loading', async () => {
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store: memoryStore(),
    clock,
    tab: () => 'T1',
  });
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  entry.saver.change({ a: 1, huge: 9 });
  await clock.pass(400);
  await server.fail(413, 'This canvas is too large to save.');
  const done = entry.saver.discard();
  entry.saver.change({ a: 1, huge: 9, note: 5 }); // typed after Discard was pressed
  await server.answer();
  await done;
  await clock.pass(0);
  expect(server.sent.at(-1)).toMatchObject({ data: { a: 1, note: 5 } }); // the refused change gone, the new edit kept
});

test('signed out (idle, another tab, or another user signing in): no saver of the old user sends, and its copy stays', async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  setBoardsUser(7);
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    clock,
    tab: () => 'T1',
  });
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  entry.saver.change({ a: 2 });
  await clock.pass(300);
  await settle();
  expect(store.map.size).toBe(1);
  await clock.pass(100);
  await server.fail(0); // offline; a retry is set
  setBoardsUser(8); // B signs in on this browser: A's saver stops for good
  await clock.pass(120_000);
  expect(server.sent).toHaveLength(1); // nothing sent under B's session
  expect(store.map.size).toBe(1); // A's copy kept for A
  // a saver of A made while B is signed in can't send either: as if signed out
  const other = boardSaver<Board>({ user: 7, project: 6, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    clock,
  });
  other.saver.start({ data: { a: 1 }, rev: 1 });
  other.saver.change({ a: 5 });
  await clock.pass(400);
  expect(server.sent).toHaveLength(1);
  expect(other.saver.snapshot().state).toBe('stopped');
  expect(other.saver.signedOut).toBe(true);
  setBoardsUser(7); // A back: a new saver, never the stopped one
  const fresh = boardSaver<Board>({ user: 7, project: 6, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    clock,
  });
  expect(fresh).not.toBe(other);
  setBoardsUser(null);
});

test('reopened after it left the registry, a saver is asked to save before a sign-out again', async () => {
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  const io = { put: server.put, load: server.load, store: memoryStore(), clock, tab: () => 'T1' };
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, io);
  mountBoard(entry);
  unmountBoard(entry); // all saved, nobody shows it: it leaves the registry
  expect(anyUnsavedBoard()).toBe(false);
  mountBoard(entry); // shown again (StrictMode draws twice; a route back)
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  entry.saver.change({ a: 2 });
  expect(anyUnsavedBoard()).toBe(true); // in the registry again
  const before = server.sent.length;
  const all = saveAll(1000); // the sign-out's save: this saver is asked
  await settle();
  expect(server.sent.length).toBe(before + 1);
  await server.answer();
  await all;
  unmountBoard(entry);
});

test('after a sign-out deleted the copies, a canvas closing writes none again', async () => {
  const store = memoryStore();
  const server = new FakeServer();
  server.data = { a: 1 };
  const clock = new FakeClock();
  const entry = boardSaver<Board>({ user: 7, project: 5, kind: KIND }, FNS, {
    put: server.put,
    load: server.load,
    store,
    clock,
    tab: () => 'T1',
  });
  mountBoard(entry);
  entry.saver.start({ data: { a: 1 }, rev: 1 });
  entry.saver.change({ a: 2 }); // not yet written (300 ms)
  closeAllBoards();
  await purgeCopies(store);
  unmountBoard(entry); // the canvas closes after
  await entry.keeper.flush();
  await clock.pass(1000);
  expect(store.map.size).toBe(0);
});

test("a crashed tab's copy comes back at once: its beat is still fresh, but it doesn't answer; an open tab's stays", async () => {
  const channel = 'test-tabs-' + Math.random().toString(36).slice(2);
  localStorage.setItem(BEAT_KEY + ':CRASHED', String(Date.now())); // beat a moment ago, then the renderer died
  localStorage.setItem(BEAT_KEY + ':LIVE', String(Date.now()));
  const stopLive = watchDuplicateTab(
    () => 'LIVE',
    () => {},
    channel,
  ); // an open tab answers "who is open?"
  const store = memoryStore();
  await store.put(copyKey(7, 5, KIND, 'CRASHED'), copyOf(7, { a: 1, moved: 1 }, { a: 1 }, Date.now(), 'CRASHED'));
  await store.put(copyKey(7, 5, KIND, 'LIVE'), copyOf(7, { a: 1, theirs: 1 }, { a: 1 }, Date.now(), 'LIVE'));
  const server = new FakeServer();
  server.data = { a: 1 };
  const { saver, shown } = page(server, store, 7, 'NEW');
  const tabs = { own: 'NEW', open: (list: string[]) => openTabs(list, 300, channel) };
  const back = await restoreCopies<Board>(
    store,
    WHO(7),
    (b, n) => saver.restore(b, n),
    Date.now(),
    () => false,
    tabs,
  );
  expect(back.map((b) => b.key)).toEqual([copyKey(7, 5, KIND, 'CRASHED')]); // "Your last canvas changes were put back."
  expect(shown.at(-1)).toEqual({ a: 1, moved: 1 });
  stopLive();
  localStorage.clear();
});

// Task 36: the page's idle clock (idle.ts), on fake timers: the warning at 1:55, Stay signed in, two tabs sharing one
// clock and one sign-out, the page to come back to, and the text being typed kept for this user only.

import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import {
  ACTIVE_KEY,
  IdleClock,
  KEPT_KEY,
  announceSignOut,
  awayOf,
  isPersonEvent,
  saveBeforeSignOut,
  backTo,
  signedOutAddress,
  type IdleState,
  type SignOutReason,
} from './idle';
import { BEAT_KEY, GONE_AFTER, openTabs, startTabBeat, watchDuplicateTab } from './tabs';
import { keepTypedText, keptKey, purgeKeptText, restoreTypedText, unfill } from './typedText';

const MIN = 60_000;
const IDLE = 120 * MIN;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-28T10:00:00Z'));
  localStorage.clear();
});
const clocks: IdleClock[] = [];
afterEach(() => {
  clocks.splice(0).forEach((c) => c.stop());
  vi.useRealTimers();
  document.body.innerHTML = '';
});

function tab(name: string, ping = vi.fn(() => Promise.resolve(true))) {
  const states: IdleState[] = [];
  const outs: [SignOutReason, boolean][] = [];
  const clock = new IdleClock({
    idleMs: IDLE,
    leftMs: IDLE,
    ping,
    tab: name,
    onState: (s) => states.push(s),
    onSignOut: (reason, other) => outs.push([reason, other]),
  }).start();
  clocks.push(clock);
  return { clock, ping, outs, last: () => states[states.length - 1] };
}

const pass = async (ms: number) => {
  await vi.advanceTimersByTimeAsync(ms);
};

test('nothing done: the warning comes at 1:55 with a 5-minute countdown, and the sign-out at 2:00', async () => {
  const a = tab('A');
  await pass(114 * MIN + 59_000);
  expect(a.last().warning).toBe(false);
  await pass(1000);
  expect(a.last()).toEqual({ warning: true, left: 5 * MIN });
  await pass(3 * MIN);
  expect(a.last()).toEqual({ warning: true, left: 2 * MIN });
  expect(a.outs).toEqual([]);
  await pass(2 * MIN);
  expect(a.outs).toEqual([['idle', false]]);
  expect(a.ping).not.toHaveBeenCalled(); // only a person's activity pings, never the clock itself
});

test('Stay signed in pings at once, closes the warning and starts the two hours again', async () => {
  const a = tab('A');
  await pass(116 * MIN);
  expect(a.last().warning).toBe(true);
  a.clock.activity(true);
  await pass(0);
  expect(a.ping).toHaveBeenCalledTimes(1);
  expect(a.last()).toEqual({ warning: false, left: IDLE });
  await pass(114 * MIN);
  expect(a.last().warning).toBe(false);
  await pass(6 * MIN);
  expect(a.outs).toEqual([['idle', false]]);
});

test('activity pings at most every 3 minutes, and a refused ping keeps nothing alive', async () => {
  const a = tab('A');
  a.clock.activity(); // just signed in: no ping needed yet
  expect(a.ping).not.toHaveBeenCalled();
  await pass(3 * MIN);
  a.clock.activity();
  a.clock.activity();
  await pass(0);
  expect(a.ping).toHaveBeenCalledTimes(1);
  await pass(MIN);
  a.clock.activity();
  expect(a.ping).toHaveBeenCalledTimes(1);
  // a ping that fails: the time isn't moved, so the sign-out still comes two hours after the last one that worked
  a.ping.mockImplementation(() => Promise.resolve(false));
  await pass(3 * MIN);
  a.clock.activity();
  await pass(0);
  expect(a.ping).toHaveBeenCalledTimes(2);
  await pass(IDLE - 4 * MIN - 1000);
  expect(a.outs).toEqual([]);
  await pass(1000); // two hours after the ping at 3 minutes
  expect(a.outs).toEqual([['idle', false]]);
});

test('activity after the time ran out (a computer that slept) signs out instead of pinging', async () => {
  const a = tab('A');
  vi.setSystemTime(Date.now() + 3 * 60 * MIN); // asleep: no timers ran
  a.clock.activity();
  expect(a.ping).not.toHaveBeenCalled();
  expect(a.outs).toEqual([['idle', false]]);
});

test('two tabs share the activity and the sign-out', async () => {
  const a = tab('A');
  const b = tab('B');
  await pass(116 * MIN);
  expect(a.last().warning && b.last().warning).toBe(true);
  a.clock.activity(); // the person is back, in tab A
  await pass(1000);
  expect(a.ping).toHaveBeenCalledTimes(1);
  expect(b.ping).not.toHaveBeenCalled();
  expect(b.last().warning).toBe(false); // tab B counts from A's ping too
  b.clock.activity(); // and B doesn't ping again so soon
  expect(b.ping).not.toHaveBeenCalled();
  await pass(IDLE);
  // the first tab whose time ran out signs out and tells the other, which follows it
  const outs = [...a.outs, ...b.outs].sort();
  expect(outs).toEqual([
    ['idle', false],
    ['idle', true],
  ]);
});

test('signing out in one tab signs out every other one; a tab opened after it does not follow it', async () => {
  const a = tab('A');
  await pass(10 * MIN);
  announceSignOut('manual', 'B');
  await pass(1000);
  expect(a.outs).toEqual([['manual', true]]);
  await pass(1000);
  const c = tab('C'); // signed in again later
  await pass(5000);
  expect(c.outs).toEqual([]);
});

test('the clock starts where the server says, when no tab knows better', async () => {
  const states: IdleState[] = [];
  const clock = new IdleClock({
    idleMs: IDLE,
    leftMs: 4 * MIN, // the studio says 4 minutes are left (the page was opened late in the two hours)
    ping: () => Promise.resolve(true),
    onState: (s) => states.push(s),
    onSignOut: () => {},
  }).start();
  clocks.push(clock);
  expect(states[0]).toEqual({ warning: true, left: 4 * MIN });
  expect(Number(localStorage.getItem(ACTIVE_KEY))).toBe(Date.now() - 116 * MIN);
});

test('signing in again goes back to the page they were on, and only to a page of the studio', () => {
  const to = signedOutAddress(120, '/canvas/PRJ7fK2mQ9xLt4wA/module/MODa83JdpQ0zR1cX', '?agent=AGTabcdefghijklm');
  expect(to).toBe(
    '/signin?away=120&next=' +
      encodeURIComponent('/canvas/PRJ7fK2mQ9xLt4wA/module/MODa83JdpQ0zR1cX?agent=AGTabcdefghijklm'),
  );
  expect(awayOf(to.slice('/signin'.length))).toEqual({
    note: 'You were signed out after 2 hours away.',
    next: '/canvas/PRJ7fK2mQ9xLt4wA/module/MODa83JdpQ0zR1cX?agent=AGTabcdefghijklm',
  });
  expect(backTo('/library')).toBe('/library');
  expect(backTo('/settings/team')).toBe('/settings/team');
  expect(backTo('/project/PRJ7fK2mQ9xLt4wA/assets')).toBe('/project/PRJ7fK2mQ9xLt4wA/assets');
  expect(backTo('/library?x=1')).toBe('/library');
  for (const bad of ['//evil.example', 'https://evil.example/home', '/\\evil', '/signin', '/nope', '', null, '/home x'])
    expect(backTo(bad)).toBeNull();
  expect(awayOf('?away=90').note).toBe('You were signed out after 90 minutes away.');
  expect(awayOf('?away=abc&next=//x').note).toBe('');
});

test('text being typed is kept for the same user and put back on the same page, never another user', () => {
  document.body.innerHTML =
    '<textarea aria-label="Prompt" data-keep-typed=""></textarea>' +
    '<div contenteditable="true" role="textbox" aria-label="Message" data-keep-typed=""></div>' +
    '<input type="password" value="secret"><input aria-label="Search" value="">';
  (document.querySelector('textarea') as HTMLTextAreaElement).value = 'A fox in the snow at dawn';
  (document.querySelector('[contenteditable]') as HTMLElement).textContent = 'Make the second shot slower';
  (document.querySelector('[aria-label="Search"]') as HTMLInputElement).value = 'searched words';
  keepTypedText(7, '/home');
  keepTypedText(7, '/library', document.createElement('div')); // another tab, nothing typed: keeps nothing, wipes nothing
  const kept = JSON.parse(localStorage.getItem(keptKey('/home')) || '{}');
  expect(kept.user).toBe(7);
  expect(kept.fields.map((f: { text: string }) => f.text)).toEqual([
    'A fox in the snow at dawn',
    'Make the second shot slower',
  ]);
  expect(JSON.stringify(kept)).not.toContain('secret');
  expect(JSON.stringify(kept)).not.toContain('searched words'); // a search box is never kept

  // the page drawn again, empty, after signing in
  document.body.innerHTML =
    '<textarea aria-label="Prompt" data-keep-typed=""></textarea>' +
    '<div contenteditable="true" role="textbox" aria-label="Message" data-keep-typed=""></div>';
  const typed: string[] = [];
  document
    .querySelector('textarea')!
    .addEventListener('input', (e) => typed.push((e.target as HTMLTextAreaElement).value));
  expect(restoreTypedText(7, '/library')).toBe(0); // another page: nothing
  expect(restoreTypedText(7, '/home')).toBe(0);
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('A fox in the snow at dawn');
  expect(typed).toEqual(['A fox in the snow at dawn']); // as typing: React's onChange sees it
  expect(document.querySelector('[contenteditable]')!.textContent).toBe('Make the second shot slower');
  expect(localStorage.getItem(keptKey('/home'))).toBeNull();

  // someone else signs in on this browser: it is thrown away, never shown
  document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
  (document.querySelector('textarea') as HTMLTextAreaElement).value = 'private words';
  keepTypedText(7, '/home');
  document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
  expect(restoreTypedText(8, '/home')).toBe(0);
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('');
  expect(localStorage.getItem(keptKey('/home'))).toBeNull();
});

test('only boxes marked data-keep-typed are kept: never a search or an address box, nor an unmarked one', () => {
  document.body.innerHTML =
    '<input type="search" aria-label="Search modules" value="fox"><input type="url" aria-label="Address" value="https://x.test">' +
    '<textarea aria-label="Notes"></textarea><div data-keep-typed=""><textarea aria-label="Inside"></textarea></div>';
  (document.querySelector('[aria-label="Notes"]') as HTMLTextAreaElement).value = 'not marked';
  (document.querySelector('[aria-label="Inside"]') as HTMLTextAreaElement).value = 'inside a marked part';
  keepTypedText(7, '/home');
  const kept = JSON.parse(localStorage.getItem(keptKey('/home')) || '{}');
  expect(kept.fields.map((f: { text: string }) => f.text)).toEqual(['inside a marked part']);
});

test("two tabs on one page keep their own text; a tab takes its own first, and a gone tab's text goes to the next tab", () => {
  const box = (text = '') => {
    document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
    (document.querySelector('textarea') as HTMLTextAreaElement).value = text;
  };
  const value = () => (document.querySelector('textarea') as HTMLTextAreaElement).value;
  const stopA = startTabBeat('A');
  const stopB = startTabBeat('B');
  box('words of A');
  keepTypedText(7, '/home', document, 'A');
  box('words of B');
  keepTypedText(7, '/home', document, 'B');
  expect(localStorage.getItem(keptKey('/home', 'A'))).toContain('words of A'); // not overwritten by B
  expect(localStorage.getItem(keptKey('/home', 'B'))).toContain('words of B');

  // A signs in again first: its own text, B's stays for B (B is open)
  box();
  expect(restoreTypedText(7, '/home', document, false, { tab: 'A' })).toBe(0);
  expect(value()).toBe('words of A');
  expect(localStorage.getItem(keptKey('/home', 'B'))).toContain('words of B');
  // a third tab, while B is open: takes nothing
  box();
  restoreTypedText(7, '/home', document, false, { tab: 'C' });
  expect(value()).toBe('');

  // B is closed (it said so on its way out): its text goes to the first tab opened on that page
  stopA(); // A's page stays open here; only B's goes
  window.dispatchEvent(new Event('pagehide'));
  stopB();
  box();
  const filled: string[] = [];
  restoreTypedText(7, '/home', document, false, { tab: 'C', filled: (_, text) => filled.push(text) });
  expect(value()).toBe('words of B');
  expect(filled).toEqual(['words of B']);
  expect(localStorage.getItem(keptKey('/home', 'B'))).toBeNull(); // taken: no other tab puts it back too
});

test('a tab not heard of for 90 seconds is gone; text kept before tabs had ids goes to the first tab', () => {
  localStorage.setItem(
    KEPT_KEY + ':/home',
    JSON.stringify({ user: 7, at: Date.now(), fields: [{ key: 'textarea|Prompt#0', text: 'old words' }] }),
  );
  document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
  restoreTypedText(7, '/home', document, false, { tab: 'D' });
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('old words');

  const stopE = startTabBeat('E');
  document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
  (document.querySelector('textarea') as HTMLTextAreaElement).value = 'words of E';
  keepTypedText(7, '/library', document, 'E');
  stopE(); // E's browser ended without a word: its last beat ages
  document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
  restoreTypedText(7, '/library', document, false, { tab: 'F' });
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe(''); // E may still be open
  vi.advanceTimersByTime(GONE_AFTER + 1000);
  restoreTypedText(7, '/library', document, false, { tab: 'F' });
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('words of E');
});

test('Discard empties a box put back, unless it was typed in since', () => {
  document.body.innerHTML =
    '<textarea aria-label="Prompt" data-keep-typed=""></textarea><textarea aria-label="Note" data-keep-typed=""></textarea>';
  const [a, b] = Array.from(document.querySelectorAll('textarea'));
  a.value = 'put back';
  b.value = 'put back too';
  b.value += ', and typed in';
  unfill(a, 'put back');
  unfill(b, 'put back too');
  expect(a.value).toBe('');
  expect(b.value).toBe('put back too, and typed in');
});

test('only real input that did something is a person: no script events, no mouse that stood still', () => {
  expect(isPersonEvent({ isTrusted: true, type: 'keydown' })).toBe(true);
  expect(isPersonEvent({ isTrusted: true, type: 'mousemove', movementX: 2, movementY: 0 })).toBe(true);
  expect(isPersonEvent({ isTrusted: true, type: 'mousemove', movementX: 0, movementY: 0 })).toBe(false);
  expect(isPersonEvent({ isTrusted: false, type: 'keydown' })).toBe(false);
  expect(isPersonEvent({ isTrusted: false, type: 'mousedown' })).toBe(false);
});

test('the page saves 15 seconds before the end, while the session still holds', async () => {
  const save = vi.fn(() => Promise.resolve());
  const off = saveBeforeSignOut(save);
  const a = tab('A');
  await pass(IDLE - 16_000);
  expect(save).not.toHaveBeenCalled();
  await pass(1000);
  expect(save).toHaveBeenCalledTimes(1);
  await pass(15_000);
  expect(save).toHaveBeenCalledTimes(1);
  expect(a.outs).toEqual([['idle', false]]);
  off();
});

test('at a sign-in, text kept for anyone else or for over 7 days is thrown away; a chosen sign-out throws all away', () => {
  const put = (path: string, user: number, at: number) =>
    localStorage.setItem(KEPT_KEY + ':' + path, JSON.stringify({ user, at, fields: [{ key: 'k', text: 'words' }] }));
  put('/home', 7, Date.now());
  put('/library', 8, Date.now());
  put('/skills', 7, Date.now() - 8 * 86_400_000);
  localStorage.setItem('scene.other', 'stays');
  purgeKeptText(7);
  expect(localStorage.getItem(KEPT_KEY + ':/home')).not.toBeNull();
  expect(localStorage.getItem(KEPT_KEY + ':/library')).toBeNull();
  expect(localStorage.getItem(KEPT_KEY + ':/skills')).toBeNull();
  purgeKeptText();
  expect(localStorage.getItem(KEPT_KEY + ':/home')).toBeNull();
  expect(localStorage.getItem('scene.other')).toBe('stays');
});

test('a duplicated tab (the same id in its sessionStorage) takes a new id; the tab it copies keeps its own', async () => {
  vi.useRealTimers();
  const name = 'test-tabs-' + Math.random().toString(36).slice(2);
  let original = 'same';
  let copy = 'same';
  const stopOriginal = watchDuplicateTab(
    () => original,
    () => (original = 'renewed-original'),
    name,
  );
  const stopCopy = watchDuplicateTab(
    () => copy,
    () => (copy = 'renewed-copy'),
    name,
  );
  await vi.waitFor(() => expect(copy).toBe('renewed-copy'));
  await new Promise((r) => setTimeout(r, 50));
  expect(original).toBe('same');
  stopOriginal();
  stopCopy();
});

test("a box's ready example is not typed text: never kept, and put-back text replaces it", () => {
  const EXAMPLE = 'A slow dolly in on a lighthouse at dawn';
  const draw = (value: string) => {
    document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
    const box = document.querySelector('textarea') as HTMLTextAreaElement;
    box.setAttribute('data-keep-typed-example', EXAMPLE);
    box.value = value;
  };
  draw(EXAMPLE);
  keepTypedText(7, '/home');
  expect(localStorage.getItem(keptKey('/home'))).toBeNull(); // only the example: nothing typed
  draw('fox at dawn');
  keepTypedText(7, '/home');
  draw(EXAMPLE); // signed in again: the page starts with its example
  expect(restoreTypedText(7, '/home')).toBe(0);
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('fox at dawn');
});

test("a crashed tab's unsent text is taken at once: its beat is fresh but it doesn't answer; an open tab keeps its own", async () => {
  vi.useRealTimers();
  const channel = 'test-tabs-' + Math.random().toString(36).slice(2);
  const draw = (text = '') => {
    document.body.innerHTML = '<textarea aria-label="Prompt" data-keep-typed=""></textarea>';
    (document.querySelector('textarea') as HTMLTextAreaElement).value = text;
  };
  for (const tab of ['CRASHED', 'LIVE']) {
    localStorage.setItem(BEAT_KEY + ':' + tab, String(Date.now())); // both beat a moment ago
    draw('words of ' + tab);
    keepTypedText(7, '/home', document, tab);
  }
  const stopLive = watchDuplicateTab(
    () => 'LIVE',
    () => {},
    channel,
  );
  draw();
  restoreTypedText(7, '/home', document, false, { tab: 'NEW' });
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe(''); // by its beat alone: both open
  const open = await openTabs(['CRASHED', 'LIVE'], 300, channel);
  expect([...open]).toEqual(['LIVE']);
  restoreTypedText(7, '/home', document, false, { tab: 'NEW', open });
  expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('words of CRASHED');
  expect(localStorage.getItem(keptKey('/home', 'LIVE'))).toContain('words of LIVE'); // the open tab keeps its own
  stopLive();
});

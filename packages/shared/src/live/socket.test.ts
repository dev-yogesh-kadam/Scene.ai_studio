import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PING, POLL, RECONNECT, SILENT, STATUS, startLive } from './socket';

// A WebSocket that opens when told to, and keeps what it was sent.
class FakeSocket {
  static OPEN = 1;
  static made: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  closed = false;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.made.push(this);
  }
  open() {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.();
  }
  say(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
  send(text: string) {
    this.sent.push(text);
  }
  close() {
    this.closed = true;
    this.readyState = 3;
  }
  drop() {
    this.readyState = 3;
    this.onclose?.();
  }
}

function start(page = () => '/home') {
  const heard: unknown[] = [];
  const pollJobs = vi.fn(() => Promise.resolve());
  const pollStatus = vi.fn(() => Promise.resolve());
  const onReconnect = vi.fn();
  const live = startLive({
    onMessage: (m) => heard.push(m),
    pollJobs,
    pollStatus,
    page,
    onReconnect,
    url: 'ws://studio/api/events',
    WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
  });
  return { live, heard, pollJobs, pollStatus, onReconnect, socket: () => FakeSocket.made[FakeSocket.made.length - 1] };
}

describe('startLive', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.made = [];
  });
  afterEach(() => vi.useRealTimers());

  it('says when it is back after a lost connection, not on the first one', () => {
    const { live, onReconnect, socket } = start();
    socket().open();
    expect(onReconnect).not.toHaveBeenCalled();
    socket().drop(); // the studio restarted
    vi.advanceTimersByTime(RECONNECT);
    socket().open();
    expect(onReconnect).toHaveBeenCalledTimes(1);
    live.stop();
  });

  it('passes on what the studio says and tells it the page', () => {
    const { live, heard, socket } = start();
    socket().open();
    expect(socket().sent).toEqual([JSON.stringify({ page: '/home' })]);
    socket().say({ jobs: [{ id: 'a' }], credits: 90 });
    expect(heard).toEqual([{ jobs: [{ id: 'a' }], credits: 90 }]);
    live.stop();
  });

  it('pings while it is open, and replaces a connection that went quiet', () => {
    const { live, pollJobs, socket } = start();
    const first = socket();
    first.open();
    vi.advanceTimersByTime(PING);
    expect(first.sent).toContain(JSON.stringify({ ping: 1 }));
    first.say({ jobs: [] }); // heard at PING
    vi.advanceTimersByTime(SILENT + PING);
    expect(first.closed).toBe(true);
    expect(socket()).not.toBe(first);
    expect(pollJobs).toHaveBeenCalled();
    live.stop();
  });

  it('connects again after the connection drops, and polls the jobs meanwhile', () => {
    const { live, pollJobs, socket } = start();
    const first = socket();
    first.open();
    first.drop();
    vi.advanceTimersByTime(POLL);
    expect(pollJobs).toHaveBeenCalledTimes(1);
    expect(FakeSocket.made).toHaveLength(2); // reconnected after RECONNECT, before POLL
    expect(RECONNECT).toBeLessThan(POLL);
    live.stop();
  });

  it('checks the status at once and then every STATUS ms', () => {
    const { live, pollStatus } = start();
    expect(pollStatus).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(STATUS * 2);
    expect(pollStatus).toHaveBeenCalledTimes(3);
    live.stop();
  });

  it('stops for good: no reconnect, no polling', () => {
    const { live, pollJobs, socket } = start();
    socket().open();
    live.stop();
    expect(socket().closed).toBe(true);
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.made).toHaveLength(1);
    expect(pollJobs).not.toHaveBeenCalled();
  });
});

describe('small, numbered messages (Task 47)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.made = [];
  });
  afterEach(() => vi.useRealTimers());

  function startSmall() {
    const heard: { seq?: number }[] = [];
    const onGap = vi.fn();
    const live = startLive({
      onMessage: (m) => heard.push(m as { seq?: number }),
      pollJobs: () => Promise.resolve(),
      pollStatus: () => Promise.resolve(),
      url: 'ws://studio/api/events',
      small: true,
      onGap,
      WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
    });
    const socket = FakeSocket.made[FakeSocket.made.length - 1];
    socket.open();
    return { live, heard, onGap, socket, asked: () => socket.sent.filter((t) => JSON.parse(t).full).length };
  }

  it('says it knows small messages; an older page does not', () => {
    startSmall();
    expect(FakeSocket.made[0].url).toBe('ws://studio/api/events?live=2');
    start();
    expect(FakeSocket.made[1].url).toBe('ws://studio/api/events');
  });

  it('goes on from the whole message, drops an older one, and asks for all after a gap', () => {
    const { heard, onGap, socket, asked } = startSmall();
    socket.say({ seq: 4, jobs: [] });
    socket.say({ seq: 4, job: [] }); // came before the whole message it holds: dropped
    socket.say({ seq: 5, job: [] });
    expect(heard.map((m) => m.seq)).toEqual([4, 5]);
    expect(asked()).toBe(0);
    socket.say({ seq: 7, job: [] }); // 6 was lost: still used (the newest values), and all is asked for
    expect(heard.map((m) => m.seq)).toEqual([4, 5, 7]);
    expect(asked()).toBe(1);
    expect(onGap).toHaveBeenCalledTimes(1);
    socket.say({ seq: 7, jobs: [] }); // the whole message: the count goes on from it
    socket.say({ seq: 8, job: [] });
    expect(heard.map((m) => m.seq)).toEqual([4, 5, 7, 7, 8]);
    expect(asked()).toBe(1);
    socket.say({ presence: { project: 1, people: [] } }); // a word that is not numbered: passed on as it is
    expect(heard).toHaveLength(6);
  });

  it('a ping answer with a newer number asks for all only if that message never comes', () => {
    const { heard, onGap, socket, asked } = startSmall();
    socket.say({ seq: 2, jobs: [] });
    socket.say({ pong: 1, seq: 3 }); // 3 may still be on its way
    expect(heard).toHaveLength(1); // the answer itself is not passed on
    socket.say({ seq: 3, job: [] });
    vi.advanceTimersByTime(2_500);
    expect(asked()).toBe(0);
    socket.say({ pong: 1, seq: 4 }); // 4 was lost on the way
    vi.advanceTimersByTime(2_500);
    expect(asked()).toBe(1);
    expect(onGap).toHaveBeenCalledTimes(1);
  });

  it('a new connection starts again from its whole message (a restarted studio counts from 0)', () => {
    const { heard, socket } = startSmall();
    socket.say({ seq: 9, jobs: [] });
    socket.drop();
    vi.advanceTimersByTime(3_000);
    const again = FakeSocket.made[FakeSocket.made.length - 1];
    again.open();
    again.say({ seq: 0, jobs: [] });
    again.say({ seq: 1, job: [] });
    expect(heard.map((m) => m.seq)).toEqual([9, 0, 1]);
  });

  it('asks again on every ping until the whole message comes, and mends a count that went back', () => {
    const { socket, asked, onGap } = startSmall();
    socket.say({ seq: 50, jobs: [] });
    socket.say({ seq: 52, job: [] }); // a gap: asked once
    expect(asked()).toBe(1);
    socket.say({ pong: 1, seq: 52 }); // its answer did not come (the studio asked at most every 2 s): asked again
    expect(asked()).toBe(2);
    socket.say({ seq: 52, jobs: [] });
    socket.say({ pong: 1, seq: 52 });
    expect(asked()).toBe(2);
    socket.say({ pong: 1, seq: 3 }); // the count started again (Redis restarted): all is asked for
    expect(asked()).toBe(3);
    socket.say({ seq: 4, job: [] }); // and the new numbers are heard
    expect(onGap).toHaveBeenCalledTimes(4); // the gap, its ping, the whole message asked for (lists read again), the count
  });

  it('asks for the whole message once a minute (every third ping)', () => {
    const { asked, socket } = startSmall();
    socket.say({ seq: 1, jobs: [] });
    for (let n = 1; n <= 3; n++) {
      vi.advanceTimersByTime(PING);
      socket.say({ pong: 1, seq: 1 }); // each ping answered
      expect(asked()).toBe(n === 3 ? 1 : 0);
    }
  });

  it('a whole message older than small ones heard is not taken as the newest: asked for again, quietly', () => {
    const { heard, socket, asked, onGap } = startSmall();
    socket.say({ seq: 3, jobs: [] });
    socket.say({ seq: 4, job: [] });
    socket.say({ seq: 3, jobs: [] }); // read before 4 was made
    expect(heard.map((m) => m.seq)).toEqual([3, 4]);
    expect(asked()).toBe(1);
    expect(onGap).not.toHaveBeenCalled();
    socket.say({ seq: 4, jobs: [] }); // the one asked for: taken, and the library lists are read again
    expect(heard.map((m) => m.seq)).toEqual([3, 4, 4]);
    expect(onGap).toHaveBeenCalledTimes(1);
  });
});

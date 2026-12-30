// The live connection to the studio (/api/events): where the user's jobs stand, their credits, and that the library
// changed, pushed as they happen. A connection can die without closing (the computer slept, the network changed), so
// it pings every PING ms, and one that has said nothing for SILENT ms is replaced. While it is down the jobs are polled
// instead. Framework-free: the web app's hook (and later the phone site's) puts what it hears into its own cache.

export const PING = 20_000;
export const SILENT = 50_000;
export const RECONNECT = 3_000;
export const POLL = 4_000; // the jobs, fetched this often while the connection is down
export const STATUS = 15_000; // the page version, checked this often
export const WHOLE_EVERY = 3; // every 3rd ping (a minute) also asks for the whole message: a change never told heals
export const LATE = 2_000; // a ping's answer said a newer number than heard: asked for all if it has not come by then

export type LiveMessage = {
  seq?: number; // Task 47: counts up per person (a small message, or the whole one it goes on from)
  jobs?: unknown[];
  credits?: number | null;
  library_changed?: boolean;
  skills_changed?: boolean; // an admin published, declined or turned off one of the user's skills
  [key: string]: unknown;
};

export type LiveHandlers = {
  onMessage: (message: LiveMessage) => void;
  pollJobs: () => Promise<unknown>; // the jobs fetched over HTTP: when the connection is down or went quiet
  pollStatus: () => Promise<unknown>; // the page version, fetched every STATUS ms
  page?: () => string; // the page this tab shows, for the admin's list of who is online
  // The connection is open again after it was lost (a restart of the studio): what was said while it was down is not
  // said again, so the page asks for what it follows (the jobs, a plan it still thinks is running)
  onReconnect?: () => void;
  url?: string; // defaults to this site's /api/events
  WebSocketImpl?: typeof WebSocket; // for the tests
  // Task 47: the page knows small messages ("?live=2"): only what changed, each numbered (`seq`, counting up per
  // person). A message older than the last one heard is dropped; after a gap (one was lost: a server process missed it)
  // the whole message is asked for (`{"full": 1}`) and onGap is called (what was lost may have been a library change).
  small?: boolean;
  onGap?: () => void;
};

export type Live = { stop: () => void; sayPage: () => void };

export function startLive({
  onMessage,
  pollJobs,
  pollStatus,
  page,
  url,
  onReconnect,
  small = false,
  onGap,
  WebSocketImpl = WebSocket,
}: LiveHandlers): Live {
  let socket: WebSocket | null = null;
  let opened = 0; // how many times a connection opened
  let heard = 0; // when the connection last said anything
  let stopped = false;
  const timers: ReturnType<typeof setTimeout>[] = [];
  const base = url || (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/events';
  const address = small ? base + (base.includes('?') ? '&' : '?') + 'live=2' : base;
  let last = -1; // the number of the last message heard on this connection (-1: none yet, its whole message comes first)
  let late: ReturnType<typeof setTimeout> | null = null;
  let behind = false; // a gap was seen: asked for all again on every ping until the whole message comes
  let pings = 0;
  const askAll = () => {
    behind = true;
    if (socket && socket.readyState === WebSocketImpl.OPEN) socket.send(JSON.stringify({ full: 1 }));
  };
  const gap = () => {
    onGap?.();
    askAll();
  };
  /** Whether a numbered message is passed on: the whole message always (the count goes on from it); a small one only
   *  when newer than the last, and a gap asks for all. */
  const inOrder = (message: LiveMessage) => {
    const seq = message.seq;
    if (typeof seq !== 'number') return true; // a word that is not numbered (who's here, a skill changed...)
    if (message.pong) {
      if (seq < last || behind) {
        // the count went back (the studio's count was lost: Redis restarted) or a gap is still not mended
        if (seq < last) last = -1;
        gap();
      } else if (seq > last) {
        // a message may still be on its way: asked for all only if it has not come by then
        const wanted = seq;
        if (late) clearTimeout(late);
        late = setTimeout(() => {
          late = null;
          if (last < wanted) gap();
        }, LATE);
        timers.push(late);
      }
      return false;
    }
    if (Array.isArray(message.jobs)) {
      if (seq < last) {
        // older than small ones already heard (it was read before them): not taken as the newest, asked for again
        if (socket && socket.readyState === WebSocketImpl.OPEN) socket.send(JSON.stringify({ full: 1 }));
        behind = true;
        return false;
      }
      const asked = behind;
      last = seq;
      behind = false;
      // what was asked for after a gap: small messages up to it still on their way are dropped now, so the library's
      // lists are read again (an item told in one of them is not lost)
      if (asked) onGap?.();
      return true;
    }
    if (seq <= last) return false; // older than what the page has (it came before the whole message it holds)
    if (last >= 0 && seq > last + 1) gap();
    last = seq;
    return true;
  };
  const quietly = (work: () => Promise<unknown>) => work().catch(() => {}); // the next try comes on its own

  const sayPage = () => {
    if (page && socket && socket.readyState === WebSocketImpl.OPEN) socket.send(JSON.stringify({ page: page() }));
  };

  const connect = () => {
    if (stopped) return;
    socket = new WebSocketImpl(address);
    heard = Date.now();
    last = -1;
    behind = false;
    socket.onopen = () => {
      sayPage();
      if (opened++ > 0) onReconnect?.();
    };
    socket.onmessage = (event) => {
      heard = Date.now();
      try {
        const message = JSON.parse(String(event.data)) as LiveMessage;
        if (!small || inOrder(message)) onMessage(message);
      } catch {
        // a message that is not JSON: nothing to show
      }
    };
    socket.onclose = () => {
      if (!stopped) timers.push(setTimeout(connect, RECONNECT));
    };
  };

  connect();
  void quietly(pollStatus);
  timers.push(setInterval(() => void quietly(pollStatus), STATUS));
  timers.push(
    setInterval(() => {
      if (!socket || socket.readyState !== WebSocketImpl.OPEN) return;
      if (Date.now() - heard > SILENT) {
        // gone quiet: the jobs fetched now, and a new connection at once
        void quietly(pollJobs);
        const dead = socket;
        dead.onclose = null; // closing a dead connection may take long to say so: the new one does not wait for it
        dead.close();
        connect();
        return;
      }
      socket.send(JSON.stringify({ ping: 1 }));
      if (small && ++pings % WHOLE_EVERY === 0) socket.send(JSON.stringify({ full: 1 })); // Task 47: once a minute
    }, PING),
  );
  timers.push(
    setInterval(() => {
      if (!socket || socket.readyState !== WebSocketImpl.OPEN) void quietly(pollJobs);
    }, POLL),
  );

  return {
    sayPage,
    stop() {
      stopped = true;
      for (const timer of timers) {
        clearTimeout(timer);
        clearInterval(timer);
      }
      if (socket) {
        socket.onclose = null;
        socket.close();
        socket = null;
      }
    },
  };
}

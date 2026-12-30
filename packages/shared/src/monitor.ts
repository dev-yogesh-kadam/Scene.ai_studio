// What goes wrong in the browser, told to the studio (POST /api/client-errors, R2 and T5): uncaught errors and unhandled
// promise rejections, with the page and the build they happened on, and for a tenth of page views the Web Vitals
// (LCP, INP, CLS). Only while someone is signed in (the route takes no one else's); each message once per page load, at
// most MOST of them, and a report that fails is let go (it never reports itself).
// Task 45: the same tenth of page views also sends the studio's own times (timing): canvas_open (a canvas opened to
// its first frames drawn), canvas_layout (one arrange()) and page_change (a menu click to the page drawn), a canvas's
// with its number of frames (the server keeps its size group), each at most TIMING_MOST a page load.

export type MonitorOptions = {
  app: 'studio' | 'phone';
  build: string; // the build's stamp: which files the page runs
  page?: () => string; // the page's path (the phone site's own router may know it better than location)
  sample?: number; // the share of page views whose vitals are sent; 0.1 by default
  send?: (body: Report) => void; // for the tests
};

export type Report = {
  app: 'studio' | 'phone';
  kind: 'error' | 'rejection' | 'vital';
  message: string;
  stack?: string;
  page: string;
  build: string;
  value?: number;
  size?: number; // a canvas time's number of frames (the server keeps its size group: up to 100, 500, 2,000, more)
};

export const MOST = 20;
export const TIMING_MOST = 5; // each of the studio's own times, at most this many a page load
export type Timing = 'canvas_open' | 'canvas_layout' | 'page_change';

let timer: ((name: Timing, ms: number, size?: number) => void) | null = null; // set while a measured page is monitored

/** One of the studio's own times, in ms: sent only for the pages whose vitals are sent (else nothing is done). */
export function timing(name: Timing, ms: number, size?: number) {
  if (timer && Number.isFinite(ms) && ms >= 0) timer(name, ms, size);
}

const now = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());
let clicked: number | null = null; // when a menu item was clicked, for page_change

/** A menu's link or item clicked: the next page drawn is timed from now (pageShown). */
function onMenuClick(event: MouseEvent) {
  const target = event.target instanceof Element ? event.target : null;
  const item = target?.closest('a[href], [role="menuitem"], [role="link"], button');
  if (item && item.closest('nav, aside, [role="menu"], [role="navigation"]')) clicked = now();
}

/** The page under the address changed (the router's effect): page_change, from the menu click before it to the next
 *  frame drawn after it. A change no menu click started (Back, a link in a page) is not timed. */
export function pageShown() {
  const from = clicked;
  clicked = null;
  if (from == null || now() - from > 10000 || !timer) return;
  requestAnimationFrame(() => setTimeout(() => timing('page_change', now() - from), 0));
}

/** The time from `from` (performance.now()) to the next frame drawn, sent as `name` (a canvas opened). */
export function timeToFrame(name: Timing, from: number, size?: number) {
  if (!timer) return;
  requestAnimationFrame(() => setTimeout(() => timing(name, now() - from, size), 0));
}

function post(body: Report) {
  try {
    void fetch('/api/client-errors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      keepalive: true, // the page may be closing (the vitals are sent when it is hidden)
      body: JSON.stringify(body),
    }).catch(() => {}); // not told: nothing more to do, and never a report of a report
  } catch {
    // no fetch: nothing to tell
  }
}

/** Starts listening; the function it gives back stops. */
export function startMonitoring({ app, build, page, sample = 0.1, send = post }: MonitorOptions) {
  const where = () => (page ? page() : location.pathname);
  const told = new Set<string>();
  const tell = (kind: 'error' | 'rejection', message: string, stack = '') => {
    const key = kind + message;
    if (told.has(key) || told.size >= MOST) return;
    told.add(key);
    send({ app, kind, message: message.slice(0, 500), stack: stack.slice(0, 4000), page: where(), build });
  };
  const onError = (event: ErrorEvent) => {
    if (!event.message && !event.error) return; // a picture or a script that did not load: not an error of the code
    // the error's own words, not the browser's ("Uncaught Error: …"), so one error reads the same from any browser
    const error = event.error instanceof Error ? event.error : null;
    tell('error', error?.message || event.message || String(event.error), error?.stack ?? '');
  };
  const onRejection = (event: PromiseRejectionEvent) => {
    const reason = event.reason as { message?: string; stack?: string } | string | undefined;
    const message = typeof reason === 'string' ? reason : reason?.message || String(reason);
    tell('rejection', message, typeof reason === 'object' && reason ? (reason.stack ?? '') : '');
  };
  addEventListener('error', onError);
  addEventListener('unhandledrejection', onRejection);

  let stopped = false;
  if (Math.random() < sample) {
    const counts: Partial<Record<Timing, number>> = {};
    timer = (name, ms, size) => {
      if (stopped || (counts[name] ?? 0) >= TIMING_MOST) return;
      counts[name] = (counts[name] ?? 0) + 1;
      const report: Report = {
        app,
        kind: 'vital',
        message: name,
        value: Math.round(ms * 100) / 100,
        page: where(),
        build,
      };
      if (size != null) report.size = size;
      send(report);
    };
    addEventListener('click', onMenuClick, true);
    // the measuring code only for the pages that are measured
    void import('web-vitals').then(({ onCLS, onINP, onLCP }) => {
      const vital = ({ name, value }: { name: string; value: number }) => {
        if (!stopped) send({ app, kind: 'vital', message: name, value, page: where(), build });
      };
      onLCP(vital);
      onINP(vital);
      onCLS(vital);
    });
  }
  return () => {
    stopped = true;
    timer = null;
    removeEventListener('click', onMenuClick, true);
    removeEventListener('error', onError);
    removeEventListener('unhandledrejection', onRejection);
  };
}

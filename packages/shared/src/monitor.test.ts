// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MOST, TIMING_MOST, pageShown, startMonitoring, timing, type Report } from './monitor';

describe('the browser tells the studio what went wrong', () => {
  let stop = () => {};
  afterEach(() => stop());

  it('an uncaught error and a rejection, with the page and the build, each message once', () => {
    const sent: Report[] = [];
    stop = startMonitoring({
      app: 'studio',
      build: 'studio-abc.js',
      page: () => '/home',
      sample: 0,
      send: (r) => sent.push(r),
    });
    const boom = new Error('x is undefined');
    dispatchEvent(new ErrorEvent('error', { message: boom.message, error: boom }));
    dispatchEvent(new ErrorEvent('error', { message: boom.message, error: boom }));
    const rejection = new Event('unhandledrejection') as PromiseRejectionEvent;
    Object.defineProperty(rejection, 'reason', { value: new Error('no answer') });
    dispatchEvent(rejection);
    expect(sent.map((r) => [r.kind, r.message, r.page, r.build])).toEqual([
      ['error', 'x is undefined', '/home', 'studio-abc.js'],
      ['rejection', 'no answer', '/home', 'studio-abc.js'],
    ]);
    expect(sent[0].stack).toContain('x is undefined');
  });

  it('at most MOST a page load, and nothing once stopped', () => {
    const send = vi.fn();
    stop = startMonitoring({ app: 'phone', build: '1', sample: 0, send });
    for (let n = 0; n < MOST + 10; n++) dispatchEvent(new ErrorEvent('error', { message: 'error ' + n }));
    expect(send).toHaveBeenCalledTimes(MOST);
    stop();
    dispatchEvent(new ErrorEvent('error', { message: 'later' }));
    expect(send).toHaveBeenCalledTimes(MOST);
  });

  it("the studio's own times go with the measured pages only, at most TIMING_MOST each, a canvas's with its size", () => {
    const unmeasured = vi.fn();
    stop = startMonitoring({ app: 'studio', build: '1', sample: 0, send: unmeasured });
    timing('canvas_open', 500, 420);
    expect(unmeasured).not.toHaveBeenCalled();
    stop();
    const sent: Report[] = [];
    stop = startMonitoring({ app: 'studio', build: '1', page: () => '/canvas', sample: 1, send: (r) => sent.push(r) });
    timing('canvas_open', 640.123, 420);
    for (let n = 0; n < TIMING_MOST + 3; n++) timing('canvas_layout', 4);
    timing('page_change', Number.NaN);
    expect(sent[0]).toEqual({
      app: 'studio',
      kind: 'vital',
      message: 'canvas_open',
      value: 640.12,
      size: 420,
      page: '/canvas',
      build: '1',
    });
    expect(sent.filter((r) => r.message === 'canvas_layout')).toHaveLength(TIMING_MOST);
    expect(sent.some((r) => r.message === 'page_change')).toBe(false);
    stop();
    timing('canvas_open', 1);
    expect(sent).toHaveLength(1 + TIMING_MOST);
  });

  it('a menu click to the page drawn is page_change; a change with no click is not timed', async () => {
    const sent: Report[] = [];
    stop = startMonitoring({ app: 'studio', build: '1', sample: 1, send: (r) => sent.push(r) });
    pageShown(); // no click before it
    const nav = document.createElement('nav');
    const link = document.createElement('button'); // a menu item (a link would navigate jsdom away)
    nav.appendChild(link);
    document.body.appendChild(nav);
    link.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    pageShown();
    await new Promise((done) => setTimeout(done, 80));
    expect(sent.filter((r) => r.message === 'page_change')).toHaveLength(1);
    nav.remove();
  });
});

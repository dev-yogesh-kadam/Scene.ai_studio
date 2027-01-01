// Task 48A: a grid sent back to a card waits until the page has stopped moving (a page rising in moves every card, and a
// place measured then is off by what is left of it): only short animations are waited for, and at most a second.

import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { VirtualGrid } from './VirtualGrid';

const ITEMS = Array.from({ length: 40 }, (_, n) => ({ id: n + 1 }));
const SPOT = { id: 6, index: 5, offset: -20 }; // row 5 (one column, rows of 100 px), 20 px above the top of the view

type Fake = { playState: string; effect: { getComputedTiming: () => object }; finished: Promise<unknown> };
/** An animation running on the page around the grid; `end()` finishes it. */
function animation(timing: { iterations: number; endTime: number }) {
  let end = () => {};
  const finished = new Promise<void>((done) => (end = done));
  const fake: Fake = { playState: 'running', effect: { getComputedTiming: () => timing }, finished };
  return { fake, end };
}

let scrolls: number[] = [];
let running: Fake[] = [];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame'] });
  scrolls = [];
  running = [];
  vi.spyOn(window, 'scrollTo').mockImplementation(((options: ScrollToOptions) => {
    scrolls.push(options.top ?? NaN);
  }) as typeof window.scrollTo);
  // a card is 100 px tall; the grid starts at the top of the view
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const height = this.hasAttribute('data-vi') ? 100 : 0;
    return { top: 0, bottom: height, left: 0, right: 100, width: 100, height, x: 0, y: 0, toJSON: () => ({}) };
  });
  // jsdom has no animations: the page around the grid (the grid's parent) runs the ones a test gives it
  Object.defineProperty(HTMLElement.prototype, 'getAnimations', {
    configurable: true,
    value(this: HTMLElement) {
      return this.dataset.page != null ? running : [];
    },
  });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete (HTMLElement.prototype as { getAnimations?: unknown }).getAnimations;
});

function grid() {
  return render(
    <div data-page="">
      <VirtualGrid
        items={ITEMS}
        className="grid"
        role="feed"
        label="Library"
        restore={() => ({ spot: SPOT })}
        render={(item, cell) => <div key={item.id} role="article" {...cell} />}
      />
    </div>,
  );
}
const WANT = 5 * 100 - SPOT.offset; // where the view goes for the spot: row 5's top, 20 px above the view's top
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

it('waits for a short animation on the page before it measures where to go back to', async () => {
  const rising = animation({ iterations: 1, endTime: 675 });
  running = [rising.fake];
  grid();
  await wait(500);
  expect(scrolls).toEqual([]); // the page is still rising: not measured yet
  act(() => rising.end());
  await wait(50);
  expect(scrolls).toEqual([WANT]);
});

it('does not wait for an endless animation (a spinner)', async () => {
  running = [animation({ iterations: Infinity, endTime: Infinity }).fake];
  grid();
  await wait(50);
  expect(scrolls).toEqual([WANT]);
});

it('does not wait for a long animation', async () => {
  running = [animation({ iterations: 1, endTime: 5000 }).fake];
  grid();
  await wait(50);
  expect(scrolls).toEqual([WANT]);
});

it('goes back after a second at most, when a short animation does not finish', async () => {
  running = [animation({ iterations: 1, endTime: 675 }).fake]; // never finishes (paused, or its tab hidden)
  grid();
  await wait(900);
  expect(scrolls).toEqual([]);
  await wait(200);
  expect(scrolls).toEqual([WANT]);
});

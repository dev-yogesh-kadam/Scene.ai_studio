// Task 45: a section's file that fails to load reloads the console once only when the person opened that section; one
// fetched ahead because the pointer rested on its menu item fails quietly (no reload: a form being filled in stays).
import { render } from '@testing-library/react';
import { Suspense, type ComponentType } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { onPreloadError } from './preloadError';
import { part, section } from './sectionList';

/** A section whose file loads when `fail` is called (as Vite does: the preload error is told before the import fails). */
type Made = { Component: ComponentType; preload: () => void };
/** section() (a section's file with the query client) or part() (search, the notes, the sign-in page). */
function failing(as: (loader: () => Promise<{ default: ComponentType }>) => Made = section) {
  let fail: () => Event = () => new Event('none');
  const made = as(
    () =>
      new Promise((_, no) => {
        fail = () => {
          const told = new Event('vite:preloadError', { cancelable: true });
          window.dispatchEvent(told);
          no(new Error('Failed to fetch dynamically imported module'));
          return told;
        };
      }),
  );
  return { made, fail: () => fail() };
}

const reload = vi.fn();
beforeEach(() => {
  reload.mockClear();
  sessionStorage.clear();
  vi.stubGlobal('location', { ...window.location, reload });
  window.addEventListener('vite:preloadError', onPreloadError);
});
afterEach(() => {
  window.removeEventListener('vite:preloadError', onPreloadError);
  vi.unstubAllGlobals();
});

describe("a section's file that fails to load", () => {
  it('fetched ahead on a resting pointer: no reload, and asked again when opened', async () => {
    const { made, fail } = failing();
    made.preload();
    const told = fail();
    await new Promise((done) => setTimeout(done, 0));
    expect(reload).not.toHaveBeenCalled();
    expect(told.defaultPrevented).toBe(false);
    made.preload(); // asked again: the failure was not kept
    const again = fail();
    await new Promise((done) => setTimeout(done, 0));
    expect(again.defaultPrevented).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it('opened by the person: the console reloads once', async () => {
    const { made, fail } = failing();
    render(
      <Suspense fallback="loading">
        <made.Component />
      </Suspense>,
    );
    await new Promise((done) => setTimeout(done, 0));
    const told = fail();
    expect(told.defaultPrevented).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('search, the notes or the sign-in page opened by the person: a reload, even while a section is fetched ahead', async () => {
    const ahead = failing();
    ahead.made.preload(); // still being fetched: the pointer rests on a menu item
    const opened = failing(part);
    render(
      <Suspense fallback="loading">
        <opened.made.Component />
      </Suspense>,
    );
    await new Promise((done) => setTimeout(done, 0));
    const told = opened.fail();
    expect(told.defaultPrevented).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);
    ahead.fail();
  });

  it('search fetched ahead while the console is idle: no reload', async () => {
    const { made, fail } = failing(part);
    made.preload();
    const told = fail();
    await new Promise((done) => setTimeout(done, 0));
    expect(told.defaultPrevented).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });
});

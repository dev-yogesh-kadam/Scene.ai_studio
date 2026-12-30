// Task 40A review: a chosen sign-out asks every tab to save its canvas first (BroadcastChannel), waits a short while,
// and asks the user only when something is still not saved.

import { afterEach, expect, test, vi } from 'vitest';
import { answerSaveRequests, readyToSignOut, saveEverywhere } from './saveEverywhere';

const stops: (() => void)[] = [];
afterEach(() => stops.splice(0).forEach((stop) => stop()));
const channel = () => 'test-save-' + Math.random().toString(36).slice(2);

test('every tab saved: nothing unsaved, and the sign-out goes on without a question', async () => {
  const name = channel();
  const otherTab = vi.fn(() => Promise.resolve(false));
  stops.push(answerSaveRequests(otherTab, name));
  expect(await saveEverywhere(() => Promise.resolve(false), 2000, name)).toBe(false);
  expect(otherTab).toHaveBeenCalledTimes(1); // the other tab was asked to save
  const ask = vi.fn(() => Promise.resolve(true));
  expect(await readyToSignOut(ask, () => saveEverywhere(() => Promise.resolve(false), 2000, name))).toBe(true);
  expect(ask).not.toHaveBeenCalled();
});

test('another tab still unsaved, or not done in time: the user is asked, and Stay keeps them signed in', async () => {
  const name = channel();
  stops.push(answerSaveRequests(() => Promise.resolve(true), name));
  expect(await saveEverywhere(() => Promise.resolve(false), 2000, name)).toBe(true);

  const slow = channel();
  stops.push(answerSaveRequests(() => new Promise<boolean>(() => {}), slow)); // never answers
  const started = Date.now();
  expect(await saveEverywhere(() => Promise.resolve(false), 600, slow)).toBe(true);
  expect(Date.now() - started).toBeLessThan(2000); // bounded

  const stay = vi.fn(() => Promise.resolve(false));
  expect(await readyToSignOut(stay, () => saveEverywhere(() => Promise.resolve(true), 600, channel()))).toBe(false);
  expect(stay).toHaveBeenCalledTimes(1);
});

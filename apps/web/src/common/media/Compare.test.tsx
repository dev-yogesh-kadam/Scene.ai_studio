// Task 57: Compare two pictures or two videos. Different lengths (the shorter holds its last frame), different shapes,
// no sound, and the keyboard; only the facts that differ are listed; Approve is offered by the role.

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Compare, differences, hasSound, timesAt, zoomAt } from './Compare';
import type { Item } from './item';

const server = vi.hoisted(() => ({ refuse: false }));
vi.mock('../api', () => ({
  ApiError: Error,
  api: (_url: string, init?: { method?: string }) =>
    server.refuse && init?.method === 'PUT'
      ? Promise.reject(new Error('only a Manager may approve.'))
      : Promise.resolve({ ok: true, moved: null }),
}));
const told = vi.hoisted(() => vi.fn());
vi.mock('../components/Dialog', async (original) => ({
  ...(await original<typeof import('../components/Dialog')>()),
  tell: told,
}));

const take = (id: number, extra: Partial<Item> = {}): Item => ({
  id,
  name: `Take ${id}`,
  kind: 'video',
  workflow: 'video/x',
  filename: `${id}.mp4`,
  created: id,
  settings: { prompt: 'a fox in snow', model_name: 'Seedance 2.5' },
  context: { width: 1920, height: 1080, seed: 7, duration: 5 },
  cost: 30,
  ...extra,
});

/** jsdom's videos neither load nor play: each gets a duration and play/pause that only say so. */
function fakeVideos(lengths: number[]) {
  const videos = [...document.querySelectorAll('video')];
  videos.forEach((v, i) => {
    Object.defineProperty(v, 'duration', { value: lengths[i], configurable: true });
    let at = 0;
    Object.defineProperty(v, 'currentTime', { get: () => at, set: (t: number) => (at = t), configurable: true });
    let paused = true;
    Object.defineProperty(v, 'paused', { get: () => paused, configurable: true });
    v.play = vi.fn(() => {
      paused = false;
      return Promise.resolve();
    });
    v.pause = vi.fn(() => {
      paused = true;
    });
    fireEvent.loadedMetadata(v);
  });
  return videos;
}

describe('Compare: what it works out', () => {
  it('lists only the facts that differ', () => {
    expect(differences(take(1), take(2))).toEqual([]);
    const other = take(2, {
      settings: { prompt: 'a fox in rain', model_name: 'Wan 3' },
      context: { width: 1080, height: 1920, seed: 8 },
      cost: 45,
    });
    expect(differences(take(1), other).map(([label]) => label)).toEqual([
      'Model',
      'Prompt',
      'Seed',
      'Resolution',
      'Credits',
    ]);
    expect(differences(take(1), other).find(([l]) => l === 'Resolution')).toEqual([
      'Resolution',
      '1920 × 1080',
      '1080 × 1920',
    ]);
  });

  it('holds the shorter video at its end on the longer one’s timeline', () => {
    expect(timesAt(3, [5, 8])).toEqual([3, 3]);
    expect(timesAt(6.5, [5, 8])).toEqual([5, 6.5]);
    expect(timesAt(-1, [5, 8])).toEqual([0, 0]);
    expect(timesAt(4, [0, 8])).toEqual([0, 4]); // a length not known yet stays at the start
  });

  it('knows a silent video, and zooms about a point', () => {
    expect(hasSound(take(1))).toBe(true);
    expect(hasSound(take(1, { context: { audio: false } }))).toBe(false);
    expect(hasSound(take(1, { kind: 'image' }))).toBe(false);
    expect(zoomAt({ k: 1, x: 0, y: 0 }, 2, 100, 0)).toEqual({ k: 2, x: -100, y: 0 });
    expect(zoomAt({ k: 2, x: -100, y: 0 }, 0.25)).toEqual({ k: 1, x: 0, y: 0 }); // never smaller than fitted
  });
});

describe('Compare: on the page', () => {
  it('plays, pauses and seeks two videos of different lengths together, with the keyboard', () => {
    render(
      <Compare pair={[take(1), take(2, { context: { width: 1080, height: 1920, duration: 8 } })]} onGone={() => {}} />,
    );
    const [a, b] = fakeVideos([5, 8]);
    const dialog = screen.getByRole('dialog', { name: 'Compare' });
    expect(screen.getByText(/0\.0 s of 8\.0 s · 5\.0 s and 8\.0 s/)).toBeInTheDocument();
    fireEvent.keyDown(dialog, { key: ' ' });
    expect(a.play).toHaveBeenCalled();
    expect(b.play).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Pause both' })).toBeInTheDocument();
    fireEvent.keyDown(dialog, { key: ' ' });
    expect(a.pause).toHaveBeenCalled();
    fireEvent.keyDown(dialog, { key: 'ArrowRight', shiftKey: true }); // five seconds on, then one more
    fireEvent.keyDown(dialog, { key: 'ArrowRight' });
    expect([a.currentTime, b.currentTime]).toEqual([5, 6]); // the shorter holds at its end
    fireEvent.keyDown(dialog, { key: 'ArrowLeft' });
    expect([a.currentTime, b.currentTime]).toEqual([5, 5]);
    // the longer one leads; the shorter follows it while it can
    b.currentTime = 2;
    fireEvent.timeUpdate(b);
    expect(a.currentTime).toBe(2);
  });

  it('takes the sound from one side at a time, and says which has none', () => {
    render(<Compare pair={[take(1), take(2)]} onGone={() => {}} />);
    const [a, b] = fakeVideos([5, 5]);
    expect([a.muted, b.muted]).toEqual([false, true]);
    fireEvent.keyDown(screen.getByRole('dialog', { name: 'Compare' }), { key: 's' });
    expect([a.muted, b.muted]).toEqual([true, false]);
    fireEvent.click(screen.getAllByRole('button', { name: /Hear this|Sound on/ })[0]);
    expect([a.muted, b.muted]).toEqual([false, true]);
  });

  it('a silent video has no sound button, and the other side is heard', () => {
    render(<Compare pair={[take(1, { context: { audio: false, duration: 5 } }), take(2)]} onGone={() => {}} />);
    const [a, b] = fakeVideos([5, 5]);
    expect(screen.getByText('No sound')).toBeInTheDocument();
    expect([a.muted, b.muted]).toEqual([true, false]);
  });

  it('zooms and pans both pictures of different shapes together', () => {
    const wide = take(1, { kind: 'image', context: { width: 1920, height: 1080 } });
    const tall = take(2, { kind: 'image', context: { width: 1080, height: 1920 } });
    render(<Compare pair={[wide, tall]} onGone={() => {}} />);
    const dialog = screen.getByRole('dialog', { name: 'Compare' });
    const views = () => [...dialog.querySelectorAll('[data-view]')].map((n) => n.getAttribute('data-view'));
    expect(screen.getAllByRole('img')).toHaveLength(2);
    fireEvent.keyDown(dialog, { key: '+' });
    expect(views()).toEqual(['1.25,0,0', '1.25,0,0']);
    const stage = screen.getByTestId('compare-stage-1');
    act(() => {
      fireEvent.pointerDown(stage, { button: 0, clientX: 10, clientY: 10, pointerId: 1 });
      fireEvent.pointerMove(stage, { clientX: 40, clientY: 30, pointerId: 1 });
      fireEvent.pointerUp(stage, { pointerId: 1 });
    });
    expect(views()).toEqual(['1.25,30,20', '1.25,30,20']);
    fireEvent.keyDown(dialog, { key: '0' });
    expect(views()).toEqual(['1.00,0,0', '1.00,0,0']);
    expect(screen.getByText('Resolution')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Play both/ })).toBeNull(); // pictures don't play
  });

  it('offers Approve only to a role that may approve', () => {
    const { unmount } = render(<Compare pair={[take(1), take(2)]} role="creator" onGone={() => {}} />);
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    unmount();
    render(<Compare pair={[take(1), take(2, { approval: 'approved' })]} role="manager" onGone={() => {}} />);
    expect(screen.getAllByRole('button', { name: 'Approve' })).toHaveLength(1);
    expect(screen.getByText('Approved')).toBeInTheDocument();
  });

  it('approving shows on its side with no box to close; only a refusal is said', async () => {
    told.mockClear();
    const changed = vi.fn();
    const { unmount } = render(
      <Compare pair={[take(1), take(2)]} role="manager" onChanged={changed} onGone={() => {}} />,
    );
    fireEvent.click(screen.getAllByRole('button', { name: 'Approve' })[0]);
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(told).not.toHaveBeenCalled(); // no "Approved." box over Compare
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    unmount();
    server.refuse = true;
    try {
      render(<Compare pair={[take(1), take(2)]} role="manager" onGone={() => {}} />);
      fireEvent.click(screen.getAllByRole('button', { name: 'Approve' })[0]);
      await waitFor(() => expect(told).toHaveBeenCalledTimes(1));
      expect(told.mock.calls[0][0]).toMatch(/^Not changed\. Take 1: /);
    } finally {
      server.refuse = false;
    }
  });

  it('plays the shorter one again when a seek goes back before its end, and waits with the leader', () => {
    render(<Compare pair={[take(1), take(2, { context: { duration: 8 } })]} onGone={() => {}} />);
    const [a, b] = fakeVideos([5, 8]);
    const dialog = screen.getByRole('dialog', { name: 'Compare' });
    fireEvent.keyDown(dialog, { key: ' ' }); // both play
    expect([a.paused, b.paused]).toEqual([false, false]);
    fireEvent.keyDown(dialog, { key: 'ArrowRight', shiftKey: true });
    fireEvent.keyDown(dialog, { key: 'ArrowRight' }); // 6 s: past the shorter one's end
    expect(a.paused).toBe(true);
    expect(b.paused).toBe(false);
    fireEvent.keyDown(dialog, { key: 'ArrowLeft', shiftKey: true }); // back to 1 s: it plays again
    expect(a.currentTime).toBe(1);
    expect(a.paused).toBe(false);
    // the leader (the longer) waits for its data: the follower waits too, then both go on
    fireEvent(b, new Event('waiting'));
    expect(a.paused).toBe(true);
    fireEvent(b, new Event('playing'));
    expect(a.paused).toBe(false);
  });
});

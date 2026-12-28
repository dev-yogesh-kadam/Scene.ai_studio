// The paper plane under the clock of a frame being made (Task 27, G4): it flies its route over and over with full
// motion, and stands still with calm motion (Less, or Auto on a computer that asks for less), starting again when the
// setting changes back. And the Motion setting itself: Full when nothing is kept in the studio, Auto in the console.
import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { applyMotion, motionChoice } from '../../hooks/useAppearance';
import { Flight } from './Film';

const root = document.documentElement;

describe('the paper plane', () => {
  let frames: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    frames = vi.spyOn(window, 'requestAnimationFrame').mockImplementation(() => 1);
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {});
  });
  afterEach(() => {
    vi.restoreAllMocks();
    delete root.dataset.motion;
  });

  it('flies with full motion', () => {
    root.dataset.motion = 'full';
    render(<Flight />);
    expect(frames).toHaveBeenCalled();
  });

  it('stands still with calm motion, and flies again once the setting is Full', async () => {
    root.dataset.motion = 'calm';
    render(<Flight />);
    expect(frames).not.toHaveBeenCalled();
    await act(async () => {
      root.dataset.motion = 'full';
      await new Promise((r) => setTimeout(r)); // the attribute's observer answers after this task
    });
    expect(frames).toHaveBeenCalled();
  });
});

describe('the Motion setting', () => {
  afterEach(() => {
    localStorage.removeItem('scene.motion');
    delete root.dataset.app;
  });

  it('is Full in the studio when nothing is kept, and Auto in the console', () => {
    root.dataset.app = 'studio';
    expect(motionChoice()).toBe('full');
    delete root.dataset.app;
    expect(motionChoice()).toBe('system');
  });

  it('keeps every choice, Auto too (with nothing kept the studio would move in full)', () => {
    root.dataset.app = 'studio';
    for (const choice of ['calm', 'system', 'full'] as const) {
      applyMotion(choice);
      expect(localStorage.getItem('scene.motion')).toBe(choice);
      expect(motionChoice()).toBe(choice);
    }
  });
});

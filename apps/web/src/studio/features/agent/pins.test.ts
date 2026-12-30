import { describe, expect, it } from 'vitest';
import type { WorkflowRow } from '../jobs/jobForm';
import { aboutOf, choosePin, clearKind, livePins, onePerKind, pinTabs, secondsOf } from './pins';

const ROWS: WorkflowRow[] = [
  {
    id: 'video/@seedance_2_5',
    kind: 'video',
    title: 'Seedance 2.5',
    source: 'generation',
    provider: true,
    model: 'seedance_2_5',
    description: 'Strong motion and character consistency, 4 to 15 seconds. 9 credits per second at 480p.',
  },
  {
    id: 'video/@kling_3_0_turbo',
    kind: 'video',
    title: 'Kling 3.0 Turbo',
    source: 'generation',
    provider: true,
    model: 'kling_3_0_turbo',
  },
  {
    id: 'image/@nano-banana-pro',
    kind: 'image',
    title: 'Nano Banana Pro',
    source: 'generation',
    provider: true,
    model: 'nano-banana-pro',
  },
  {
    id: 'audio/@music',
    kind: 'audio',
    title: 'Music',
    source: 'generation',
    provider: true,
    model: 'music',
    description: 'A background-music track, 10 to 120 seconds.',
  },
  { id: 'video/@broken', kind: 'video', title: 'Broken', error: 'unreadable' },
];

describe('the workflows for a chat', () => {
  it('are tabs by kind, each model on its own in the order listed', () => {
    const tabs = pinTabs(ROWS);
    expect(tabs.map((t) => t.label)).toEqual(['Image', 'Video', 'Audio']);
    const video = tabs[1];
    expect(video.models.map((m) => m.value)).toEqual(['video/@seedance_2_5', 'video/@kling_3_0_turbo']); // a broken one is left out
    expect(video.models[0]).toMatchObject({
      title: 'Seedance 2.5',
      about: 'Strong motion and character consistency, 4 to 15 seconds.',
      meta: ['4–15 s'],
    });
    expect(video.models[1]).toMatchObject({ title: 'Kling 3.0 Turbo', about: '', meta: [] }); // no description: its name alone
    expect(tabs[2].models[0]).toMatchObject({ value: 'audio/@music', meta: ['10–120 s'] });
  });

  it('show the studio’s facts and the console’s marks when the listing has them', () => {
    const video = pinTabs([
      {
        id: 'video/@seedance_2_5',
        kind: 'video',
        title: 'Seedance 2.5',
        description: 'Strong motion, 4 to 15 seconds.',
        resolution: '1080p',
        seconds: { min: 4, max: 12 },
        sound: true,
        featured: true,
        new: true,
      },
    ]).find((t) => t.kind === 'video')!;
    expect(video.models[0]).toMatchObject({ meta: ['1080p', '4–12 s'], sound: true, featured: true, isNew: true });
  });

  it('always have Image, Video and Audio, and mark the ComfyUI workflows', () => {
    expect(pinTabs([]).map((t) => t.kind)).toEqual(['image', 'video', 'audio']); // no models yet: empty tabs
    const [image] = pinTabs([
      { id: 'image/flux_t2i', kind: 'image', title: 'Flux', source: 'comfyui' },
      { id: 'image/@nano-banana-pro', kind: 'image', title: 'Nano Banana Pro', source: 'generation', provider: true },
    ]);
    expect(image.models.map((m) => m.comfyui)).toEqual([true, false]);
  });

  it('say no prices and read lengths as people do', () => {
    expect(aboutOf('2K 18, 4K 36 credits per image.')).toBe('');
    expect(secondsOf('Clips of 3-15 s')).toBe('3–15 s');
    expect(secondsOf('Up to 22 s')).toBe('');
  });

  // Changed on purpose in Task 33: one model at a time in each tab (several ticks a tab before)
  it('are one a kind: choosing another replaces it, the chosen one again or "Agent selects" clears it', () => {
    let pins = choosePin([], 'video/@seedance_2_5');
    pins = choosePin(pins, 'image/@nano-banana-pro'); // one image and one video together: a film needs both
    expect(pins).toEqual(['video/@seedance_2_5', 'image/@nano-banana-pro']);
    expect(choosePin(pins, 'video/@kling')).toEqual(['image/@nano-banana-pro', 'video/@kling']); // replaced
    expect(choosePin(pins, 'video/@seedance_2_5')).toEqual(['image/@nano-banana-pro']); // again: the agent selects
    expect(clearKind(pins, 'video')).toEqual(['image/@nano-banana-pro']);
  });

  it('of an older chat with several of one kind, keep the one chosen last of each', () => {
    const old = ['video/@a', 'image/@x', 'video/@b', 'image/@y', 'video/@a'];
    expect(onePerKind(old)).toEqual(['image/@y', 'video/@a']);
    expect(onePerKind(['video/@a', 'video/@b', 'video/@c', 'video/@d'])).toEqual(['video/@d']);
    // changing something then starts from that one alone
    expect(choosePin(['video/@a', 'video/@b', 'video/@c', 'video/@d'], 'image/@x')).toEqual(['video/@d', 'image/@x']);
    expect(onePerKind([])).toEqual([]);
  });
});

describe('livePins', () => {
  it('drops a pin to a model that is no longer offered, so its kind goes back to the agent', () => {
    const tabs = pinTabs(ROWS);
    expect(livePins(['video/@video_lipsync', 'video/@seedance_2_5'], tabs)).toEqual(['video/@seedance_2_5']);
    expect(livePins(['video/@video_lipsync'], tabs)).toEqual([]);
    expect(livePins(['video/@broken'], tabs)).toEqual([]);
  });
  it('keeps the pins when no model could be listed', () => {
    expect(livePins(['video/@video_lipsync'], pinTabs([]))).toEqual(['video/@video_lipsync']);
  });
});

describe('locked paid models (Task 34)', () => {
  const comfy: WorkflowRow = { id: 'video/@h3', kind: 'video', title: 'H3', source: 'comfyui', provider: true };
  const locked = (row: WorkflowRow): WorkflowRow => ({ ...row, locked: 'purchase' });
  const models = {
    org: 'Kite Films',
    ref: 'ORGabcdefghijklm',
    choice: 'comfyui' as const,
    none_left: {},
    locked: ['video/@seedance_2_5', 'audio/@music'],
    need_credits: { music: 'These need purchased credits.' },
    purchase: { title: 'Purchase credits to use this model', text: '{model} is a paid model.', ask: 'Ask the Owner.' },
  };
  const rows = [locked(ROWS[0]), comfy, locked(ROWS[3])];

  it('are listed after the models it can use, flagged, with the words of the pop-up and the line of an empty kind', () => {
    const tabs = pinTabs(rows, models);
    const video = tabs.find((t) => t.kind === 'video')!;
    expect(video.models.map((m) => [m.value, m.locked])).toEqual([
      ['video/@h3', false],
      ['video/@seedance_2_5', true],
    ]);
    expect(video.purchase?.title).toBe('Purchase credits to use this model');
    const audio = tabs.find((t) => t.kind === 'audio')!;
    expect(audio.models.every((m) => m.locked)).toBe(true);
    expect(audio.need).toBe('These need purchased credits.');
  });

  it('are never a pin: an old pin to one is dropped', () => {
    const tabs = pinTabs(rows, models);
    expect(livePins(['video/@seedance_2_5', 'video/@h3'], tabs)).toEqual(['video/@h3']);
    expect(livePins(['audio/@music'], pinTabs([locked(ROWS[3])], models))).toEqual([]);
  });

  it('change nothing where every model may be used (Both)', () => {
    expect(pinTabs(ROWS).flatMap((t) => t.models).some((m) => m.locked)).toBe(false);
  });
});

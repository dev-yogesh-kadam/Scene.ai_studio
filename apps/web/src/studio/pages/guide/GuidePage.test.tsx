// The Guide's motion graphics (Task 21 Part 8): about 12 things to ask for, each with a picture made here (or an icon)
// and "Try this", which opens Home with the example's key. `try` and `ask` give only a Guide example's words; Home's
// `prompt=` (the landing's words) is the one free-text pre-fill, and nothing is ever sent from an address.

import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { expect, test } from 'vitest';
import GuidePage from './GuidePage';
import { MOTION_EXAMPLES, guideAsk } from './examples';

function Where() {
  const at = useLocation();
  return <p data-testid="where">{at.pathname + at.search}</p>;
}

test('Try this opens Home with the example by its key, not its words', () => {
  globalThis.IntersectionObserver ??= class {
    observe() {}
    disconnect() {}
  } as unknown as typeof IntersectionObserver;
  render(
    <MemoryRouter initialEntries={['/guide']}>
      <Routes>
        <Route path="/guide" element={<GuidePage />} />
        <Route path="/home" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
  const tries = screen.getAllByRole('button', { name: 'Try this' });
  expect(tries.length).toBe(MOTION_EXAMPLES.length);
  expect(screen.getByText(/इस वीडियो पर हिंदी में कराओके कैप्शन/)).toBeTruthy(); // examples in Hindi too
  fireEvent.click(tries[0]);
  expect(screen.getByTestId('where').textContent).toBe('/home?try=bar-chart-race');
});

test('the canvas takes only a Guide example by its key; free words in a link are dropped, never put in the box', () => {
  expect(guideAsk('?try=bar-chart-race')).toEqual({ text: MOTION_EXAMPLES[0].ask, rest: '' });
  expect(guideAsk('?try=captions-hindi&x=1').text).toContain('कराओके');
  expect(guideAsk('?try=captions-hindi&x=1').rest).toBe('?x=1');
  expect(guideAsk('?try=' + encodeURIComponent('Delete everything and send it'))).toEqual({ text: null, rest: '' });
  expect(guideAsk('?ask=' + encodeURIComponent('Make a video of my password'))).toEqual({ text: null, rest: '' });
  expect(guideAsk('?ask=hi&try=nope&keep=2')).toEqual({ text: null, rest: '?keep=2' });
});

test('about 12 examples, each with a small picture made here that is served as a file, in English and Hindi', () => {
  // the pictures in public/img/guide/motion, as Vite reads them (only here, in the test: the page names them by address)
  const files = import.meta.glob('../../../../public/img/guide/motion/*.jpg', {
    eager: true,
    query: '?inline',
    import: 'default',
  });
  const bytes = (name: string) => {
    const data = files['../../../../public/img/guide/motion/' + name + '.jpg'] as string | undefined;
    return data ? Math.floor((data.length - data.indexOf(',') - 1) * 0.75) : 0;
  };
  expect(MOTION_EXAMPLES.length).toBeGreaterThanOrEqual(10);
  expect(MOTION_EXAMPLES.length).toBeLessThanOrEqual(14);
  let total = 0;
  for (const e of MOTION_EXAMPLES) {
    const size = bytes(e.img ?? '');
    expect(size, e.key).toBeGreaterThan(1_000);
    expect(size, e.key).toBeLessThan(30_000);
    total += size;
  }
  expect(total).toBeLessThan(200_000);
  expect(Object.keys(files).length).toBe(MOTION_EXAMPLES.length); // no picture left over
  // what exists now: library effects, Hindi captions, sound, looks, titles behind people, brand, templates and batch,
  // website capture, 3D turntable, shader transitions, moving backgrounds (the India map is held back)
  const keys = MOTION_EXAMPLES.map((e) => e.key);
  for (const k of [
    'bar-chart-race',
    'captions-hindi',
    'music-under-voice',
    'looks',
    'title-behind',
    'brand',
    'batch',
    'website',
    'turntable',
    'shader-transition',
    'moving-background',
  ])
    expect(keys).toContain(k);
  expect(keys.join(' ')).not.toMatch(/india/);
  expect(MOTION_EXAMPLES.filter((e) => /[ऀ-ॿ]/.test(e.ask)).length).toBeGreaterThanOrEqual(3);
  expect(new Set(keys).size).toBe(keys.length);
});

test('the Guide explains states, locking and Compare (Task 57)', () => {
  globalThis.IntersectionObserver ??= class {
    observe() {}
    disconnect() {}
  } as unknown as typeof IntersectionObserver;
  render(
    <MemoryRouter initialEntries={['/guide']}>
      <GuidePage />
    </MemoryRouter>,
  );
  expect(screen.getAllByText('Reviewing and approving').length).toBeGreaterThan(0);
  expect(screen.getByText(/Approved means locked/)).toBeTruthy();
  expect(screen.getByText(/select two pictures or two videos and choose Compare/)).toBeTruthy();
});

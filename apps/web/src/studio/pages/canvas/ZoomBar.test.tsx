// The zoom bar's hints name the keys the shortcut sheet names (Shift + 0, Shift + 1), and the 100% button zooms to 1.
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, test, vi } from 'vitest';
import { CANVAS } from '../../features/shortcuts/shortcutSheet';
import { ZoomBar } from './Toolbar';

test('the zoom bar says Shift + 0 and Shift + 1, as the shortcut sheet does', () => {
  const zoomTo = vi.fn();
  const camera = { subscribe: () => () => {}, zoom: () => 100, zoomTo, cam: { k: 1 } };
  const onFit = vi.fn();
  render(<ZoomBar camera={camera as never} mapOn={false} onMap={() => {}} onFit={onFit} />);
  fireEvent.click(screen.getByTitle('Zoom to 100% (Shift + 0)'));
  expect(zoomTo).toHaveBeenCalledWith(1);
  fireEvent.click(screen.getByTitle('Fit everything (Shift + 1)'));
  expect(onFit).toHaveBeenCalledTimes(1);
  const keys = Object.fromEntries(CANVAS.flatMap((group) => group.keys).map(([name, k]) => [name, k.join(' + ')]));
  expect(keys['Zoom to 100%']).toBe('Shift + 0');
  expect(keys['Zoom to fit']).toBe('Shift + 1');
});

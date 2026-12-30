// Task 40B: the canvas's earlier versions: the list says when and who; Restore asks first and does nothing on No; a yes
// restores and hands the new versions on; a refusal is shown; a viewer's tools have no entry.

import { createRef } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, test, vi } from 'vitest';
import { Tools } from './Toolbar';
import { restoreMessage, VersionsList, type CanvasVersion } from './Versions';

const NOW = Date.now() / 1000;
const LIST: CanvasVersion[] = [
  { id: 7, kind: 'canvas', at: NOW - 3600, by: 'Ada' },
  { id: 6, kind: 'canvas-marks', at: NOW - 7200, by: '' },
];

test('the list says when each was saved, by whom and what it holds; Restore asks first', async () => {
  const load = vi.fn(async () => ({ versions: LIST }));
  const restore = vi.fn(async () => ({ ok: true as const, revs: { canvas: 9, 'canvas-marks': 4 } }));
  const confirm = vi.fn(async () => false);
  const onRestored = vi.fn();
  render(<VersionsList project={5} onRestored={onRestored} load={load} restore={restore} confirm={confirm} />);
  const rows = await screen.findAllByRole('listitem');
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain('Ada');
  expect(rows[0].textContent).toContain('1h ago');
  expect(rows[0].textContent).toContain('Frames and shots');
  expect(rows[1].textContent).toContain('Unknown'); // who saved it is not known
  expect(rows[1].textContent).toContain('Texts, drawings and moved frames');
  expect(load).toHaveBeenCalledWith(5);

  fireEvent.click(screen.getAllByRole('button', { name: 'Restore' })[0]);
  await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
  const asked = (confirm.mock.calls[0] as unknown as [{ message: string }])[0].message;
  expect(asked).toMatch(/^Frames and shots will go back to .+\. Texts, drawings and moved frames stay as they are\./);
  expect(restore).not.toHaveBeenCalled(); // No: nothing changes

  confirm.mockResolvedValueOnce(true);
  fireEvent.click(screen.getAllByRole('button', { name: 'Restore' })[0]);
  await waitFor(() => expect(onRestored).toHaveBeenCalledWith({ canvas: 9, 'canvas-marks': 4 }));
  expect(restore).toHaveBeenCalledWith(5, 7);
});

test('a refused restore says why, and an empty history says how it fills', async () => {
  const restore = vi.fn(async () => {
    throw new Error('As viewer in this project you can’t do that.');
  });
  const { unmount } = render(
    <VersionsList
      project={5}
      onRestored={() => {}}
      load={async () => ({ versions: LIST })}
      restore={restore}
      confirm={async () => true}
    />,
  );
  fireEvent.click((await screen.findAllByRole('button', { name: 'Restore' }))[1]);
  expect((await screen.findByRole('alert')).textContent).toContain('viewer');
  unmount();
  render(<VersionsList project={5} onRestored={() => {}} load={async () => ({ versions: [] })} />);
  expect(await screen.findByText(/No earlier versions yet/)).toBeTruthy();
});

test("a viewer's tools have no Earlier versions; a creator's have it", () => {
  const props = {
    tool: 'move' as const,
    onTool: () => {},
    picker: createRef<HTMLInputElement>(),
    libraryOpen: false,
    onFiles: () => {},
    onLibrary: () => {},
  };
  const opened = vi.fn();
  const { unmount } = render(<Tools {...props} readOnly onVersions={opened} />);
  expect(screen.queryByRole('button', { name: 'Earlier versions' })).toBeNull();
  unmount();
  render(<Tools {...props} onVersions={opened} />);
  fireEvent.click(screen.getByRole('button', { name: 'Earlier versions' }));
  expect(opened).toHaveBeenCalledTimes(1);
});

test('Restore says which board goes back and that the other stays', () => {
  expect(restoreMessage(LIST[1])).toMatch(
    /^Texts, drawings and moved frames will go back to .+\. Frames and shots stay as they are\./,
  );
});

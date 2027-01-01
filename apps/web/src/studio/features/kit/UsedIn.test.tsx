// Task 52B: "Used in 6 shots" on a NeuralCore entry, and once its picture changed, the shots made with the old one,
// priced, none ticked; the ticked ones go to the agent's box (never made by themselves); Leave them is kept.

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { CastEntry } from '@scene/shared/api/kit';

const api = vi.hoisted(() => ({
  entryUsed: vi.fn(),
  leaveUsed: vi.fn(),
}));
vi.mock('@scene/shared/api/kit', () => api);

import { UsedDialog, UsedLine, askLine, oldLine } from './UsedIn';

const MAYA = { id: 4, name: 'Maya', type: 'character', kind: 'image', used: { used: 6, old: 2 } } as CastEntry;
const FOUND = {
  may_leave: true,
  used: 6,
  old: 2,
  left: false,
  shots: [
    { id: 11, name: 'Shot 1', kind: 'video', project_id: 3, created: 1, old: true, before: false, credits: 300 },
    { id: 12, name: 'Shot 2', kind: 'video', project_id: 3, created: 1, old: false, before: true, credits: 200 },
    { id: 13, name: 'Shot 3', kind: 'video', project_id: 3, created: 1, old: false, before: false },
  ],
};

describe('which shots used an entry', () => {
  it('shows a Viewer the shots without Leave them or Make again', async () => {
    api.entryUsed.mockResolvedValue({ ...FOUND, may_leave: false });
    render(<UsedDialog entry={MAYA} old onLeft={() => {}} close={() => {}} />);
    await waitFor(() => expect(screen.getByText('Shot 1')).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'Leave them' })).toBeNull();
    expect(screen.queryAllByRole('checkbox')).toEqual([]);
  });

  it('says how many used it and how many with the old picture', () => {
    render(<UsedLine entry={MAYA} onLeft={() => {}} />);
    expect(screen.getByText('Used in 6 shots')).toBeTruthy();
    expect(screen.getByText(oldLine(2))).toBeTruthy();
    const { container } = render(<UsedLine entry={{ ...MAYA, used: undefined }} onLeft={() => {}} />);
    expect(container.innerHTML).toBe('');
  });

  it('offers the old ones priced and none ticked; the ticked go to the agent', async () => {
    api.entryUsed.mockResolvedValue(FOUND);
    const onAsk = vi.fn();
    const close = vi.fn();
    render(<UsedDialog entry={MAYA} old onAsk={onAsk} onLeft={() => {}} close={close} />);
    await waitFor(() => expect(screen.getByText('Shot 1')).toBeTruthy());
    expect(api.entryUsed).toHaveBeenCalledWith(4, true);
    expect(screen.queryByText('Shot 3')).toBeNull(); // made with the new picture: not offered
    expect(screen.getByText('30 cr')).toBeTruthy();
    expect(screen.getByText('made before the change')).toBeTruthy();
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes.map((b) => b.checked)).toEqual([false, false]);
    const go = screen.getByRole('button', { name: 'Tick the shots to make again' }) as HTMLButtonElement;
    expect(go.disabled).toBe(true);
    fireEvent.click(boxes[1]);
    fireEvent.click(screen.getByRole('button', { name: 'Make 1 shot again' }));
    expect(onAsk).toHaveBeenCalledWith(askLine(MAYA, 1), [{ id: 12, name: 'Shot 2', kind: 'video' }]);
    expect(close).toHaveBeenCalledWith(true);
  });

  it('keeps Leave them', async () => {
    api.entryUsed.mockResolvedValue(FOUND);
    api.leaveUsed.mockResolvedValue({ ok: true });
    const onLeft = vi.fn();
    render(<UsedDialog entry={MAYA} old onLeft={onLeft} close={() => {}} />);
    await waitFor(() => expect(screen.getByText('Shot 1')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Leave them' }));
    await waitFor(() => expect(onLeft).toHaveBeenCalled());
    expect(api.leaveUsed).toHaveBeenCalledWith(4);
  });
});

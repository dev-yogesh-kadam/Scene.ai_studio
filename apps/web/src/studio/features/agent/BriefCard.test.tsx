// Task 51: the brief card: one quiet line, "Add a brief" when empty (only for those who may edit), never in Assets; a
// viewer reads; a module field kept for this module only, with a way back; a save someone else made meanwhile is said;
// the plan card says when a plan passes the brief's budget.

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@scene/shared/api/client';
import type { BriefView } from '@scene/shared/api/brief';
import type { Run } from './types';

const briefRead = vi.fn();
const briefSave = vi.fn();
vi.mock('@scene/shared/api/brief', async () => {
  const real = await vi.importActual<typeof import('@scene/shared/api/brief')>('@scene/shared/api/brief');
  return { ...real, briefRead: (...a: unknown[]) => briefRead(...a), briefSave: (...a: unknown[]) => briefSave(...a) };
});
const { BriefCard, briefChanges, briefLine } = await import('./BriefCard');
const { overBudget } = await import('./PlanView');

const LABELS = { goal: 'Goal', shape: 'Shape', length: 'Length', language: 'Language', tone: 'Tone and look' };
const viewOf = (over: Partial<BriefView>): BriefView => ({
  project: {},
  module: {},
  fields: {},
  own: [],
  versions: { project: 0, module: 0 },
  can_edit: true,
  where: 'module',
  labels: LABELS,
  makes: ['draft', 'standard', 'final'],
  ...over,
});
const PROJECT = { length: '30 s', shape: '9:16', language: 'Hindi', tone: 'Premium' };

beforeEach(() => {
  briefRead.mockReset();
  briefSave.mockReset();
});

describe('the brief line', () => {
  it('reads length, shape, language and tone', () => {
    expect(briefLine(PROJECT)).toBe('30 s · 9:16 · Hindi · Premium');
    expect(briefLine({})).toBe('');
    expect(briefLine({ audience: 'kids 8-12' })).toBe('kids 8-12'); // an old brief with none of them
  });

  it('is one closed line that opens only when clicked, and says Add a brief when empty', async () => {
    briefRead.mockResolvedValue(viewOf({ project: PROJECT, fields: PROJECT, versions: { project: 5, module: 0 } }));
    const { unmount } = render(<BriefCard project={7} />);
    const line = await screen.findByRole('button', { name: /Brief: 30 s · 9:16 · Hindi · Premium/ });
    expect(line.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText('Tone and look')).toBeNull();
    fireEvent.click(line);
    expect(screen.getByText('Tone and look')).toBeTruthy();
    unmount();
    briefRead.mockResolvedValue(viewOf({}));
    render(<BriefCard project={8} />);
    expect(await screen.findByRole('button', { name: 'Add a brief' })).toBeTruthy();
  });

  it('shows nothing in Assets, and nothing to a viewer when there is no brief', async () => {
    briefRead.mockResolvedValue(viewOf({ where: 'assets', project: PROJECT, fields: PROJECT }));
    const { container, unmount } = render(<BriefCard project={9} />);
    await waitFor(() => expect(briefRead).toHaveBeenCalled());
    expect(container.querySelector('[data-brief]')).toBeNull();
    unmount();
    briefRead.mockResolvedValue(viewOf({ can_edit: false }));
    const second = render(<BriefCard project={10} />);
    await waitFor(() => expect(briefRead).toHaveBeenCalledTimes(2));
    expect(second.container.querySelector('[data-brief]')).toBeNull();
  });

  it('lets a viewer read the fields, with no box to type in', async () => {
    briefRead.mockResolvedValue(viewOf({ can_edit: false, project: PROJECT, fields: PROJECT }));
    render(<BriefCard project={7} />);
    fireEvent.click(await screen.findByRole('button', { name: /Brief:/ }));
    expect(screen.getByText('Premium')).toBeTruthy();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
  });
});

describe('saving', () => {
  it('saves a field for this module only, and the way back gives it to the project again', () => {
    const view = viewOf({ project: PROJECT, fields: PROJECT });
    const values = { ...PROJECT, shape: '16:9' } as Record<string, string>;
    expect(briefChanges(view, { values, only: { shape: true } })).toEqual({ project: null, module: { shape: '16:9' } });
    // not ticked: the project's brief changes
    expect(briefChanges(view, { values, only: {} })).toEqual({ project: { ...PROJECT, shape: '16:9' }, module: null });
    // a module field taken back
    const own = viewOf({
      project: PROJECT,
      module: { shape: '16:9' },
      fields: { ...PROJECT, shape: '16:9' },
      own: ['shape'],
    });
    expect(briefChanges(own, { values: { ...PROJECT }, only: { shape: false } })).toEqual({
      project: null,
      module: {},
    });
  });

  it('says so when someone else saved first, and shows their version', async () => {
    const view = viewOf({ where: 'project', project: PROJECT, fields: PROJECT, versions: { project: 5, module: 0 } });
    const theirs = viewOf({
      where: 'project',
      project: { ...PROJECT, tone: 'Gritty' },
      fields: { ...PROJECT, tone: 'Gritty' },
      versions: { project: 6, module: 0 },
    });
    briefRead.mockResolvedValue(view);
    briefSave.mockRejectedValue(new ApiError(409, 'stale', { detail: 'stale', current: theirs }));
    render(<BriefCard project={7} />);
    fireEvent.click(await screen.findByRole('button', { name: /Brief:/ }));
    fireEvent.change(screen.getByDisplayValue('Premium'), { target: { value: 'Warm' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/Someone else saved this brief/);
    expect(briefSave).toHaveBeenCalledWith(7, 'project', { ...PROJECT, tone: 'Warm' }, 5);
    expect(screen.getByDisplayValue('Gritty')).toBeTruthy();
  });
});

describe('the budget on the plan card', () => {
  it('is said only when the plan passes it', () => {
    const run = { total: 450, briefBudget: 300 } as Run;
    expect(overBudget(run)).toBe(true);
    expect(overBudget({ ...run, total: 300 })).toBe(false);
    expect(overBudget({ ...run, briefBudget: null })).toBe(false);
  });
});

describe('how to make it', () => {
  it('says Draft or Final on the line, never Standard', () => {
    expect(briefLine({ ...PROJECT, make: 'final' })).toBe('30 s · 9:16 · Hindi · Premium · Final');
    expect(briefLine({ ...PROJECT, make: 'standard' })).toBe('30 s · 9:16 · Hindi · Premium');
  });

  it('is chosen on the card and saved with the brief', async () => {
    briefRead.mockResolvedValue(
      viewOf({ where: 'project', project: PROJECT, fields: PROJECT, versions: { project: 5, module: 0 } }),
    );
    briefSave.mockImplementation(async (_p: number, _s: string, fields: Record<string, unknown>) =>
      viewOf({ where: 'project', project: fields, fields, versions: { project: 6, module: 0 } }),
    );
    render(<BriefCard project={7} />);
    fireEvent.click(await screen.findByRole('button', { name: /Brief:/ }));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'draft' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(briefSave).toHaveBeenCalledWith(7, 'project', { ...PROJECT, make: 'draft' }, 5));
  });
});

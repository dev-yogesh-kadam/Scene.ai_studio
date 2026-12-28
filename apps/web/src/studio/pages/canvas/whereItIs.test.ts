// Task 29 Fix 4 (review): where an item is, when it is not on the canvas, says only what the server knows. An item in
// no project, or one seen from All work, is never "kept with the conversation".

import { beforeEach, describe, expect, it, vi } from 'vitest';

const items = new Map<number, unknown>();
const pages = new Map<number, unknown>();
vi.mock('@scene/shared/api/items', () => ({
  oneItem: (id: number) => (items.has(id) ? Promise.resolve(items.get(id)) : Promise.reject(new Error('404'))),
}));
vi.mock('../../../common/api', () => ({
  api: (path: string) => {
    const id = Number(path.split('/').pop());
    return pages.has(id) ? Promise.resolve(pages.get(id)) : Promise.reject(new Error('404'));
  },
}));

const { whereItIs } = await import('./whereItIs');

const PAGE = {
  project: { id: 10, ref: 'PRJaaaaaaaaaaaaa', name: 'Diwali' },
  modules: [
    { id: 10, ref: 'PRJaaaaaaaaaaaaa', name: 'Module 1' },
    { id: 11, ref: 'MODbbbbbbbbbbbbb', name: 'Module 2' },
  ],
};

describe('whereItIs', () => {
  beforeEach(() => {
    items.clear();
    pages.clear();
    pages.set(11, PAGE);
    pages.set(10, PAGE);
  });

  it('says an item is gone when the server no longer has it', async () => {
    expect(await whereItIs(1, 11)).toEqual({ gone: true });
  });

  it('calls only a working file of this module "kept with the conversation"', async () => {
    items.set(1, { id: 1, project_id: 11, run: 'tab1-abc' });
    items.set(2, { id: 2, project_id: 11, run: '' });
    expect(await whereItIs(1, 11)).toEqual({ kept: true });
    expect(await whereItIs(2, 11)).toEqual({}); // here but not drawn: only "not on this canvas"
  });

  it('never says so of an item in no project, nor of one seen from All work', async () => {
    items.set(3, { id: 3, project_id: null, run: 'tab1-abc' });
    items.set(4, { id: 4, project_id: 11, run: 'tab1-abc', project_name: 'Module 2' });
    expect(await whereItIs(3, 11)).toEqual({});
    expect(await whereItIs(3, 0)).toEqual({});
    expect(await whereItIs(4, 0)).toEqual({
      module: 'Diwali › Module 2',
      path: '/canvas/PRJaaaaaaaaaaaaa/module/MODbbbbbbbbbbbbb',
    });
  });

  it('names another module, with its address only when the person may open it', async () => {
    items.set(5, { id: 5, project_id: 10, run: '' });
    expect(await whereItIs(5, 11)).toEqual({ module: 'Diwali › Module 1', path: '/canvas/PRJaaaaaaaaaaaaa' });
    items.set(6, { id: 6, project_id: 99, run: '', project_name: 'Their film' });
    expect(await whereItIs(6, 11)).toEqual({ module: 'Their film' });
  });
});

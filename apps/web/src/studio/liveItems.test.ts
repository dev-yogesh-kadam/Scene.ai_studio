import { InfiniteQueryObserver, QueryClient, QueryObserver, type InfiniteData } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import type { ProjectRow } from '@scene/shared/types/api';
import type { Item } from '../common/media/item';
import { applyItemEvents, FETCH_MOST_MS, fetchItems, fits, libraryListsOld, type LiveItem } from './liveItems';

type Page = { items: Item[]; next_cursor: string | null };

const item = (id: number, more: Partial<LiveItem> = {}): LiveItem => ({
  id,
  name: 'Item ' + id,
  kind: 'image',
  workflow: 'image/x',
  filename: id + '.png',
  created: id,
  project_id: 5,
  top: 1,
  mine: true,
  org: 'ORG1',
  working: false,
  light: true,
  ...more,
});

const flush = () => new Promise((done) => setTimeout(done, 0));

/** A page of this studio: the canvas of module 5 open (its whole list) and the Library scrolled ten pages down, each
 *  query watched (as a page does), with how often each was asked for. */
async function page() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  const canvasFetch = vi.fn(async () => [item(30), item(20), item(10)]);
  const canvas = new QueryObserver(client, { queryKey: ['library', 'canvas', 5], queryFn: canvasFetch });
  const stopCanvas = canvas.subscribe(() => {});
  const filter = { kind: '', q: '', project: undefined, modules: false, org: 'ORG1' };
  const pageFetch = vi.fn(async ({ pageParam }: { pageParam: number }) => ({
    items: [item(1000 - pageParam * 10), item(1000 - pageParam * 10 - 5)],
    next_cursor: pageParam < 9 ? String(pageParam + 1) : null,
  }));
  const library = new InfiniteQueryObserver(client, {
    queryKey: ['library', 'page', filter],
    queryFn: ({ pageParam }) => pageFetch({ pageParam: Number(pageParam) }),
    initialPageParam: 0,
    getNextPageParam: (last: Page) => (last.next_cursor ? Number(last.next_cursor) : undefined),
  });
  const stopLibrary = library.subscribe(() => {});
  await vi.waitFor(() => expect(library.getCurrentResult().data?.pages).toHaveLength(1));
  for (let n = 1; n < 10; n++) await library.fetchNextPage();
  await vi.waitFor(() => expect(canvas.getCurrentResult().data).toHaveLength(3));
  client.setQueryData<ProjectRow[]>(
    ['projects'],
    [
      { id: 1, items: 3, cover_id: 30, cover_kind: 'image', updated: 30, parent_id: null } as ProjectRow,
      { id: 5, items: 3, cover_id: 30, cover_kind: 'image', updated: 30, parent_id: 1 } as ProjectRow,
    ],
  );
  const counts = () => ({ canvas: canvasFetch.mock.calls.length, library: pageFetch.mock.calls.length });
  const libraryItems = () =>
    (client.getQueryData<InfiniteData<Page>>(['library', 'page', filter])?.pages ?? []).flatMap((p) =>
      p.items.map((i) => i.id),
    );
  return {
    client,
    counts,
    canvasIds: () => (client.getQueryData<Item[]>(['library', 'canvas', 5]) ?? []).map((i) => i.id),
    libraryItems,
    pages: () => client.getQueryData<InfiniteData<Page>>(['library', 'page', filter])?.pages.length,
    projects: () => client.getQueryData<ProjectRow[]>(['projects']) ?? [],
    stop: () => {
      stopCanvas();
      stopLibrary();
    },
  };
}

describe('items told by the live connection (Task 47)', () => {
  it('a finished picture with the canvas open: one small request, no list asked again', async () => {
    const p = await page();
    const before = p.counts();
    expect(before).toEqual({ canvas: 1, library: 10 });
    const fetch = vi.fn(async (ids: number[]) => ids.map((id) => item(id)));
    await applyItemEvents(p.client, [{ what: 'made', project: 5, ids: [2000] }], fetch);
    await flush();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledWith([2000]);
    expect(p.counts()).toEqual(before); // neither the canvas nor the ten Library pages were fetched again
    expect(p.canvasIds()).toEqual([2000, 30, 20, 10]); // newest first, on its module's canvas
    expect(p.libraryItems()[0]).toBe(2000); // at the top of the Library
    expect(p.pages()).toBe(10);
    const [top, module] = p.projects(); // the project and its module: one more, and the new cover
    expect([top.items, top.cover_id, module.items, module.cover_id]).toEqual([4, 2000, 4, 2000]);
    p.stop();
  });

  it('told twice, it is put in once and counted once', async () => {
    const p = await page();
    const fetch = vi.fn(async (ids: number[]) => ids.map((id) => item(id)));
    await applyItemEvents(p.client, [{ what: 'made', project: 5, ids: [2000] }], fetch);
    await applyItemEvents(p.client, [{ what: 'made', project: 5, ids: [2000] }], fetch);
    expect(p.canvasIds()).toEqual([2000, 30, 20, 10]);
    expect(p.libraryItems().filter((id) => id === 2000)).toHaveLength(1);
    expect(p.projects()[1].items).toBe(4);
    p.stop();
  });

  it('a rename changes the item where it is; a delete takes it out everywhere', async () => {
    const p = await page();
    const fetch = vi.fn(async (ids: number[]) => ids.map((id) => item(id, { name: 'Renamed' })));
    await applyItemEvents(p.client, [{ what: 'changed', project: 5, ids: [20] }], fetch);
    expect(p.canvasIds()).toEqual([30, 20, 10]);
    expect(p.client.getQueryData<Item[]>(['library', 'canvas', 5])![1].name).toBe('Renamed');
    await applyItemEvents(p.client, [{ what: 'deleted', project: 5, ids: [20, 995] }], fetch);
    await flush();
    expect(p.canvasIds()).toEqual([30, 10]);
    expect(p.libraryItems()).not.toContain(995);
    expect(p.projects()[1].items).toBe(1); // two fewer (each was counted there)
    expect(p.counts()).toEqual({ canvas: 1, library: 10 });
    p.stop();
  });

  it('a move to another module changes both canvases', async () => {
    const p = await page();
    p.client.setQueryData<Item[]>(['library', 'canvas', 6], [item(40, { project_id: 6 })]);
    const fetch = vi.fn(async (ids: number[]) => ids.map((id) => item(id, { project_id: 6 })));
    await applyItemEvents(p.client, [{ what: 'moved', ids: [20], from: 5, to: 6 }], fetch);
    expect(p.canvasIds()).toEqual([30, 10]);
    expect(p.client.getQueryData<Item[]>(['library', 'canvas', 6])!.map((i) => i.id)).toEqual([40, 20]);
    p.stop();
  });

  it('an item the person may not see (nothing fetched) is taken out of their lists, never added', async () => {
    const p = await page();
    const nothing = vi.fn(async () => [] as LiveItem[]);
    await applyItemEvents(p.client, [{ what: 'made', project: 5, ids: [3000] }], nothing);
    expect(p.canvasIds()).toEqual([30, 20, 10]);
    await applyItemEvents(p.client, [{ what: 'moved', ids: [20], from: 5 }], nothing);
    expect(p.canvasIds()).toEqual([30, 10]);
    p.stop();
  });

  it('a list with a search is marked old and only its first page is asked again', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const asked = vi.fn(async () => ({ items: [item(1)], next_cursor: 'x' }));
    const searched = new InfiniteQueryObserver(client, {
      queryKey: ['library', 'shelf', '', 'fox'],
      queryFn: asked,
      initialPageParam: '',
      getNextPageParam: (last: Page) => last.next_cursor || undefined,
    });
    const stop = searched.subscribe(() => {});
    await vi.waitFor(() => expect(searched.getCurrentResult().data?.pages).toHaveLength(1));
    await searched.fetchNextPage();
    await searched.fetchNextPage();
    expect(asked).toHaveBeenCalledTimes(3);
    await applyItemEvents(client, [{ what: 'made', project: 5, ids: [9] }], async (ids) => ids.map((id) => item(id)));
    await vi.waitFor(() => expect(asked).toHaveBeenCalledTimes(4)); // one page, not three
    await flush();
    expect(asked).toHaveBeenCalledTimes(4);
    expect(client.getQueryData<InfiniteData<Page>>(['library', 'shelf', '', 'fox'])!.pages).toHaveLength(1);
    stop();
  });

  it('after a lost message every list is marked old, each with its first page only', async () => {
    const p = await page();
    libraryListsOld(p.client);
    await vi.waitFor(() => expect(p.counts()).toEqual({ canvas: 2, library: 11 }));
    expect(p.pages()).toBe(1);
    p.stop();
  });

  it('judges a Library filter as the server does', () => {
    const own = item(1);
    expect(fits({}, own)).toBe('yes');
    expect(fits({}, item(1, { mine: false }))).toBe('no'); // without a project: one's own work only
    expect(fits({ kind: 'video' }, own)).toBe('no');
    expect(fits({ q: 'fox' }, own)).toBe('unknown');
    expect(fits({ project: 5 }, item(1, { mine: false }))).toBe('yes');
    expect(fits({ project: 1 }, own)).toBe('no');
    expect(fits({ project: 1, modules: true }, own)).toBe('yes');
    expect(fits({ project: 'none' }, item(1, { project_id: null }))).toBe('yes');
    expect(fits({ org: 'older' }, own)).toBe('no');
    expect(fits({ org: 'ORG1' }, own)).toBe('yes');
    expect(fits({}, item(1, { working: true }))).toBe('no');
  });

  it('a new item told twice by two messages counts once, even where no list holds it', async () => {
    const client = new QueryClient();
    client.setQueryData<ProjectRow[]>(
      ['projects'],
      [{ id: 5, items: 3, cover_id: 1, cover_kind: 'image', updated: 1, parent_id: null } as ProjectRow],
    );
    const fetch = vi.fn(async (ids: number[]) => ids.map((id) => item(id)));
    await applyItemEvents(client, [{ what: 'made', project: 5, ids: [77] }], fetch);
    await applyItemEvents(client, [{ what: 'made', project: 5, ids: [77] }], fetch);
    expect(client.getQueryData<ProjectRow[]>(['projects'])![0].items).toBe(4);
  });

  it('an answer that takes too long is given up', async () => {
    vi.useFakeTimers();
    const real = globalThis.fetch;
    globalThis.fetch = vi.fn(
      (_url: unknown, init?: RequestInit) =>
        new Promise<Response>((_, fail) => init?.signal?.addEventListener('abort', () => fail(new Error('aborted')))),
    ) as typeof fetch;
    try {
      const asked = fetchItems([1]);
      const failed = expect(asked).rejects.toThrow();
      await vi.advanceTimersByTimeAsync(FETCH_MOST_MS + 10);
      await failed;
    } finally {
      globalThis.fetch = real;
      vi.useRealTimers();
    }
  });
});

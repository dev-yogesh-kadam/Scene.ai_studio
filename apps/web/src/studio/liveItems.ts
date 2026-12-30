// Task 47: library items the live connection says were made, changed, moved or deleted, put into the lists this page
// holds, without asking for any list again. The made, changed and moved ones are fetched alone (GET
// /api/library/items, light, at most 50 at a time, the same rights as one item: one the person may not see is not
// given). Each goes into the canvas list of its module and at the top of the Library lists it belongs to; a list whose
// filter the page cannot judge (a search) is marked old and only its first page is asked again. The projects' counts
// and covers are raised where they are listed. An access change keeps the broad refresh ("library_changed", live.ts).

import type { InfiniteData, QueryClient, QueryKey } from '@tanstack/react-query';
import type { ProjectRow } from '@scene/shared/types/api';
import { api } from '../common/api';
import type { Item } from '../common/media/item';

export type ItemEvent = {
  what: 'made' | 'changed' | 'deleted' | 'moved' | string;
  ids: number[];
  project?: number | null; // where it is (made, changed, deleted)
  from?: number | null; // a move: where it was (told only to the people of that project)
  to?: number | null; // a move: where it is now (told only to the people of that project)
  placed?: boolean; // a finished job put it on a named board: the canvas's placement is read again
};

/** An item as GET /api/library/items gives it: light, with its top project, its organization and whether it is a
 *  run's working file (which no list here shows). */
export type LiveItem = Item & { top?: number | null; org?: string | null; working?: boolean };

export const ITEMS_MOST = 50;

export const FETCH_MOST_MS = 10_000; // an answer that takes longer is given up (the lists are then marked old)

export async function fetchItems(ids: number[]): Promise<LiveItem[]> {
  const found: LiveItem[] = [];
  for (let at = 0; at < ids.length; at += ITEMS_MOST) {
    const part = ids.slice(at, at + ITEMS_MOST);
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), FETCH_MOST_MS);
    try {
      found.push(
        ...(await api<{ items: LiveItem[] }>('/api/library/items?ids=' + part.join(','), { signal: stop.signal }))
          .items,
      );
    } finally {
      clearTimeout(timer);
    }
  }
  return found;
}

/** The made items already counted in a page's projects list (an item told twice, by two messages, counts once). */
const countedBy = new WeakMap<QueryClient, Set<number>>();
const COUNTED_MOST = 2000;
function countOnce(client: QueryClient, id: number) {
  const counted = countedBy.get(client) ?? new Set<number>();
  countedBy.set(client, counted);
  if (counted.has(id)) return false;
  counted.add(id);
  if (counted.size > COUNTED_MOST) counted.delete(counted.values().next().value as number);
  return true;
}

type Page = { items: Item[]; next_cursor: string | null };
type Filter = { kind?: string; q?: string; project?: number | 'none'; modules?: boolean; org?: string; run?: string };
type Fit = 'yes' | 'no' | 'unknown';

/** Newest first, the library's order (created, then id). */
const newer = (a: Item, b: Item) => b.created - a.created || b.id - a.id;

/** Whether an item belongs in a Library list with this filter (useLibraryPages: the Library page, the canvas's
 *  drawer), as GET /api/library would decide; "unknown" for what the page cannot judge (words searched). */
export function fits(filter: Filter, item: LiveItem): Fit {
  if (item.working || filter.run) return item.working && filter.run ? 'unknown' : 'no';
  if (filter.q && filter.q.trim()) return 'unknown';
  if (filter.kind && item.kind !== filter.kind) return 'no';
  if (filter.project === 'none') return item.project_id == null && item.mine ? 'yes' : 'no';
  if (typeof filter.project === 'number' && filter.project > 0) {
    const here = item.project_id === filter.project || (!!filter.modules && item.top === filter.project);
    return here ? 'yes' : 'no';
  }
  if (!item.mine) return 'no'; // without a project: the person's own work only
  if (filter.org === 'older') return item.org ? 'no' : 'yes';
  if (filter.org) return item.org === filter.org ? 'yes' : 'no';
  return 'yes';
}

/** The filter a Library list's key stands for, or null for a key that is not a paged list. */
function filterOf(key: QueryKey): Filter | null {
  if (key[0] !== 'library') return null;
  if (key[1] === 'page' && key[2] && typeof key[2] === 'object') return key[2] as Filter;
  if (key[1] === 'shelf') return { kind: String(key[2] ?? ''), q: String(key[3] ?? '') };
  return null;
}

/** A sorted list with the item in it: replaced where it is, else put in its place (newest first). `undefined` when an
 *  item older than every one listed would only belong on a page not loaded yet. */
function placed<T extends Item>(list: T[], item: T, more: boolean): T[] | undefined {
  const at = list.findIndex((one) => one.id === item.id);
  if (at >= 0) return list.map((one, n) => (n === at ? item : one));
  const place = list.findIndex((one) => newer(item, one) < 0);
  if (place < 0) return more ? undefined : [...list, item];
  return [...list.slice(0, place), item, ...list.slice(place)];
}

const without = <T extends Item>(list: T[], ids: Set<number>) =>
  list.some((one) => ids.has(one.id)) ? list.filter((one) => !ids.has(one.id)) : list;

/** Marked old, only its first page asked for again (not all the pages scrolled). */
function firstPageAgain(client: QueryClient, key: QueryKey) {
  client.setQueryData<InfiniteData<Page>>(key, (data) =>
    data && data.pages.length > 1 ? { pages: data.pages.slice(0, 1), pageParams: data.pageParams.slice(0, 1) } : data,
  );
  void client.invalidateQueries({ queryKey: key, exact: true });
}

/** Every paged Library list marked old, each with only its first page asked again (after a lost message). */
export function libraryListsOld(client: QueryClient) {
  for (const query of client.getQueryCache().findAll({ queryKey: ['library'] })) {
    if (filterOf(query.queryKey)) firstPageAgain(client, query.queryKey);
    else void client.invalidateQueries({ queryKey: query.queryKey, exact: true });
  }
  void client.invalidateQueries({ queryKey: ['projects'] });
}

function removeEverywhere(client: QueryClient, ids: Set<number>) {
  for (const query of client.getQueryCache().findAll({ queryKey: ['library'] })) {
    const key = query.queryKey;
    if (key[1] === 'canvas') client.setQueryData<Item[]>(key, (list) => (list ? without(list, ids) : list));
    else if (filterOf(key))
      client.setQueryData<InfiniteData<Page>>(key, (data) => {
        if (!data) return data;
        const pages = data.pages.map((page) => {
          const items = without(page.items, ids);
          return items === page.items ? page : { ...page, items };
        });
        return pages.some((page, n) => page !== data.pages[n]) ? { ...data, pages } : data;
      });
  }
}

function putEverywhere(client: QueryClient, item: LiveItem) {
  for (const query of client.getQueryCache().findAll({ queryKey: ['library'] })) {
    const key = query.queryKey;
    if (key[1] === 'canvas') {
      const project = Number(key[2]);
      if (!project) {
        void client.invalidateQueries({ queryKey: key, exact: true }); // the canvas of work in no project: not judged
        continue;
      }
      const list = client.getQueryData<Item[]>(key);
      if (!list) continue;
      const fit = item.project_id === project && !item.working;
      const next = fit ? placed(list, item, false) : without(list, new Set([item.id]));
      if (next && next !== list) client.setQueryData(key, next);
      continue;
    }
    const filter = filterOf(key);
    if (!filter) continue;
    const data = client.getQueryData<InfiniteData<Page>>(key);
    if (!data) continue;
    const fit = fits(filter, item);
    if (fit === 'unknown') {
      firstPageAgain(client, key);
      continue;
    }
    if (fit === 'no') {
      // renamed, rated or moved out of what this list shows: taken out of it (when it was in it)
      const pages = data.pages.map((page) => {
        const items = without(page.items, new Set([item.id]));
        return items === page.items ? page : { ...page, items };
      });
      if (pages.some((page, n) => page !== data.pages[n])) client.setQueryData(key, { ...data, pages });
      continue;
    }
    const flat = data.pages.flatMap((page) => page.items);
    const more = !!data.pages[data.pages.length - 1]?.next_cursor;
    const next = placed(flat, item, more);
    if (!next) continue;
    // the same pages, each as long as before, the last one taking what was pushed down
    let at = 0;
    const pages = data.pages.map((page, n) => {
      const size = n === data.pages.length - 1 ? next.length - at : page.items.length;
      const items = next.slice(at, at + size);
      at += size;
      return { ...page, items };
    });
    client.setQueryData<InfiniteData<Page>>(key, { ...data, pages });
  }
}

/** The projects list (one request for all, kept as it is): a new item raises its module's and its project's count, and
 *  becomes their cover when it is the newest; a deleted one lowers them (a cover gone: the list is asked again). */
function countProjects(
  client: QueryClient,
  item: { id: number; created?: number; kind?: string; project: number | null; top?: number | null },
  by: 1 | -1,
) {
  const list = client.getQueryData<ProjectRow[]>(['projects']);
  if (!Array.isArray(list) || item.project == null) return;
  const parent = list.find((p) => p.id === item.project)?.parent_id ?? item.top ?? null;
  const places = new Set([item.project, ...(parent ? [parent] : [])]);
  let again = false;
  const next = list.map((row) => {
    if (!places.has(row.id)) return row;
    if (by < 0) {
      if (row.cover_id === item.id) again = true;
      return { ...row, items: Math.max(0, row.items - 1) };
    }
    const newest = item.created != null && (row.updated == null || item.created >= row.updated);
    return {
      ...row,
      items: row.items + 1,
      ...(newest
        ? {
            cover_id: item.id,
            cover_kind: (item.kind ?? row.cover_kind) as ProjectRow['cover_kind'],
            updated: item.created,
          }
        : {}),
    };
  });
  client.setQueryData(['projects'], next);
  if (again) void client.invalidateQueries({ queryKey: ['projects'] });
}

/** Where an item is listed now on this page (its project, created, kind and approval), if anywhere. */
function listed(client: QueryClient, id: number): Item | undefined {
  for (const query of client.getQueryCache().findAll({ queryKey: ['library'] })) {
    const data = query.state.data as Item[] | InfiniteData<Page> | undefined;
    const items = Array.isArray(data) ? data : data && 'pages' in data ? data.pages.flatMap((p) => p.items) : [];
    const found = items.find((one) => one && one.id === id);
    if (found) return found;
  }
  return undefined;
}

/** Put what a batch of item events says into this page's lists. `fetch`: for the tests. */
export async function applyItemEvents(client: QueryClient, events: ItemEvent[], fetch = fetchItems) {
  const gone = new Set<number>();
  const wanted = new Set<number>();
  const made = new Set<number>();
  const movedFrom = new Map<number, number | null>();
  const moved = new Set<number>();
  const placedIn = new Set<number>();
  const before = new Map<number, Item | undefined>();
  for (const event of events) {
    for (const id of event.ids ?? []) {
      if (typeof id !== 'number') continue;
      if (!before.has(id)) before.set(id, listed(client, id));
      if (event.what === 'deleted') {
        gone.add(id);
        wanted.delete(id);
        continue;
      }
      gone.delete(id);
      wanted.add(id);
      if (event.what === 'made') made.add(id);
      if (event.what === 'moved') moved.add(id);
      if (event.what === 'moved' && 'from' in event && !movedFrom.has(id)) movedFrom.set(id, event.from ?? null);
    }
    if (event.placed && typeof event.project === 'number') placedIn.add(event.project);
  }
  if (gone.size) {
    removeEverywhere(client, gone);
    for (const id of gone) {
      client.removeQueries({ queryKey: ['library', 'item', id], exact: true });
      const project = before.get(id)?.project_id ?? events.find((e) => e.ids.includes(id))?.project ?? null;
      countProjects(client, { id, project }, -1);
    }
  }
  for (const [id, from] of movedFrom) countProjects(client, { id, project: from }, -1);
  const found = wanted.size ? await fetch([...wanted]) : [];
  const shown = new Set(found.map((item) => item.id));
  const lost = new Set([...wanted].filter((id) => !shown.has(id) && !made.has(id)));
  if (lost.size) removeEverywhere(client, lost); // changed or moved where this person no longer sees it
  for (const item of found) {
    putEverywhere(client, item);
    if (client.getQueryData(['library', 'item', item.id]))
      void client.invalidateQueries({ queryKey: ['library', 'item', item.id], exact: true }); // the viewer's whole item
    // a new one (not listed here already: told twice) and a moved one count where they are now
    const raise = (made.has(item.id) && !before.get(item.id) && countOnce(client, item.id)) || moved.has(item.id);
    if (raise && !item.working) countProjects(client, { ...item, project: item.project_id ?? null }, 1);
  }
  for (const project of placedIn) void client.invalidateQueries({ queryKey: ['library', 'placement', project] });
  if (found.length || gone.size) {
    // small answers that follow the library: the Create page's latest, a project page's details
    void client.invalidateQueries({ queryKey: ['library', 'latest'] });
    void client.invalidateQueries({ queryKey: ['library', 'project'] });
  }
}

// What the canvas shows and where: the project's items, NeuralCore entries and placed boards (TanStack Query, kept
// current by the live connection's "library changed"), the jobs, and the layout of the shots. The layout is the saved
// one (GET /api/boards/canvas) with the user's moves on it; arrange() puts everything new in its place, and the frames
// moved freely (useCanvasMarks, given here as `free`) where they were dropped. Nothing is placed before the saved
// layout is loaded.
//
// The layout is saved a moment after the last change, by the canvas's saver (reliableSave.ts, Task 40A): one save at a
// time, always the newest layout, tried again until the studio has it, and kept in this browser meanwhile
// (canvasCopy.ts). A change made just before the page is left is sent at once then (keepalive when small enough).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { canvasItems, getBoard, placement } from '@scene/shared/api/canvas';
import { kit } from '@scene/shared/api/studio';
import type { Item } from '../../../common/media/item';
import { useJobsWith } from '../../live';
import { arrange, placingJobs, type PlacingJob } from './arrange';
import { readLayout, type KitEntry, type Layout, type Placed } from './geometry';
import type { Free } from './marks';
import { mergeLayouts, putBackLayout, sameLayout } from './merge';
import { useBoardSaver } from './useBoardSaver';

export const canvasKeys = {
  items: (project: number) => ['library', 'canvas', project] as const,
  placed: (project: number) => ['library', 'placement', project] as const,
  board: (project: number) => ['board', 'canvas', project] as const,
  kit: (project: number) => ['kit', project] as const,
};

const NO_JOBS: PlacingJob[] = [];
const NO_ITEMS: Item[] = [];

/** Seconds since 1970, moving on every `ms`: what arrange() reads as "now" (failed frames go after a day). */
function useNow(ms: number) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), ms);
    return () => clearInterval(timer);
  }, [ms]);
  return now;
}

export function useCanvasItems(project: number) {
  const items = useQuery({
    queryKey: canvasKeys.items(project),
    queryFn: () => canvasItems<Item>(project).then((found) => found.items),
  });
  const entries = useQuery({
    queryKey: canvasKeys.kit(project),
    queryFn: () => (project ? kit(project).then((found) => found.entries as KitEntry[]) : []),
  });
  const placed = useQuery({
    queryKey: canvasKeys.placed(project),
    queryFn: () =>
      placement<Placed['boards'][number]>(project).then(
        (found): Placed => ({ boards: Array.isArray(found.boards) ? found.boards : [] }),
        (): Placed => ({ boards: [] }),
      ),
  });
  return { items: items.data, entries: entries.data ?? [], placed: placed.data, error: items.error };
}

/** The newest canvas version the live connection has told of, per project (live.ts, canvas_changed). */
export const canvasRevKey = (project: number) => ['canvas-rev', project] as const;

/**
 * `readOnly`: a viewer's canvas, never saved (the server refuses it too). `hold`: true while a frame is dragged, so a
 * change someone else saved waits until it is dropped. `free`: the frames moved freely (null until they are loaded:
 * nothing is placed before). `user`: who is signed in (the copy kept in this browser is theirs). `onPutBack`: changes
 * kept in this browser were put back as the canvas opened.
 */
export function useCanvasLayout(
  project: number,
  {
    readOnly = false,
    hold = false,
    free = null as Record<string, Free> | null,
    user = 0,
    onPutBack = undefined as (() => void) | undefined,
  } = {},
) {
  const { items, entries, placed, error } = useCanvasItems(project);
  // only what places a job, the same list while none of that changes: a progress message lays nothing out again (each
  // job's frame follows its own progress, JobFrame)
  const jobs = useJobsWith(placingJobs) ?? NO_JOBS;
  const client = useQueryClient();
  const board = useQuery({
    queryKey: canvasKeys.board(project),
    queryFn: () => getBoard<Layout>('canvas', project),
    staleTime: Infinity,
    gcTime: 0, // read again every time the canvas opens: another tab may have moved things
  });
  const [edited, setEdited] = useState<Layout | null>(null);
  const now = useNow(15_000);
  const loaded = useMemo(() => (board.data ? readLayout(board.data.data) : null), [board.data]);
  const loadedRev = board.data?.rev ?? 0;
  const kept = useMemo(() => (loaded ? { data: loaded, rev: loadedRev } : null), [loaded, loadedRev]);
  const shown = edited ?? loaded;
  const arranged = useMemo(
    () =>
      shown && items && placed && free
        ? arrange({ layout: shown, items, jobs, entries, placed, project, now, free })
        : null,
    [shown, items, jobs, entries, placed, project, now, free],
  );

  // the layout last loaded, merged or handed to the saver: what the page shows is saved when it differs
  const sent = useRef('');
  // Saving (reliableSave.ts): one save at a time, the newest state, tried again until it is kept; a refusal (409) or
  // someone else's newer layout is merged, this page's changes on top.
  const { saver, ready } = useBoardSaver<Layout>({
    user,
    project,
    kind: 'canvas',
    readOnly,
    loaded: kept,
    read: readLayout,
    merge: mergeLayouts,
    same: sameLayout,
    restoreMerge: putBackLayout,
    onRebased: (merged, theirs) => {
      sent.current = JSON.stringify(theirs.data);
      setEdited(merged);
    },
    onPutBack,
  });
  // turned to text only when arrange() ran (a new layout), not on every drawing of the page
  const json = useMemo(() => (arranged ? JSON.stringify(arranged.layout) : ''), [arranged]);
  useEffect(() => {
    if (!arranged || !saver || !ready) return;
    // the layout as it was loaded: saved only when placing or a move changed it
    if (!sent.current) sent.current = JSON.stringify(loaded);
    if (json === sent.current) return;
    sent.current = json;
    saver.change(arranged.layout);
  }, [json, arranged, loaded, saver, ready]);

  // Someone else saved this canvas (live.ts): their layout is loaded and this page's unsaved changes go on top. Never
  // while a frame is dragged; the selection and the camera are the page's and stay as they are.
  const told = useQuery({
    queryKey: canvasRevKey(project),
    queryFn: () => 0,
    enabled: false,
    staleTime: Infinity,
  }).data;
  useEffect(() => {
    const at = saver?.kept;
    if (!told || hold || !saver || !at || told <= at.rev) return;
    let live = true;
    void getBoard<Layout>('canvas', project).then(
      (found) => {
        // what was waiting to be saved goes on top of theirs, and is saved when it differs
        if (live && saver.rebase({ data: readLayout(found.data), rev: found.rev ?? 0 }))
          client.setQueryData(canvasKeys.board(project), found);
      },
      () => {},
    );
    return () => {
      live = false;
    };
  }, [told, hold, project, saver, client]);

  /** Change the layout (a move, a take put on top, a shot named). */
  const change = useCallback((next: Layout) => setEdited(next), []);

  const list = items ?? NO_ITEMS;
  // each item by its id, for a click, a selection or a drag (never a search through every item); the first of an id,
  // as a search finds
  const byId = useMemo(() => {
    const found = new Map<number, Item>();
    for (const item of list) if (!found.has(item.id)) found.set(item.id, item);
    return found;
  }, [list]);

  return {
    arranged,
    items: list,
    byId,
    entries,
    jobs,
    change,
    saver,
    error: error ?? board.error,
  };
}

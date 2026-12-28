// What the canvas shows and where: the project's items, NeuralCore entries and placed boards (TanStack Query, kept
// current by the live connection's "library changed"), the jobs, and the layout of the shots. The layout is the saved
// one (GET /api/boards/canvas) with the user's moves on it; arrange() puts everything new in its place, and the frames
// moved freely (useCanvasMarks, given here as `free`) where they were dropped. Nothing is placed before the saved
// layout is loaded.
//
// The layout is saved a moment after the last change. A change made just before the page is left, or the tab is
// closed, is saved at once then (keepalive lets it finish after the page is gone); a save that fails is tried once more
// instead of being lost quietly.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { canvasItems, getBoard, placement, putBoard } from '@scene/shared/api/canvas';
import { kit } from '@scene/shared/api/studio';
import { ApiError } from '../../../common/api';
import type { Item } from '../../../common/media/item';
import { useJobs } from '../../live';
import { arrange, type CanvasJob } from './arrange';
import { readLayout, type KitEntry, type Layout, type Placed } from './geometry';
import type { Free } from './marks';
import { mergeLayouts, sameLayout } from './merge';

const SAVE_AFTER = 400;

export const canvasKeys = {
  items: (project: number) => ['library', 'canvas', project] as const,
  placed: (project: number) => ['library', 'placement', project] as const,
  board: (project: number) => ['board', 'canvas', project] as const,
  kit: (project: number) => ['kit', project] as const,
};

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

type Saved = { layout: Layout; rev: number };
const RETRIES = 3;

/**
 * `readOnly`: a viewer's canvas, never saved (the server refuses it too). `hold`: true while a frame is dragged, so a
 * change someone else saved waits until it is dropped. `free`: the frames moved freely (null until they are loaded:
 * nothing is placed before).
 */
export function useCanvasLayout(
  project: number,
  { readOnly = false, hold = false, free = null as Record<string, Free> | null } = {},
) {
  const { items, entries, placed, error } = useCanvasItems(project);
  const jobs = useJobs() as CanvasJob[];
  const client = useQueryClient();
  const board = useQuery({
    queryKey: canvasKeys.board(project),
    queryFn: () => getBoard<Layout>('canvas', project),
    staleTime: Infinity,
    gcTime: 0, // read again every time the canvas opens: another tab may have moved things
  });
  const [edited, setEdited] = useState<Layout | null>(null);
  const [problem, setProblem] = useState('');
  const now = useNow(15_000);
  const loaded = useMemo(() => (board.data ? readLayout(board.data.data) : null), [board.data]);
  // What this page's changes started from: the kept layout and its version (moves on with each save and each merge).
  const base = useRef<Saved | null>(null);
  const loadedRev = board.data?.rev ?? 0;
  useEffect(() => {
    if (!base.current && loaded) base.current = { layout: loaded, rev: loadedRev };
  }, [loaded, loadedRev]);
  const shown = edited ?? loaded;
  const arranged = useMemo(
    () =>
      shown && items && placed && free
        ? arrange({ layout: shown, items, jobs, entries, placed, project, now, free })
        : null,
    [shown, items, jobs, entries, placed, project, now, free],
  );
  const latest = useRef<Layout | null>(null); // this page's layout now, for a merge
  useEffect(() => {
    latest.current = arranged?.layout ?? null;
  }, [arranged]);

  // Saving: the newest layout waits here until it is sent.
  const unsaved = useRef<Layout | null>(null);
  const sent = useRef('');
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const conflicts = useRef(0); // refusals in a row (409): a few are merged and saved again, then the user is told

  /** Someone else's newer copy, with this page's own changes put on top. Returns what is to be saved (null: nothing). */
  const rebase = useCallback((theirs: Saved) => {
    const from = base.current;
    const mine = latest.current;
    const merged = from && mine ? mergeLayouts(from.layout, mine, theirs.layout) : theirs.layout;
    base.current = theirs;
    sent.current = JSON.stringify(theirs.layout);
    setEdited(merged);
    return sameLayout(merged, theirs.layout) ? null : merged;
  }, []);

  const again = useRef<(data: Layout) => void>(() => {});
  const send = useCallback(
    (data: Layout, keepalive = false, tries = 0) => {
      if (readOnly || conflicts.current > RETRIES) return;
      const rev = base.current?.rev ?? 0;
      putBoard('canvas', project || null, data, keepalive, rev).then(
        (done) => {
          base.current = { layout: data, rev: done.rev ?? rev + 1 };
          conflicts.current = 0;
          setProblem('');
        },
        async (e: unknown) => {
          if (keepalive) return; // the page is going away: nothing can be merged now
          if (e instanceof ApiError && e.status === 409) {
            conflicts.current += 1;
            if (conflicts.current > RETRIES) {
              setProblem(
                "Your last canvas changes couldn't be saved: someone else keeps changing it. Reload to see theirs.",
              );
              return;
            }
            // the newest copy with this page's changes on top: shown, and saved by the effect below when it differs
            const found = await getBoard<Layout>('canvas', project).catch(() => null);
            if (found) rebase({ layout: readLayout(found.data), rev: found.rev ?? 0 });
            return;
          }
          if (e instanceof ApiError && e.status === 403) return; // not allowed to arrange this canvas: nothing to keep
          if (tries < 1) setTimeout(() => again.current(data), 2000); // tried once more
        },
      );
    },
    [project, readOnly, rebase],
  );
  useEffect(() => {
    again.current = (data: Layout) => send(data, false, 1);
  }, [send]);
  const flush = useCallback(
    (keepalive = false) => {
      clearTimeout(timer.current);
      const data = unsaved.current;
      if (!data) return;
      unsaved.current = null;
      send(data, keepalive);
    },
    [send],
  );
  const json = arranged ? JSON.stringify(arranged.layout) : '';
  useEffect(() => {
    if (!arranged || readOnly) return;
    // the layout as it was loaded: saved only when placing or a move changed it
    if (!sent.current) sent.current = JSON.stringify(loaded);
    if (json === sent.current) return;
    sent.current = json;
    unsaved.current = arranged.layout;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => flush(), SAVE_AFTER);
  }, [json, arranged, loaded, flush, readOnly]);
  useEffect(() => {
    const onHide = () => flush(true);
    window.addEventListener('pagehide', onHide);
    return () => {
      window.removeEventListener('pagehide', onHide);
      flush(true); // a move made just before leaving is kept
    };
  }, [flush]);

  // Someone else saved this canvas (live.ts): their layout is loaded and this page's unsaved changes go on top. Never
  // while a frame is dragged; the selection and the camera are the page's and stay as they are.
  const told = useQuery({
    queryKey: canvasRevKey(project),
    queryFn: () => 0,
    enabled: false,
    staleTime: Infinity,
  }).data;
  useEffect(() => {
    if (!told || hold || !base.current || told <= base.current.rev) return;
    let live = true;
    void getBoard<Layout>('canvas', project).then(
      (found) => {
        if (!live || !base.current || (found.rev ?? 0) <= base.current.rev) return;
        // what was waiting to be saved goes on top of theirs, and is saved by the effect below when it differs
        clearTimeout(timer.current);
        unsaved.current = null;
        rebase({ layout: readLayout(found.data), rev: found.rev ?? 0 });
        client.setQueryData(canvasKeys.board(project), found);
      },
      () => {},
    );
    return () => {
      live = false;
    };
  }, [told, hold, project, rebase, client]);

  /** Change the layout (a move, a take put on top, a shot named). */
  const change = useCallback((next: Layout) => setEdited(next), []);

  return {
    arranged,
    items: items ?? [],
    entries,
    jobs,
    change,
    problem,
    error: error ?? board.error,
  };
}

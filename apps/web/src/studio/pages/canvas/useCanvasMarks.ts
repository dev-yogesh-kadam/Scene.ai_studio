// The canvas's marks (marks.ts): the frames moved freely. Loaded with the canvas, kept current by the live connection
// ("canvas_changed" with kind "canvas-marks"), and saved as the layout is (useCanvasLayout.ts): a moment after the last
// change, with the version it started from; a refusal (409) is merged and saved again, a few times, then the user is
// told. Each board has its own version, so moving a frame freely never fights with a change of the layout.
//
// On leaving the page a change not saved yet is sent at once with keepalive, when it is small enough for that (the
// browser takes about 64 KB then); a bigger one is sent the usual way and may not arrive, which is why the save comes
// so soon after a change.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getBoard, putBoard } from '@scene/shared/api/canvas';
import { ApiError } from '../../../common/api';
import { diff, emptyHistory, record, redo, undo } from './history';
import { emptyMarks, fullness, mergeMarks, readMarks, sameMarks, sendable, staleKeys, type Marks } from './marks';

const SAVE_AFTER = 400;
const RETRIES = 3;
const KEEPALIVE_MAX = 60_000; // bytes a save sent as the page goes away may have
export const MARKS = 'canvas-marks';

export const marksKey = (project: number) => ['board', MARKS, project] as const;
/** The newest marks version the live connection has told of, per project (live.ts, canvas_changed). */
export const marksRevKey = (project: number) => ['canvas-marks-rev', project] as const;

type Saved = { marks: Marks; rev: number };

/**
 * `readOnly`: a viewer's canvas, never saved (the server refuses it too). `hold`: true while a frame is dragged, so a
 * change someone else saved waits until it is dropped. Marks that could not be loaded are shown as none and never
 * saved, so what is kept is not written over.
 */
export function useCanvasMarks(project: number, { readOnly: viewer = false, hold = false } = {}) {
  const client = useQueryClient();
  const board = useQuery({
    queryKey: marksKey(project),
    queryFn: () => getBoard<Marks>(MARKS, project),
    staleTime: Infinity,
    gcTime: 0, // read again every time the canvas opens: another tab may have moved things
  });
  const failed = !board.data && !!board.error;
  const readOnly = viewer || failed;
  const loaded = useMemo(
    () => (board.data ? readMarks(board.data.data) : failed ? emptyMarks() : null),
    [board.data, failed],
  );
  const [edited, setEdited] = useState<Marks | null>(null);
  const [problem, setProblem] = useState('');
  const marks = edited ?? loaded;
  const base = useRef<Saved | null>(null);
  const loadedRev = board.data?.rev ?? 0;
  useEffect(() => {
    if (!base.current && loaded) base.current = { marks: loaded, rev: loadedRev };
  }, [loaded, loadedRev]);
  const latest = useRef<Marks | null>(null); // this page's marks now, for a change and a merge
  useEffect(() => {
    latest.current = marks;
  }, [marks]);

  const unsaved = useRef<Marks | null>(null);
  // the marks last loaded, merged or sent: what the page shows is saved when it is another object (never compared as
  // text, so a change costs no reading of the whole marks)
  const sent = useRef<Marks | null>(null);
  const soon = useRef(false); // the next change is saved at once (a stroke ended, a text finished)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const conflicts = useRef(0);

  const rebase = useCallback((theirs: Saved) => {
    const from = base.current;
    const mine = latest.current;
    const mixed = from && mine ? mergeMarks(from.marks, mine, theirs.marks) : theirs.marks;
    const merged = sameMarks(mixed, theirs.marks) ? theirs.marks : mixed; // nothing of mine on top: nothing to save
    base.current = theirs;
    sent.current = theirs.marks;
    latest.current = merged;
    setEdited(merged);
  }, []);

  const again = useRef<(data: Marks) => void>(() => {});
  // One save at a time: a change made while one is on its way waits for it (it would start from the same version and
  // be refused), then goes with the newest marks.
  const going = useRef(false);
  const resume = useRef<(data: Marks) => void>(() => {});
  const waiting = useRef<Marks | null>(null);
  const send = useCallback(
    (data: Marks, keepalive = false, tries = 0) => {
      if (readOnly || conflicts.current > RETRIES) return;
      if (going.current && !keepalive) {
        waiting.current = data;
        return;
      }
      going.current = !keepalive;
      const next = () => {
        going.current = false;
        const later = waiting.current;
        waiting.current = null;
        if (later) resume.current(later);
      };
      const rev = base.current?.rev ?? 0;
      putBoard(MARKS, project || null, data, keepalive, rev)
        .then(
          (done) => {
            // never back to an older version: someone else's newer marks may have been merged in meanwhile (live)
            const kept = done.rev ?? rev + 1;
            if (!base.current || kept > base.current.rev) base.current = { marks: data, rev: kept };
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
              const found = await getBoard<Marks>(MARKS, project).catch(() => null);
              if (found) rebase({ marks: readMarks(found.data), rev: found.rev ?? 0 });
              return;
            }
            if (e instanceof ApiError && e.status === 403) return; // not allowed to arrange this canvas
            if (e instanceof ApiError && (e.status === 413 || e.status === 400)) return setProblem(e.message);
            if (tries < 1) setTimeout(() => again.current(data), 2000); // tried once more
          },
        )
        .finally(next);
    },
    [project, readOnly, rebase],
  );
  useEffect(() => {
    again.current = (data: Marks) => send(data, false, 1);
    resume.current = (data: Marks) => send(data);
  }, [send]);
  const flush = useCallback(
    (keepalive = false) => {
      clearTimeout(timer.current);
      const data = unsaved.current;
      if (!data) return;
      unsaved.current = null;
      const clean = sendable(data); // a place the studio wouldn't keep never goes
      send(clean, keepalive && JSON.stringify(clean).length < KEEPALIVE_MAX);
    },
    [send],
  );
  useEffect(() => {
    if (!marks || readOnly) return;
    if (!sent.current) sent.current = loaded;
    if (marks === sent.current) return;
    sent.current = marks;
    unsaved.current = marks;
    clearTimeout(timer.current);
    const now = soon.current;
    soon.current = false;
    timer.current = setTimeout(() => flush(), now ? 0 : SAVE_AFTER);
  }, [marks, loaded, flush, readOnly]);
  useEffect(() => {
    const onHide = () => flush(true);
    window.addEventListener('pagehide', onHide);
    return () => {
      window.removeEventListener('pagehide', onHide);
      flush(true);
    };
  }, [flush]);

  // Someone else saved them: theirs loaded, this page's changes on top. Never while a frame is dragged.
  const told = useQuery({
    queryKey: marksRevKey(project),
    queryFn: () => 0,
    enabled: false,
    staleTime: Infinity,
  }).data;
  useEffect(() => {
    if (!told || hold || !base.current || told <= base.current.rev) return;
    let live = true;
    void getBoard<Marks>(MARKS, project).then(
      (found) => {
        if (!live || !base.current || (found.rev ?? 0) <= base.current.rev) return;
        clearTimeout(timer.current);
        unsaved.current = null;
        rebase({ marks: readMarks(found.data), rev: found.rev ?? 0 });
        client.setQueryData(marksKey(project), found);
      },
      () => {},
    );
    return () => {
      live = false;
    };
  }, [told, hold, project, rebase, client]);

  /** Change the marks. A change that would go past the limits is not made (what is there is never lost): the user is
   *  told, and near the limits warned. `keep`: the user's own change, which undo can take back. */
  // Undo: this window's own changes, as they are made (history.ts); a merge of someone else's never comes here.
  const history = useRef(emptyHistory());
  useEffect(() => {
    history.current = emptyHistory();
  }, [project]);

  const apply = useCallback(
    (change: (marks: Marks) => Marks, keep: boolean, urgent = false) => {
      const now = latest.current;
      if (!now || readOnly) return false;
      const next = change(now);
      const step = diff(now, next); // object by object, by reference first: cheap with a thousand strokes
      if (!step.length) return false;
      const full = fullness(next);
      if (full > 1 && full > fullness(now)) {
        setProblem('This canvas is full: delete some texts or drawings, or put moved frames back in their place.');
        return false;
      }
      if (full > 0.9)
        setProblem(
          'This canvas is nearly full: delete some texts or drawings, or put moved frames back in their place.',
        );
      latest.current = next;
      if (urgent) soon.current = true;
      setEdited(next);
      if (keep) history.current = record(history.current, step);
      return true;
    },
    [readOnly],
  );
  const update = useCallback((change: (marks: Marks) => Marks, urgent = false) => apply(change, true, urgent), [apply]);
  /** A change that is not the user's to undo (what is gone from the canvas taking its places with it). */
  const quietly = useCallback((change: (marks: Marks) => Marks) => apply(change, false), [apply]);
  /** Undo (back) or redo the last of this window's own changes; false when there is nothing to. */
  const step = useCallback(
    (back: boolean) =>
      apply((marks) => {
        const done = (back ? undo : redo)(history.current, marks);
        if (!done) return marks;
        history.current = done.history;
        return done.marks;
      }, false),
    [apply],
  );

  return { marks, update, quietly, step, problem };
}

/** The free places of what is no longer on the canvas go (staleKeys): an item or a file that was here and is gone, or
 *  whose id is below the newest one loaded, and a stack that is no more. A place of something newer than anything
 *  loaded stays: it may not have loaded yet. `on`: what is on the canvas, null until all of it is loaded. */
export function useForgetGone(
  project: number,
  on: { items: number[]; files: number[]; stacks: Set<string> } | null,
  marks: Marks | null,
  update: (change: (marks: Marks) => Marks) => unknown,
) {
  const seen = useRef<{ project: number; keys: Set<string> } | null>(null);
  const ready = !!marks;
  useEffect(() => {
    if (!on || !ready) return;
    const was = seen.current?.project === project ? seen.current.keys : undefined;
    const now = new Set([...on.items.map(String), ...on.files.map((id) => 'kit:' + id)]);
    seen.current = { project, keys: now };
    update((marks) => {
      const drop = staleKeys(marks.free, { ...on, was });
      if (!drop.length) return marks;
      const free = { ...marks.free };
      for (const key of drop) delete free[key];
      return { ...marks, free };
    });
  }, [on, project, update, ready]);
}

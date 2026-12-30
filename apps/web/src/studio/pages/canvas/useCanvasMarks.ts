// The canvas's marks (marks.ts): the frames moved freely. Loaded with the canvas, kept current by the live connection
// ("canvas_changed" with kind "canvas-marks"), and saved as the layout is (useCanvasLayout.ts): a moment after the last
// change, with the version it started from, by the same saver (reliableSave.ts, Task 40A); a refusal (409) is merged and
// saved again, a few times, then the user is told. Each board has its own version, so moving a frame freely never
// fights with a change of the layout.
//
// On leaving the page a change not saved yet is sent at once with keepalive, when it is small enough for that (60,000
// bytes); a bigger one is sent the usual way and may not arrive: the copy kept in this browser (canvasCopy.ts) is put
// back when the canvas opens again.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getBoard } from '@scene/shared/api/canvas';
import { diff, emptyHistory, record, redo, undo } from './history';
import {
  emptyMarks,
  fullness,
  mergeMarks,
  putBackMarks,
  readMarks,
  sameMarks,
  sendable,
  staleKeys,
  type Marks,
} from './marks';
import { useBoardSaver } from './useBoardSaver';

export const MARKS = 'canvas-marks';

export const marksKey = (project: number) => ['board', MARKS, project] as const;
/** The newest marks version the live connection has told of, per project (live.ts, canvas_changed). */
export const marksRevKey = (project: number) => ['canvas-marks-rev', project] as const;

/**
 * `readOnly`: a viewer's canvas, never saved (the server refuses it too). `hold`: true while a frame is dragged, so a
 * change someone else saved waits until it is dropped. Marks that could not be loaded are shown as none and never
 * saved, so what is kept is not written over. `user`: who is signed in (the copy kept in this browser is theirs).
 * `onPutBack`: changes kept in this browser were put back as the canvas opened.
 */
export function useCanvasMarks(
  project: number,
  { readOnly: viewer = false, hold = false, user = 0, onPutBack = undefined as (() => void) | undefined } = {},
) {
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
  const loadedRev = board.data?.rev ?? 0;
  const kept = useMemo(() => (loaded ? { data: loaded, rev: loadedRev } : null), [loaded, loadedRev]);
  const latest = useRef<Marks | null>(null); // this page's marks now, for a change and a merge
  useEffect(() => {
    latest.current = marks;
  }, [marks]);

  // the marks last loaded, merged or handed to the saver: what the page shows is saved when it is another object
  // (never compared as text, so a change costs no reading of the whole marks)
  const sent = useRef<Marks | null>(null);
  const soon = useRef(false); // the next change is saved at once (a stroke ended, a text finished)

  // Saving (reliableSave.ts): one save at a time, the newest marks, tried again until they are kept; a refusal (409)
  // or someone else's newer marks are merged, this page's changes on top.
  const { saver, ready } = useBoardSaver<Marks>({
    user,
    project,
    kind: MARKS,
    readOnly,
    loaded: kept,
    read: readMarks,
    merge: mergeMarks,
    same: sameMarks,
    restoreMerge: putBackMarks,
    prepare: sendable, // a place the studio wouldn't keep never goes
    onRebased: (merged, theirs) => {
      const shown = sameMarks(merged, theirs.data) ? theirs.data : merged; // nothing of mine on top: nothing to save
      sent.current = theirs.data;
      latest.current = shown;
      setEdited(shown);
    },
    onPutBack,
  });
  useEffect(() => {
    if (!marks || !saver || !ready) return;
    if (!sent.current) sent.current = loaded;
    if (marks === sent.current) return;
    sent.current = marks;
    const now = soon.current;
    soon.current = false;
    saver.change(marks, now);
  }, [marks, loaded, saver, ready]);

  // Someone else saved them: theirs loaded, this page's changes on top. Never while a frame is dragged.
  const told = useQuery({
    queryKey: marksRevKey(project),
    queryFn: () => 0,
    enabled: false,
    staleTime: Infinity,
  }).data;
  useEffect(() => {
    const at = saver?.kept;
    if (!told || hold || !saver || !at || told <= at.rev) return;
    let live = true;
    void getBoard<Marks>(MARKS, project).then(
      (found) => {
        if (live && saver.rebase({ data: readMarks(found.data), rev: found.rev ?? 0 }))
          client.setQueryData(marksKey(project), found);
      },
      () => {},
    );
    return () => {
      live = false;
    };
  }, [told, hold, project, saver, client]);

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

  return { marks, update, quietly, step, problem, saver };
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

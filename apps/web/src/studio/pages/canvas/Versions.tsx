// Earlier versions of a project's canvas (Task 40B): the list (when each copy was saved, and by whom) and Restore,
// which asks first. The studio keeps today's canvas as a version before it puts the old one back, and tells everyone
// with the canvas open (backend/scene/board_versions.py). Loaded only when the window is opened (openVersions.ts), so
// it costs nothing on the first load.

import { useEffect, useState } from 'react';
import { api } from '../../../common/api';
import { ask, DialogHead, openDialog } from '../../../common/components/Dialog';
import { ago, when } from '../../../common/format';
import s from './Versions.module.css';

/** An earlier version: `kind` canvas is the frames' places and shots, canvas-marks the texts, drawings and frames moved
 *  freely; `at` when that copy was saved (seconds), `by` who saved it ("" for someone no longer here). */
export type CanvasVersion = { id: number; kind: 'canvas' | 'canvas-marks'; at: number; by: string };

/** The kept versions of a project's canvas, the newest first (backend/scene/api/canvas_versions.py). */
export function canvasVersions(project: number) {
  return api<{ versions: CanvasVersion[] }>('/api/canvas/versions?project=' + project);
}

/** Put one back: today's canvas is kept as a version first; everyone with it open is told. */
export function restoreCanvasVersion(project: number, id: number) {
  return api<{ ok: true; revs: Record<string, number> }>(`/api/canvas/versions/${id}/restore`, {
    method: 'POST',
    json: { project },
  });
}

const WHAT: Record<CanvasVersion['kind'], string> = {
  canvas: 'Frames and shots',
  'canvas-marks': 'Texts, drawings and moved frames',
};

/** What Restore asks: only the chosen board goes back (the server leaves the other as it is). */
export function restoreMessage(version: CanvasVersion) {
  const other = version.kind === 'canvas' ? 'canvas-marks' : 'canvas';
  return `${WHAT[version.kind]} will go back to ${when(version.at)}. ${WHAT[other]} stay as they are. Today's ${WHAT[version.kind].toLowerCase()} are kept as a version, so you can come back to them. Videos and pictures are never deleted or brought back; anything made since is placed as new work is.`;
}

export type Restored = Record<string, number>;

/** The versions and their Restore buttons. `onRestored`: the new versions of the boards put back. */
export function VersionsList({
  project,
  onRestored,
  load = canvasVersions,
  restore = restoreCanvasVersion,
  confirm = ask,
}: {
  project: number;
  onRestored: (revs: Restored) => void;
  load?: typeof canvasVersions;
  restore?: typeof restoreCanvasVersion;
  confirm?: typeof ask;
}) {
  const [versions, setVersions] = useState<CanvasVersion[] | null>(null);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(0);
  useEffect(() => {
    let live = true;
    load(project).then(
      (found) => live && setVersions(found.versions),
      (error: unknown) =>
        live && setProblem(error instanceof Error ? error.message : 'The versions could not be loaded.'),
    );
    return () => {
      live = false;
    };
  }, [project, load]);

  const put = async (version: CanvasVersion) => {
    const yes = await confirm({
      title: 'Restore this version?',
      message: restoreMessage(version),
      confirm: 'Restore',
    });
    if (!yes) return;
    setBusy(version.id);
    setProblem('');
    try {
      const done = await restore(project, version.id);
      onRestored(done.revs);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The version could not be restored.');
    } finally {
      setBusy(0);
    }
  };

  if (!versions && !problem) return <p className={s.quiet}>Loading…</p>;
  return (
    <>
      {problem && (
        <p className={s.problem} role="alert">
          {problem}
        </p>
      )}
      {versions && !versions.length && (
        <p className={s.quiet}>
          No earlier versions yet. A copy is kept as the canvas changes, at most one every 10 minutes.
        </p>
      )}
      {versions && versions.length > 0 && (
        <ul className={s.list} aria-label="Earlier versions">
          {versions.map((v) => (
            <li key={v.id} className={s.row}>
              <div className={s.about}>
                <span className={s.time} title={when(v.at)}>
                  {when(v.at)} <span className={s.quiet}>· {ago(v.at)}</span>
                </span>
                <span className={s.quiet}>
                  {v.by || 'Unknown'} · {WHAT[v.kind] ?? v.kind}
                </span>
              </div>
              <button type="button" className="btn small" disabled={busy !== 0} onClick={() => void put(v)}>
                {busy === v.id ? 'Restoring…' : 'Restore'}
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className={s.note}>Kept: every 10 minutes for the last day, then one a day for 14 days.</p>
    </>
  );
}

/** Opens the window; resolves once it is closed. */
export function versionsDialog(project: number, onRestored: (revs: Restored) => void) {
  return openDialog<boolean>(
    (close) => (
      <>
        <DialogHead title="Earlier versions" onClose={() => close()} />
        <VersionsList
          project={project}
          onRestored={(revs) => {
            onRestored(revs);
            close(true);
          }}
        />
      </>
    ),
    { label: 'Earlier versions', size: 'm' },
  );
}

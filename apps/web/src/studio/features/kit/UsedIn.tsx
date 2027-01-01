// Task 52B: which shots used a NeuralCore entry. Its row says "Used in 6 shots", which opens them; once its picture
// was replaced (or a copy updated), "4 shots were made with the old picture": the shots, each priced as made again,
// none ticked. The ticked ones go to the agent as a line with the shots attached, made again through the smallest way
// and the normal Generate; "Leave them" is kept for this picture. Only results the person may open are counted.

import { useEffect, useState } from 'react';
import { entryUsed, leaveUsed, type CastEntry, type UsedIn, type UsedShot } from '@scene/shared/api/kit';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { shownCredits } from '../../../common/format';
import { openLarge } from '../../../common/media/openLarge';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0, css1);

/** What the agent is asked for the shots ticked: the line, and the shots to attach. */
export type Ask = (text: string, shots: { id: number; name: string; kind: string }[]) => void;

export const shotsWord = (n: number) => `${n} ${n === 1 ? 'shot' : 'shots'}`;

export const oldLine = (n: number) => `${shotsWord(n)} ${n === 1 ? 'was' : 'were'} made with the old picture`;

/** The line put in the agent's box for the shots ticked. */
export const askLine = (entry: Pick<CastEntry, 'name'>, n: number) =>
  `Make ${n === 1 ? 'this shot' : `these ${n} shots`} again with the new picture of ${entry.name}, each the smallest way that keeps the rest: `;

/** The row's line: how many shots used it, and how many with the old picture (until Leave them). */
export function UsedLine({ entry, onAsk, onLeft }: { entry: CastEntry; onAsk?: Ask; onLeft: () => void }) {
  const used = entry.used;
  if (!used?.used) return null;
  return (
    <div className="small muted row" data-used="">
      <button type="button" className="btn small quiet" onClick={() => void showUsed(entry, false, onAsk, onLeft)}>
        {`Used in ${shotsWord(used.used)}`}
      </button>
      {used.old > 0 && (
        <button type="button" className="btn small quiet" onClick={() => void showUsed(entry, true, onAsk, onLeft)}>
          {oldLine(used.old)}
        </button>
      )}
    </div>
  );
}

export function showUsed(entry: CastEntry, old: boolean, onAsk: Ask | undefined, onLeft: () => void) {
  return openDialog<boolean>(
    (close) => <UsedDialog entry={entry} old={old} onAsk={onAsk} onLeft={onLeft} close={close} />,
    { label: `Shots made with ${entry.name}` },
  );
}

export function UsedDialog({
  entry,
  old,
  onAsk,
  onLeft,
  close,
}: {
  entry: CastEntry;
  old: boolean;
  onAsk?: Ask;
  onLeft: () => void;
  close: (done?: boolean) => void;
}) {
  const [found, setFound] = useState<UsedIn | null>(null);
  const [error, setError] = useState('');
  const [ticked, setTicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let gone = false;
    entryUsed(entry.id, old).then(
      (got) => !gone && setFound(got),
      (e: Error) => !gone && setError(e.message),
    );
    return () => {
      gone = true;
    };
  }, [entry.id, old]);
  const acts = old && !!found?.may_leave; // a Viewer sees the shots, without Leave them or Make again
  const shots: UsedShot[] = (found?.shots || []).filter((shot) => !old || shot.old || shot.before);
  const picked = shots.filter((shot) => ticked.includes(shot.id));
  const tick = (id: number, on: boolean) => setTicked(on ? [...ticked, id] : ticked.filter((other) => other !== id));
  const leave = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await leaveUsed(entry.id);
      onLeft();
      close(true);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  return (
    <>
      <DialogHead
        title={
          old
            ? oldLine(shots.length || entry.used?.old || 0)
            : `Used in ${shotsWord(found?.used ?? entry.used?.used ?? 0)}`
        }
        onClose={() => close()}
      />
      {!found && !error && <p className="muted">Looking…</p>}
      <ul className="plain">
        {shots.map((shot) => (
          <li key={shot.id} className="row">
            {acts && (
              <input
                type="checkbox"
                aria-label={`Make ${shot.name} again`}
                checked={ticked.includes(shot.id)}
                onChange={(e) => tick(shot.id, e.target.checked)}
              />
            )}
            <button
              type="button"
              className="btn small quiet"
              onClick={() => void openLarge(shot.id, { onFail: setError })}
            >
              {shot.name}
            </button>
            {!old && (shot.old || shot.before) && <span className="small muted">the old picture</span>}
            {old && shot.before && !shot.old && <span className="small muted">made before the change</span>}
            {old && typeof shot.credits === 'number' && (
              <span className="small muted">{`${shownCredits(shot.credits)} cr`}</span>
            )}
          </li>
        ))}
      </ul>
      {found && found.used > found.shots.length && (
        <p className="small muted">{`And ${shotsWord(found.used - found.shots.length)} more.`}</p>
      )}
      <p className="error notice" role="alert">
        {error}
      </p>
      {acts && (
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn" disabled={busy} onClick={() => void leave()}>
            Leave them
          </button>
          <span style={{ flex: 1 }} />
          <button
            type="button"
            className="btn primary"
            disabled={!picked.length || !onAsk}
            onClick={() => {
              onAsk?.(
                askLine(entry, picked.length),
                picked.map((shot) => ({ id: shot.id, name: shot.name, kind: shot.kind })),
              );
              close(true);
            }}
          >
            {picked.length ? `Make ${shotsWord(picked.length)} again` : 'Tick the shots to make again'}
          </button>
        </div>
      )}
    </>
  );
}

// The one save state of the canvas (Task 40A, point 4), for the layout and the marks together: nothing when all is
// saved, "Saving…" only when a save takes over a second, "Not saved. Trying again" with Try now while it fails, and
// the words of a refusal with Try now (and Discard when the change itself is refused: too large or wrong). It stays until it is solved: it is not a note that goes by itself.

import { useCallback, useSyncExternalStore } from 'react';
import { cx } from '../../../common/cx';
import shared from './Shared.module.css';
import { together, type ReliableSaver, type SaverSnapshot } from './reliableSave';
import s from './SaveState.module.css';

type AnySaver = ReliableSaver<unknown>;

export function SaveState({ layout, marks }: { layout: AnySaver | null; marks: AnySaver | null }) {
  const subscribe = useCallback(
    (listener: () => void) => {
      const offs = [layout, marks].map((saver) => saver?.subscribe(listener));
      return () => offs.forEach((off) => off?.());
    },
    [layout, marks],
  );
  const list = [layout, marks].filter((x): x is AnySaver => !!x);
  // a text, so the same state is the same snapshot
  const shown = useSyncExternalStore(subscribe, () => JSON.stringify(together(list.map((x) => x.snapshot()))));
  const snap = JSON.parse(shown) as SaverSnapshot;
  if (snap.state === 'saved') return null;
  if (snap.state === 'saving')
    return (
      <div
        className={cx(shared.float, s.state, s.saving)}
        role="status"
        aria-live="polite"
        data-testid="canvas-save-state"
      >
        Saving…
      </div>
    );
  return (
    <div
      className={cx(shared.float, s.state, s.failing)}
      role="status"
      aria-live="polite"
      data-testid="canvas-save-state"
    >
      <span>{snap.state === 'failing' ? 'Not saved. Trying again' : snap.problem || 'Not saved.'}</span>
      <button type="button" className="btn small quiet" onClick={() => list.forEach((saver) => saver.tryNow())}>
        Try now
      </button>
      {snap.canDiscard && (
        <button
          type="button"
          className="btn small quiet"
          title="Drop the changes that can't be saved and show the canvas as it is kept"
          onClick={() => list.forEach((saver) => saver.snapshot().canDiscard && void saver.discard())}
        >
          Discard
        </button>
      )}
    </div>
  );
}

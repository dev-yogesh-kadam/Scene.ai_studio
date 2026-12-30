// After a delete (Task 55): "Moved to Recently deleted" at the bottom of the page for some seconds, with Undo, which
// restores what went (POST /api/trash/items/{id}/restore, or /projects/{id}/restore): the same ids come back.

import { api } from '../../../common/api';
import { tell } from '../../../common/components/Dialog';
import { showOverlay } from '../../../common/components/OverlayHost';
import css from './trash.module.css';

const SHOWN_MS = 10000;
let close: (() => void) | null = null;

/** Show the note for these deleted `items` (or `projects`); `done` runs after an Undo put them back. */
export function movedToBin({
  items = [],
  projects = [],
  done,
}: {
  items?: number[];
  projects?: number[];
  done?: () => void;
}) {
  close?.();
  const undo = async () => {
    hide();
    try {
      for (const id of projects) await api('/api/trash/projects/' + id + '/restore', { method: 'POST' });
      for (const id of items) await api('/api/trash/items/' + id + '/restore', { method: 'POST' });
    } catch (e) {
      await tell((e as Error).message);
    }
    done?.();
  };
  const remove = showOverlay(
    <div className={css.note} role="status" aria-live="polite">
      <span>Moved to Recently deleted.</span>
      <button className="btn small quiet" onClick={() => void undo()}>
        Undo
      </button>
    </div>,
  );
  const timer = setTimeout(() => hide(), SHOWN_MS);
  function hide() {
    clearTimeout(timer);
    remove();
    if (close === hide) close = null;
  }
  close = hide;
}

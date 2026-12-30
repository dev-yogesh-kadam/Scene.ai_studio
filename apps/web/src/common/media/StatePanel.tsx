// The state of an item in the viewer (Task 57): Draft (shown as nothing but the buttons), Ready for review, Changes
// requested with its note, Approved (locked); who set it and when, its history, and the states this person's project
// role lets them set. Everyone in the project sees it; the server decides what is allowed (approval.py).

import { useEffect, useState } from 'react';
import { tell } from '../components/Dialog';
import { aboutState, ACTION, setStates, type About } from './approval';
import type { Item } from './item';
import s from './StatePanel.module.css';

const when = (at: number | null | undefined) =>
  at ? new Date(at * 1000).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '';

export function StatePanel({ item, onChanged }: { item: Item; onChanged?: () => void }) {
  const [about, setAbout] = useState<{ id: number; found: About } | null>(null);
  const [busy, setBusy] = useState(false);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let live = true;
    aboutState(item.id).then(
      (found) => live && setAbout({ id: item.id, found }),
      () => live && setAbout(null), // no state here (not in a project): nothing shown
    );
    return () => {
      live = false;
    };
  }, [item.id, item.approval, again]);
  const found = about?.id === item.id ? about.found : null;
  if (!found) return null;
  const set = async (state: About['may'][number]) => {
    setBusy(true);
    try {
      // Done is shown by the badge above; only a refusal is said (a box saying "Ready for review." over the viewer
      // blocked it until OK).
      const say = (text: string, error?: boolean) => void (error && tell(text));
      if (await setStates([{ ...item, approval: found.state }], state, { say })) onChanged?.();
    } finally {
      setBusy(false);
      setAgain((n) => n + 1);
    }
  };
  return (
    <div className={s.panel} aria-label="State">
      <div className={s.head}>
        <h3>State</h3>
        <span className={s.badge} data-state={found.state}>
          {found.label}
        </span>
      </div>
      {found.state !== 'draft' && found.by && (
        <p className={s.by}>{`${found.by}${found.at ? ', ' + when(found.at) : ''}`}</p>
      )}
      {found.state === 'changes' && found.note && <p className={s.note}>{found.note}</p>}
      {found.state === 'approved' && (
        <p className={s.by}>Locked: it can’t be deleted or moved until a Manager or above sets another state.</p>
      )}
      {found.also_approved && found.approved_take && (
        <p className={s.note}>
          {`“${found.approved_take.name}” of the same shot is approved too (the shot changed since). The latest approved counts; a Manager sets the other one back.`}
        </p>
      )}
      {found.may.length > 0 && (
        <div className={s.actions}>
          {found.may.map((state) => (
            <button
              key={state}
              type="button"
              className={'btn small' + (state === 'approved' ? ' primary' : '')}
              disabled={busy}
              onClick={() => void set(state)}
            >
              {ACTION[state]}
            </button>
          ))}
        </div>
      )}
      {found.history.length > 0 && (
        <details className={s.history}>
          <summary>{`History (${found.history.length})`}</summary>
          <ol>
            {found.history.map((h, i) => (
              <li key={i}>
                <b>{h.label}</b>
                {` · ${h.by} · ${when(h.at)}`}
                {h.note && <q>{h.note}</q>}
                {h.why && <em>{h.why}</em>}
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

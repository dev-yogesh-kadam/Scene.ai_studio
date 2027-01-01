// Task 52A: change one thing on a finished shot. "Change" under a result and "Fix this" on a check's note open the
// message box with the shot attached (no form); the agent finds the smallest way (backend scene/change.py) and its plan
// card says, before Generate, what stays, what changes and how, and which later shots start from this one. Those are
// made again only when the person ticks them and sends the line the box is given after Generate: never by itself.

import type { AgentChat } from './chat';
import type { Change, Run } from './types';
import s from './Plan.module.css';

export const CHANGE_WORDS = 'Change this shot: ';

/** Open the message box with the shot attached, and the fault filled in for Fix this. */
export function startChange(chat: AgentChat, item: { id: number; name: string; kind: string }, fault = '') {
  const box = chat.box;
  if (!box?.setText || !box.attach) return;
  box.setText(fault ? `${CHANGE_WORDS}fix this: ${fault.trim()} ` : CHANGE_WORDS);
  box.attach(item);
  box.focus();
}

/** The line put in the box after Generate for the later shots ticked: the person sends it, or not. */
export function laterLine(run: Run): string {
  const lines = (run.changes || []).map((change) => {
    const picked = change.later.filter((shot) => run.ui.later?.includes(shot.id));
    if (!picked.length) return '';
    const names = picked.map((shot) => shot.name).join(', ');
    return `Make ${names} again so ${picked.length > 1 ? 'they start' : 'it starts'} from the new take of ${change.name}.`;
  });
  return lines.filter(Boolean).join(' ');
}

/** After Generate: the ticked later shots wait in the box as a line to send. */
export function offerLater(chat: AgentChat, run: Run) {
  const line = run.state === 'proposed' ? '' : laterLine(run); // not approved (short of credits, a change on its way)
  if (line && chat.box?.setText) {
    chat.box.setText(line);
    chat.box.focus();
  }
}

export function ChangeLines({ chat, run }: { chat: AgentChat; run: Run }) {
  if (!run.changes?.length) return null;
  return (
    <>
      {run.changes.map((change) => (
        <OneChange key={change.item} chat={chat} run={run} change={change} />
      ))}
    </>
  );
}

function OneChange({ chat, run, change }: { chat: AgentChat; run: Run; change: Change }) {
  const ticked = run.ui.later || [];
  const tick = (id: number, on: boolean) =>
    chat.patch(run.ui, { later: on ? [...ticked, id] : ticked.filter((other) => other !== id) });
  return (
    <div className={s['change-lines']} data-change="" aria-label={`Change of ${change.name}`}>
      {change.stays && (
        <p className="small">
          <b>Stays:</b> {change.stays}
        </p>
      )}
      {change.changes && (
        <p className="small">
          <b>Changes:</b> {change.changes}
        </p>
      )}
      <p className="small">
        <b>How:</b> {change.how}
      </p>
      {change.warn && <p className="small muted">{change.warn}</p>}
      {change.alt && <p className="small muted">{change.alt}</p>}
      {change.later.length > 0 && (
        <div className="small" role="group" aria-label="Later shots">
          <p>{`${laterNames(change.later)} ${change.later.length > 1 ? 'start' : 'starts'} from this one and may no longer match. Make again:`}</p>
          {change.later.map((shot) => (
            <label key={shot.id} className="row">
              <input
                type="checkbox"
                checked={ticked.includes(shot.id)}
                onChange={(e) => tick(shot.id, e.target.checked)}
              />
              {shot.name}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

const laterNames = (later: { name: string }[]) =>
  later.length === 1
    ? later[0].name
    : `${later
        .slice(0, -1)
        .map((shot) => shot.name)
        .join(', ')} and ${later[later.length - 1].name}`;

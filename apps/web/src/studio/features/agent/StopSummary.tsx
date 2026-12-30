// What the agent's Stop did to a turn's shots (Task 42): "Stopped. 3 shots not started, 1 cancelled, …" under the
// plan, opening to a line per shot (a shot that could not be stopped has Try again). A Stop that did not reach the
// studio says so here, with Try again: it never looks done when it isn't.

import type { AgentChat } from './chat';
import { outcomeWords, stopEverything, stopSummary } from './stop';
import type { Run } from './types';
import s from './StopSummary.module.css';

export function StopSummary({ chat, run }: { chat: AgentChat; run: Run }) {
  const failed = chat.stopFailed && chat.stopFailed.run === run ? chat.stopFailed : null;
  const saved = run.stop;
  // Try again stops the same again: what is open still is cancelled, what ended is only read back
  const retry = saved
    ? [
        ...new Set([
          ...saved.jobs,
          ...saved.entries.filter((e) => e.outcome === 'not_stopped' && e.plan == null).map((e) => e.job as string),
        ]),
      ]
    : [];
  const again = (plans: number[], jobs: string[]) => () => void stopEverything(chat, { plans, jobs });
  return (
    <>
      {saved && (
        <details className={s.stop} data-testid="stop-summary">
          <summary>{stopSummary(saved)}</summary>
          <ul className={s.list}>
            {saved.entries.map((entry, i) => (
              <li key={(entry.job ?? '') + i}>
                <span className={s.name}>{entry.name}</span>: {outcomeWords(entry)}
                {entry.outcome === 'not_stopped' && entry.job && (
                  <>
                    {' '}
                    <button
                      type="button"
                      className="btn small"
                      disabled={chat.stopping}
                      onClick={again(saved.plans, retry)}
                    >
                      Try again
                    </button>
                  </>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
      {failed && <StopFailedLine chat={chat} />}
    </>
  );
}

/** The Stop that did not reach the studio (or was refused), with Try again: under its turn, or above the message box
 *  when no turn shows it (stopFailedHere). */
export function StopFailedLine({ chat }: { chat: AgentChat }) {
  const failed = chat.stopFailed;
  if (!failed) return null;
  return (
    <div className={s.failed} role="alert">
      <span>{failed.text}</span>
      <button
        type="button"
        className="btn small primary"
        disabled={chat.stopping}
        onClick={() => void stopEverything(chat, failed.targets)}
      >
        {chat.stopping ? 'Stopping…' : 'Try again'}
      </button>
    </div>
  );
}

/** Whether the failed Stop has no turn to show it under (none named, or the turn shows no plan): the box shows it. */
export const stopFailedHere = (chat: AgentChat) =>
  !!chat.stopFailed && (!chat.stopFailed.run || chat.stopFailed.run.state !== 'approved');

// Task 56: "Where the time went" in the console's job panel. One row per step the job recorded (jobs.steps, read by
// job_steps.timeline on the server) with its length and a bar, the longest marked, and the total; time nothing explains
// is a "Not recorded" row, never hidden. A running job's current step counts up. For the same model, the usual length
// of each step (the median of its last 50 finished jobs) once there are at least 5. A job made before steps were
// recorded shows its two times and "Recorded from (date)": nothing is guessed. Console only.

import { useEffect, useState } from 'react';
import { span, stamp } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from './JobDrawer.module.css';
const css = classesOf(css0);

export type StepRow = {
  step: string;
  start: number | null;
  end: number | null;
  seconds: number | null;
  clip?: number;
  try?: number;
  why?: string;
  outcome?: string; // failed, cancelled, interrupted
  said?: string;
  open?: boolean; // the step going on now (counts up)
  gap?: boolean; // "Not recorded"
  small?: boolean; // short moments between steps, added up (no start or end)
  longest?: boolean;
};
export type TimeSpent = {
  rows: StepRow[];
  background: StepRow[];
  total: number | null;
  running: boolean;
  recorded: number;
};

/** A length as the panel says it: tenths under 10 s, else as the console says spans. */
export const took = (seconds: number | null | undefined) =>
  seconds == null ? '' : seconds < 10 ? `${seconds.toFixed(1)} s` : span(seconds);

const OUTCOME: Record<string, string> = {
  failed: 'failed here',
  cancelled: 'cancelled here',
  interrupted: 'cut short (restart)',
};

function label(r: StepRow) {
  return [r.step, r.clip ? `clip ${r.clip}` : '', r.try ? `try ${r.try}` : ''].filter(Boolean).join(' · ');
}

export function TimeSpentView({
  time,
  usual,
  started,
  created,
  finished,
  recordedFrom,
}: {
  time: TimeSpent | null | undefined;
  usual: Record<string, number>;
  started: number | null;
  created: number;
  finished: number | null;
  recordedFrom: number | null;
}) {
  // a running job's clock: the server's lengths when it answered, moved on by this page's clock since (the panel
  // draws it anew, keyed, for each answer)
  const [moved, setMoved] = useState(0);
  const running = !!time?.running;
  useEffect(() => {
    if (!running) return;
    const from = Date.now();
    const timer = window.setInterval(() => setMoved((Date.now() - from) / 1000), 1000);
    return () => window.clearInterval(timer);
  }, [running]);
  if (!time) {
    return (
      <div data-testid="time-older">
        <ul className={css('steps-plain')}>
          <li>{`Waited in queue: ${started ? span(started - created) : 'not started'}`}</li>
          <li>{`Time to make: ${finished && started ? span(finished - started) : '—'}`}</li>
        </ul>
        <p className="muted small">
          {recordedFrom
            ? `Steps are recorded from ${stamp(recordedFrom)}; this job is older.`
            : 'Steps are not recorded for this job.'}
        </p>
      </div>
    );
  }
  const rows = time.rows.map((r) => (r.open && r.seconds != null ? { ...r, seconds: r.seconds + moved } : r));
  const total = time.total == null ? null : time.total + moved;
  const most = Math.max(1e-9, ...rows.map((r) => r.seconds ?? 0));
  const line = (r: StepRow, i: number) => {
    const usualSeconds = !r.gap ? usual[r.step] : undefined;
    return (
      <div
        key={i}
        className={css('step-row' + (r.gap ? ' gap' : '') + (r.longest ? ' longest' : '') + (r.open ? ' open' : ''))}
        data-testid="time-row"
      >
        <div className={css('step-name')}>
          <span>{label(r)}</span>
          {r.longest && <span className={css('step-mark')}>longest</span>}
          {r.open && <span className={css('step-mark')}>now</span>}
          {r.outcome && <span className={css('step-outcome')}>{OUTCOME[r.outcome] ?? r.outcome}</span>}
        </div>
        <div className={css('step-bar')} aria-hidden="true">
          <span style={{ width: `${Math.min(100, ((r.seconds ?? 0) / most) * 100)}%` }} />
        </div>
        <div className={css('step-len')}>{r.seconds == null ? 'not known' : took(r.seconds)}</div>
        {(r.why || r.said || usualSeconds != null) && (
          <div className={css('step-note') + ' muted small'}>
            {[r.why, r.said, usualSeconds != null ? `usually ${took(usualSeconds)}` : ''].filter(Boolean).join(' · ')}
          </div>
        )}
      </div>
    );
  };
  return (
    <div data-testid="time-spent">
      <div className={css('steps')}>{rows.map(line)}</div>
      <div className={css('step-total')}>
        <span>{running ? 'So far' : 'Total'}</span>
        <b>{took(total)}</b>
      </div>
      {time.background.length > 0 && (
        <>
          <div className="muted small">In the background, after it was made</div>
          <div className={css('steps')}>{time.background.map((r, i) => line({ ...r, longest: false }, 1000 + i))}</div>
        </>
      )}
    </div>
  );
}

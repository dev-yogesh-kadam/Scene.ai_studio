// A frame for work in progress, where its result will land: it develops like a print in a tray (the grain clears as
// the steps go by), with a clock of how long it has been at it, a paper plane or a clapperboard looping under it, and a
// reel that fills in. A job that failed is not drawn (arrange leaves it out).

import { memo, useEffect, useState } from 'react';
import { Clapper, Flight, Reel, Run } from '../../../common/components/Film/Film';
import { cx } from '../../../common/cx';
import type { CanvasJob } from './arrange';
import type { Spot } from './geometry';
import s from './Frame.module.css';

const elapsed = (job: CanvasJob, now: number) => {
  const sec = Math.max(0, Math.round(now / 1000 - (job.started || now / 1000)));
  return String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0');
};

/** The time now, moving every second while `on`. */
function useClock(on: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [on]);
  return now;
}

export const JobFrame = memo(function JobFrame({
  job,
  spot,
  byAgent,
}: {
  job: CanvasJob;
  spot: Spot;
  byAgent: boolean;
}) {
  const waiting = job.status === 'queued';
  const now = useClock(job.status === 'running');
  // The pick comes from the job's id, so a frame keeps its own while it is drawn again.
  const clapper = [...job.id].reduce((n, c) => n + c.charCodeAt(0), 0) % 2 === 1;
  const done = job.steps ? (Math.max(job.clip, 1) - 1 + job.step / job.steps) / Math.max(job.clips, 1) : 0;
  return (
    <div
      className={cx(s.frame, s.developing, waiting && s.waiting, byAgent && s['by-agent'])}
      style={{ left: spot.x, top: spot.y }}
      title={job.name}
    >
      <div className={s.shot} style={{ height: spot.h, ['--developed' as string]: done.toFixed(3) }}>
        <div className={s['shot-wait']}>
          {/* how long it has been at it; no percentage */}
          <span>{waiting ? 'queued' : elapsed(job, now)}</span>
          {clapper ? <Clapper className={s.film} /> : <Flight className={s.film} />}
        </div>
        {!waiting && <Run className={s.run} />}
      </div>
      <Reel share={done} count={32} className={s.reel} />
      <div className={s.slate}>
        <b>{job.workflow.split('/')[0]}</b>
        {/* words only while it waits (its place in the queue); while it runs, the clock and the animation are enough */}
        <span>{waiting ? `position ${job.position}` : ''}</span>
      </div>
    </div>
  );
});

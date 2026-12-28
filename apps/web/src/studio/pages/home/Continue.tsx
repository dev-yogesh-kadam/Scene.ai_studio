// Continue (Task 25, I4): the places to pick up, under the slate (continueCards.ts says which). Each card is a still, the
// project and its module, its state, and Review or Open.

import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { Link } from 'react-router';
import type { ProjectRow } from '@scene/shared/types/api';
import { api } from '../../../common/api';
import { Still } from '../../../common/components/Still';
import { EmptyCover } from '../../features/projects/ProjectCover';
import { PLANS, useJobs } from '../../live';
import { lastPlace } from '../../place';
import { continueCards, type PlanRow } from './continueCards';
import s from './HomePage.module.css';

/** The person's plans (listed once, their states then as the live connection says them) and jobs. */
export function usePlansAndJobs() {
  const listed = useQuery({
    queryKey: ['agent-plans', 'home'],
    queryFn: () => api<{ plans: PlanRow[] }>('/api/agent/plans').then((a) => a.plans),
    staleTime: 30_000,
  });
  const heard = useQuery<Map<number, { state: string }>>({
    queryKey: PLANS,
    queryFn: () => new Map(),
    staleTime: Infinity,
    enabled: false,
  }).data;
  const jobs = useJobs();
  // a plan made since the list was read (the live connection names it): read the list again, once for each
  const known = listed.data;
  const { refetch } = listed;
  const asked = useRef(new Set<number>());
  useEffect(() => {
    if (!heard || !known) return;
    const fresh = [...heard.keys()].filter((id) => !asked.current.has(id) && !known.some((p) => p.id === id));
    if (!fresh.length) return;
    for (const id of fresh) asked.current.add(id);
    void refetch();
  }, [heard, known, refetch]);
  const plans = (known ?? []).map((p) => {
    const live = heard?.get(p.id);
    return live ? { ...p, state: live.state } : p;
  });
  return { plans, jobs };
}

/** The cards Continue shows (continueCards.ts). */
export function useContinue(rows: ProjectRow[]) {
  const { plans, jobs } = usePlansAndJobs();
  return continueCards(rows, plans, jobs, lastPlace());
}

export function Continue({ rows }: { rows: ProjectRow[] }) {
  const { cards, moving } = useContinue(rows);
  if (!cards.length) return null;
  return (
    <section className={s.section} aria-labelledby="continue-head">
      <div className={s.head}>
        <h2 id="continue-head">Continue</h2>
        {moving > 0 && (
          <span className={s.sub}>{moving === 1 ? '1 production moving' : `${moving} productions moving`}</span>
        )}
        <Link className={s.more} to="/projects">
          All projects
        </Link>
      </div>
      <div className={s.continue}>
        {cards.map((card) => {
          const row = card.place;
          const project = row.parent_id ? row.parent_name || 'Project' : row.name;
          const module = row.parent_id ? row.name : row.canvas_name || 'Module 1';
          return (
            <article key={card.key} className={s.going} data-kind={card.kind} aria-label={card.where}>
              <div className={s.thumb}>
                {row.cover_id ? (
                  <Still url={`/api/library/${row.cover_id}/file`} kind={row.cover_kind || 'image'} name="" />
                ) : (
                  <EmptyCover name={project} />
                )}
              </div>
              <div className={s.about}>
                <b>{project}</b>
                <span className={s.module}>{module}</span>
                <span className={s.state}>{card.state}</span>
                {card.progress != null && (
                  <progress
                    className={s.progress}
                    max={1}
                    value={card.progress}
                    aria-label={`${card.where}: done so far`}
                  />
                )}
              </div>
              <Link
                className={'btn small ' + (card.action === 'Review' ? 'primary' : s.open)}
                to={card.to}
                aria-label={`${card.action} ${card.where}`}
              >
                {card.action}
              </Link>
            </article>
          );
        })}
      </div>
    </section>
  );
}

// Task 54: the model record. How each model has done in the last 7, 30 or 90 days (GET /api/admin/workflows/record,
// backend/scene/model_record.py): usual and slow time, the wait in the queue, finished against failed, why it failed,
// how often its results were made again, the check's clear problems, and (for the roles that read Economics) its real
// cost against the credits charged. Every number says how many jobs it stands on; under 20 it says "Too few to say".

import { api } from '../../../common/api';
import { creditsText } from '../../../common/format';
import { Segmented } from '../../../common/components/Segmented';
import { useSection } from '../shared/context';
import { Facts, Section, Table, number, span } from '../shared/ui';

type Counted = { jobs: number };
type Times = Counted & { usual: number | null; slow: number | null; wait: number | null };
export type RecordRow = {
  times?: Times;
  groups?: (Times & { resolution: string; length: string })[];
  outcome?: Counted & { done: number; failed: number; users: number; own_jobs: number; rate: number | null };
  failures?: { group: string; words: string; jobs: number; users: boolean }[];
  again?: Counted & { again: number; rate: number | null };
  problems?: Counted & { clear: number; rate: number | null };
  cost?: Counted & { cost_inr: number | null; charged_inr: number | null; credits: number | null; partial: boolean };
};
export type RecordReport = { days: number; at: number; enough: number; models: Record<string, RecordRow> };

export const PERIODS = [
  { id: '7', label: '7 days' },
  { id: '30', label: '30 days' },
  { id: '90', label: '90 days' },
];
export const FEW = 'Too few to say';

export function useRecord(days: string) {
  return useSection('workflows', ['record', days], () => api<RecordReport>(`/api/admin/workflows/record?days=${days}`));
}

const share = (rate: number | null | undefined) => (rate == null ? null : `${Math.round(rate * 100)} %`);
const oneIn = (rate: number | null | undefined) =>
  rate == null ? null : rate ? `1 in ${Math.max(1, Math.round(1 / rate))}` : 'none';
/** A number with the jobs it stands on, or "Too few to say". */
export const said = (value: string | null | undefined, jobs: number | undefined) =>
  value == null || value === '' ? `${FEW} (${number(jobs)})` : `${value} · ${number(jobs)} jobs`;

/** The three columns of the Models list: usual time, finish rate, made again. */
export function recordCells(r: RecordRow | undefined) {
  const few = (jobs: number | undefined) => <span className="muted small">{jobs ? FEW : ''}</span>;
  return [
    r?.times?.usual != null ? span(r.times.usual) : few(r?.times?.jobs),
    r?.outcome?.rate != null ? share(r.outcome.rate) : few(r?.outcome?.jobs),
    r?.again?.rate != null ? oneIn(r.again.rate) : few(r?.again?.jobs),
  ];
}

const rupees = (v: number | null | undefined) => (v == null ? null : `₹${v.toFixed(2)}`);

/** One model's record, on its page. */
export function ModelRecord({ id, days, onDays }: { id: string; days: string; onDays: (days: string) => void }) {
  const query = useRecord(days);
  const r = query.data?.models[id];
  return (
    <Section title="How it has done">
      <Segmented choices={PERIODS} current={days} onPick={onDays} />
      {!query.data ? (
        <p className="muted small">{query.isError ? 'Could not be read.' : 'Reading…'}</p>
      ) : !r ? (
        <p className="muted small">No jobs in these {days} days.</p>
      ) : (
        <>
          <Facts
            pairs={[
              ['Usual time', said(r.times?.usual != null ? span(r.times.usual) : null, r.times?.jobs)],
              ['Slow time (1 in 20 is slower)', said(r.times?.slow != null ? span(r.times.slow) : null, r.times?.jobs)],
              ['Waiting in the queue (usual)', said(r.times?.wait != null ? span(r.times.wait) : null, r.times?.jobs)],
              ['Finished', said(share(r.outcome?.rate), r.outcome?.own_jobs)],
              !!r.outcome?.users && [
                "Failed for the user's content or a setting (not counted above)",
                `${number(r.outcome.users)} of ${number(r.outcome.jobs)} jobs`,
              ],
              ['Made again', said(oneIn(r.again?.rate), r.again?.jobs)],
              ['Clear problems (the check)', said(share(r.problems?.rate), r.problems?.jobs)],
              !!r.cost && [
                'Real cost of a finished job',
                said(
                  r.cost.cost_inr != null
                    ? `${rupees(r.cost.cost_inr)}${r.cost.partial ? ' (some costs not known)' : ''} against ${rupees(r.cost.charged_inr)} charged (${creditsText(r.cost.credits)})`
                    : null,
                  r.cost.jobs,
                ),
              ],
            ]}
          />
          {!!r.failures?.length && (
            <Table
              head={['Why it failed', 'Jobs', "The user's"]}
              rows={r.failures.map((f) => [f.words, number(f.jobs), f.users ? 'yes' : ''])}
            />
          )}
          {(r.groups?.length ?? 0) > 1 && (
            <Table
              head={['Resolution', 'Length', 'Usual', 'Slow', 'Jobs']}
              rows={(r.groups || []).map((g) => [
                g.resolution || 'any',
                g.length || 'any',
                g.usual != null ? span(g.usual) : FEW,
                g.slow != null ? span(g.slow) : '',
                number(g.jobs),
              ])}
            />
          )}
          <p className="muted small">
            Jobs started in the last {days} days. Cancelled jobs are not counted. A number needs {query.data.enough}{' '}
            finished jobs. Worked out every few minutes; no one&apos;s name, prompt or picture is read.
          </p>
        </>
      )}
    </Section>
  );
}

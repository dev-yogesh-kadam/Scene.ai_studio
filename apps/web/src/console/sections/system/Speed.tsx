// The System section's Speed card (Task 45): the slowest API routes (by their pattern, never an address with its ids),
// the queue's waits and runs by kind of work, how often a job waited behind more than five jobs of one other
// organization, and the pages' own times by canvas size, each beside its target (GET /api/admin/system/speed). The
// targets are aims, not promises: what was measured is shown, also when it misses.

import { Facts, Table, bytes, number } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../shared/Console.module.css';
const css = classesOf(css0, css1);

type Window = { count: number; median_ms: number | null; p95_ms: number | null; largest_bytes: number };
type Route = { method: string; route: string; hour: Window; day: Window };
type Stat = { count: number; median_s: number | null; p95_s: number | null };
type Kind = { waited: Stat; ran: Stat; filed_to_finished: Stat };
type Browser = { name: string; group: string; count: number; median_ms: number | null; p95_ms: number | null };
type Target = { label: string; ms: number };
export type Speed = {
  routes: Route[];
  queue: {
    '24h': Record<string, Kind>;
    '7d': Record<string, Kind>;
    behind_other_org: { jobs: number; behind: number; share: number | null; more_than: number; most_ahead: number };
  };
  browser: Browser[];
  targets: Record<string, Target>;
};

const ms = (v: number | null | undefined) =>
  v == null ? '–' : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${v < 10 ? v.toFixed(1) : Math.round(v)} ms`;
const secs = (v: number | null | undefined) =>
  v == null ? '–' : v >= 120 ? `${(v / 60).toFixed(1)} min` : `${v.toFixed(1)} s`;
const pair = (w: Window) => (w.count ? `${ms(w.median_ms)} / ${ms(w.p95_ms)} · ${number(w.count)}` : '–');
const stat = (s: Stat) => (s.count ? `${secs(s.median_s)} / ${secs(s.p95_s)} · ${number(s.count)}` : '–');
const GROUPS: Record<string, string> = { '100': 'up to 100', '500': 'up to 500', '2000': 'up to 2,000', more: 'more' };

/** What was measured for a target, and whether it met it ('' when nothing was measured yet). */
function measured(id: string, s: Speed): { value: number | null; from: string } {
  const browser = (name: string, groups: string[]) => {
    const found = s.browser.filter((b) => b.name === name && groups.includes(b.group) && b.p95_ms != null);
    return found.length ? Math.max(...found.map((b) => b.p95_ms as number)) : null;
  };
  const route = (method: string, path: string) =>
    s.routes.find((r) => r.method === method && r.route === path)?.day.p95_ms ?? null;
  switch (id) {
    case 'page_change':
      return { value: browser('page_change', ['']), from: 'browsers, 95th percentile' };
    case 'canvas_open_500':
      return { value: browser('canvas_open', ['100', '500']), from: 'browsers, 95th percentile' };
    case 'canvas_open_2000':
      return { value: browser('canvas_open', ['2000']), from: 'browsers, 95th percentile' };
    case 'canvas_layout':
      return { value: browser('canvas_layout', ['2000']), from: 'browsers, 95th percentile' };
    case 'library_search':
      return { value: route('GET', '/api/library'), from: 'GET /api/library, last day' };
    case 'job_accepted':
      return { value: route('POST', '/api/jobs'), from: 'POST /api/jobs, last day' };
    default:
      return { value: null, from: 'not measured here (scripts/speed.py)' };
  }
}

export function SpeedCard({ s }: { s: Speed }) {
  const behind = s.queue.behind_other_org;
  const kinds = Object.keys({ ...s.queue['7d'], ...s.queue['24h'] }).sort();
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Speed</h2>
      </div>
      <Table
        head={['Target', 'Aim', 'Measured', 'From']}
        rows={Object.entries(s.targets).map(([id, t]) => {
          const m = measured(id, s);
          const met = m.value == null ? '' : m.value <= t.ms ? ' · met' : ' · missed';
          return [t.label, `under ${ms(t.ms)}`, m.value == null ? '–' : ms(m.value) + met, m.from];
        })}
      />
      <h3>Slowest routes (median / 95th percentile · count)</h3>
      <Table
        head={['Route', 'Last hour', 'Last day', 'Largest answer']}
        rows={s.routes.map((r) => [
          `${r.method} ${r.route}`,
          pair(r.hour),
          pair(r.day),
          bytes(Math.max(r.hour.largest_bytes, r.day.largest_bytes)),
        ])}
        empty="No requests since the studio started."
      />
      <h3>Queue (waited, ran: median / 95th percentile · jobs)</h3>
      <Table
        head={[
          'Kind of work',
          'Waited, 24 h',
          'Ran, 24 h',
          'Waited, 7 days',
          'Ran, 7 days',
          'Filed to finished, 7 days',
        ]}
        rows={kinds.map((k) => {
          const day = s.queue['24h'][k];
          const week = s.queue['7d'][k];
          return [
            k,
            day ? stat(day.waited) : '–',
            day ? stat(day.ran) : '–',
            week ? stat(week.waited) : '–',
            week ? stat(week.ran) : '–',
            week ? stat(week.filed_to_finished) : '–',
          ];
        })}
        empty="No jobs in the last 7 days."
      />
      <Facts
        pairs={[
          [
            `Waited behind more than ${behind.more_than} jobs of one other organization (7 days)`,
            behind.jobs
              ? `${number(behind.behind)} of ${number(behind.jobs)} jobs (${((behind.share ?? 0) * 100).toFixed(1)}%) · ` +
                `most ahead of one job: ${number(behind.most_ahead)}`
              : 'No jobs in the last 7 days',
          ],
        ]}
      />
      <h3>In the browser (median / 95th percentile, 7 days)</h3>
      <Table
        head={['Time', 'Canvas size', 'Median', '95th percentile', 'Measured']}
        rows={s.browser.map((b) => [b.name, GROUPS[b.group] ?? '', ms(b.median_ms), ms(b.p95_ms), number(b.count)])}
        empty="No page sent its times yet (a tenth of page views do)."
      />
    </div>
  );
}

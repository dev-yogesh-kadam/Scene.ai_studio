// The bug reports users sent from the studio (bug_reports.py): whether Slack is connected, how many wait, the last
// problem in plain words, a test message, and the newest reports. One opens with its text, its files and what came
// with it; a failed one can be sent again. Reading follows the system area's rights; sending is for an admin.

import { api } from '../../../common/api';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { useConsole, useNotice } from '../shared/context';
import { Facts, Notice, Table, ago, bytes, failed, stamp } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import s from './BugReports.module.css';
const css = classesOf(css0, css1, css2);

type Listed = {
  id: number;
  number: string;
  title: string;
  type: string;
  status: 'waiting' | 'sent' | 'failed';
  created: number;
  sent: number | null;
  attempts: number;
  last_error: string;
  email: string;
  name: string;
  files: number;
  /** Task 33: offered by the agent in a chat and sent with the person's click */
  agent?: boolean;
};
export type BugReports = {
  connected: boolean;
  channel: string;
  waiting: number;
  oldest_waiting: number | null;
  failed: number;
  problem: string;
  reports: Listed[];
  may_send: boolean;
};
type Ping = { p50: number; p90: number; p99: number; count?: number | null };
type Report = Omit<Listed, 'files'> & {
  description: string;
  page: string;
  user_agent: string;
  message: string;
  files: { n: number; name: string; size: number; kind: string; removed: boolean; url: string }[];
  details: {
    site?: string;
    build?: string;
    browser?: string;
    window?: string;
    ping?: Ping | null;
    project?: string;
    module?: string;
    canvas?: Record<string, number> | null;
    failed_jobs?: { id: string; model: string; at: number; error: string }[];
  };
};

const PILL = { waiting: 'queued', sent: 'done', failed: 'failed' } as const;
const WORD = { waiting: 'Waiting', sent: 'Sent', failed: 'Failed' } as const;
const status = (r: { status: Listed['status'] }) => (
  <span className={css('pill ' + PILL[r.status])}>{WORD[r.status]}</span>
);

export function BugReportsCard({ b }: { b: BugReports }) {
  const { refresh } = useConsole();
  const { notice, run } = useNotice();
  const test = () =>
    run(async () => {
      await api('/api/admin/system/bug-reports/test', { method: 'POST' });
      await refresh();
      return 'Sent. Look for the test message in the Slack channel.';
    });
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Bug reports</h2>
        <span className={css('pill ' + (!b.connected ? 'failed' : b.problem ? 'queued' : 'done'))}>
          {!b.connected ? 'Slack is not connected' : b.problem ? 'Needs a look' : 'Connected to Slack'}
        </span>
      </div>
      <p className="muted small">
        What users send with Report bug. Each is kept here at once and sent to the Slack channel after; while Slack
        can&apos;t take it, it waits and is tried again.
      </p>
      <Facts
        pairs={[
          ['Slack', b.connected ? `Connected · channel ${b.channel}` : 'Slack is not connected'],
          [
            'Waiting',
            b.waiting
              ? `${b.waiting} report${b.waiting === 1 ? '' : 's'}${b.oldest_waiting ? ` · the oldest ${ago(b.oldest_waiting)}` : ''}`
              : 'None',
          ],
          b.failed > 0 && ['Failed', `${b.failed} (open one to send it again)`],
          !!b.problem && b.connected && ['Last problem', b.problem],
          !b.connected && [
            'To connect',
            'Put SCENE_SLACK_BOT_TOKEN and SCENE_SLACK_BUG_CHANNEL in scene.env, then restart Studio.',
          ],
        ]}
      />
      {b.may_send && (
        <div className="row" style={{ margin: '10px 0 4px' }}>
          <button className="btn small" disabled={!b.connected} onClick={() => void test()}>
            Send test message
          </button>
        </div>
      )}
      <Notice notice={notice} />
      <Table
        head={['Number', 'Who', 'Title', 'Type', 'When', 'Status']}
        rows={b.reports.map((r) => [
          r.number,
          r.email,
          <span key="t" className={s.title}>
            {r.title}
            {r.agent && <span className={css('pill')}> Reported with the agent</span>}
          </span>,
          r.type,
          ago(r.created),
          status(r),
        ])}
        onRow={(i) => void openReport(b.reports[i].id, b.may_send, refresh)}
        empty="No bug reports yet."
      />
    </div>
  );
}

async function openReport(id: number, maySend: boolean, refresh: () => Promise<void>) {
  let report: Report;
  try {
    report = await api<Report>(`/api/admin/system/bug-reports/${id}`);
  } catch (e) {
    return failed(e);
  }
  const d = report.details;
  const canvas = d.canvas
    ? `${d.canvas.total} items (` +
      ['image', 'video', 'audio', 'text', 'other']
        .filter((k) => d.canvas?.[k])
        .map((k) => `${k}: ${d.canvas?.[k]}`)
        .join(', ') +
      ')'
    : '';
  await openDialog<null>(
    (close) => (
      <div className={s.report}>
        <DialogHead
          title={
            <>
              {report.number}: {report.title} {status(report)}
              {report.agent && <span className={css('pill')}>Reported with the agent</span>}
            </>
          }
          onClose={() => close()}
        />
        <Facts
          pairs={[
            ['From', `${report.name} · ${report.email}`],
            ['Type', report.type],
            ['When', stamp(report.created)],
            report.sent ? ['Sent to Slack', stamp(report.sent)] : null,
            report.last_error ? ['Last problem', report.last_error] : null,
            ['Page', (d.site || '') + report.page],
            d.project ? ['Project', d.project + (d.module ? ' › ' + d.module : '')] : null,
            canvas ? ['Canvas', canvas] : null,
            ['Ping', d.ping ? `P50 ${d.ping.p50} ms · P90 ${d.ping.p90} ms · P99 ${d.ping.p99} ms` : 'Not measured'],
            ['Browser', [d.browser, d.window].filter(Boolean).join(', ') || report.user_agent || 'Unknown'],
            d.build ? ['Build', d.build] : null,
          ]}
        />
        <h3>Description</h3>
        <p className={s.description}>{report.description}</p>
        {d.failed_jobs && d.failed_jobs.length > 0 && (
          <>
            <h3>Failed jobs in the hour before</h3>
            <Table
              head={['Job', 'Model', 'When', 'Error']}
              rows={d.failed_jobs.map((j) => [j.id, j.model, stamp(j.at), j.error])}
            />
          </>
        )}
        {report.files.length > 0 && (
          <>
            <h3>Files</h3>
            <div className={s.files}>
              {report.files.map((f) =>
                f.removed ? (
                  <div key={f.n} className={s.gone}>
                    {f.name} · removed after 90 days
                  </div>
                ) : (
                  <figure key={f.n}>
                    {f.kind === 'video' ? (
                      <video src={f.url} controls preload="metadata" />
                    ) : (
                      <a href={f.url} target="_blank" rel="noopener">
                        <img src={f.url} alt={f.name} />
                      </a>
                    )}
                    <figcaption className="muted small">
                      {f.name} · {bytes(f.size)}
                    </figcaption>
                  </figure>
                ),
              )}
            </div>
          </>
        )}
        <div className={css('dialog-buttons')}>
          {maySend && report.status === 'failed' && (
            <button
              className="btn"
              onClick={() => {
                api(`/api/admin/system/bug-reports/${id}/send-again`, { method: 'POST' })
                  .then(() => refresh())
                  .then(() => close())
                  .catch(failed);
              }}
            >
              Send again
            </button>
          )}
          <button className="btn primary" autoFocus onClick={() => close()}>
            Close
          </button>
        </div>
      </div>
    ),
    { label: report.number, size: 'l' },
  );
}

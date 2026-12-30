// Backups in the console's System section: dated copies of the studio's database, whether the newest reads back whole,
// whether a copy has been proven to restore, how large the copy of the files grows (counted once a day by the studio,
// never while this page loads), and how to put one back (docs/restore.md).

import { useState } from 'react';
import { api } from '../../../common/api';
import { useConsole } from '../shared/context';
import { Facts, Table, ago, bytes, failed, number, span, stamp } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from './Shared.module.css';
import css4 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3, css4);

type Made = { when: number; copy: string; seconds: number; bytes: number; ok: boolean; detail: string };
export type Sizes = {
  when: number;
  database_bytes: number;
  database_copies: number;
  files_bytes: number;
  files_count: number;
  added_30_days: number;
  free: number;
  total: number;
  months_left: number | null;
  space_low: boolean;
  gone_bytes: number;
  gone_count: number;
  unknown_bytes: number;
  unknown_count: number;
  old_bytes: number;
  old_count: number;
  due_bytes: number;
  due_count: number;
  freed_bytes: number;
  freed_count: number;
  prune_error: string;
  gone_since: number;
};
export type Backups = {
  on: boolean;
  keep: number;
  folder: string;
  storage: string;
  database_kind: string;
  check?: { ok: boolean; copy?: string; detail: string; when: number } | null;
  copies: { what: string; name: string; made: number; bytes: number }[];
  // newer studios (Task 43)
  made?: Made[];
  files?: { when?: number; seconds?: number; copied?: number; failed_count?: number } | null;
  verify?: { when: number; compared: number; differ: { path: string; kept: string }[] } | null;
  sizes?: Sizes | null;
  go_live?: { name: string; where: string; bytes: number; made: number }[];
  restore?: {
    on: boolean;
    running?: boolean;
    last: {
      when: number;
      ok: boolean;
      copy: string;
      detail: string;
      files?: { missing: string[]; missing_count: number };
    } | null;
  };
  warnings?: { key: string; level: string; text: string }[];
};

/** The growth facts: what the copy holds, how fast it grows, how long the disk lasts, and what the 30-day rule frees. */
export function sizeFacts(z: Sizes): [string, string][] {
  return [
    ['Files copied', `${bytes(z.files_bytes)} · ${number(z.files_count)} files`],
    ['Added in the last 30 days', bytes(z.added_30_days)],
    ['Free on the backup disk', `${bytes(z.free)} of ${bytes(z.total)}`],
    [
      'Lasts at this rate',
      z.months_left == null ? 'Nothing was added in 30 days' : `About ${z.months_left.toFixed(1)} months`,
    ],
    ['Database copies', `${bytes(z.database_bytes)} · ${z.database_copies} copies`],
    [
      'Files deleted in Studio',
      `${bytes(z.gone_bytes)} · ${number(z.gone_count)} copies kept` +
        (z.unknown_count ? ` (${number(z.unknown_count)} deleted before ${stamp(z.gone_since)}: kept for good)` : ''),
    ],
    [
      'Deleted over 30 days ago',
      z.prune_error
        ? `${bytes(z.old_bytes)}, kept: ${z.prune_error}`
        : `${bytes(z.due_bytes)} · ${number(z.due_count)} copies: deleting them frees this (the daily copy does it the next day)`,
    ],
    ['Cleared at the last count', z.freed_count ? `${bytes(z.freed_bytes)} · ${number(z.freed_count)} copies` : 'None'],
  ];
}

const RESTORE: Record<string, (b: Backups) => string[]> = {
  postgres: (b) => [
    'Stop the studio app (Ctrl+C in its window).',
    'In a Command Prompt, as the postgres account: pg_restore -h localhost -U postgres --clean --if-exists -d scene ' +
      b.folder +
      '\\scene_<date>.dump',
    'Start the app again and sign in to check. docs/restore.md has every step, and how to bring back one project’s files.',
  ],
};

function Doing({
  path,
  idle,
  busy,
  className,
  disabled,
}: {
  path: string;
  idle: string;
  busy: string;
  className: string;
  disabled: boolean;
}) {
  const { refresh } = useConsole();
  const [working, setWorking] = useState(false);
  return (
    <button
      className={className}
      disabled={disabled || working}
      onClick={() => {
        setWorking(true);
        void api(path, { method: 'POST' })
          .then(refresh, failed)
          .finally(() => setWorking(false));
      }}
    >
      {working ? busy : idle}
    </button>
  );
}

export function BackupsCard({ b }: { b: Backups }) {
  const c = b.check;
  const databases = b.copies.filter((x) => x.what === 'database');
  const newest = b.made?.[0];
  const restored = b.restore?.last;
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Backups</h2>
        <span className={css('pill ' + (b.on ? 'done' : 'failed'))}>{b.on ? 'On' : 'Off'}</span>
        <Doing
          path="/api/admin/backups"
          idle="Back up now"
          busy="Backing up…"
          className="btn small primary"
          disabled={!b.on}
        />
      </div>
      <p className="muted small">
        A backup is a dated copy of the studio&apos;s database: the accounts, projects, canvases, jobs, credits, prices
        and settings. With it goes a copy of config.json, which holds the server addresses and keys. The finished
        pictures, videos and sounds and NeuralCore&apos;s uploads are copied too, into the files folder beside them:
        only what is new or changed each time, and a file deleted in the studio keeps its copy there.
      </p>
      <p className="muted small">
        {b.on
          ? `A copy is made about a minute after the app starts, unless today's is there already, and once a day while it runs. The last ${b.keep} days are kept in ${b.folder}. A copy of a file deleted in Studio is kept 30 days after it was deleted, then cleared.`
          : 'Backups are switched off on this installation (backup_keep is 0 in config.json).'}
      </p>
      <p className="muted small">
        Keep a copy of secret.key somewhere else (a USB stick, a password manager): it is never in the backup folder,
        and the sealed config copies and the stored keys can&apos;t be opened without it.
      </p>
      {(b.warnings || []).map((w) => (
        <div key={w.key} className="notice error">
          {w.text}
        </div>
      ))}
      <Facts
        pairs={[
          newest && [
            'Newest database copy',
            newest.ok
              ? `${newest.copy} · ${ago(newest.when)} · ${bytes(newest.bytes)} · took ${span(newest.seconds)}`
              : `Failed ${ago(newest.when)}: ${newest.detail}`,
          ],
          !!b.files?.when && [
            'Newest file copy',
            `${ago(b.files.when)} · ${number(b.files.copied)} new files · took ${span(b.files.seconds)}`,
          ],
          b.restore && [
            'Restore test',
            !b.restore.on
              ? 'Off: no copy has been proven to restore'
              : restored
                ? `${restored.ok ? 'Passed' : 'Failed'} ${ago(restored.when)} · ${restored.copy} · ${restored.detail}`
                : 'On: runs within the hour, then weekly',
          ],
          !!b.go_live?.length && [
            'Go-live copies',
            `${b.go_live.length} · newest ${b.go_live[0].name} (${ago(b.go_live[0].made)}) · kept by hand, never cleared by Studio`,
          ],
          b.verify && [
            'Older copies read again',
            `${number(b.verify.compared)} compared ${ago(b.verify.when)} · ${b.verify.differ.length ? `${b.verify.differ.length} differ (both kept)` : 'all match'}`,
          ],
        ]}
      />
      {b.restore?.on && (
        <div className="notice" style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ flex: 1, minWidth: 200 }}>
            {b.restore.running
              ? 'The restore test is running. Its result shows here when it ends.'
              : 'Put the newest copy into a scratch database and count its rows and files.'}
          </span>
          <Doing
            path="/api/admin/backups/restore-test"
            idle="Run the restore test now"
            busy="Starting…"
            className="btn small"
            disabled={!!b.restore.running || !databases.length}
          />
        </div>
      )}
      {b.sizes ? (
        <>
          <h3>{`How large it grows (counted ${ago(b.sizes.when)})`}</h3>
          <Facts pairs={sizeFacts(b.sizes)} />
        </>
      ) : (
        b.on && <p className="muted small">The sizes are counted once a day, about a minute after the start.</p>
      )}
      <div
        className={'notice ' + (!c ? '' : c.ok ? 'ok' : 'error')}
        style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}
      >
        <span style={{ flex: 1, minWidth: 200 }}>
          {!c
            ? 'The newest copy has not been read back yet. It is checked once a day.'
            : `${c.ok ? 'Whole' : 'Not whole'}: ${c.copy || ''} ${c.detail} Checked ${ago(c.when)}.`}
        </span>
        <Doing
          path="/api/admin/backups/check"
          idle="Check the newest copy"
          busy="Checking…"
          className="btn small"
          disabled={!b.copies.length}
        />
      </div>
      <h3>{databases.length ? `Copies (${databases.length})` : 'Copies'}</h3>
      {databases.length ? (
        <Table
          head={['Copy', 'Made', 'Size']}
          rows={databases.slice(0, 14).map((x) => [x.name, stamp(x.made), bytes(x.bytes)])}
        />
      ) : (
        <p className="muted">No copies yet.</p>
      )}
      <h3>To put a copy back</h3>
      <ol className={css('steps')}>
        {(RESTORE[b.database_kind] || RESTORE.postgres)(b).map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <p className="muted small">
        Everything done in the studio after that copy was made is lost, so restore only when the database is damaged or
        lost.
      </p>
    </div>
  );
}

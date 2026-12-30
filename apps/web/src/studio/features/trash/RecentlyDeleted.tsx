// Recently deleted (Task 55, backend trash.py): what this person deleted and may still restore, for 30 days. In the
// Library it lists items; on All projects, projects and modules. Each row: picture, name, where it was, who deleted it,
// days left, Restore and Delete now; several can be selected and restored or deleted together. Delete now keeps the
// warning of before: that is for good.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { ask, tell } from '../../../common/components/Dialog';
import { EmptyState, ErrorBanner, Skeleton } from '../../../common/components/States';
import { ago } from '../../../common/format';
import css from './trash.module.css';

export type DeletedItem = {
  id: number;
  name: string;
  kind: string;
  where: string;
  deleted: number;
  deleted_by: string;
  days_left: number;
  project_deleted: boolean;
  poster: boolean;
};
export type DeletedProject = {
  id: number;
  name: string;
  module: boolean;
  where: string;
  items: number;
  cover_id: number | null;
  deleted: number;
  deleted_by: string;
  days_left: number;
  project_deleted: boolean;
};
type Bin = { items: DeletedItem[]; projects: DeletedProject[]; days: number };

export const useBin = () => useQuery({ queryKey: ['trash'], queryFn: () => api<Bin>('/api/trash') });

type Row = { key: number; name: string; picture: string | null; lines: string[]; waits: string };

const daysLeft = (n: number) => (n <= 0 ? 'goes today' : n === 1 ? '1 day left' : `${n} days left`);

export function RecentlyDeleted({ show }: { show: 'items' | 'projects' }) {
  const client = useQueryClient();
  const bin = useBin();
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const base = show === 'items' ? '/api/trash/items/' : '/api/trash/projects/';

  const rows: Row[] =
    show === 'items'
      ? (bin.data?.items ?? []).map((i) => ({
          key: i.id,
          name: i.name || 'Untitled',
          picture: i.poster ? `/api/trash/items/${i.id}/poster` : null,
          lines: [
            i.where || 'No project',
            `deleted ${ago(i.deleted)}${i.deleted_by ? ' by ' + i.deleted_by : ''}`,
            daysLeft(i.days_left),
          ],
          waits: i.project_deleted ? 'Its project is in Recently deleted: restore the project first.' : '',
        }))
      : (bin.data?.projects ?? []).map((p) => ({
          key: p.id,
          name: p.name,
          picture: p.cover_id ? `/api/trash/projects/${p.id}/cover` : null,
          lines: [
            p.module ? `Module of ${p.where}` : p.where || 'Project',
            p.items === 1 ? '1 item' : `${p.items} items`,
            `deleted ${ago(p.deleted)}${p.deleted_by ? ' by ' + p.deleted_by : ''}`,
            daysLeft(p.days_left),
          ],
          waits: p.project_deleted ? 'Its project is in Recently deleted too: restore the project first.' : '',
        }));

  const refresh = () => {
    setChosen(new Set());
    void client.invalidateQueries({ queryKey: ['trash'] });
    void client.invalidateQueries({ queryKey: ['projects'] });
    void client.invalidateQueries({ queryKey: ['library'] });
  };
  const each = async (ids: number[], method: 'POST' | 'DELETE') => {
    setBusy(true);
    const failed: string[] = [];
    // a project before its modules, so a module whose project comes back with it can follow
    const ordered =
      show === 'projects' && method === 'POST'
        ? [...ids].sort((a, b) => Number(rowOf(a)?.module) - Number(rowOf(b)?.module))
        : ids;
    for (const id of ordered)
      await api(base + id + (method === 'POST' ? '/restore' : ''), { method }).catch((e: Error) =>
        failed.push(`${rows.find((r) => r.key === id)?.name}: ${e.message}`),
      );
    setBusy(false);
    refresh();
    if (failed.length) await tell('Not everything could be done', failed.join('\n'));
  };
  const rowOf = (id: number) => bin.data?.projects.find((p) => p.id === id);
  const restore = (ids: number[]) => void each(ids, 'POST');
  const deleteNow = async (ids: number[]) => {
    const one = ids.length === 1;
    const sure = await ask({
      title: one ? `Delete "${rows.find((r) => r.key === ids[0])?.name}" now?` : `Delete ${ids.length} now?`,
      danger: true,
      confirm: 'Delete now',
      message:
        show === 'items'
          ? `${one ? 'It is' : 'They are'} deleted for good. This can't be undone.`
          : `${one ? 'It is' : 'They are'} deleted for good, with everything made in ${one ? 'it' : 'them'}, the canvases, agent tabs and NeuralCore. This can't be undone.`,
    });
    if (sure) await each(ids, 'DELETE');
  };
  const toggle = (id: number) =>
    setChosen((now) => {
      const next = new Set(now);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  if (bin.isError) return <ErrorBanner error={bin.error} onRetry={() => void bin.refetch()} wide />;
  if (!bin.data) return <Skeleton count={4} />;
  const picked = rows.filter((r) => chosen.has(r.key)).map((r) => r.key);
  return (
    <div>
      <p className="muted" style={{ margin: '0 0 12px' }}>
        {show === 'items' ? 'Items you deleted' : 'Projects and modules you deleted'} stay here for {bin.data.days}{' '}
        days, then they are deleted for good. Restore brings {show === 'items' ? 'an item' : 'one'} back as it was.
      </p>
      {rows.length ? (
        <>
          <div className={css.bar}>
            <label className="row" style={{ gap: 6 }}>
              <input
                type="checkbox"
                checked={picked.length === rows.length}
                onChange={(e) => setChosen(new Set(e.target.checked ? rows.map((r) => r.key) : []))}
              />
              Select all
            </label>
            {picked.length ? (
              <>
                <button className="btn small" disabled={busy} onClick={() => restore(picked)}>
                  Restore {picked.length}
                </button>
                <button className="btn small quiet danger" disabled={busy} onClick={() => void deleteNow(picked)}>
                  Delete {picked.length} now
                </button>
              </>
            ) : null}
          </div>
          <div className={css.list}>
            {rows.map((r) => (
              <div key={r.key} className={css.row}>
                <input
                  type="checkbox"
                  aria-label={'Select ' + r.name}
                  checked={chosen.has(r.key)}
                  onChange={() => toggle(r.key)}
                />
                {r.picture ? (
                  <img className={css.picture} src={r.picture} alt="" loading="lazy" />
                ) : (
                  <span className={css.picture}>—</span>
                )}
                <div className={css.about}>
                  <b title={r.name}>{r.name}</b>
                  <span>{r.lines.join(' · ')}</span>
                  {r.waits ? <span>{r.waits}</span> : null}
                </div>
                <div className={css.actions}>
                  <button className="btn small" disabled={busy || !!r.waits} onClick={() => restore([r.key])}>
                    Restore
                  </button>
                  <button className="btn small quiet danger" disabled={busy} onClick={() => void deleteNow([r.key])}>
                    Delete now
                  </button>
                </div>
              </div>
            ))}
          </div>
        </>
      ) : (
        <EmptyState wide icon="trash">
          Nothing in Recently deleted.
        </EmptyState>
      )}
    </div>
  );
}

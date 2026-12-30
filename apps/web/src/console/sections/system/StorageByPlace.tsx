// Task 55B: System > Storage beside "Storage by user": by organization and by project (size and number of items, from
// generations.size), with the totals they add up to, and the size of Recently deleted with what goes in the next 7
// days. Items without a size are counted and said. An organization's row opens its page.

import { Link } from 'react-router';
import { Table, bytes, number } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
const css = classesOf(css0);

type Sized = { items: number; bytes: number; unsized: number };
export type ByPlace = {
  by_org: (Sized & { ref: string | null; name: string; org_deleted: boolean })[];
  by_project: (Sized & {
    id: number | null;
    ref: string | null;
    name: string;
    org_ref: string | null;
    org_name: string | null;
    deleted: boolean;
  })[];
  total: Sized;
  bin: Sized & {
    soon_items: number;
    soon_bytes: number;
    deleted_items: number;
    in_deleted_projects: number;
    days: number;
  };
};

const size = (s: Sized) =>
  `${bytes(s.bytes)} · ${number(s.items)} items` + (s.unsized ? ` (${number(s.unsized)} without a size)` : '');

export function StorageByPlace({ st }: { st: ByPlace }) {
  return (
    <>
      <div className={css('card')}>
        <div className={css('card-head')}>
          <h2>By organization</h2>
          <span className="muted small">{`all finished work: ${size(st.total)}`}</span>
        </div>
        <Table
          head={['Organization', 'Size', 'Items', 'Without a size']}
          rows={st.by_org.map((o) => [
            o.ref ? (
              <Link key="o" to={'/organizations/' + o.ref}>
                {o.name + (o.org_deleted ? ' (deleted)' : '')}
              </Link>
            ) : (
              <span key="o" className="muted">
                {o.name}
              </span>
            ),
            bytes(o.bytes),
            number(o.items),
            o.unsized ? number(o.unsized) : '',
          ])}
          empty="Nothing made yet."
        />
      </div>
      <div className={css('card')}>
        <div className={css('card-head')}>
          <h2>By project</h2>
          <span className="muted small">a project with its modules and Assets</span>
        </div>
        <Table
          head={['Project', 'Organization', 'Size', 'Items', 'Without a size']}
          rows={st.by_project.map((p) => [
            <b key="p">{p.name + (p.deleted ? ' (in Recently deleted)' : '')}</b>,
            p.org_ref ? (
              <Link key="o" to={'/organizations/' + p.org_ref}>
                {p.org_name}
              </Link>
            ) : (
              ''
            ),
            bytes(p.bytes),
            number(p.items),
            p.unsized ? number(p.unsized) : '',
          ])}
          empty="Nothing made yet."
        />
      </div>
      <div className={css('card')}>
        <div className={css('card-head')}>
          <h2>Recently deleted</h2>
          <span className="muted small">{`kept ${st.bin.days} days`}</span>
        </div>
        <p>
          {`${size(st.bin)} in the bin: ${number(st.bin.deleted_items)} deleted items and ${number(st.bin.in_deleted_projects)} items of deleted projects and modules.`}
        </p>
        <p className="muted small">{`Deleted for good within the next 7 days: ${bytes(st.bin.soon_bytes)} · ${number(st.bin.soon_items)} items.`}</p>
      </div>
    </>
  );
}

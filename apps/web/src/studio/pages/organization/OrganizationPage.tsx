// Organization settings (/settings/organization, Task 35 fix 2): the organization shown now (orgs.tsx), for its Owner and
// a Studio admin only (the server's GET /api/orgs/{ref} refuses the others). Its name, balance, public video links, the
// models it may use (read only) and, for the Owner, handing it over and deleting it. Its people are Manage team's
// (/settings/team), its spend Analytics' (/settings/analytics); leaving is in the organization switcher. The old
// addresses of those parts (#people, #usage) open their pages. One centred column of grouped lists (Task 26).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { ask as askConfirm } from '../../../common/components/Dialog';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { creditWord, shownCredits } from '../../../common/format';
import { LowNote } from '../../features/credits/panel';
import { NoticeLine } from '../../../common/components/NoticeLine';
import { OrgFrame, RoleLine, useRun, type Run, type Settings } from './orgPage';
import s from './OrganizationPage.module.css';

export default function OrganizationPage() {
  const { hash } = useLocation();
  const navigate = useNavigate();
  // Manage team and Usage were parts of this page: their old addresses open their own pages now (Task 35)
  const moved = hash === '#people' ? '/settings/team' : hash === '#usage' ? '/settings/analytics' : '';
  useEffect(() => {
    if (moved) void navigate(moved, { replace: true });
  }, [moved, navigate]);
  if (moved) return null;
  return <OrgFrame page="settings">{(ref) => <Organization key={ref} orgRef={ref} />}</OrgFrame>;
}

function Organization({ orgRef }: { orgRef: string }) {
  const key = ['org', orgRef];
  const found = useQuery<Settings>({ queryKey: key, queryFn: () => api<Settings>('/api/orgs/' + orgRef) });
  const { notice, run } = useRun(key);
  if (found.isPending)
    return (
      <div className={g.page} aria-busy="true">
        <Skeleton count={4} shape="line" />
      </div>
    );
  if (found.isError) return <ErrorBanner error={found.error} onRetry={() => void found.refetch()} />;
  const org = found.data;
  return (
    <div className={g.page}>
      <div className={g.pageHead}>
        <h1>{org.name}</h1>
        <RoleLine org={org} />
      </div>
      <NoticeLine notice={notice} />
      <NameCard org={org} run={run} />
      <BalanceCard org={org} />
      <ModelsCard org={org} />
      <LinksCard org={org} run={run} />
      {org.may.hand_over && <HandOver org={org} run={run} />}
      {org.may.delete && <DeleteCard org={org} run={run} />}
    </div>
  );
}

function NameCard({ org, run }: { org: Settings; run: Run }) {
  const [name, setName] = useState(org.name);
  return (
    <Group title="Name" note={org.may.rename ? undefined : 'Only its Owner renames it.'}>
      {org.may.rename ? (
        <form
          className={g.list}
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => api<Settings>('/api/orgs/' + org.ref, { method: 'PUT', json: { name } }), 'Renamed.');
          }}
        >
          <FieldRow
            label="Organization name"
            after={
              <button className="btn small" type="submit" disabled={!name.trim() || name.trim() === org.name}>
                Save
              </button>
            }
          >
            <input type="text" maxLength={60} required value={name} onChange={(e) => setName(e.target.value)} />
          </FieldRow>
        </form>
      ) : (
        <div className={g.list}>
          <div className={g.row}>
            <span className={g.name}>Organization name</span>
            <span className={g.value}>{org.name}</span>
          </div>
        </div>
      )}
    </Group>
  );
}

/** The balance: only a Studio admin adds credits. What each person may spend is Manage team's. */
function BalanceCard({ org }: { org: Settings }) {
  const c = org.credits;
  return (
    <Group
      title="Credits"
      note={
        <>
          <p>Credits belong to the organization, never to a person. Only the Studio admin adds them.</p>
          <p>
            <Link to="/settings/plan">Plan and credits</Link>
            {' · '}
            <Link to="/settings/team">Limits, in Manage team</Link>
          </p>
        </>
      }
    >
      <div className={g.list}>
        <div className={g.row} data-testid="org-balance">
          <span className={g.name}>Balance</span>
          <span className={s.balance}>
            <b>{shownCredits(c.balance)}</b> {creditWord(c.balance)}
          </span>
        </div>
      </div>
      {c.switched_off ? (
        <p className={'error ' + s.alert}>This organization is switched off for now. Ask the Studio admin.</p>
      ) : c.balance <= 0 ? (
        <p className={'error ' + s.alert}>No credits left. Ask the Studio admin to add credits.</p>
      ) : null}
      {c.low && <LowNote ref_={org.ref} low={c.low} />}
    </Group>
  );
}

/** Which models it may use (Task 31/34), read only: a Studio admin changes it in the console. */
function ModelsCard({ org }: { org: Settings }) {
  return (
    <Group title="Models" note="Only the Studio admin changes this, for example when a plan is bought.">
      <div className={g.list}>
        <div className={g.row} data-testid="org-models">
          <span className={g.name}>Models it may use</span>
          <span className={g.value}>{org.models}</span>
        </div>
      </div>
    </Group>
  );
}

function HandOver({ org, run }: { org: Settings; run: Run }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const others = org.people.filter((p) => !p.me && p.role !== 'owner');
  const [to, setTo] = useState(String(others[0]?.user_id ?? ''));
  if (!others.length) return null;
  return (
    <Group title="Hand over">
      <form
        className={g.list}
        onSubmit={(e) => {
          e.preventDefault();
          const person = others.find((p) => String(p.user_id) === to);
          if (!person) return;
          void askConfirm({
            title: `Make ${person.name} the Owner?`,
            message: org.as_admin
              ? `${person.name} becomes the Owner of ${org.name} and its Owner now becomes a Manager.`
              : `${person.name} becomes the Owner of ${org.name} and you become a Manager: you will only see the projects you made or are added to. Only the new Owner can undo it.`,
            confirm: 'Hand over',
          }).then((yes) =>
            !yes
              ? undefined
              : run(async () => {
                  await api(`/api/orgs/${org.ref}/hand-over`, { method: 'POST', json: { user_id: person.user_id } });
                  await client.invalidateQueries();
                  if (!org.as_admin) void navigate('/settings/team');
                }, 'Handed over.'),
          );
        }}
      >
        <FieldRow
          label="Hand the organization over to"
          after={
            <button type="submit" className="btn small">
              Hand over
            </button>
          }
        >
          <select value={to} onChange={(e) => setTo(e.target.value)}>
            {others.map((p) => (
              <option key={p.user_id} value={p.user_id}>
                {p.name} ({p.email})
              </option>
            ))}
          </select>
        </FieldRow>
      </form>
    </Group>
  );
}

function LinksCard({ org, run }: { org: Settings; run: Run }) {
  const note = useId();
  return (
    <Group
      title="Public video links"
      noteId={note}
      note={
        <>
          <p>Turning this off ends every public link to this organization&apos;s videos.</p>
          {!org.may.public_links && <p>Only its Owner changes this.</p>}
        </>
      }
    >
      <div className={g.list}>
        <label className={g.row}>
          <span className={g.name}>Allow links anyone can open without an account</span>
          <input
            type="checkbox"
            role="switch"
            className="switch"
            aria-describedby={note}
            checked={org.public_links}
            disabled={!org.may.public_links}
            onChange={(e) =>
              void run(
                () =>
                  api<Settings>('/api/orgs/' + org.ref, { method: 'PUT', json: { public_links: e.target.checked } }),
                e.target.checked
                  ? 'Public links are allowed.'
                  : 'Public links are off. Every public link here has ended.',
              )
            }
          />
        </label>
      </div>
    </Group>
  );
}

function DeleteCard({ org, run }: { org: Settings; run: Run }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [typed, setTyped] = useState('');
  return (
    <Group
      title="Delete"
      note={
        <p>
          Its projects and links stop opening for everyone. Hand it over first if you only want to leave. Only a Studio
          admin can restore it. It can&apos;t be deleted while work runs in it.
        </p>
      }
    >
      <form
        className={g.list}
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            await api('/api/orgs/' + org.ref, { method: 'DELETE', json: { name: typed } });
            await client.invalidateQueries();
            void navigate('/projects');
          });
        }}
      >
        <FieldRow
          label={`Type “${org.name}” to delete it`}
          after={
            <button className="btn small danger" type="submit" disabled={typed.trim() !== org.name}>
              Delete organization
            </button>
          }
        >
          <input type="text" value={typed} onChange={(e) => setTyped(e.target.value)} />
        </FieldRow>
      </form>
    </Group>
  );
}

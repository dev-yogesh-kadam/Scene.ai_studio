// The console's Organizations section (Task 5): every organization with its owner, members, balance and use this month,
// sortable by balance so the empty ones come first; one opened: add or take credits with a note, turn it off or on, its
// people with their use, use by person and model with our real cost in dollars, and its credit log. Studio admins only.
// Task 29 Fix 7: its current plan (the last one given "From a plan") in its row and its drawer, where it can be cleared.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { OrgCreditsDialog, planWords, type OrgForCredits, type OrgPlan } from '../credits/CreditsDialog';
import { REASON } from '../credits/reasons';
import { useFilters, useSection } from '../shared/context';
import { Drawer } from '../shared/Drawer';
import { Loaded, Person, SearchBox, Section, Table, Tile, ago, failed, number, stamp, sure } from '../shared/ui';
import { rupees, shownCredits } from '../../../common/format';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import { Loading } from '../../../common/components/States';
const css = classesOf(css0, css1, css2);

type OrgRow = {
  ref: string;
  name: string;
  credits: number;
  created: number;
  switched_off: number | null;
  owner_name: string | null;
  owner_email: string | null;
  members: number;
  projects: number;
  used_month: number;
  /** the plan it has (Task 29 Fix 7): its name and the day it was given, or null */
  plan_name: string | null;
  plan_given: number | null;
  /** that day in the studio's time zone ("27 December 2026") */
  plan_given_words: string | null;
};
type Detail = {
  organization: {
    ref: string;
    name: string;
    credits: number;
    created: number;
    switched_off: number | null;
    plan: OrgPlan;
    plan_seq: number;
  };
  people: { user_id: number; role: string; name: string; email: string; used_today: number; used_month: number }[];
  usage: {
    name: string;
    email: string;
    model: string;
    credits: number;
    cost_usd: number | null;
    events: number;
    last: number;
  }[];
  log: {
    id: number;
    amount: number;
    reason: string;
    note: string;
    created: number;
    charged_at: number | null;
    model: string | null;
    cost_usd: number | null;
    job_cost_usd: number | null;
    workflow: string | null;
    user_name: string;
    user_email: string;
  }[];
};

const usd = (value: number | null | undefined) => (value == null ? '' : '$' + Number(value).toFixed(4));
const ROLE: Record<string, string> = { owner: 'Owner', admin: 'Admin', member: 'Member' };

export default function Organizations() {
  const [s, set] = useFilters<{ sort: string; q: string }>('organizations');
  const sort = s.sort || 'balance';
  const [open, setOpen] = useState<string | null>(null);
  const query = useSection('organizations', [sort, s.q], () =>
    api<{ organizations: OrgRow[] }>(
      '/api/admin/organizations?' +
        new URLSearchParams({ sort, order: sort === 'balance' || sort === 'name' ? 'asc' : 'desc', q: s.q }),
    ).then((a) => a.organizations),
  );
  return (
    <Loaded query={query}>
      {(list) => (
        <>
          <div className={css('toolbar')}>
            <SearchBox placeholder="Search organization" value={s.q} onChange={(q) => set({ q })} />
            <Segmented
              choices={[
                { id: 'balance', label: 'Lowest balance' },
                { id: 'used', label: 'Most used' },
                { id: 'name', label: 'Name' },
                { id: 'members', label: 'Most people' },
              ]}
              current={sort}
              onPick={(sort) => set({ sort })}
            />
            <span className="muted small" style={{ marginLeft: 'auto' }}>
              {`${list.length} organization${list.length === 1 ? '' : 's'}`}
            </span>
          </div>
          <div className={css('card')}>
            <Table
              head={['Organization', 'Owner', 'Plan', 'People', 'Balance', 'Used this month', 'Made', '']}
              rows={list.map((o) => [
                <div key="n">
                  <b>{o.name}</b>
                  <div className="muted small">{o.ref}</div>
                </div>,
                <Person key="o" name={o.owner_name || '—'} email={o.owner_email || ''} />,
                o.plan_name ? (
                  <div key="p" data-testid="org-row-plan">
                    {o.plan_name}
                    {o.plan_given_words ? <div className="muted small">{o.plan_given_words}</div> : null}
                  </div>
                ) : (
                  <span key="p" className="muted" data-testid="org-row-plan">
                    No plan
                  </span>
                ),
                number(o.members),
                <b key="b" className={o.credits <= 0 ? 'error' : undefined}>
                  {shownCredits(o.credits)}
                </b>,
                shownCredits(o.used_month),
                ago(o.created),
                o.switched_off ? (
                  <span key="s" className={css('pill failed')}>
                    Turned off
                  </span>
                ) : (
                  ''
                ),
              ])}
              onRow={(i) => setOpen(list[i].ref)}
              empty="No organizations yet."
            />
          </div>
          <p className="muted small" style={{ marginTop: 10 }}>
            Credits belong to organizations: only a Studio admin adds them, here. A new organization starts at 0. Select
            one to add or take credits, turn it off, and see who used what.
          </p>
          {open && <OrgDrawer key={open} ref_={open} onClose={() => setOpen(null)} />}
        </>
      )}
    </Loaded>
  );
}

function OrgDrawer({ ref_, onClose }: { ref_: string; onClose: () => void }) {
  const client = useQueryClient();
  const [giving, setGiving] = useState<OrgForCredits | null>(null);
  const query = useQuery({
    queryKey: ['console', 'organization', ref_],
    queryFn: () => api<Detail>(`/api/admin/organizations/${ref_}/usage`),
  });
  const after = () => {
    void client.invalidateQueries({ queryKey: ['console', 'organization', ref_] });
    void client.invalidateQueries({ queryKey: ['console', 'organizations'] });
  };
  const o = query.data?.organization;
  return (
    <Drawer title={o?.name || 'Organization'} onClose={onClose}>
      {() =>
        !query.data || !o ? (
          query.isError ? (
            <p className="muted">{(query.error as Error).message}</p>
          ) : (
            <Loading />
          )
        ) : (
          <>
            <div className={css('tiles small-tiles')}>
              <Tile label="Balance" value={shownCredits(o.credits)} sub={o.switched_off ? 'Turned off' : 'On'} />
              <Tile label="People" value={number(query.data.people.length)} />
              <Tile
                label="Used this month"
                value={shownCredits(query.data.people.reduce((sum, p) => sum + p.used_month, 0))}
              />
              <Tile
                label="Current plan"
                value={o.plan ? o.plan.name : 'No plan yet'}
                sub={
                  o.plan
                    ? `${rupees(o.plan.price_inr)} · ${shownCredits(o.plan.credits + o.plan.bonus_credits)} credits · given on ${o.plan.given_words}`
                    : 'Add credits from a plan to give one'
                }
              />
            </div>
            <div className="row">
              <button className="btn small primary" onClick={() => setGiving(o as OrgForCredits)}>
                Add or take credits
              </button>
              <button
                className={'btn small' + (o.switched_off ? '' : ' quiet danger')}
                onClick={() =>
                  void sure(
                    o.switched_off
                      ? `Turn ${o.name} on again? Its people can generate again.`
                      : `Turn ${o.name} off? Nothing paid starts in it, and its waiting work stops before its next paid call.`,
                  ).then((yes) => {
                    if (yes)
                      void api(`/api/admin/organizations/${ref_}/switch`, {
                        method: 'PUT',
                        json: { off: !o.switched_off },
                      }).then(after, failed);
                  })
                }
              >
                {o.switched_off ? 'Turn on' : 'Turn off'}
              </button>
              {o.plan ? (
                <button
                  className="btn small quiet"
                  onClick={() =>
                    void sure(
                      `Clear the plan of ${o.name}? It shows "No plan yet". Its balance and credit log stay as they are. Now: ${planWords(o.plan)}.`,
                    ).then((yes) => {
                      if (yes)
                        void api(`/api/admin/organizations/${ref_}/plan/clear`, {
                          method: 'POST',
                          json: { expect: o.plan_seq },
                        }).then(after, failed);
                    })
                  }
                >
                  Clear plan
                </button>
              ) : null}
            </div>
            <Section title="People">
              <Table
                head={['Person', 'Role', 'Used today', 'Used this month']}
                rows={query.data.people.map((p) => [
                  <Person key="p" name={p.name} email={p.email} />,
                  ROLE[p.role] || p.role,
                  shownCredits(p.used_today),
                  shownCredits(p.used_month),
                ])}
                empty="Nobody."
              />
            </Section>
            <Section title="Who used what">
              <Table
                head={['Person', 'Model', 'Credits', 'Our cost', 'Times', 'Last']}
                rows={query.data.usage.map((u) => [
                  <Person key="p" name={u.name} email={u.email} />,
                  u.model,
                  shownCredits(u.credits),
                  usd(u.cost_usd),
                  number(u.events),
                  ago(u.last),
                ])}
                empty="Nothing used yet."
              />
            </Section>
            <Section title="Credit log">
              <Table
                head={['When', 'Person', 'Credits', 'Reason', 'Model', 'Our cost', 'Note']}
                rows={query.data.log.map((e) => [
                  stamp(e.created),
                  <Person key="p" name={e.user_name} email={e.user_email} />,
                  <b key="b">{(e.amount > 0 ? '+' : '') + shownCredits(e.amount)}</b>,
                  REASON[e.reason] || e.reason,
                  e.model || e.workflow || '',
                  usd(e.cost_usd ?? e.job_cost_usd),
                  e.note || (e.charged_at ? `for ${stamp(e.charged_at)}` : ''),
                ])}
                empty="No changes yet."
              />
            </Section>
            {giving && (
              <OrgCreditsDialog
                org={giving}
                onClose={() => setGiving(null)}
                after={() => {
                  setGiving(null);
                  after();
                }}
              />
            )}
          </>
        )
      }
    </Drawer>
  );
}

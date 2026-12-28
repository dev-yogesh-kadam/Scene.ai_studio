// The credit packages, and the servers with what they draw.

import { useState } from 'react';
import { api } from '../../../common/api';
import { useConsole, useNotice } from '../shared/context';
import { Notice, Table, number } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { perCredit } from '../../../common/creditTyping';
import type { EditField, Editing } from './EditDialog';
import { rupees, trim, type Data, type PackageRow } from './pricingData';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3);

const PACKAGE: EditField[] = [
  { id: 'name', label: 'Name', type: 'text', hint: 'Starter' },
  { id: 'price_inr', label: 'Price (₹)', type: 'number', hint: 'Before GST' },
  { id: 'credits', label: 'Credits', type: 'credits' },
  { id: 'bonus_credits', label: 'Bonus credits', type: 'credits' },
  { id: 'description', label: 'Description', type: 'text', hint: 'One short line on the plan’s card (120 characters)' },
  { id: 'popular', label: 'Mark as Popular (one plan at most: this takes the mark from any other; a plan not offered has none)', type: 'check' },
  { id: 'active', label: 'Shown on Plan and credits', type: 'check' },
];
const SERVER: EditField[] = [
  { id: 'name', label: 'Name', type: 'text' },
  { id: 'role', label: 'What it does', type: 'text' },
  { id: 'cpu', label: 'CPU', type: 'text' },
  { id: 'gpu', label: 'GPU', type: 'text' },
  { id: 'vram_gb', label: 'Video memory (GB)', type: 'number' },
  { id: 'idle_power_w', label: 'Idle power (W)', type: 'number', hint: 'Not measured yet' },
  { id: 'generation_power_w', label: 'Average power while generating (W)', type: 'number', hint: 'Not measured yet' },
  { id: 'max_power_w', label: 'Maximum power (W)', type: 'number', hint: 'Not measured yet' },
  { id: 'preferred_workflows', label: 'Preferred for', type: 'text', hint: 'video, image, audio' },
  { id: 'supported_workflows', label: 'Can also run', type: 'text', hint: 'image' },
  { id: 'purchase_price_inr', label: 'Purchase price (₹)', type: 'number' },
  { id: 'purchase_date', label: 'Purchase date', type: 'text', hint: '2026-01-31' },
  { id: 'life_months', label: 'Expected life (months)', type: 'number' },
  { id: 'salvage_value_inr', label: 'Salvage value (₹)', type: 'number' },
  { id: 'productive_hours', label: 'Productive hours a month', type: 'number', hint: 'Hours of rendering a month' },
  { id: 'renders', label: 'Generation jobs are recorded against this server', type: 'check' },
  { id: 'active', label: 'In use', type: 'check' },
];

function useRowDialog(edit: (e: Editing) => void) {
  const { refresh } = useConsole();
  return <T extends { id: number; name: string }>(list: string, what: string, fields: EditField[], row?: T) =>
    edit({
      title: row ? row.name : 'New ' + what,
      fields,
      values: (row as unknown as Record<string, unknown>) || { active: true },
      save: (values) =>
        api(`/api/admin/pricing/${list}` + (row ? '/' + row.id : ''), {
          method: row ? 'PUT' : 'POST',
          json: values,
        }).then(refresh),
      remove: row ? () => api(`/api/admin/pricing/${list}/${row.id}`, { method: 'DELETE' }).then(refresh) : undefined,
    });
}

export function Packages({ data, edit }: { data: Data; edit: (e: Editing) => void }) {
  const open = useRowDialog(edit);
  // the suggested plans' words live here: once they are made, the list refreshes and their box is gone
  const { notice, run } = useNotice();
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Credit packages</h2>
        <button className="btn small primary" onClick={() => open('packages', 'package', PACKAGE)}>
          Add a package
        </button>
      </div>
      <Table
        head={['Package', 'Price (before GST)', 'Credits', 'Bonus', 'Per credit', 'Status']}
        rows={data.packages.map((p) => [
          <div key="n">
            <b>{p.name}</b>
            {p.popular ? <span className={css('pill done')} style={{ marginLeft: 8 }}>Popular</span> : null}
            {p.description ? <div className="muted small">{p.description}</div> : null}
          </div>,
          rupees(p.price_inr),
          shownCredits(p.credits),
          p.bonus_credits ? '+' + shownCredits(p.bonus_credits) : '',
          p.credits + p.bonus_credits ? rupees(perCredit(p.price_inr, p.credits + p.bonus_credits)) : '',
          <span key="s" className={css('pill ' + (p.active ? 'done' : 'cancelled'))}>
            {p.active ? 'Offered' : 'Not offered'}
          </span>,
        ])}
        onRow={(i) => open('packages', 'package', PACKAGE, data.packages[i])}
        empty="No packages yet."
      />
      {data.packages.length === 0 && <SuggestedPlans run={run} />}
      <Notice notice={notice} />
      <p className="muted small" style={{ marginTop: 10 }}>
        The packages offered are shown to everyone signed in on Plan and credits, lowest price first, as plans to look
        at: nothing can be bought yet. Until payments are added, credits are given by an admin. Changing or switching
        off a package never changes any balance.
      </p>
    </div>
  );
}

type Suggested = { plans: PackageRow[]; exists: boolean };

/** Add suggested plans (Task 15), offered only while there are no packages: a preview from the server first, and
 *  nothing is made until the admin confirms. The server makes them once, also with two clicks. */
function SuggestedPlans({ run }: { run: ReturnType<typeof useNotice>['run'] }) {
  const { refresh } = useConsole();
  const [preview, setPreview] = useState<Suggested | null>(null);
  return (
    <div style={{ marginTop: 12 }} data-testid="suggested-plans">
      {!preview ? (
        <button
          className="btn small"
          onClick={() => void run(async () => setPreview(await api<Suggested>('/api/admin/pricing/packages/suggested')))}
        >
          Add suggested plans
        </button>
      ) : (
        <>
          <p className="small">These three plans would be made, offered on Plan and credits:</p>
          <Table
            head={['Name', 'Price before GST', 'Credits people see', 'Description']}
            rows={preview.plans.map((p) => [
              <b key="n">{p.name + (p.popular ? ' (Popular)' : '')}</b>,
              rupees(p.price_inr),
              shownCredits(p.credits + p.bonus_credits) +
                (p.bonus_credits ? ` (${shownCredits(p.bonus_credits)} of them bonus)` : ''),
              p.description ?? '',
            ])}
          />
          <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
            <button
              className="btn primary"
              onClick={() =>
                void run(async () => {
                  const done = await api<{ made: number[] }>('/api/admin/pricing/packages/suggested', {
                    method: 'POST',
                  });
                  setPreview(null);
                  await refresh();
                  return done.made.length ? 'The suggested plans were added.' : 'There are plans already: nothing was added.';
                })
              }
            >
              Add these plans
            </button>
            <button className="btn" onClick={() => setPreview(null)}>
              Cancel
            </button>
          </div>
        </>
      )}
    </div>
  );
}

export function Servers({ data, edit }: { data: Data; edit: (e: Editing) => void }) {
  const open = useRowDialog(edit);
  const none = (word: string) => <span className="muted">{word}</span>;
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Servers</h2>
        <button className="btn small primary" onClick={() => open('servers', 'server', SERVER)}>
          Add a server
        </button>
      </div>
      <Table
        head={[
          'Server',
          'Hardware',
          'Power while generating',
          'Electricity while generating',
          'Preferred for',
          'Status',
        ]}
        rows={data.servers.map((s) => [
          <div key="n">
            <b>{s.name}</b>
            <div className="muted small">{s.role}</div>
          </div>,
          <div key="h">
            {s.gpu + (s.vram_gb ? ` · ${trim(s.vram_gb)} GB` : '')}
            <div className="muted small">{s.cpu}</div>
          </div>,
          s.generation_power_w ? number(s.generation_power_w) + ' W' : none('Not measured'),
          s.generation_power_w
            ? rupees((s.generation_power_w / 1000) * data.electricity_inr_per_kwh) + ' an hour'
            : none('Not measured'),
          s.preferred_workflows || none('Not set'),
          <span key="s" className={css('pill ' + (s.active ? 'done' : 'cancelled'))}>
            {s.active ? (s.renders ? 'Renders jobs' : 'In use') : 'Not in use'}
          </span>,
        ])}
        onRow={(i) => open('servers', 'server', SERVER, data.servers[i])}
        empty="No servers yet."
      />
      <p className="muted small" style={{ marginTop: 10 }}>
        Electricity only: cooling, depreciation, storage and failed runs are not counted here. Replace an assumed power
        with one measured at the wall.
      </p>
    </div>
  );
}

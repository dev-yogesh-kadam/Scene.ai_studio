// The admin console's Pricing section: what credits are worth, the rate of each kind of work, each workflow's own
// pricing, the credit packages, and the servers with what they draw.

import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { useConsole, useNotice, useSection } from '../shared/context';
import { Loaded, Notice, Table } from '../shared/ui';
import { creditsText, shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { EditDialog, type Editing } from './EditDialog';
import { FactorsCard } from './Factors';
import { LlmCard, type Llm } from './LlmCard';
import { GROUPS, KINDS, rupees, trim, type Data, type Factors, type WorkflowRow } from './pricingData';
import { Packages, Servers } from './Lists';
import { H3Card, RepriceCard } from './Reprice';

const MARKUPS = [
  { id: 'paid_markup', label: 'Markup for paid models (×)' },
  { id: 'agent_markup', label: "Markup for the agent's tokens (×)" },
  { id: 'least_markup', label: 'Least markup a paid model may have (×)' },
] as const;
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from '../shared/Console.module.css';
import css4 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3, css4);

function Rates({ data }: { data: Data }) {
  const { refresh } = useConsole();
  const [power, setPower] = useState(String(data.electricity_inr_per_kwh));
  const [dollar, setDollar] = useState(String(data.inr_per_usd));
  const [markups, setMarkups] = useState(() => Object.fromEntries(MARKUPS.map((m) => [m.id, String(data[m.id])])));
  // rates are typed in credits, two decimals, and sent in stored units (Task 8); unchanged, what was stored
  const [rates, setRates] = useState(() =>
    Object.fromEntries(KINDS.map((k) => [k.id, creditsInput(data.rates[k.id])])),
  );
  const { notice, run } = useNotice();
  const price = (units: number) => `${creditsText(units)} · ${rupees((units * data.inr_per_1000_credits) / 1000)}`;
  const typedRates = () =>
    Object.fromEntries(
      KINDS.map((k) => {
        const found = unitsFromTyped(rates[k.id], { decimals: 2, was: data.rates[k.id] });
        if (found.error) throw new Error(`${k.label}: ${found.error}`);
        return [k.id, found.units];
      }),
    );
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Rates</h2>
      </div>
      <p className="muted small">
        What a user pays follows what they asked for, never how long the render took: a flat price for an image, a price
        per second of the result for everything else.
      </p>
      <div className={css('grid2')}>
        {KINDS.map((k) => (
          <Field key={k.id} label={`${k.label} (credits per ${data.per_job.includes(k.id) ? 'generation' : 'second'})`}>
            <input
              type="text"
              inputMode="decimal"
              value={rates[k.id]}
              onChange={(e) => setRates((was) => ({ ...was, [k.id]: e.target.value }))}
            />
          </Field>
        ))}
        <div className="field">
          <span className="label">What a credit is worth</span>
          <b data-testid="credit-worth">1 credit = ₹1</b> <span className="muted small">before GST</span>
        </div>
      </div>
      <p className="muted small" style={{ marginTop: 8 }}>
        {`Now: an image costs ${price(data.rates.image)}, a 5-second video ${price(data.rates.video * 5)}, a minute of music ${price(data.rates.audio * 60)}.`}
      </p>
      <h3>Electricity</h3>
      <Field label="Price of electricity (₹ per kWh)">
        <input type="number" min={0} step="any" value={power} onChange={(e) => setPower(e.target.value)} />
      </Field>
      <p className="muted small" style={{ marginTop: 8 }}>
        Used for the running cost of each server below. It is never shown to users and does not change what they pay.
      </p>
      <h3>The dollar and the markups</h3>
      <Field label="Landed dollar: rupees per US dollar (₹)">
        <input type="number" min={0} step="any" value={dollar} onChange={(e) => setDollar(e.target.value)} />
      </Field>
      <p className="muted small" style={{ marginTop: 8 }}>
        The landed dollar: the exchange rate, OpenRouter&apos;s 5.5% fee and a small margin for card charges. Paid
        models and Claude&apos;s tokens are costed at this rate.
      </p>
      {data.inr_per_usd < data.low_inr_per_usd && (
        <p className="error small" data-testid="low-dollar">
          {`₹${data.inr_per_usd} is below ₹${data.low_inr_per_usd}: it may not cover the exchange rate, OpenRouter's fee and card charges. ₹100 is suggested.`}
        </p>
      )}
      <div className={css('grid2')}>
        {MARKUPS.map((m) => (
          <Field key={m.id} label={m.label}>
            <input
              type="number"
              min={1}
              step="any"
              value={markups[m.id]}
              onChange={(e) => setMarkups((was) => ({ ...was, [m.id]: e.target.value }))}
            />
          </Field>
        ))}
      </div>
      <p className="muted small" style={{ marginTop: 8 }}>
        Paid models: OpenRouter&apos;s and ElevenLabs&apos; cost times this, when you reprice them below. The
        agent&apos;s markup multiplies Claude&apos;s tokens (a flat price per message is not multiplied). A paid model
        priced under its cost times the least markup is warned about and can&apos;t be offered to everyone.
      </p>
      <Notice notice={notice} />
      <button
        className="btn primary"
        style={{ marginTop: 12 }}
        onClick={() =>
          void run(async () => {
            await api('/api/admin/pricing', {
              method: 'PUT',
              json: { electricity_inr_per_kwh: power, inr_per_usd: dollar, ...markups, rates: typedRates() },
            });
            await refresh();
          })
        }
      >
        Save
      </button>
    </div>
  );
}

function Workflows({ data, factors, edit }: { data: Data; factors: Factors; edit: (e: Editing) => void }) {
  const { refresh } = useConsole();
  const perJob = (kind: string) => data.per_job.includes(kind);
  const worth = (units: number) => rupees((units * data.inr_per_1000_credits) / 1000);
  const servers = [{ id: '', label: 'Any' }, ...data.servers.map((s) => ({ id: s.name, label: s.name }))];
  const rateText = (w: WorkflowRow) =>
    w.credits_per_1000_chars != null
      ? `${creditsText(w.credits_per_1000_chars, 2)} per 1,000 characters` +
        (w.min_credits ? `, at least ${shownCredits(w.min_credits, 2)}` : '')
      : [w.base ? creditsText(w.base, 2) : null, w.per_second ? `${shownCredits(w.per_second, 2)} credits/s` : null]
          .filter(Boolean)
          .join(' + ') || 'Free';
  const own = (w: WorkflowRow) =>
    w.credits_per_second != null || w.base_credits != null || w.credits_per_1000_chars != null;
  // a voiceover priced by its characters: those two fields first (ElevenLabs' Eleven v4)
  const byCharacters = (w: WorkflowRow) =>
    w.credits_per_1000_chars != null || w.eleven?.unit === '1,000 characters'
      ? [
          {
            id: 'credits_per_1000_chars',
            label: 'Credits per 1,000 characters',
            type: 'credits' as const,
            decimals: 2 as const,
            hint: 'Rounded up. Empty: priced as 5 seconds of audio',
          },
          {
            id: 'min_credits',
            label: 'Least credits a job',
            type: 'credits' as const,
            decimals: 2 as const,
            hint: 'None',
          },
        ]
      : [];
  const open = (w: WorkflowRow) =>
    edit({
      title: w.title,
      about: `${w.id}. Leave a rate empty to follow the rate for its type.`,
      fields: [
        ...byCharacters(w),
        {
          id: 'credits_per_second',
          label: 'Credits per second',
          type: 'credits',
          decimals: 2,
          hint: perJob(w.kind) ? 'None' : `${shownCredits(data.rates[w.kind], 2)} (the ${w.kind} rate)`,
        },
        {
          id: 'base_credits',
          label: 'Base credits per generation',
          type: 'credits',
          decimals: 2,
          hint: perJob(w.kind) ? `${shownCredits(data.rates[w.kind], 2)} (the ${w.kind} rate)` : 'None',
        },
        { id: 'resolution_multiplier', label: 'Resolution multiplier', type: 'number' },
        { id: 'quality_multiplier', label: 'Quality multiplier', type: 'number' },
        { id: 'preferred_server', label: 'Preferred server', type: 'choice', choices: servers },
        { id: 'fallback_servers', label: 'Fallback servers', type: 'text', hint: 'Names, separated by commas' },
        { id: 'enabled', label: 'Offered to users', type: 'check' },
        ...GROUPS.flatMap((g) =>
          g.keys.map((k) => ({
            id: `factor:${g.id}:${k}`,
            label: `${g.name(k)} factor (its own)`,
            type: 'number' as const,
            hint: `${factors.factors[g.id][k]} (the studio's)`,
          })),
        ),
      ],
      values: {
        ...w,
        ...Object.fromEntries(
          GROUPS.flatMap((g) => g.keys.map((k) => [`factor:${g.id}:${k}`, (w.own_factors?.[g.id] || {})[k]])),
        ),
      },
      save: async (values) => {
        const mine = Object.fromEntries(
          GROUPS.map((g) => [
            g.id,
            Object.fromEntries(g.keys.map((k) => [k, values[`factor:${g.id}:${k}`]]).filter(([, v]) => v != null)),
          ]),
        );
        const plain = Object.fromEntries(Object.entries(values).filter(([k]) => !k.startsWith('factor:')));
        await api('/api/admin/pricing/workflow', { method: 'PUT', json: { workflow: w.id, ...plain } });
        if (!w.id.startsWith('edit/'))
          await api('/api/admin/pricing/workflow/factors', { method: 'PUT', json: { workflow: w.id, ...mine } });
        await refresh();
      },
    });
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Models</h2>
      </div>
      <Table
        head={[
          'Model',
          'Type',
          'Rate',
          'Multiplier',
          'One image, or 5 seconds at 720p Final',
          'Preferred server',
          'Status',
        ]}
        rows={data.workflows.map((w) => [
          <div key="t">
            {w.title}
            <div className="muted small">{w.id}</div>
          </div>,
          w.kind,
          <div key="r">
            {rateText(w)}
            <div className="muted small">{own(w) ? 'Its own rate' : 'The rate of its type'}</div>
            {w.paid ? <PaidCost paid={w.paid} /> : null}
            {w.eleven ? <ElevenCost eleven={w.eleven} /> : null}
          </div>,
          <div key="m">
            {w.multiplier === 1 ? '' : '× ' + trim(w.multiplier)}
            {Object.values(w.own_factors || {}).some((g) => Object.keys(g).length) && (
              <div className="muted small">Its own factors</div>
            )}
          </div>,
          `${creditsText(w.example)} · ${worth(w.example)}`,
          w.preferred_server || (
            <span key="s" className="muted">
              Any
            </span>
          ),
          <span key="p" className={css('pill ' + (!w.enabled ? 'cancelled' : w.admins_only ? 'running' : 'done'))}>
            {!w.enabled ? 'Switched off' : w.admins_only ? 'Admins only' : 'Offered'}
          </span>,
        ])}
        onRow={(i) => open(data.workflows[i])}
      />
      <p className="muted small" style={{ marginTop: 10 }}>
        Select a model to give it its own rate or multipliers, or to switch it off. The server is recorded for the
        scheduler; jobs are not routed by it yet.
      </p>
    </div>
  );
}

/** A paid model's (OpenRouter's) cost beside its price: a second at each resolution, or a picture at each size and
 *  quality (and each picture given), and its warnings in red. */
function PaidCost({ paid }: { paid: NonNullable<WorkflowRow['paid']> }) {
  return (
    <div className="small" data-testid="paid-cost">
      {paid.rows.map((r) => (
        <div key={r.resolution} className="muted">
          {r.resolution}:{' '}
          {r.price == null ? 'no price' : `${shownCredits(r.price, 2)} ${r.unit === 'image' ? 'cr' : 'cr/s'}`} · costs
          us {shownCredits(r.cost, 2)} {r.unit === 'image' ? 'cr' : 'cr/s'}
          {r.margin == null ? '' : ` (${r.margin > 0 ? '+' : ''}${r.margin}%)`}
        </div>
      ))}
      {paid.warnings.map((w) => (
        <div key={w} className="error">
          {w}
        </div>
      ))}
    </div>
  );
}

/** An ElevenLabs model's cost beside its price (for 1,000 characters, or a sound effect), and its warnings in red. */
function ElevenCost({ eleven }: { eleven: NonNullable<WorkflowRow['eleven']> }) {
  return (
    <div className="small" data-testid="eleven-cost">
      <div className="muted">
        A {eleven.unit}: {eleven.price == null ? 'no price' : `${shownCredits(eleven.price, 2)} cr`} · costs us about{' '}
        {shownCredits(eleven.cost, 2)} cr (US${eleven.usd.toFixed(2)})
        {eleven.margin == null ? '' : ` (${eleven.margin > 0 ? '+' : ''}${eleven.margin}%)`}
      </div>
      {eleven.warnings.map((w) => (
        <div key={w} className="error">
          {w}
        </div>
      ))}
    </div>
  );
}

export default function Pricing() {
  const [editing, setEditing] = useState<Editing | null>(null);
  const query = useSection('pricing', [], async () => {
    // The agent models' prices come from a call of their own: when it fails, the rest of the section still shows.
    const [data, llm, factors] = await Promise.all([
      api<Data>('/api/admin/pricing'),
      api<Llm>('/api/admin/pricing/llm').catch((e: Error): Llm => ({ models: [], error: e.message, inr_per_usd: 0 })),
      api<Factors>('/api/admin/pricing/factors'),
    ]);
    return { data, llm, factors };
  });
  return (
    <Loaded query={query}>
      {({ data, llm, factors }) => {
        const version = JSON.stringify([data, factors]);
        return (
          <>
            <Rates key={'r' + version} data={data} />
            <FactorsCard key={'f' + version} data={data} factors={factors} />
            <RepriceCard />
            <H3Card />
            <Workflows data={data} factors={factors} edit={setEditing} />
            <LlmCard llm={llm} worth={(units) => rupees((units * data.inr_per_1000_credits) / 1000)} />
            <Packages data={data} edit={setEditing} />
            <Servers data={data} edit={setEditing} />
            {editing && <EditDialog key={editing.title} editing={editing} onClose={() => setEditing(null)} />}
          </>
        );
      }}
    </Loaded>
  );
}

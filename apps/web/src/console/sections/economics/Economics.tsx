// The console's Economics section: what each workflow earned in credits and what it cost, from real jobs: electricity,
// the server's hardware, what a paid provider charged and the agent's tokens (Task 9). Credits spent from old personal
// (welcome) credits are history, apart. It is for the studio's own eyes: none of it is shown to users.

import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { useConsole, useSection } from '../shared/context';
import { ExportLink, Loaded, Table, Tile, bytes, number, span } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3);

const rupees = (value: number | null | undefined) =>
  value == null ? 'Not measured' : (value < 0 ? '−₹' : '₹') + Number(Math.abs(value).toFixed(2)).toLocaleString();
const percent = (value: number | null | undefined) => (value == null ? '' : value + '%');

type Workflow = {
  id: string;
  title: string;
  done: number;
  failed: number;
  success_rate: number;
  runs_per_success: number | null;
  avg_seconds: number;
  render_ratio: number | null;
  credits: number;
  revenue_inr: number;
  electricity_inr: number | null;
  hardware_inr: number | null;
  provider_inr: number;
  token_inr: number;
  profit_inr: number;
  partial: boolean;
  old_credits: number;
  margin_inr: number | null;
  output_bytes: number;
};
type Data = {
  days: number;
  electricity_inr_per_kwh: number;
  totals: {
    revenue_inr: number;
    credits: number;
    refunded: number;
    electricity_inr: number;
    hardware_inr: number;
    provider_inr: number;
    token_inr: number;
    profit_inr: number;
    profit_percent: number | null;
    old_credits: number;
    old_credits_ever: number;
    run_seconds: number;
    margin_inr: number;
    margin_percent: number | null;
    failure_rate: number | null;
    failed: number;
    done: number;
    cancelled: number;
  };
  workflows: Workflow[];
  unmeasured: string[];
  no_hardware: string[];
  inr_per_usd: number;
};

const None = () => <span className="muted">Not measured</span>;

export default function Economics() {
  const { days, setDays } = useConsole();
  const query = useSection('economics', [days], () => api<Data>('/api/admin/economics?days=' + days));
  return (
    <Loaded query={query}>
      {(data) => {
        const t = data.totals;
        return (
          <>
            <div className={css('toolbar')}>
              <Segmented
                choices={[7, 30, 90].map((d) => ({ id: d, label: `${d} days` }))}
                current={data.days}
                onPick={setDays}
              />
              <span className={css('push')} />
              <ExportLink name="jobs" />
            </div>
            <div className={css('tiles')}>
              <Tile
                label="Value of credits used"
                value={rupees(t.revenue_inr)}
                sub={`${shownCredits(t.credits)} credits used · ${shownCredits(t.refunded)} credits refunded`}
              />
              <Tile
                label="Electricity"
                value={rupees(t.electricity_inr)}
                sub={`${span(t.run_seconds) || '0 s'} of rendering at ₹${data.electricity_inr_per_kwh} per kWh`}
              />
              <Tile
                label="Paid providers and tokens"
                value={rupees(t.provider_inr + t.token_inr)}
                sub={`Providers ${rupees(t.provider_inr)} · agent tokens ${rupees(t.token_inr)} · hardware ${rupees(t.hardware_inr)}`}
              />
              <Tile
                label="Profit"
                value={<span className={t.profit_inr < 0 ? 'error' : ''}>{rupees(t.profit_inr)}</span>}
                sub={t.profit_percent == null ? 'No credits used yet' : `${t.profit_percent}% of the value`}
              />
              <Tile
                label="Runs that failed"
                value={t.failure_rate == null ? 'None yet' : t.failure_rate + '%'}
                sub={`${number(t.failed)} failed · ${number(t.done)} done · ${number(t.cancelled)} cancelled`}
              />
            </div>
            <div className={css('card')}>
              <div className={css('card-head')}>
                <h2>By model</h2>
              </div>
              <Table
                head={[
                  'Model',
                  'Done',
                  'Failed',
                  'Runs per result',
                  'Avg. render',
                  'Render per second made',
                  'Credits used',
                  'Value',
                  'Electricity',
                  'Hardware',
                  'Provider',
                  'Tokens',
                  'Profit',
                  'Old credits (history)',
                  'Output',
                ]}
                rows={data.workflows.map((w) => [
                  <div key="w">
                    {w.title}
                    <div className="muted small">{w.id}</div>
                  </div>,
                  number(w.done),
                  w.failed ? (
                    <span key="f" className="error">
                      {`${number(w.failed)} · ${percent(100 - w.success_rate)}`}
                    </span>
                  ) : (
                    '0'
                  ),
                  w.runs_per_success == null ? '' : String(w.runs_per_success),
                  span(w.avg_seconds),
                  w.render_ratio == null ? '' : span(w.render_ratio),
                  shownCredits(w.credits),
                  rupees(w.revenue_inr),
                  w.electricity_inr == null ? <None key="e" /> : rupees(w.electricity_inr),
                  w.hardware_inr == null ? (
                    <span key="h" className="muted">
                      Not set
                    </span>
                  ) : (
                    rupees(w.hardware_inr)
                  ),
                  w.provider_inr ? rupees(w.provider_inr) : '',
                  w.token_inr ? rupees(w.token_inr) : '',
                  <b
                    key="p"
                    className={w.profit_inr < 0 ? 'error' : ''}
                    data-testid={w.profit_inr < 0 ? 'negative-profit' : undefined}
                    title={w.partial ? 'A cost is not known: only the known ones are taken off' : undefined}
                  >
                    {(w.profit_inr < 0 ? '● ' : '') + rupees(w.profit_inr) + (w.partial ? ' *' : '')}
                  </b>,
                  w.old_credits ? shownCredits(w.old_credits) : '',
                  w.output_bytes ? bytes(w.output_bytes) : '',
                ])}
                empty="No jobs finished in this period."
              />
            </div>
            <p className="muted small" style={{ marginTop: 10 }}>
              Value is credits used in organizations at 1 credit = ₹1 (before GST). Electricity is the time each job
              ran, failed runs included, at the power of its server; hardware, that time at the server&apos;s purchase
              price less its salvage value over its life and productive hours a month. Provider is what OpenRouter or
              another paid provider charged, failed and cancelled jobs included, at ₹{data.inr_per_usd} a dollar;
              tokens, what Anthropic charged for the agent&apos;s messages (0 on a subscription). Profit is the value
              less all of these; * means a cost is not known. Cooling, storage and bandwidth are not counted. Runs per
              result: 1.08 means 108 runs were needed for 100 results.
            </p>
            <p className="muted small" data-testid="old-credits">
              {`Old personal (welcome) credits spent: ${shownCredits(t.old_credits)} in this period, ${shownCredits(t.old_credits_ever)} in all. History only: nobody paid for them, so they are not in the value.`}
            </p>
            {data.no_hardware.length > 0 && (
              <p className="muted small">{`Hardware not set for ${data.no_hardware.join(' and ')}: set its purchase price, life in months and productive hours a month in Pricing, under Servers.`}</p>
            )}
            {data.unmeasured.length > 0 && (
              <p className="muted small">{`No power is set for ${data.unmeasured.join(' and ')}, so work done there shows as not measured. Set it in Pricing, under Servers.`}</p>
            )}
          </>
        );
      }}
    </Loaded>
  );
}

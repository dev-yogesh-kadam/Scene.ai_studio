// Task 9: "Reprice paid models" and "Apply suggested H3 prices" in the console's Pricing. Each first shows a preview
// (our cost, today's price, the new one, the margin); nothing changes until the admin confirms. A model whose price was
// changed by hand starts unticked.

import { useState } from 'react';
import { api } from '../../../common/api';
import { useConsole, useNotice } from '../shared/context';
import { Notice, Table } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3);

type Line = {
  what: string;
  unit: string;
  usd: number;
  cost: number;
  now: number | null;
  new: number;
  margin_now: number | null;
  margin_new: number | null;
};
type Model = {
  workflow: string;
  kind: string;
  name: string;
  by_hand: boolean;
  changed: boolean;
  tick: boolean;
  rows: Line[];
};
export type RepricePreview = {
  models: Model[];
  inr_per_usd: number;
  paid_markup: number;
  least_markup: number;
  token: string; // what the preview showed: confirming writes exactly that, or is refused
  repriced?: string[];
};
type H3Row = { resolution: string; quality: string; seconds: number; now: number; new: number };
export type H3Preview = { workflow: string; rows: H3Row[] };

const credits = (units: number | null) => (units == null ? 'none' : shownCredits(units, 2));
const margin = (value: number | null) => (value == null ? '' : ` (${value > 0 ? '+' : ''}${value}%)`);

/** Reprice paid models: a preview with a tick box per model, then the change for the ticked ones. */
export function RepriceCard() {
  const { refresh } = useConsole();
  const [preview, setPreview] = useState<RepricePreview | null>(null);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const { notice, run } = useNotice();
  const open = () =>
    void run(async () => {
      const found = await api<RepricePreview>('/api/admin/pricing/reprice');
      setPreview(found);
      setTicked(new Set(found.models.filter((m) => m.tick).map((m) => m.workflow)));
    });
  const confirm = () =>
    void run(async () => {
      const done = await api<RepricePreview>('/api/admin/pricing/reprice', {
        method: 'POST',
        json: { workflows: [...ticked], token: preview?.token, confirm: true },
      });
      setPreview(null);
      await refresh();
      return `${done.repriced?.length ?? 0} models repriced.`;
    });
  const flip = (id: string) =>
    setTicked((was) => {
      const next = new Set(was);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <div className={css('card')} data-testid="reprice-card">
      <div className={css('card-head')}>
        <h2>Reprice paid models</h2>
        {!preview && (
          <button className="btn small primary" onClick={open}>
            Reprice paid models
          </button>
        )}
      </div>
      <p className="muted small">
        OpenRouter&apos;s and ElevenLabs&apos; models priced at what they cost us (the higher of our table and
        OpenRouter&apos;s listed price), at the landed dollar, times the markup for paid models. Video rounds up to 0.5
        credits a second, pictures to 0.1 credits. Nothing changes until you confirm; a model whose price was changed by
        hand starts unticked.
      </p>
      {preview && (
        <>
          <p className="small">
            {`At ₹${preview.inr_per_usd} a dollar and a markup of ${preview.paid_markup}. ${ticked.size} of ${preview.models.length} ticked.`}
          </p>
          <Table
            head={['', 'Model', 'Resolution or size', 'Our cost', 'Today', 'New']}
            rows={preview.models.flatMap((m) =>
              m.rows.map((r, i) => [
                i === 0 ? (
                  <input
                    key="t"
                    type="checkbox"
                    checked={ticked.has(m.workflow)}
                    onChange={() => flip(m.workflow)}
                    aria-label={`Reprice ${m.name}`}
                  />
                ) : (
                  ''
                ),
                i === 0 ? (
                  <div key="n">
                    {m.name}
                    {m.by_hand && <div className="muted small">Price changed by hand</div>}
                    {!m.changed && <div className="muted small">Already at this price</div>}
                  </div>
                ) : (
                  ''
                ),
                `${r.what} (${r.unit})`,
                `${shownCredits(r.cost, 2)} cr`,
                <span key="o" className={r.margin_now != null && r.margin_now < 0 ? 'error' : ''}>
                  {credits(r.now) + margin(r.margin_now)}
                </span>,
                <b key="w">{credits(r.new) + margin(r.margin_new)}</b>,
              ]),
            )}
          />
          <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
            <button className="btn primary" disabled={!ticked.size} onClick={confirm}>
              {`Confirm the new prices of ${ticked.size} models`}
            </button>
            <button className="btn" onClick={() => setPreview(null)}>
              Cancel
            </button>
          </div>
        </>
      )}
      <Notice notice={notice} />
    </div>
  );
}

/** Apply suggested H3 prices: MiniMax H3 on our own server, priced by resolution, quality and length. */
export function H3Card() {
  const { refresh } = useConsole();
  const [preview, setPreview] = useState<H3Preview | null>(null);
  const { notice, run } = useNotice();
  return (
    <div className={css('card')} data-testid="h3-card">
      <div className={css('card-head')}>
        <h2>MiniMax H3 on our server</h2>
        {!preview && (
          <button
            className="btn small primary"
            onClick={() => void run(async () => setPreview(await api<H3Preview>('/api/admin/pricing/h3')))}
          >
            Apply suggested H3 prices
          </button>
        )}
      </div>
      <p className="muted small">
        A long clip takes far longer to render than its seconds: 4 credits a second, 480p ×0.4, 720p ×1, 1080p ×2;
        quality low ×0.3, medium ×0.6, high ×1; a clip up to 5 s ×1, up to 10 s ×1.5, up to 15 s ×2, on its whole
        length.
      </p>
      {preview && (
        <>
          <Table
            head={['Resolution', 'Quality', 'Length', 'Today', 'New']}
            rows={preview.rows.map((r) => [
              r.resolution,
              r.quality,
              `${r.seconds} s`,
              `${shownCredits(r.now, 2)} cr`,
              <b key="n">{`${shownCredits(r.new, 2)} cr`}</b>,
            ])}
          />
          <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
            <button
              className="btn primary"
              onClick={() =>
                void run(async () => {
                  await api('/api/admin/pricing/h3', { method: 'POST', json: { confirm: true } });
                  setPreview(null);
                  await refresh();
                  return 'The suggested H3 prices are in force.';
                })
              }
            >
              Confirm the H3 prices
            </button>
            <button className="btn" onClick={() => setPreview(null)}>
              Cancel
            </button>
          </div>
        </>
      )}
      <Notice notice={notice} />
    </div>
  );
}

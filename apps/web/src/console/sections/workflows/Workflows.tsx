// The console's Workflows section: every model the providers offer (each a workflow of its own), who each is offered
// to, its resolutions, how it has done, and a test run. Task 35A fix 12: a filter by type (All, Video, Image, Audio,
// Upscale and any other type found, each with its count) beside All / Need attention / Admins only / Off, both in the
// address; a model opens a page at /workflows/<its id> (it was a side panel: WorkflowPage.tsx).

import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { useAddressFilters, useSection } from '../shared/context';
import { Facts, Loaded, Table, ago, failed, number } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { ResolutionSwitches } from './ResolutionSwitches';
import { WorkflowPage } from './WorkflowPage';
import { PILL, Tag, needsAttention, succeeded, type Report } from './workflowData';
import { PERIODS, recordCells, useRecord } from './modelRecord';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3);

const SHOW = [
  { id: '', label: 'All' },
  { id: 'attention', label: 'Need attention' },
  { id: 'admins', label: 'Admins only' },
  { id: 'off', label: 'Off' },
];

/** Whether new models start for admins only, and how many there are of each state. */
function Offering({ report }: { report: Report }) {
  const [hold, setHold] = useState(report.new_admins_only);
  const change = (on: boolean) => {
    setHold(on);
    api('/api/admin/workflows/settings', { method: 'PUT', json: { new_admins_only: on } }).catch((e: Error) => {
      failed(e);
      setHold(!on);
    });
  };
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Models offered</h2>
      </div>
      <p className="muted small">
        Each model a provider key unlocks is listed here. Add or remove keys in Servers &amp; APIs.
      </p>
      <Facts
        pairs={[
          ['Models', number(report.workflows.length)],
          ['Need attention (no price yet)', number(report.workflows.filter(needsAttention).length)],
          ['Offered to admins only', number(report.workflows.filter((w) => w.audience === 'admins').length)],
          ['Switched off', number(report.workflows.filter((w) => w.audience === 'off').length)],
        ]}
      />
      <label className="check">
        <input type="checkbox" checked={hold} onChange={(e) => change(e.target.checked)} />
        New models start for admins only, until you offer them to everyone
      </label>
    </div>
  );
}

// The types in the order the filter lists them; any other type found comes after, as it is named.
const TYPE_ORDER = ['video', 'image', 'audio', 'upscaler'];
const TYPE_WORDS: Record<string, string> = { video: 'Video', image: 'Image', audio: 'Audio', upscaler: 'Upscale' };
export const typeWords = (kind: string) => TYPE_WORDS[kind] || kind.charAt(0).toUpperCase() + kind.slice(1);

/** The types of the models listed, each with its count: the four first, then any other, by name. */
export function typesOf(workflows: { kind: string }[]) {
  const counts = new Map<string, number>();
  for (const w of workflows) counts.set(w.kind, (counts.get(w.kind) ?? 0) + 1);
  const rank = (k: string) => (TYPE_ORDER.includes(k) ? TYPE_ORDER.indexOf(k) : TYPE_ORDER.length);
  return [...counts.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

export default function Workflows() {
  const location = useLocation();
  const id = location.pathname.slice('/workflows/'.length);
  return location.pathname.startsWith('/workflows/') && id ? <ModelPage key={id} id={id} /> : <ModelList />;
}

/** One model's page, from the same list the section reads (its id escaped in the address). */
function ModelPage({ id }: { id: string }) {
  let wanted = id;
  try {
    wanted = decodeURIComponent(id);
  } catch {
    // an address typed by hand: looked for as it is
  }
  const query = useSection('workflows', ['list'], () => api<Report>('/api/admin/workflows'));
  return (
    <Loaded query={query}>
      {(report) => <WorkflowPage workflow={report.workflows.find((w) => w.id === wanted)} report={report} />}
    </Loaded>
  );
}

function ModelList() {
  const navigate = useNavigate();
  const [s, set, search] = useAddressFilters('workflows', { show: '', type: '', days: '30' });
  const query = useSection('workflows', ['list'], () => api<Report>('/api/admin/workflows'));
  const record = useRecord(s.days); // Task 54: usual time, finish rate and made again, for the period
  return (
    <Loaded query={query}>
      {(report) => {
        const types = typesOf(report.workflows);
        const shown = report.workflows.filter(
          (w) =>
            (!s.type || w.kind === s.type) &&
            (s.show === 'attention' ? needsAttention(w) : s.show ? w.audience === s.show : true),
        );
        return (
          <>
            <Offering report={report} />
            <div className={css('card')}>
              <div className={css('card-head')}>
                <h2>Resolutions for everyone</h2>
              </div>
              <p className="muted small">
                Untick a resolution to switch it off for every model of that type. A model can switch off more of its
                own (select it below). A job asked at one that is off is made at the next one allowed, and the reply
                says so.
              </p>
              <Table
                head={['Type', 'On']}
                rows={['video', 'image', 'upscaler'].map((kind) => [
                  kind,
                  <ResolutionSwitches key={kind} id={kind} off={report.resolutions_off?.[kind]} />,
                ])}
              />
            </div>
            <div className={css('card')}>
              <div className={css('card-head')}>
                <h2>Models</h2>
                <Segmented choices={SHOW} current={s.show} onPick={(show) => set({ show })} />
              </div>
              <div className={css('toolbar')} data-testid="model-types">
                <Segmented
                  choices={[
                    { id: '', label: `All · ${report.workflows.length}` },
                    ...types.map(([kind, n]) => ({ id: kind, label: `${typeWords(kind)} · ${n}` })),
                  ]}
                  current={s.type}
                  onPick={(type) => set({ type })}
                />
                <span className="muted small" style={{ marginLeft: 'auto' }}>
                  {`${shown.length} shown`}
                </span>
              </div>
              <div className={css('toolbar')} aria-label="Period of the record">
                <Segmented choices={PERIODS} current={s.days} onPick={(days) => set({ days })} />
              </div>
              <Table
                head={[
                  'Model',
                  'Type',
                  'Offered to',
                  'Price',
                  'Jobs',
                  'Succeeded',
                  'Usual time',
                  'Finish',
                  'Made again',
                  'Last used',
                ]}
                rows={shown.map((w) => [
                  <div key="t">
                    {w.title}
                    <div className="muted small">{w.model || w.id}</div>
                  </div>,
                  typeWords(w.kind),
                  <Tag key="a" of={PILL[w.audience]} />,
                  w.example ? (
                    shownCredits(w.example) + ' cr'
                  ) : (
                    <span key="f" className={css('pill failed')}>
                      Free
                    </span>
                  ),
                  number(w.jobs),
                  succeeded(w),
                  ...recordCells(record.data?.models[w.id]),
                  w.last_used ? ago(w.last_used) : '',
                ])}
                onRow={(i) =>
                  void navigate('/workflows/' + encodeURIComponent(shown[i].id), { state: { list: search } })
                }
                empty="None."
              />
              <p className="muted small" style={{ marginTop: 10 }}>
                Price: an image, or 5 seconds of video or sound. Usual time, Finish and Made again: the jobs of the
                period above (Finish leaves out failures that were the user&apos;s content or setting), each from 20
                finished jobs. Select a model to open its page: who it is offered to, its resolutions, a test run and
                its full record.
              </p>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

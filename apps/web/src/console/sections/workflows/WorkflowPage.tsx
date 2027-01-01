// One workflow (one provider model): who it is offered to, its resolutions, a test run, and how it has done. Task 35A
// fix 12: a page at /workflows/<id> (it was a side panel), its link back keeping the list's filters.

import { useState } from 'react';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { useEffect } from 'react';
import { useConsole } from '../shared/context';
import { BackTo, Facts, Section, ago, number, span } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { ResolutionSwitches } from './ResolutionSwitches';
import { AUDIENCE, succeeded, type Report, type Workflow } from './workflowData';
import { ModelRecord } from './modelRecord';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../shared/Console.module.css';
const css = classesOf(css0, css1);

export function WorkflowPage({ workflow, report }: { workflow: Workflow | undefined; report: Report }) {
  return (
    <div className={css('model-page')} data-testid="model-page">
      <div className="row">
        <BackTo path="/workflows" label="Models" />
      </div>
      {workflow ? (
        <Model key={workflow.id} w={workflow} report={report} />
      ) : (
        <div className={css('card')}>
          <p style={{ margin: 0 }}>No such model.</p>
        </div>
      )}
    </div>
  );
}

function Model({ w, report }: { w: Workflow; report: Report }) {
  const { refresh } = useConsole();
  const [audience, setAudience] = useState(w.audience);
  const [notice, setNotice] = useState({ text: '', ok: false });
  const [testing, setTesting] = useState(false);
  const [mark, setMark] = useState({ featured: !!w.featured, new: !!w.new });
  const [days, setDays] = useState('30'); // Task 54: the record's period
  const fail = (e: Error) => setNotice({ text: e.message, ok: false });
  const marked = (next: { featured: boolean; new: boolean }) =>
    api<{ featured: boolean; new: boolean }>('/api/admin/workflows/marks', {
      method: 'PUT',
      json: { workflow: w.id, ...next },
    }).then((kept) => {
      setMark({ featured: kept.featured, new: kept.new });
      return refresh();
    }, fail);
  const offer = (value: string) =>
    api('/api/admin/workflows/audience', { method: 'PUT', json: { workflow: w.id, audience: value } }).then(() => {
      setAudience(value);
      return refresh();
    }, fail);
  const test = async () => {
    setTesting(true);
    try {
      const job = await api<{ name: string }>('/api/admin/workflows/test', {
        method: 'POST',
        json: { workflow: w.id },
      });
      setNotice({
        text: `"${job.name}" is first in the queue, free. Its provider makes it, and the result goes to your library.`,
        ok: true,
      });
    } catch (e) {
      fail(e as Error);
    }
    setTesting(false);
  };
  const everyKind = report.resolutions_off?.[w.kind] || [];
  useEffect(() => {
    document.title = `${w.title} · Models · Admin console`;
    return () => {
      document.title = 'Models · Admin console';
    };
  }, [w.title]);
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>{w.title}</h2>
        <span className="muted small">{w.model || w.id}</span>
      </div>
      <>
        <Section title="Offered to">
          <Segmented choices={AUDIENCE} current={audience} onPick={(v) => void offer(v)} />
          <p className="muted small">
            Admins only: you and the other admins see it on Create and the agent can use it for you; users don&apos;t,
            until you offer it to everyone.
          </p>
        </Section>
        <Section title="In the model picker">
          <label className="check">
            <input
              type="checkbox"
              checked={mark.featured}
              onChange={(e) => void marked({ ...mark, featured: e.target.checked })}
            />{' '}
            Featured: listed first, under Featured
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={mark.new}
              onChange={(e) => void marked({ ...mark, new: e.target.checked })}
            />{' '}
            New: shows a NEW badge
          </label>
          <p className="muted small">Shown to everyone in the agent&apos;s model picker, on this model&apos;s tab.</p>
        </Section>
        {w.kind !== 'audio' && (
          <Section title="Resolutions">
            <ResolutionSwitches id={w.id} off={w.resolutions_off} onError={(text) => setNotice({ text, ok: false })} />
            <p className="muted small">
              {`Untick one to switch it off for this model (768p counts as 720p). ${
                everyKind.length ? `Off for every ${w.kind} model: ${everyKind.map((t) => t + 'p').join(', ')}. ` : ''
              }A job asked at one that is off is made at the next one down (or up, when none is lower) and says so. Only models that take a resolution change.`}
            </p>
          </Section>
        )}
        <Section title="Try it">
          <p className="muted small">
            Runs it once with its own settings and a sample prompt, as you: free in studio credits (the provider's own
            credits are still spent), first in the queue, and even under maintenance.
          </p>
          <button className="btn primary" disabled={testing} onClick={() => void test()}>
            Test run
          </button>
          <p className={'notice' + (notice.text ? (notice.ok ? ' ok' : ' error') : '')}>{notice.text}</p>
        </Section>
        <ModelRecord id={w.id} days={days} onDays={setDays} />
        <Section title="About it">
          <Facts
            pairs={[
              ['Model', w.model],
              ['Type', w.kind],
              ['What it does', w.description],
              ['License', [w.license, w.license_note].filter(Boolean).join(': ')],
              [
                'Price',
                w.example
                  ? `${shownCredits(w.example)} credits ${w.kind === 'image' ? 'an image' : 'for 5 s'}`
                  : 'Free',
              ],
              ['Jobs', number(w.jobs)],
              ['Succeeded', succeeded(w)],
              ['Average time', span(w.avg_seconds)],
              ['Last used', w.last_used ? ago(w.last_used) : ''],
            ]}
          />
        </Section>
      </>
    </div>
  );
}

// One job in the console: what it was asked to make, what became of it, and what can be done with it.

import { useQuery } from '@tanstack/react-query';
import { api } from '../../../common/api';
import { useConsole } from '../shared/context';
import { Drawer } from '../shared/Drawer';
import { Facts, Pill, Section, Thumb, bytes, failed, itemUrl, span, stamp, sure } from '../shared/ui';
import { creditsText, shownCredits } from '../../../common/format';
import { cancelJob } from '../../../studio/features/jobs/cancel';
import { modelOf, promptSections, resolutionLabel, type Item } from '../../../common/media/item';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
import css1 from './JobDrawer.module.css';
import css2 from '../shared/Console.module.css';
import { Loading } from '../../../common/components/States';
import { TimeSpentView, type TimeSpent } from './TimeSpent';
const css = classesOf(css0, css1, css2);

type Job = {
  id: string;
  name: string;
  user_name: string;
  user_email: string;
  status: string;
  error?: string;
  explained?: string;
  cost: number;
  workflow: string;
  summary?: string;
  credits_reserved?: boolean;
  credits_consumed?: boolean;
  seconds_requested?: number;
  server?: string;
  output_size?: number;
  created: number;
  started: number | null;
  finished: number | null;
  est_seconds?: number;
  settings: {
    prompt?: string; // the words the job sent (its prompt control's value, create_job)
    user_prompt?: string; // Task 63: what the person typed in the direct generator
    final_prompt?: string;
    final_prompt_note?: string;
    values?: Record<string, unknown>;
    options?: Record<string, unknown>;
    chosen?: [string, string][]; // the options that applied, saved since Task 16
    model_name?: string;
    workflow_title?: string;
    resolution?: number | string | null;
    orientation?: string;
    clips?: number;
    seed_mode?: string;
    refs?: Record<string, { name?: string; comfy_name?: string }>;
  };
  items: { id: number; kind: string; name: string; filename: string }[];
  // the provider note (jobs.provider, JSON): who made it, and for a paid model what the provider charged in US dollars
  provider?: string | ProviderNote | null;
  // Task 56: where its time went (null for a job made before steps were recorded), the usual length of each step for
  // its model, and since when steps are recorded
  time?: TimeSpent | null;
  usual?: Record<string, number>;
  recorded_from?: number | null;
};

type ProviderNote = {
  provider?: string;
  key?: string;
  job?: string;
  cost_usd?: number;
  character_cost?: number; // ElevenLabs credits the job took (its character-cost header)
  once?: boolean; // made in one call (ElevenLabs): never sent again
  paid?: boolean;
  let_go?: boolean;
  links?: string[]; // the files a provider fetched by a short-lived link (provider_links.py)
  links_at?: number; // when those links were made (seconds); each opens at most 2 hours, while the job runs
};

function noteOf(value: Job['provider']): ProviderNote {
  if (!value) return {};
  if (typeof value !== 'string') return value;
  try {
    return JSON.parse(value) as ProviderNote;
  } catch {
    return {};
  }
}

function Body({ j, close }: { j: Job; close: () => void }) {
  const { refresh, go } = useConsole();
  const st = j.settings;
  const values = Object.entries(st.values || {});
  // the words the job sent (settings.prompt, its prompt control's value); an older job that did not keep them: the first
  // long text
  const promptText =
    st.prompt ?? (values.find(([, v]) => typeof v === 'string' && v.length > 20)?.[1] as string | undefined);
  const active = ['queued', 'running'].includes(j.status);
  const note = noteOf(j.provider);
  const after = () => {
    close();
    void refresh();
  };
  const retry = (free: boolean) =>
    api(`/api/admin/jobs/${j.id}/retry`, { method: 'POST', json: { free } }).then(() => {
      close();
      go('jobs', { status: 'active' });
    }, failed);
  const held = j.credits_reserved
    ? ' (held)'
    : j.credits_consumed
      ? ' (used)'
      : j.status === 'done' || active
        ? ''
        : ' (refunded)';
  return (
    <>
      <div className={css('drawer-title')}>
        <div>
          <b>{j.name}</b>
          <div className="muted">{`${j.user_name} · ${j.user_email}`}</div>
        </div>
        <Pill status={j.status} />
      </div>
      {j.error && (
        <div className={css('alert critical static')}>
          <span className={css('alert-level')}>Error</span>
          <span className={css('alert-text')}>
            {j.explained ? (
              <span>
                <b>{j.explained}</b>
                <div className="muted small">{j.error}</div>
              </span>
            ) : (
              j.error
            )}
          </span>
        </div>
      )}
      <div className="row">
        {active && (
          <button
            className="btn small danger"
            onClick={() => {
              void sure(`Cancel "${j.name}"? The user's credits are refunded.`).then((yes) => {
                // a paid clip already sent is made and charged anyway: the studio asks again (409) before letting go
                if (yes) void cancelJob('/api/admin/jobs/' + j.id).then(after, failed);
              });
            }}
          >
            Cancel this job
          </button>
        )}
        {j.status === 'queued' && (
          <button
            className="btn small"
            onClick={() => void api(`/api/admin/jobs/${j.id}/front`, { method: 'POST' }).then(after, failed)}
          >
            Move to the front
          </button>
        )}
        {['failed', 'cancelled'].includes(j.status) && (
          <>
            <button
              className="btn small primary"
              title="Its first run was refunded, so this is charged like a new job"
              onClick={() => {
                void sure(
                  `Run "${j.name}" again for ${j.user_name}? It costs them ${creditsText(j.cost)}, as a new job would.`,
                ).then((yes) => {
                  if (yes) void retry(false);
                });
              }}
            >
              {`Run again (${creditsText(j.cost)})`}
            </button>
            <button
              className="btn small"
              title="For a failure that was the studio's fault"
              onClick={() => {
                void sure(`Run "${j.name}" again for ${j.user_name} at no charge?`).then((yes) => {
                  if (yes) void retry(true);
                });
              }}
            >
              Run again free
            </button>
          </>
        )}
      </div>
      <Section title="Details">
        <Facts
          pairs={[
            ['Model', modelOf({ workflow: j.workflow, summary: j.summary, settings: st as Item['settings'] }) || null],
            ['Workflow', j.workflow],
            ['Settings', j.summary],
            ['Credits', shownCredits(j.cost) + held],
            [
              'Paid to the provider',
              typeof note.cost_usd === 'number'
                ? `US$${note.cost_usd.toFixed(4)} for ${shownCredits(j.cost)} studio credits${note.let_go ? ' (the user stopped waiting)' : ''}`
                : note.paid
                  ? 'Not known yet'
                  : null,
            ],
            [
              'ElevenLabs credits counted',
              typeof note.character_cost === 'number'
                ? `${note.character_cost.toLocaleString('en-US')} for ${shownCredits(j.cost)} studio credits`
                : note.once
                  ? 'Not said'
                  : null,
            ],
            [
              'Files sent by link',
              note.links?.length
                ? `${note.links.join(', ')} (made ${note.links_at ? stamp(note.links_at) : 'when sent'}; open only while the job runs, at most 2 hours)`
                : null,
            ],
            ['Provider job', note.paid ? `${note.provider ?? ''} ${note.job ?? 'not answered yet'}`.trim() : null],
            ['Length asked for', j.seconds_requested ? span(j.seconds_requested) : null],
            ['Made by', j.server],
            ['Output size', j.output_size ? bytes(j.output_size) : null],
            ['Added', stamp(j.created)],
            ['Waited in queue', j.started ? span(j.started - j.created) : 'Not started'],
            ['Time to make', j.finished && j.started ? span(j.finished - j.started) : null],
            ['Estimated', j.est_seconds ? span(j.est_seconds) : 'No estimate'],
            ['Job id', j.id],
          ]}
        />
      </Section>
      <Section title="Where the time went">
        <TimeSpentView
          key={j.time?.total ?? 0}
          time={j.time}
          usual={j.usual ?? {}}
          started={j.started}
          created={j.created}
          finished={j.finished}
          recordedFrom={j.recorded_from ?? null}
        />
      </Section>
      {promptSections(st, promptText).map((p) => (
        <Section key={p.label} title={p.label}>
          <p className={css('prose' + (p.note ? ' muted' : ''))}>{p.note || p.text}</p>
        </Section>
      ))}
      <Section title="Options">
        <Facts
          pairs={[
            // the options that applied (a job since Task 16); an older job's own, every model's switches included
            ...(Array.isArray(st.chosen)
              ? st.chosen.map(([k, v]) => [String(k), String(v)] as const)
              : Object.entries(st.options || {}).map(([k, v]) => [k, String(v)] as const)),
            ['Resolution', [resolutionLabel(st.resolution), st.orientation].filter(Boolean).join(' ') || null],
            ['Clips', (st.clips ?? 0) > 1 ? String(st.clips) : null],
            ['Seed', st.seed_mode],
            ...values.filter(([, v]) => v !== promptText).map(([k, v]) => ['Setting ' + k, String(v)] as const),
          ]}
        />
      </Section>
      {Object.keys(st.refs || {}).length > 0 && (
        <Section title="References">
          <Facts
            pairs={Object.entries(st.refs || {}).map(([slot, r]) => ['Slot ' + slot, r.name || r.comfy_name] as const)}
          />
        </Section>
      )}
      {j.items.length > 0 && (
        <Section title="Result">
          <div className={css('thumbs')}>
            {j.items.map((i) => (
              <a
                key={i.id}
                className={css('thumb-box')}
                href={itemUrl(i.id)}
                target="_blank"
                rel="noreferrer"
                title={'Open ' + i.filename}
              >
                <Thumb item={i} />
              </a>
            ))}
          </div>
        </Section>
      )}
    </>
  );
}

export function JobDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const query = useQuery({
    queryKey: ['console', 'job', id],
    queryFn: () => api<Job>('/api/admin/jobs/' + id),
    // a job still waiting or being made is read again now and then: its steps move on
    refetchInterval: (q) => (['queued', 'running'].includes(q.state.data?.status ?? '') ? 5000 : false),
  });
  return (
    <Drawer title="Job" onClose={onClose}>
      {(close) =>
        query.error ? (
          <p className="error">{query.error.message}</p>
        ) : query.data ? (
          <Body j={query.data} close={() => close()} />
        ) : (
          <Loading />
        )
      }
    </Drawer>
  );
}

// The export for Adobe Premiere (backend premiere.py, layers.py): what will come out before it is made ("6 shots,
// 9 titles, music, 3 sound effects"), a choice of separate layers or one quick clip, its progress while it is prepared
// in the background (the window, even the page, may be closed meanwhile: it is found again when opened), and then the
// three steps to open it in Premiere, the second the most visible.

import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { DialogHead } from '../components/Dialog';
import { Loading } from '../components/States';
import s from './PremiereDialog.module.css';

type Plan = { layers: boolean; summary: string; notes: string[]; job?: string };
type Progress = {
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
  step: number;
  steps: number;
  words: string;
  error?: string;
  expired?: boolean;
  url?: string;
  size?: number;
  notes?: string[];
  layers?: boolean;
};

const kept = (id: number) => 'scene.premiere.' + id;
const remember = (id: number, job: string | null) => {
  try {
    if (job) sessionStorage.setItem(kept(id), job);
    else sessionStorage.removeItem(kept(id));
  } catch {
    /* a private window: the export still goes on; this window just won't find it again */
  }
};
const recall = (id: number) => {
  try {
    return sessionStorage.getItem(kept(id));
  } catch {
    return null;
  }
};

export default function PremiereDialog({ id, name, close }: { id: number; name: string; close: () => void }) {
  const [plan, setPlan] = useState<Plan>();
  const [mode, setMode] = useState<'layers' | 'quick'>('layers');
  const [job, setJob] = useState<string | null>(() => recall(id));
  const [progress, setProgress] = useState<Progress>();
  const [error, setError] = useState('');
  const alive = useRef(true);
  useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );

  useEffect(() => {
    if (job) return;
    api<Plan>('/api/library/' + id + '/premiere').then(
      (found) => {
        if (!alive.current) return;
        setPlan(found);
        setMode(found.layers ? 'layers' : 'quick');
        if (found.job) {
          // this film's export is under way or ready (from another tab, or before the page was closed): taken up again
          remember(id, found.job);
          setJob(found.job);
        }
      },
      (e: unknown) => alive.current && setError((e as Error).message),
    );
  }, [id, job]);

  // the export's progress, asked every second while it is prepared
  useEffect(() => {
    if (!job) return;
    let stop = false;
    const look = async () => {
      try {
        const now = await api<Progress>('/api/premiere/job/' + job);
        if (stop) return;
        setProgress(now);
        if (now.status === 'queued' || now.status === 'running') setTimeout(() => void look(), 1000);
        else if (now.status !== 'done' || now.expired) remember(id, null);
      } catch (e) {
        if (stop) return;
        remember(id, null);
        setJob(null);
        setError((e as Error).message);
      }
    };
    void look();
    return () => {
      stop = true;
    };
  }, [job, id]);

  const prepare = useCallback(async () => {
    setError('');
    try {
      const started = await api<{ job: string }>('/api/library/' + id + '/premiere', {
        method: 'POST',
        json: { mode },
      });
      remember(id, started.job);
      setJob(started.job);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id, mode]);
  const cancel = useCallback(async () => {
    if (!job) return;
    setError('');
    try {
      await api('/api/jobs/' + job, { method: 'DELETE' });
    } catch (e) {
      // Task 42: a cancel that did not reach the studio never looks done; the export goes on and says so
      setError(`Not stopped: ${((e as Error).message || 'the studio did not answer').replace(/\.$/, '')}. Try again.`);
      return;
    }
    remember(id, null);
    setJob(null);
    setProgress(undefined);
  }, [job, id]);

  const working = !!job && (!progress || progress.status === 'queued' || progress.status === 'running');
  const ready = progress?.status === 'done' && !progress.expired && progress.url;
  const failed = progress && (progress.status === 'failed' || progress.status === 'cancelled' || progress.expired);
  const notes = ready ? (progress.notes ?? []) : (plan?.notes ?? []);
  return (
    <div className={s.premiere}>
      <header>
        <DialogHead title="Export for Adobe Premiere" onClose={close} />
        <p className={'muted ' + s.name}>{name}</p>
      </header>
      <div className={s.body}>
        {ready ? (
          <ol
            className="premiere-steps"
            style={{ display: 'grid', gap: 'var(--sp-2)', paddingLeft: 'var(--sp-5)', margin: 0 }}
          >
            <li>Extract the whole ZIP first. Don't open the files from inside the ZIP.</li>
            <li style={{ font: 'var(--t-title2)', fontWeight: 700 }}>
              In Premiere choose File &gt; Import and pick <u>Sequence.xml</u>, not the files in Media.
            </li>
            <li>Open the sequence it adds (double-click it in the Project panel).</li>
          </ol>
        ) : working ? (
          <div role="status" aria-live="polite" style={{ display: 'grid', gap: 'var(--sp-2)' }}>
            <p>
              {progress?.status === 'running' && progress.steps
                ? `Step ${progress.step} of ${progress.steps}: ${progress.words}`
                : 'Waiting for its turn…'}
            </p>
            <progress
              max={progress?.steps || 1}
              value={progress?.status === 'running' ? Math.max(0, progress.step - 0.5) : 0}
              style={{ width: '100%' }}
              aria-label="How far the export is"
            />
            <p className="muted small">
              It is prepared in the background: you can close this window, or the page, and come back.
            </p>
          </div>
        ) : plan ? (
          <>
            <p>
              <b>What comes out:</b> {plan.summary}.
            </p>
            <fieldset style={{ display: 'grid', gap: 'var(--sp-2)', border: 0, padding: 0, margin: 0 }}>
              <legend className="sr-only">How to export</legend>
              <label className="row" style={{ gap: 'var(--sp-2)', alignItems: 'flex-start', flexWrap: 'nowrap' }}>
                <input
                  type="radio"
                  name="premiere-mode"
                  checked={mode === 'layers'}
                  disabled={!plan.layers}
                  onChange={() => setMode('layers')}
                />
                <span>
                  <b>Separate layers</b>
                  <span className="muted small" style={{ display: 'block' }}>
                    {plan.layers
                      ? 'Shots, a clean film, the text and graphics and each sound on their own tracks.'
                      : 'Not for this video: Studio has no separate parts for it.'}
                  </span>
                </span>
              </label>
              <label className="row" style={{ gap: 'var(--sp-2)', alignItems: 'flex-start', flexWrap: 'nowrap' }}>
                <input type="radio" name="premiere-mode" checked={mode === 'quick'} onChange={() => setMode('quick')} />
                <span>
                  <b>Quick, one clip</b>
                  <span className="muted small" style={{ display: 'block' }}>
                    The finished film and its final mix (and the shots of a cut Studio saved).
                  </span>
                </span>
              </label>
            </fieldset>
          </>
        ) : !error ? (
          <Loading>Looking at what is in it…</Loading>
        ) : null}
        {!!notes.length && (
          <details open>
            <summary>Good to know</summary>
            <ul>
              {notes.map((note, i) => (
                <li key={i}>{note}</li>
              ))}
            </ul>
          </details>
        )}
        {ready && <p className="muted small">Available for one download for 15 minutes or until your next export.</p>}
        {(error || failed) && (
          <p role="alert" className="error">
            {error ||
              (progress?.expired
                ? 'That export was downloaded or has expired. Prepare it again.'
                : progress?.status === 'cancelled'
                  ? 'The export was cancelled.'
                  : progress?.error || 'The export failed.')}
          </p>
        )}
      </div>
      <div className={s.buttons}>
        {working ? (
          <button className="btn" onClick={() => void cancel()}>
            Cancel export
          </button>
        ) : null}
        <button className="btn" onClick={close}>
          Close
        </button>
        {ready ? (
          <a
            className="btn primary"
            download
            href={progress.url}
            onClick={() => {
              remember(id, null);
              setTimeout(close, 100);
            }}
          >
            Download ZIP · {((progress.size ?? 0) / 1048576).toFixed(1)} MB
          </a>
        ) : !working ? (
          <button
            className="btn primary"
            disabled={!plan && !failed}
            onClick={() => {
              if (failed) {
                setProgress(undefined);
                setJob(null);
              } else void prepare();
            }}
          >
            {failed ? 'Start again' : 'Prepare ZIP'}
          </button>
        ) : null}
      </div>
    </div>
  );
}

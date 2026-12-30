// Export of a film the studio drew from a page (backend exports.py, Task 21 Part 7): its format (MP4, see-through
// MOV or WebM, GIF, PNG frames as a ZIP), its size (its own, 1080p, 1440p, 4K) and frame rate, the same choices the
// agent knows. A bigger size is drawn again from the page, never blown up. It is made in the background (the window may
// be closed): MP4, MOV, WebM and GIF land in the library beside the film; PNG frames are a ZIP for one download.

import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { DialogHead } from '../components/Dialog';
import { Loading } from '../components/States';

type Size = { size: string; width?: number; height?: number; bigger?: boolean; ok: boolean; why?: string };
type Choices = {
  ok: boolean;
  why?: string;
  formats?: string[];
  sizes?: Size[];
  fps?: number[];
  own_fps?: number;
  gif_fps?: number[];
  notes?: string[];
  job?: string;
};
type Progress = {
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
  step: number;
  steps: number;
  words: string;
  error?: string;
  expired?: boolean;
  url?: string;
  item?: number;
  size?: number;
  notes?: string[];
};

const FORMATS: Record<string, string> = {
  mp4: 'MP4',
  mov: 'MOV (see-through, ProRes 4444)',
  webm: 'WebM (see-through)',
  gif: 'GIF',
  frames: 'PNG frames (ZIP)',
};
const SIZES: Record<string, string> = { same: 'Its own size', '1080p': '1080p', '1440p': '1440p', '4k': '4K' };

export default function ExportDialog({ id, name, close }: { id: number; name: string; close: () => void }) {
  const [choices, setChoices] = useState<Choices>();
  const [format, setFormat] = useState('mp4');
  const [size, setSize] = useState('same');
  const [fps, setFps] = useState<number>();
  const [job, setJob] = useState<string | null>(null);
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
    api<Choices>('/api/library/' + id + '/export').then(
      (found) => {
        if (!alive.current) return;
        setChoices(found);
        setFps(found.own_fps);
        if (found.job) setJob(found.job);
      },
      (e: unknown) => alive.current && setError((e as Error).message),
    );
  }, [id]);

  // the export's progress, asked every second while it is made
  useEffect(() => {
    if (!job) return;
    let stop = false;
    const look = async () => {
      try {
        const now = await api<Progress>('/api/export/job/' + job);
        if (stop) return;
        setProgress(now);
        if (now.status === 'queued' || now.status === 'running') setTimeout(() => void look(), 1000);
      } catch (e) {
        if (stop) return;
        setJob(null);
        setError((e as Error).message);
      }
    };
    void look();
    return () => {
      stop = true;
    };
  }, [job]);

  const start = useCallback(async () => {
    setError('');
    try {
      const started = await api<{ job: string }>('/api/library/' + id + '/export', {
        method: 'POST',
        json: { format, size, fps },
      });
      setJob(started.job);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id, format, size, fps]);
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
    setJob(null);
    setProgress(undefined);
  }, [job]);

  const working = !!job && (!progress || progress.status === 'queued' || progress.status === 'running');
  const ready = progress?.status === 'done' && !progress.expired && progress.url;
  const failed = progress && (progress.status === 'failed' || progress.status === 'cancelled' || progress.expired);
  const gif = format === 'gif';
  const rates = (gif ? choices?.gif_fps : choices?.fps) ?? [];
  const sizeOk = (s: Size) => s.ok && !(gif && (s.size === '1440p' || s.size === '4k'));
  const chosen = choices?.sizes?.find((s) => s.size === size);
  const notes = ready ? (progress.notes ?? []) : (choices?.notes ?? []);
  return (
    <div style={{ display: 'grid', gap: 14, maxHeight: '76vh', overflowY: 'auto' }}>
      <header>
        <DialogHead title="Export" onClose={close} />
        <p className="muted" style={{ overflowWrap: 'anywhere', marginTop: -8 }}>
          {name}
        </p>
      </header>
      {ready ? (
        <p role="status">
          {progress.item
            ? 'It is in your library beside the film.'
            : 'The frames are ready: one download, for 15 minutes or until your next export.'}
        </p>
      ) : working ? (
        <div role="status" aria-live="polite" style={{ display: 'grid', gap: 8 }}>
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
          <p className="muted small">It is made in the background: you can close this window and come back.</p>
        </div>
      ) : choices && !choices.ok ? (
        <p>{choices.why}</p>
      ) : choices ? (
        <div style={{ display: 'grid', gap: 10 }}>
          <label style={{ display: 'grid', gap: 4 }}>
            <b>Format</b>
            <select
              value={format}
              onChange={(e) => {
                const next = e.target.value;
                setFormat(next);
                // a GIF is a preview: at most 1080p and 50 fps
                if (next === 'gif' && (size === '1440p' || size === '4k')) setSize('same');
                if (next === 'gif' && fps && !(choices.gif_fps ?? []).includes(fps)) setFps(30);
              }}
            >
              {(choices.formats ?? []).map((f) => (
                <option key={f} value={f}>
                  {FORMATS[f] ?? f}
                </option>
              ))}
            </select>
          </label>
          <label style={{ display: 'grid', gap: 4 }}>
            <b>Size</b>
            <select value={size} onChange={(e) => setSize(e.target.value)}>
              {(choices.sizes ?? []).map((s) => (
                <option key={s.size} value={s.size} disabled={!sizeOk(s)}>
                  {SIZES[s.size] ?? s.size}
                  {s.width ? ` · ${s.width}×${s.height}` : ''}
                </option>
              ))}
            </select>
          </label>
          <label style={{ display: 'grid', gap: 4 }}>
            <b>Frames a second</b>
            <select value={fps ?? ''} onChange={(e) => setFps(Number(e.target.value))}>
              {rates.map((r) => (
                <option key={r} value={r}>
                  {r} fps{r === choices.own_fps ? ' (the film’s own)' : ''}
                </option>
              ))}
            </select>
          </label>
          {chosen?.bigger && (
            <p className="muted small">
              Drawn again from the page at {chosen.width}×{chosen.height}: its words and graphics get sharper; a clip
              inside it keeps its own resolution (a 1080p clip is not sharper).
            </p>
          )}
        </div>
      ) : !error ? (
        <Loading>Looking at the film…</Loading>
      ) : null}
      {!!notes.length && !working && (
        <details>
          <summary>Good to know</summary>
          <ul>
            {notes.map((note, i) => (
              <li key={i}>{note}</li>
            ))}
          </ul>
        </details>
      )}
      {(error || failed) && (
        <p role="alert" className="error">
          {error ||
            (progress?.expired
              ? 'That export was downloaded or has expired. Make it again.'
              : progress?.status === 'cancelled'
                ? 'The export was cancelled.'
                : progress?.error || 'The export failed.')}
        </p>
      )}
      <div className="row" style={{ marginTop: 10, justifyContent: 'flex-end' }}>
        {working ? (
          <button className="btn" onClick={() => void cancel()}>
            Cancel export
          </button>
        ) : null}
        <button className="btn" onClick={close}>
          Close
        </button>
        {ready ? (
          <a className="btn primary" download href={progress.url} onClick={() => setTimeout(close, 100)}>
            Download{progress.size ? ` · ${(progress.size / 1048576).toFixed(1)} MB` : ''}
          </a>
        ) : !working && choices?.ok ? (
          <button
            className="btn primary"
            onClick={() => {
              if (failed) {
                setProgress(undefined);
                setJob(null);
              } else void start();
            }}
          >
            {failed ? 'Start again' : 'Export'}
          </button>
        ) : null}
      </div>
    </div>
  );
}

// Report a bug: a short form (title, kind, what happened, pictures or clips) sent to the studio, which keeps it and
// passes it on to the team's Slack channel (bug_reports.py). The server checks everything again and adds what it knows
// itself (who, the project, the canvas, recent failed jobs); the page adds the path, the build, the window's size and
// how long the studio takes to answer (ping), measured in the background while the form is open.
// Task 33: opened from the agent's report card (See what is sent), it comes filled in with the server's draft and
// names the card ("offer_id"): the person may change it and attach pictures; sending it sends that card, once.

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ClipboardEvent, type DragEvent } from 'react';
import { reasonOf } from '@scene/shared/api/client';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { ask, DialogHead, openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { BUILD } from '../../live';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
import css1 from './BugReport.module.css';
const css = classesOf(css0, css1);

export const TITLE_MOST = 120;
export const DESCRIPTION_MOST = 2500;
export const MAX_FILES = 5;
export const MAX_TOTAL = 90 * 1024 * 1024;
export const TOO_LARGE = 'Files can be 90 MB in total. Trim the video or send a screenshot.';
const COUNT_FROM = 2000; // the description's count shows from here on
const PINGS = 20;
// The same names the server takes (references.KINDS): images and videos, no sounds
const IMAGES = ['.png', '.jpg', '.jpeg', '.webp', '.heic', '.heif', '.avif'];
const VIDEOS = ['.mp4', '.webm', '.mov', '.mkv'];
const ACCEPT = 'image/*,video/*,.heic,.heif,.avif,.mkv';

type Facts = { types: string[] };
type Attached = { id: number; file: File; kind: 'image' | 'video'; url: string };
export type Sent = { id: number; number: string };
/** The agent's card this form sends (Task 33), with its draft. */
export type Prefill = { offer: number; title: string; type: string; description: string };

type Facts33 = {
  name: string;
  email: string;
  browser: string;
  project: string;
  module: string;
  canvas: { total: number } | null;
  failed_jobs: { id: string; model: string; at: number; error: string }[];
};

/** Task 33: what the studio adds to an agent's card's report, shown read only, so what is shown is what is sent. */
function AddedFacts({ offer }: { offer: number }) {
  const [facts, setFacts] = useState<Facts33 | null>(null);
  useEffect(() => {
    api<Facts33>(`/api/bug-offers/${offer}/facts`)
      .then(setFacts)
      .catch(() => setFacts(null));
  }, [offer]);
  if (!facts) return null;
  const lines = [
    `From: ${facts.name} · ${facts.email}`,
    `Page: ${location.pathname}`,
    facts.browser && `Browser: ${facts.browser}`,
    facts.project && `Project: ${facts.project}${facts.module ? ' › ' + facts.module : ''}`,
    facts.canvas && `Canvas: ${facts.canvas.total} items`,
    ...facts.failed_jobs.map((j) => `Failed job ${j.id}: ${j.model}, ${j.error}`),
  ].filter(Boolean) as string[];
  return (
    <section className={css('bug-facts')} aria-label="Also sent with the report" data-testid="bug-facts">
      <p className="muted">Also sent with it (added by the studio):</p>
      <ul>
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </section>
  );
}

export function bugReportDialog(projectId?: number, prefill?: Prefill) {
  return openDialog<Sent>((close) => <BugReport projectId={projectId} prefill={prefill} close={close} />, {
    label: 'Report a bug',
  });
}

/** The nearest-rank percentile of times in ms. */
export function percentile(sorted: number[], share: number) {
  return sorted[Math.max(0, Math.ceil(share * sorted.length) - 1)];
}

export function kindOf(name: string): 'image' | 'video' | null {
  const dot = name.lastIndexOf('.');
  const suffix = dot >= 0 ? name.slice(dot).toLowerCase() : '';
  return IMAGES.includes(suffix) ? 'image' : VIDEOS.includes(suffix) ? 'video' : null;
}

export function size(bytes: number) {
  return bytes >= 1024 * 1024
    ? (bytes / 1024 / 1024).toFixed(1) + ' MB'
    : Math.max(1, Math.round(bytes / 1024)) + ' KB';
}

/** The files to add, checked as the server will: images and videos only, MAX_FILES and MAX_TOTAL at most. */
export function checkFiles(had: File[], adding: File[]): { take: File[]; problem: string } {
  const take: File[] = [];
  for (const file of adding) {
    if (!kindOf(file.name)) return { take, problem: `${file.name} is not an image or a video.` };
    if (had.length + take.length >= MAX_FILES) return { take, problem: `Attach ${MAX_FILES} files at most.` };
    const total = [...had, ...take, file].reduce((sum, f) => sum + f.size, 0);
    if (total > MAX_TOTAL) return { take, problem: TOO_LARGE };
    take.push(file);
  }
  return { take, problem: '' };
}

/** Times PINGS small requests to /api/status, one after another, while the form is open. */
function usePing() {
  const times = useRef<number[]>([]);
  useEffect(() => {
    let stopped = false;
    void (async () => {
      for (let n = 0; n < PINGS && !stopped; n++) {
        const start = performance.now();
        try {
          await fetch('/api/status', { cache: 'no-store', credentials: 'same-origin' });
        } catch {
          return; // no connection: what there is goes
        }
        if (!stopped) times.current.push(performance.now() - start);
      }
    })();
    return () => {
      stopped = true;
    };
  }, []);
  return () => {
    const sorted = [...times.current].sort((a, b) => a - b);
    if (sorted.length < 3) return null; // not measured
    return {
      p50: Math.round(percentile(sorted, 0.5)),
      p90: Math.round(percentile(sorted, 0.9)),
      p99: Math.round(percentile(sorted, 0.99)),
      count: sorted.length,
    };
  };
}

/** The report, sent with its progress told (fetch can't tell an upload's). */
function post(form: FormData, onProgress: (share: number) => void, offer?: number) {
  return new Promise<Sent>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    // an agent's card (Task 33): named in the address too, so a card sent from another window answers with its number
    xhr.open('POST', '/api/bug-reports' + (offer ? `?offer=${offer}` : ''));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        // not JSON: a proxy's page (Cloudflare's "too large")
      }
      if (xhr.status === 200 && body) resolve(body as Sent);
      else if (xhr.status === 413) reject(new Error(TOO_LARGE));
      else reject(new Error(body ? reasonOf(xhr.status, body) : `The report was not sent (${xhr.status}). Try again.`));
    };
    xhr.onerror = () => reject(new Error("Can't reach the studio. Check your connection and try again."));
    xhr.send(form);
  });
}

function BugReport({
  projectId,
  prefill,
  close,
}: {
  projectId?: number;
  prefill?: Prefill;
  close: (value?: Sent | null) => void;
}) {
  const [types, setTypes] = useState<string[]>([]);
  const [title, setTitle] = useState(prefill?.title ?? '');
  const [type, setType] = useState(prefill?.type ?? '');
  const [description, setDescription] = useState(prefill?.description ?? '');
  const [files, setFiles] = useState<Attached[]>([]);
  const [problem, setProblem] = useState('');
  const [progress, setProgress] = useState<number | null>(null); // while sending
  const [sent, setSent] = useState<Sent | null>(null);
  const [over, setOver] = useState(false); // a file dragged over the drop area
  const box = useRef<HTMLDivElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const nextId = useRef(1);
  const ping = usePing();

  useEffect(() => {
    api<Facts>('/api/bug-reports/types')
      .then((found) => setTypes(found.types))
      .catch((e: Error) => setProblem(e.message));
  }, []);

  // the agent's draft is kept on its card: closing it unchanged asks nothing
  const typed =
    !sent &&
    (prefill
      ? title !== prefill.title || type !== prefill.type || description !== prefill.description || !!files.length
      : !!(title.trim() || type || description.trim() || files.length));
  const ready = !!(title.trim() && type && description.trim()) && progress === null;

  // Closing with something typed asks first: Cancel, and Escape (the dialog's own "cancel")
  // While it is being sent it stays open: the answer (its number, or why it failed) is shown here.
  const leave = async () => {
    if (progress !== null) return;
    if (
      typed &&
      !(await ask({
        title: 'Discard this report?',
        message: 'What you typed and attached will be lost.',
        confirm: 'Discard',
        cancel: 'Keep editing',
        danger: true,
      }))
    )
      return;
    close(sent);
  };
  const leaving = useRef(leave);
  useLayoutEffect(() => {
    leaving.current = leave;
  });
  useEffect(() => {
    const dialog = box.current?.closest('dialog');
    if (!dialog) return;
    const escape = (e: Event) => {
      e.preventDefault();
      void leaving.current();
    };
    dialog.addEventListener('cancel', escape);
    return () => dialog.removeEventListener('cancel', escape);
  }, []);

  // The previews' addresses, let go of when a file is removed or the form closes
  const urls = useRef(new Set<string>());
  useEffect(
    () => () => {
      for (const url of urls.current) URL.revokeObjectURL(url);
    },
    [],
  );

  const add = (adding: File[]) => {
    if (!adding.length) return;
    const { take, problem: why } = checkFiles(
      files.map((f) => f.file),
      adding,
    );
    setProblem(why);
    if (!take.length) return;
    const made = take.map((file) => {
      const url = URL.createObjectURL(file);
      urls.current.add(url);
      return { id: nextId.current++, file, kind: kindOf(file.name) ?? 'image', url } as Attached;
    });
    setFiles((list) => [...list, ...made]);
  };
  const remove = (id: number) => {
    const gone = files.find((f) => f.id === id);
    if (gone) {
      URL.revokeObjectURL(gone.url);
      urls.current.delete(gone.url);
    }
    setFiles((list) => list.filter((f) => f.id !== id));
    setProblem('');
  };
  const total = useMemo(() => files.reduce((sum, f) => sum + f.file.size, 0), [files]);

  const send = async () => {
    if (!ready) return;
    const form = new FormData();
    form.set('title', title.trim());
    form.set('type', type);
    form.set('description', description.trim());
    form.set('page', location.pathname); // the path only: a query or a hash can hold a token
    form.set('build', BUILD);
    form.set('width', String(window.innerWidth));
    form.set('height', String(window.innerHeight));
    const measured = ping();
    if (measured) form.set('ping', JSON.stringify(measured));
    if (projectId) form.set('project_id', String(projectId));
    if (prefill) form.set('offer_id', String(prefill.offer));
    for (const f of files) form.append('files', f.file, f.file.name);
    setProblem('');
    setProgress(0);
    try {
      setSent(await post(form, setProgress, prefill?.offer));
    } catch (e) {
      setProblem((e as Error).message); // everything typed stays
    } finally {
      setProgress(null);
    }
  };

  if (sent) {
    return (
      <div ref={box} className={css('bug-report')}>
        <DialogHead
          className={css('bug-done')}
          title={
            <>
              <Icon name="check" />
              Thanks. Your report was sent.
            </>
          }
          onClose={() => close(sent)}
        />
        <p className="muted" role="status">
          Its number is <b>{sent.number}</b>. Mention it if you write to us about this.
        </p>
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn primary" autoFocus onClick={() => close(sent)}>
            Done
          </button>
        </div>
      </div>
    );
  }

  return (
    <div ref={box} className={css('bug-report')}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
        onPaste={(e: ClipboardEvent) => {
          const pasted = [...e.clipboardData.files];
          if (!pasted.length) return; // words: pasted as usual
          e.preventDefault();
          add(pasted);
        }}
      >
        <DialogHead title="Report a bug" onClose={() => void leave()} />
        <Field label="Title">
          <input
            type="text"
            required
            autoFocus
            maxLength={TITLE_MOST}
            value={title}
            placeholder="Add a short title describing your issue"
            onChange={(e) => setTitle(e.target.value)}
          />
        </Field>
        <Field label="Type">
          <select
            required
            value={type}
            onChange={(e) => setType(e.target.value)}
            className={css(type ? '' : 'bug-unset')}
          >
            <option value="" disabled>
              What kind of bug are you trying to report?
            </option>
            {types.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Description">
          <textarea
            required
            rows={5}
            maxLength={DESCRIPTION_MOST}
            value={description}
            placeholder="Please describe the issue you are facing"
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        {description.length >= COUNT_FROM && (
          <div className={css('bug-count')} aria-live="polite">
            {description.length.toLocaleString()} / {DESCRIPTION_MOST.toLocaleString()}
          </div>
        )}
        {prefill && <AddedFacts offer={prefill.offer} />}
        <Field label="Files">
          <div
            className={css('bug-drop' + (over ? ' over' : ''))}
            onDragOver={(e: DragEvent) => {
              e.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(e: DragEvent) => {
              e.preventDefault();
              setOver(false);
              add([...e.dataTransfer.files]);
            }}
          >
            <button type="button" className={css('bug-pick')} onClick={() => picker.current?.click()}>
              <Icon name="upload" />
              <span>Please upload images or videos indicating the issue</span>
              <span className="muted small">Click, drop or paste a screenshot · up to 5 files, 90 MB in total</span>
            </button>
            <input
              ref={picker}
              type="file"
              accept={ACCEPT}
              multiple
              hidden
              aria-label="Attach images or videos"
              onChange={(e) => {
                add([...(e.target.files ?? [])]);
                e.target.value = '';
              }}
            />
          </div>
        </Field>
        {files.length > 0 && (
          <ul className={css('bug-files')} aria-label="Attached files">
            {files.map((f) => (
              <li key={f.id}>
                {f.kind === 'video' ? (
                  <video src={f.url} muted preload="metadata" aria-hidden="true" />
                ) : (
                  <img src={f.url} alt="" />
                )}
                <span className={css('bug-file-name')} title={f.file.name}>
                  {f.file.name}
                </span>
                <span className="muted small">{size(f.file.size)}</span>
                <button
                  type="button"
                  className={css('bug-remove')}
                  aria-label={'Remove ' + f.file.name}
                  title="Remove"
                  disabled={progress !== null}
                  onClick={() => remove(f.id)}
                >
                  <Icon name="close" />
                </button>
              </li>
            ))}
            <li className={css('bug-total')} aria-hidden="true">
              <span className="muted small">{size(total)} of 90 MB</span>
            </li>
          </ul>
        )}
        {problem && (
          <p className={css('bug-problem')} role="alert">
            {problem}
          </p>
        )}
        {progress !== null && (
          <div className={css('bug-progress')}>
            <progress max={1} value={progress} aria-label="Sending the report" />
            <span className="muted small">{progress < 1 ? `Sending… ${Math.round(progress * 100)}%` : 'Saving…'}</span>
          </div>
        )}
        <p className={css('bug-note') + ' muted small'}>
          We also send your name, email, this page&apos;s address, your browser and connection speed, canvas counts and
          recent failed jobs.
        </p>
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn" disabled={progress !== null} onClick={() => void leave()}>
            Cancel
          </button>
          <button type="submit" className="btn primary" disabled={!ready}>
            {progress !== null ? 'Sending…' : 'Send'}
          </button>
        </div>
      </form>
    </div>
  );
}

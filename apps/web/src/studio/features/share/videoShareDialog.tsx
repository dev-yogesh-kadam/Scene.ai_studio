// Sharing one video: who can open it, Copy link (and Share... where the device has its own share menu), the download
// switch and the public link. Opened from the frame's line on the canvas, the bar over a selected frame, the agent's reply
// and the viewer (openVideoShare.ts). The server decides what each person may change (api/shares.py): anyone who sees
// the video copies the "People with access" link; creators and above make, change and stop the public link and turn
// downloads on or off; the project's owner and managers see who was given this one video, and their requests.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { ask, DialogHead, openDialog } from '../../../common/components/Dialog';
import { initials } from '../../../common/format';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../../../common/components/Shared4.module.css';
import css3 from './shareDialog.module.css';
import v from './videoShare.module.css';
import { shareLink } from '../../links';
import { CopyLink, Requests } from './shareDialog';
import { Loading } from '../../../common/components/States';
const css = classesOf(css0, css1, css2, css3);

type Person = { user_id: number; name: string; email: string; added: number };
export type ShareInfo = {
  watch: string; // /v/<public id>
  public_id: string;
  name: string;
  kind: string;
  in_project: boolean;
  role: string | null;
  may_change: boolean;
  may_manage: boolean;
  allow_download?: boolean;
  public_links?: boolean;
  day_choices?: number[];
  default_days?: number;
  public?: { expires: number; views: number; days: number; show_prompt: boolean } | null;
  project_id?: number;
  people?: Person[];
};

const shareKey = (itemId: number) => ['video-share', itemId];
const ends = (expires: number) => new Date(expires * 1000).toLocaleDateString([], { day: 'numeric', month: 'long' });

/** Opens the Share dialog of a library item (a video, mostly). */
export function videoShareDialog({ itemId, name, publicUrl }: { itemId: number; name: string; publicUrl?: string }) {
  return openDialog<boolean>((close) => <VideoShare itemId={itemId} publicUrl={publicUrl} close={close} />, {
    label: 'Share ' + name,
  });
}

function VideoShare({
  itemId,
  publicUrl,
  close,
}: {
  itemId: number;
  publicUrl?: string;
  close: (value?: boolean | null) => void;
}) {
  const client = useQueryClient();
  const found = useQuery({
    queryKey: shareKey(itemId),
    queryFn: () => api<ShareInfo>(`/api/library/${itemId}/share`),
    staleTime: 0,
  });
  const info = found.data;
  // The studio's public address for the link: the page's own when it passed it, else asked once (a dialog opened from
  // the viewer is drawn outside the signed-in page's context).
  const me = useQuery({
    queryKey: ['me-public-url'],
    queryFn: () => api<{ public_url?: string }>('/api/auth/me'),
    enabled: publicUrl === undefined,
    staleTime: Infinity,
  });
  const base = publicUrl ?? me.data?.public_url;
  const [mode, setMode] = useState<'people' | 'anyone' | null>(null); // null: as the video is
  const [fresh, setFresh] = useState(''); // a public link just made: its address, shown this once
  const [days, setDays] = useState<number | null>(null);
  const [showPrompt, setShowPrompt] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const keep = (next: ShareInfo) => {
    client.setQueryData(shareKey(itemId), next);
  };
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
      void found.refetch();
    }
    setBusy(false);
  };

  if (found.isError)
    return (
      <>
        <Head name="this video" close={close} />
        <p className="error" role="alert">
          {(found.error as Error).message}
        </p>
        <div className={css('dialog-buttons')}>
          <button className="btn" type="button" onClick={() => void found.refetch()}>
            Try again
          </button>
        </div>
      </>
    );
  if (!info)
    return (
      <>
        <Head name="this video" close={close} />
        <Loading />
      </>
    );

  const link = shareLink(info.watch, base);
  const isOn = !!info.public;
  const shown = mode ?? (isOn ? 'anyone' : 'people');
  const chosenDays = days ?? info.public?.days ?? info.default_days ?? 30;
  const promptOn = isOn ? !!info.public?.show_prompt : showPrompt;

  const makeLink = () =>
    run(async () => {
      const made = await api<ShareInfo & { path: string }>(`/api/library/${itemId}/share`, {
        method: 'POST',
        json: { days: chosenDays, show_prompt: promptOn },
      });
      keep(made);
      setFresh(shareLink(made.path, base));
      setMode(null);
    });
  const turnOff = async () => {
    const sure = await ask({
      title: 'Turn off the public link?',
      message: 'Anyone who has it can no longer open the video. People with access still can.',
      confirm: 'Turn off',
      danger: true,
    });
    if (!sure) return false;
    await run(async () => {
      await api(`/api/library/${itemId}/share`, { method: 'DELETE' });
      setFresh('');
      setMode('people');
      await found.refetch();
    });
    return true;
  };
  const change = (json: Record<string, unknown>) =>
    run(async () => {
      keep(await api<ShareInfo>(`/api/library/${itemId}/share`, { method: 'PUT', json }));
    });
  const remove = async (person: Person) => {
    const sure = await ask({
      title: `Remove ${person.name}?`,
      message: 'They can no longer watch this video.',
      confirm: 'Remove',
      danger: true,
    });
    if (sure)
      await run(async () =>
        keep(await api<ShareInfo>(`/api/library/${itemId}/access/${person.user_id}`, { method: 'DELETE' })),
      );
  };

  return (
    <>
      <Head name={info.name} close={close} />
      {info.may_change && (
        <fieldset className={v.who} disabled={busy}>
          <legend className={css('share-sub')}>Who can open it</legend>
          <label className={v.choice}>
            <input
              type="radio"
              name="share-who"
              checked={shown === 'people'}
              onChange={() => (isOn ? void turnOff() : setMode('people'))}
            />
            <span>
              <b>People with access</b>
              <span className="muted small">
                {info.in_project ? 'People in the project, and people let in to watch this video.' : 'Only you.'}
              </span>
            </span>
          </label>
          <label className={v.choice}>
            <input
              type="radio"
              name="share-who"
              checked={shown === 'anyone'}
              disabled={!info.public_links}
              onChange={() => setMode('anyone')}
            />
            <span>
              <b>Anyone with the link</b>
              <span className="muted small">
                {info.public_links
                  ? 'No account needed, until the link ends.'
                  : 'Public links are turned off on this studio.'}
              </span>
            </span>
          </label>
        </fieldset>
      )}
      {shown === 'people' || !info.may_change ? (
        <CopyLink
          link={link}
          label="Link to this video"
          note={
            info.in_project
              ? 'Only people with access can open it. Anyone else can ask for access.'
              : 'Only you can open this link.'
          }
        />
      ) : (
        <div className={v.public}>
          {fresh && (
            <CopyLink
              link={fresh}
              label="Public link to this video"
              note="Copy it now: this link is shown only once."
            />
          )}
          {isOn && info.public && (
            <p className={v.state} role="status">
              {`Public link on, ends ${ends(info.public.expires)}, ${info.public.views} ${info.public.views === 1 ? 'view' : 'views'}`}
            </p>
          )}
          <div className={v.options}>
            <label className="label" htmlFor="share-days">
              Link ends after
            </label>
            <select
              id="share-days"
              className={css('small share-role')}
              value={chosenDays}
              disabled={busy}
              onChange={(e) => {
                const next = Number(e.target.value);
                setDays(next);
                if (isOn) void change({ days: next });
              }}
            >
              {(info.day_choices ?? [7, 30, 90]).map((d) => (
                <option key={d} value={d}>{`${d} days`}</option>
              ))}
            </select>
            <label className={v.switch}>
              <input
                type="checkbox"
                role="switch"
                className="switch"
                checked={promptOn}
                disabled={busy}
                onChange={(e) =>
                  isOn ? void change({ show_prompt: e.target.checked }) : setShowPrompt(e.target.checked)
                }
              />
              <span>Show prompt and model</span>
            </label>
          </div>
          <div className={v.buttons}>
            {isOn ? (
              <>
                <button className="btn" type="button" disabled={busy} onClick={() => void makeLink()}>
                  New link
                </button>
                <button className="btn danger" type="button" disabled={busy} onClick={() => void turnOff()}>
                  Turn off
                </button>
              </>
            ) : (
              <button className="btn primary" type="button" disabled={busy} onClick={() => void makeLink()}>
                Create public link
              </button>
            )}
          </div>
          <p className={css('share-note muted small')}>
            {isOn
              ? 'New link ends the old one. A changed end date counts from today.'
              : 'The link is shown once, when it is made. Its page never shows the project.'}
          </p>
        </div>
      )}
      {info.may_change && (
        <label className={v.switch}>
          <input
            type="checkbox"
            role="switch"
            className="switch"
            checked={!!info.allow_download}
            disabled={busy}
            onChange={(e) => void change({ allow_download: e.target.checked })}
          />
          <span>
            <b>Allow download</b>
            <span className="muted small">
              {' '}
              People outside the project can only watch when this is off. It doesn't stop screen recording.
            </span>
          </span>
        </label>
      )}
      {info.may_manage && info.project_id ? (
        <Requests projectId={info.project_id} givable={[]} itemId={itemId} onDecided={() => void found.refetch()} />
      ) : null}
      {info.may_manage && info.people && info.people.length > 0 && (
        <>
          <h3 className={css('share-sub')}>Can watch this video</h3>
          <div className={css('share-people')}>
            {info.people.map((p) => (
              <div key={p.user_id} className={css('share-row member')}>
                <span className={css('share-avatar')} aria-hidden="true">
                  {initials(p.name || p.email)}
                </span>
                <span className={css('grow share-who')}>
                  <b>{p.name}</b>
                  <span className="muted small">{p.email}</span>
                </span>
                <button className="btn small quiet" type="button" disabled={busy} onClick={() => void remove(p)}>
                  Remove
                </button>
              </div>
            ))}
          </div>
        </>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className={css('dialog-buttons')}>
        <button className="btn" type="button" onClick={() => close(true)}>
          Done
        </button>
      </div>
    </>
  );
}

function Head({ name, close }: { name: string; close: (value?: boolean | null) => void }) {
  return <DialogHead title={`Share ${name}`} onClose={() => close(true)} />;
}

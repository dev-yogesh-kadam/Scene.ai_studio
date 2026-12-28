// One shared video's page, /v/<public id>: the link the Share button copies. Details on the left, the video on the
// right with its controls under it; on a phone the video, its controls, then the details. The server says who may
// watch (watch.py) and leaves out what someone outside the project may not see (the project, the model, the prompt,
// Open in canvas): the page shows what it is given. Someone who may not watch is told "Access required" and can ask for
// this one video; when the owner lets them in, the page opens by itself (live.ts asks again for a link that failed).
// An old link may name a picture, a sound or a NeuralCore entry: those are shown simply too.

import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router';
import { ApiError, api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import { Skeleton } from '../../../common/components/States';
import { tabTitle } from '../../../common/format';
import { openVideoShare } from '../../features/share/openVideoShare';
import { CopyLink } from '../../features/share/shareDialog';
import { shareLink } from '../../links';
import { AccessRequired, CouldNotOpen } from '../../place';
import { useUser } from '../../session';
import { Player, clock } from './Player';
import s from './VideoPage.module.css';

export type Watch = {
  public_id: string;
  name: string;
  kind: string;
  duration?: number | null;
  width?: number | null;
  height?: number | null;
  size?: number | null;
  created?: number;
  shared_by?: string;
  insider: boolean;
  download: boolean;
  entry?: boolean; // a NeuralCore entry, named by an old link
  file?: string;
  // only for people in the project:
  item_id?: number;
  prompt?: string;
  models?: string[];
  project?: { name: string; ref: string };
  module?: { name: string; ref: string };
  role?: string | null;
};

const PUBLIC_ID = /^[0-9a-f]{12}$/;

const fileSize = (bytes = 0) =>
  bytes >= 1e9
    ? (bytes / 1e9).toFixed(1) + ' GB'
    : bytes >= 1e6
      ? (bytes / 1e6).toFixed(1) + ' MB'
      : Math.max(1, Math.round(bytes / 1e3)) + ' KB';

export default function VideoPage() {
  const { id = '' } = useParams();
  const ref = id.toLowerCase();
  const valid = PUBLIC_ID.test(ref);
  const found = useQuery({
    // under 'ref': a link that could not be opened is asked again when the user's work changes (live.ts), so the page
    // opens by itself once the owner lets them in
    queryKey: ['ref', 'v', ref],
    queryFn: () => api<Watch>('/api/v/' + ref),
    enabled: valid,
    retry: false,
    staleTime: Infinity,
    gcTime: 60_000,
  });
  useEffect(() => {
    if (found.data) tabTitle(found.data.name);
  }, [found.data]);

  if (!valid || found.isError) {
    const status = found.error instanceof ApiError ? found.error.status : 404;
    if (!valid || status === 404 || status === 403)
      return <AccessRequired asked={'v.' + ref} send={{ item: ref }} about="video" />;
    return <CouldNotOpen what="video" retry={() => void found.refetch()} busy={found.isFetching} />;
  }
  if (!found.data)
    return (
      <div className={s.page} aria-busy="true">
        <div className={s.details}>
          <Skeleton count={4} shape="line" />
        </div>
        <div className={s.media}>
          <div className={s.placeholder} />
        </div>
      </div>
    );
  return <Shown watch={found.data} recheck={() => void found.refetch()} />;
}

function Shown({ watch: w, recheck }: { watch: Watch; recheck: () => void }) {
  const me = useUser();
  const base = '/api/v/' + w.public_id;
  const src = w.file ?? base + '/file';
  const portrait = !!w.width && !!w.height && w.height > w.width;
  const made = w.created ? new Date(w.created * 1000) : null;
  const facts: [string, string][] = [];
  if (w.duration) facts.push(['Length', clock(w.duration)]);
  if (w.size) facts.push(['Size', fileSize(w.size)]);
  if (made) facts.push(['Date', made.toLocaleDateString([], { dateStyle: 'long' })]);
  if (w.shared_by) facts.push(['Shared by', w.shared_by]);
  if (w.project) facts.push(['Project', w.module ? `${w.project.name} · ${w.module.name}` : w.project.name]);
  if (w.models?.length) facts.push([w.models.length === 1 ? 'Model' : 'Models', w.models.join(', ')]);
  const canvas = w.project ? `/canvas/${w.project.ref}${w.module ? '/module/' + w.module.ref : ''}` : '';

  return (
    <div className={s.page}>
      <section className={s.media} aria-label={w.kind === 'video' ? 'Video' : 'File'}>
        {w.kind === 'video' || w.kind === 'audio' ? (
          <Player
            src={src}
            poster={w.kind === 'video' && !w.entry ? base + '/poster' : undefined}
            name={w.name}
            audio={w.kind === 'audio'}
            portrait={portrait}
            recheck={recheck}
          />
        ) : w.kind === 'image' ? (
          <img className={s.picture} src={src} alt={w.name} />
        ) : (
          <div className={s.file}>
            <Icon name="book" />
            <span>{w.name}</span>
          </div>
        )}
      </section>
      <aside className={s.details}>
        <h1 className={s.title}>{w.name}</h1>
        {facts.length > 0 && (
          <dl className={s.facts}>
            {facts.map(([k, v]) => (
              <div key={k} className={s.fact}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        )}
        {w.prompt ? <Prompt text={w.prompt} /> : null}
        <div className={s.actions}>
          {canvas && (
            <Link className="btn primary" to={canvas}>
              Open in canvas
            </Link>
          )}
          {w.download && (
            <a className="btn" href={w.entry ? src : src + '?download=1'} download>
              <Icon name="download" />
              Download
            </a>
          )}
          {w.insider && w.item_id ? (
            <button
              className="btn"
              type="button"
              onClick={() => openVideoShare({ id: w.item_id as number, name: w.name }, me.public_url)}
            >
              <Icon name="share" />
              Share
            </button>
          ) : null}
        </div>
        {!w.insider && (
          <CopyLink
            link={shareLink('/v/' + w.public_id, me.public_url)}
            label="Link to this video"
            note="Only people with access can open it."
            focus={false}
          />
        )}
        {!w.insider && (
          <p className="muted small">
            {w.download
              ? 'You were let in to watch this video.'
              : 'You were let in to watch this video. Downloads are off.'}
          </p>
        )}
        <Link className={s.back} to="/projects">
          All projects
        </Link>
      </aside>
    </div>
  );
}

function Prompt({ text }: { text: string }) {
  const [said, setSaid] = useState('Copy');
  return (
    <div className={s.prompt}>
      <div className={s.promptHead}>
        <h2>Prompt</h2>
        <button
          className="btn small quiet"
          type="button"
          onClick={() =>
            void navigator.clipboard.writeText(text).then(
              () => setSaid('Copied'),
              () => setSaid("Couldn't copy"),
            )
          }
        >
          {said}
        </button>
      </div>
      <p>{text}</p>
    </div>
  );
}

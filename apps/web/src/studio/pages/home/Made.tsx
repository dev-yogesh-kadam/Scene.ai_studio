// Made on Scene.ai (Task 25): the work an admin picked for every Home (the console's Home page section), as a short
// row under "Your projects" on the Screening Room, when there is any. Tiles of one shape (16:9, cover) with the title
// and the kind under each; a video there loads nothing until pointed at, and only the tile under the pointer plays.
// (The hero above shows the Site media an admin uploads for Home, never anyone's library.)

import { useQuery } from '@tanstack/react-query';
import { useRef } from 'react';
import { Link } from 'react-router';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import { thumbUrl } from '../../../common/components/Still';
import type { Item } from '../../../common/media/item';
import { openViewer } from '../../../common/media/Viewer';
import { useUserPrefs } from '../../userPrefs';
import s from './HomePage.module.css';

export type Picked = Item & { section?: string };
type Showcase = { sections: string[]; items: Picked[] };

const ROW_MOST = 8;
const KIND_WORD: Record<string, string> = { video: 'Video', image: 'Picture' };
const isTile = (i: Item) => i.kind === 'video' || i.kind === 'image';

/** 0:12, from seconds. */
const clock = (seconds?: number | null) =>
  seconds ? `${Math.floor(seconds / 60)}:${String(Math.round(seconds % 60)).padStart(2, '0')}` : '';

/** The picked work (none until an admin picks some). */
export function usePicked(): Picked[] {
  const showcase = useQuery({
    queryKey: ['showcase'],
    queryFn: () => api<Showcase>('/api/showcase').catch((): Showcase => ({ sections: [], items: [] })),
    staleTime: Infinity,
  }).data;
  return (showcase?.items ?? []).filter(isTile);
}

/** The picked work, when there is any. */
export function MadeRow({ items }: { items: Picked[] }) {
  const shown = items.slice(0, ROW_MOST);
  if (!shown.length) return null;
  return (
    <section className={s.section} aria-labelledby="made-head">
      <div className={s.head}>
        <h2 id="made-head">Made on Scene.ai</h2>
        <span className={s.sub}>Picked by the studio</span>
        <Link className={s.more} to="/library">
          See all
        </Link>
      </div>
      <div className={s.made} data-testid="made-row">
        {shown.map((item) => (
          <Tile
            key={item.id}
            item={item}
            base="/api/showcase"
            kind={item.section || KIND_WORD[item.kind] || item.kind}
          />
        ))}
      </div>
    </section>
  );
}

function Tile({ item, base, kind }: { item: Picked; base: string; kind: string }) {
  const video = useRef<HTMLVideoElement>(null);
  const hoverPlay = useUserPrefs().studio.hover_play !== false; // Settings: "Play frames when I point at them"
  const file = `${base}/${item.id}/file`;
  const play = () => {
    if (hoverPlay) video.current?.play().catch(() => {});
  };
  const stop = () => video.current?.pause();
  const length = clock(item.context?.duration as number | undefined);
  return (
    <button
      type="button"
      className={s.tile}
      data-picture
      onClick={() => openViewer(item, { base })}
      onPointerEnter={play}
      onPointerLeave={stop}
      onFocus={play}
      onBlur={stop}
    >
      <span className={s.frame}>
        {item.kind === 'video' ? (
          <video
            ref={video}
            src={file}
            poster={`${base}/${item.id}/poster`}
            muted
            loop
            playsInline
            preload="none"
            aria-hidden="true"
          />
        ) : (
          <img src={thumbUrl(file)} alt="" loading="lazy" decoding="async" draggable={false} />
        )}
        {length && (
          <span className={s.length}>
            <Icon name="play" />
            {length}
          </span>
        )}
      </span>
      <b className={s.title}>{item.name}</b>
      <span className={s.kind}>{kind}</span>
    </button>
  );
}

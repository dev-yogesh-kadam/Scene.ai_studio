// One place of the landing or Home: where it shows, how full it is ("2 of 4"), what the page shows while it is empty,
// its items in order, and Upload: the share sent, then "Converting…" while the server makes it web-ready, then the item.

import { useRef, useState } from 'react';
import { Icon } from '../../../common/components/Icon/Icon';
import type { SitePlace } from '../../../common/siteMedia';
import { ItemCard, itemName } from './ItemCard';
import {
  ACCEPT,
  moved,
  problemOf,
  uploadFile,
  type AdminItem,
  type Data,
  type Field,
  type PlaceInfo,
} from './siteMediaData';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from './SiteMedia.module.css';
const css = classesOf(css0, css1);

type Sending = { name: string; share: number; converting: boolean };

export type PlaceActions = {
  save: (item: AdminItem, changes: Partial<Record<Field, string>>) => void;
  order: (keys: string[]) => void;
  moveTo: (item: AdminItem, place: SitePlace) => void;
  remove: (item: AdminItem, name: string) => void;
  /** after an upload: the section is asked again; resolves when it shows the new item */
  uploaded: (data: Data) => Promise<unknown>;
};

export function PlaceGroup({
  place,
  items,
  limit,
  room,
  actions,
  preview,
}: {
  /** the studio's page it shows on, to open in a new tab (Task 35A: each place says where it shows, with a Preview) */
  preview?: string;
  place: PlaceInfo;
  items: AdminItem[];
  limit: number;
  room: Partial<Record<SitePlace, boolean>>;
  actions: PlaceActions;
}) {
  const [sending, setSending] = useState<Sending | null>(null);
  const [problem, setProblem] = useState('');
  const picker = useRef<HTMLInputElement>(null);
  const full = items.length >= limit;
  const heading = `sm-${place.id}`;

  const send = (file: File) => {
    const refused = problemOf(file);
    setProblem(refused);
    if (refused) return;
    setSending({ name: file.name, share: 0, converting: false });
    uploadFile(
      file,
      place.id,
      (share) => setSending((was) => was && { ...was, share }),
      () => setSending((was) => was && { ...was, share: 1, converting: true }),
    )
      .then(actions.uploaded)
      .catch((e: Error) => setProblem(e.message))
      .finally(() => setSending(null));
  };

  return (
    <section className={css('card sm-group')} aria-labelledby={heading}>
      <div className={css('sm-head')}>
        <h2 id={heading}>{place.title}</h2>
        <span className={css('sm-count' + (full ? ' full' : ''))}>{`${items.length} of ${limit}`}</span>
        {preview && (
          <a className="btn small" href={preview} target="_blank" rel="noopener" aria-label={`Preview ${place.title}`}>
            Preview
          </a>
        )}
        <button
          type="button"
          className="btn primary small"
          disabled={full || !!sending}
          title={full ? `This place holds ${limit} at most: delete one first.` : undefined}
          onClick={() => picker.current?.click()}
        >
          <Icon name="upload" />
          Upload
        </button>
        <input
          ref={picker}
          className={css('sm-picker')}
          type="file"
          accept={ACCEPT}
          aria-label={`Upload to ${place.title}`}
          tabIndex={-1}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) send(file);
          }}
        />
      </div>
      {place.shows && (
        <p className="muted small" data-testid="place-shows">
          {'Shows on: ' + place.shows}
        </p>
      )}
      {sending && (
        <div className={css('sm-sending')} role="status">
          <span>
            {sending.converting
              ? `Converting ${sending.name}…`
              : `Uploading ${sending.name} · ${Math.round(sending.share * 100)}%`}
          </span>
          {sending.converting ? (
            <progress aria-label="Converting" />
          ) : (
            <progress aria-label="Uploaded" max={1} value={sending.share} />
          )}
        </div>
      )}
      {problem && (
        <p className={css('sm-problem')} role="alert">
          {problem}
        </p>
      )}
      {items.length ? (
        <ol className={css('sm-items')}>
          {items.map((item, at) => (
            <ItemCard
              key={item.key}
              item={item}
              n={at + 1}
              count={items.length}
              fields={place.fields}
              place={place.id}
              room={room}
              onSave={(changes) => actions.save(item, changes)}
              onMove={(by) => actions.order(moved(items, at, by).map((i) => i.key))}
              onMoveTo={(to) => actions.moveTo(item, to)}
              onDelete={() => actions.remove(item, itemName(item, at + 1))}
            />
          ))}
        </ol>
      ) : (
        <p className={css('sm-empty')}>{place.empty}</p>
      )}
    </section>
  );
}

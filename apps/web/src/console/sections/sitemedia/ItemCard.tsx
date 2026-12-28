// One uploaded clip or picture of a place: its poster (opens the file), kind and length, the words its place shows as
// small boxes (each saved when it is done being typed), earlier/later, a move to another place, and delete.

import { useState } from 'react';
import { Icon } from '../../../common/components/Icon/Icon';
import type { SitePlace } from '../../../common/siteMedia';
import { FIELD_MOST, PLACES, kindWords, sizeWords, type AdminItem, type Field, type FieldInfo } from './siteMediaData';
import { classesOf } from '../../../common/cx';
import css0 from './SiteMedia.module.css';
const css = classesOf(css0);

export const itemName = (item: AdminItem, n: number) => item.title || item.name || `Item ${n}`;

function FieldBox({ info, value, onSave }: { info: FieldInfo; value: string; onSave: (value: string) => void }) {
  const [text, setText] = useState(value);
  const [seen, setSeen] = useState(value);
  const [sent, setSent] = useState(value); // what was last saved, so Enter and then leaving the box save once
  if (seen !== value) {
    // saved, or changed by another admin: the box shows what is kept
    setSeen(value);
    setText(value);
    setSent(value);
  }
  const save = () => {
    const clean = text.split(/\s+/).filter(Boolean).join(' ');
    if (clean !== sent) {
      setSent(clean);
      onSave(clean);
    }
  };
  const common = {
    value: text,
    maxLength: FIELD_MOST[info.field],
    placeholder: `e.g. ${info.hint}`,
    onBlur: save,
  };
  return (
    <label className={css('sm-field')}>
      <span>{info.label}</span>
      {info.field === 'sentence' ? (
        <textarea {...common} rows={2} onChange={(e) => setText(e.target.value)} />
      ) : (
        <input
          {...common}
          type="text"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save();
          }}
        />
      )}
    </label>
  );
}

export function ItemCard({
  item,
  n,
  count,
  fields,
  place,
  room,
  onSave,
  onMove,
  onMoveTo,
  onDelete,
}: {
  item: AdminItem;
  /** its place in the order, from 1 */
  n: number;
  count: number;
  fields: FieldInfo[];
  place: SitePlace;
  /** the other places, and whether each has room for one more */
  room: Partial<Record<SitePlace, boolean>>;
  onSave: (changes: Partial<Record<Field, string>>) => void;
  onMove: (by: number) => void;
  onMoveTo: (place: SitePlace) => void;
  onDelete: () => void;
}) {
  const name = itemName(item, n);
  return (
    <li className={css('sm-item')} aria-label={name}>
      <a
        className={css('sm-thumb')}
        href={item.src}
        target="_blank"
        rel="noopener"
        title={item.name ? `Open ${item.name}` : 'Open the file'}
      >
        <img src={item.poster} alt={`Open ${name}`} loading="lazy" decoding="async" draggable={false} />
        <span className={css('sm-badge')} aria-hidden="true">
          <Icon name={item.kind === 'video' ? 'video' : 'image'} />
          {n}
        </span>
      </a>
      <div className={css('sm-meta')}>
        <span>{kindWords(item)}</span>
        {sizeWords(item) && <span>{sizeWords(item)}</span>}
      </div>
      {fields.map((info) => (
        <FieldBox
          key={info.field}
          info={info}
          value={item[info.field] ?? ''}
          onSave={(value) => onSave({ [info.field]: value })}
        />
      ))}
      <div className={css('sm-row')}>
        <button
          type="button"
          className="btn small"
          title="Show it earlier"
          aria-label="Show it earlier"
          disabled={n === 1}
          onClick={() => onMove(-1)}
        >
          ←
        </button>
        <button
          type="button"
          className="btn small"
          title="Show it later"
          aria-label="Show it later"
          disabled={n === count}
          onClick={() => onMove(1)}
        >
          →
        </button>
        <select
          className={css('sm-select')}
          aria-label="Move to another place"
          value=""
          onChange={(e) => {
            if (e.target.value) onMoveTo(e.target.value as SitePlace);
          }}
        >
          <option value="">Move to…</option>
          {PLACES.filter((p) => p.id !== place).map((p) => (
            <option key={p.id} value={p.id} disabled={!room[p.id]}>
              {room[p.id] ? p.title : `${p.title} (full)`}
            </option>
          ))}
        </select>
        <button type="button" className="btn small danger" onClick={onDelete}>
          Delete
        </button>
      </div>
    </li>
  );
}

// The reference boxes of the Create form: drop a file on one, click it, or pick from the project's NeuralCore. A list of
// references shows the filled boxes and one empty one, up to its maximum; several files can be picked or dropped on it
// at once (they fill the next boxes in order) and a filled one moved earlier or later (← →).

import { useRef, useState, type DragEvent, type MouseEvent } from 'react';
import { KIT, addToKitDialog, pickFromKit, typeForSlot } from '../../features/kit/kit';
import { inUse, type JobForm, type RefValue, type Slot } from '../../features/jobs/jobForm';
import { thumbUrl } from '../../../common/components/Still';
import s from './CreatePage.module.css';
import { classesOf } from '../../../common/cx';
import css0 from './CreatePage.module.css';
import css1 from './References.module.css';
import { Icon } from '../../../common/components/Icon/Icon';
const css = classesOf(css0, css1);

const ACCEPT = { image: 'image/*', video: 'video/*', audio: 'audio/*,video/*' };

/** The form with `slot` set to `value` (a File, a reference, or null to empty it). In a list of references the ones
 *  after a removed one move up. */
export function withRef(form: JobForm, slot: Slot, value: File | RefValue | null): JobForm {
  const refs = { ...form.refs };
  const old = refs[slot.id];
  if (old?.file && old.url) URL.revokeObjectURL(old.url);
  if (value instanceof File) refs[slot.id] = { file: value, name: value.name, url: URL.createObjectURL(value) };
  else if (value) refs[slot.id] = value;
  else delete refs[slot.id];
  if (!value && slot.order) {
    const listed = form.wf.refs.filter((r) => r.order);
    const kept = listed.map((r) => refs[r.id]).filter(Boolean);
    for (const r of listed) delete refs[r.id];
    kept.forEach((ref, i) => (refs[listed[i].id] = ref));
  }
  return { ...form, refs };
}

/** The form with several files put in a list of references at once, from `slot` on, in the order given: each goes in
 *  the next box of the list (a filled one is replaced only when it is `slot` itself). Files past the list's maximum
 *  are left out; `left` says how many. */
export function withRefs(form: JobForm, slot: Slot, files: File[]): { form: JobForm; left: number } {
  if (!slot.order || files.length < 2) return { form: files[0] ? withRef(form, slot, files[0]) : form, left: 0 };
  const listed = form.wf.refs.filter((r) => r.order).sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
  let next = form;
  let i = 0;
  for (const box of listed) {
    if (i >= files.length) break;
    if ((box.order ?? 0) < (slot.order ?? 0) || (box.id !== slot.id && next.refs[box.id])) continue;
    next = withRef(next, box, files[i++]);
  }
  return { form: next, left: files.length - i };
}

/** The form with the numbered reference in `slot` moved one place earlier (-1) or later (+1): the prompt's image 1 is
 *  the first sent, so the order is the order the model reads them in. */
export function movedRef(form: JobForm, slot: Slot, by: -1 | 1): JobForm {
  const listed = form.wf.refs.filter((r) => r.order).sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
  const at = listed.findIndex((r) => r.id === slot.id);
  const other = listed[at + by];
  if (at < 0 || !other || !form.refs[slot.id] || !form.refs[other.id]) return form;
  const refs = { ...form.refs, [slot.id]: form.refs[other.id], [other.id]: form.refs[slot.id] };
  return { ...form, refs };
}

export function References({ form, onChange }: { form: JobForm; onChange: (form: JobForm) => void }) {
  const wf = form.wf;
  const filled = wf.refs.filter((r) => r.order && form.refs[r.id]).length;
  const shown = wf.refs.filter((r) => inUse(r, form.options) && (!r.order || r.order <= filled + 1));
  if (!shown.length) return <div />;
  const set = (slot: Slot, value: File | RefValue | null) => onChange(withRef(form, slot, value));
  const setMany = (slot: Slot, files: File[]) => {
    const { form: next, left } = withRefs(form, slot, files);
    onChange(next);
    const most = wf.refs.filter((r) => r.order).length;
    if (left) window.alert(`This model takes at most ${most} reference pictures: the last ${left} were left out.`);
  };
  const frameSlots = [wf.slots?.first_frame, wf.slots?.last_frame].filter(Boolean);
  const mixed = frameSlots.some((id) => form.refs[id as string]) && filled > 0;
  return (
    <div className={s['form-section']}>
      <h2>References</h2>
      <p className="muted">{`All optional unless marked with *. Drop a file on a box, click it, or pick one from this project's ${KIT}.`}</p>
      {mixed && (
        <p className="note warn" role="alert">
          A first or last frame and reference pictures can't be used together: keep the frames or the pictures. To open
          on a picture while using references, make it the first reference picture and write "Use @Image1 as the first
          frame." in the prompt.
        </p>
      )}
      <div className={s.refs}>
        {shown.map((slot) => (
          <RefBox
            key={slot.id}
            slot={slot}
            current={form.refs[slot.id]}
            projectId={form.projectId}
            onSet={(v) => set(slot, v)}
            onSetMany={slot.order ? (files) => setMany(slot, files) : undefined}
            onMove={slot.order && form.refs[slot.id] ? (by) => onChange(movedRef(form, slot, by)) : undefined}
            first={slot.order === 1}
            last={!slot.order || slot.order >= filled}
          />
        ))}
      </div>
    </div>
  );
}

function RefBox({
  slot,
  current,
  projectId,
  onSet,
  onSetMany,
  onMove,
  first,
  last,
}: {
  slot: Slot;
  current?: RefValue;
  projectId: number | null;
  onSet: (value: File | RefValue | null) => void;
  onSetMany?: (files: File[]) => void;
  onMove?: (by: -1 | 1) => void;
  first?: boolean;
  last?: boolean;
}) {
  const put = (list: FileList | null | undefined) => {
    const files = Array.from(list ?? []);
    if (files.length > 1 && onSetMany) onSetMany(files);
    else if (files[0]) onSet(files[0]);
  };
  const file = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const stop = (fn: () => void) => (e: MouseEvent) => {
    e.stopPropagation();
    fn();
  };
  const chooseSaved = async () => {
    const asset = await pickFromKit(slot.kind, projectId || 0);
    if (asset) onSet({ assetId: asset.id, name: asset.name, kind: asset.kind, url: `/api/kit/${asset.id}/file` });
  };
  let content;
  if (!current) {
    content = slot.default
      ? `Uses ${slot.default} unless you add a file`
      : { image: 'Drop an image', video: 'Drop a video', audio: 'Drop audio or video' }[slot.kind];
  } else if (slot.kind === 'image') {
    content = <img src={thumbUrl(current.url ?? '')} alt="" />;
  } else if (slot.kind === 'video') {
    content = <video src={current.url} muted preload="metadata" />;
  } else {
    content = <span className="note">♪</span>;
  }
  return (
    <div
      className={css(s.ref + (current ? ' filled' : '') + (over ? ' over' : ''))}
      title={slot.label}
      onClick={() => file.current?.click()}
      onDragOver={(e: DragEvent) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e: DragEvent) => {
        e.preventDefault();
        setOver(false);
        put(e.dataTransfer.files);
      }}
    >
      <div className={s['ref-label']}>{slot.label + (slot.optional ? '' : ' *')}</div>
      {slot.tag && (
        <div className={css('slot-tag')} title={`The prompt calls this reference ${slot.tag}`}>
          {'In the prompt: ' + slot.tag}
        </div>
      )}
      <div className={s['ref-body']}>{content}</div>
      {current && <div className={s['ref-name']}>{current.name}</div>}
      <div className={s['ref-actions']}>
        {!current && (
          <button
            type="button"
            className="btn small quiet"
            title={`Pick from this project's ${KIT}`}
            onClick={stop(() => void chooseSaved())}
          >
            {KIT}
          </button>
        )}
        {current?.file && (
          <button
            type="button"
            className="btn small quiet"
            title={`Keep this file in this project's ${KIT} under a name`}
            onClick={stop(
              () => void addToKitDialog({ project: projectId || 0, file: current.file, type: typeForSlot(slot.label) }),
            )}
          >
            {`Add to ${KIT}`}
          </button>
        )}
        {onMove && !first && (
          <button
            type="button"
            className="btn small quiet"
            title="Move one place earlier"
            onClick={stop(() => onMove(-1))}
          >
            <Icon name="arrowleft" />
          </button>
        )}
        {onMove && !last && (
          <button
            type="button"
            className="btn small quiet"
            title="Move one place later"
            onClick={stop(() => onMove(1))}
          >
            <Icon name="arrowright" />
          </button>
        )}
      </div>
      {current && (
        <button type="button" className={css('remove')} title="Remove" onClick={stop(() => onSet(null))}>
          <Icon name="close" />
        </button>
      )}
      <input
        ref={file}
        type="file"
        accept={ACCEPT[slot.kind]}
        multiple={Boolean(onSetMany)}
        hidden
        onChange={(e) => {
          put(e.target.files);
          e.target.value = '';
        }}
      />
    </div>
  );
}

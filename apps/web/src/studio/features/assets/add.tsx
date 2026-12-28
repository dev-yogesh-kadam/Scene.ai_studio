// How assets come into a project's Assets: an upload, an item of the library, or a module's files and NeuralCore
// entries ("From a module", "Choose from Module 1"). Each is a copy: what it came from stays as it was.

import { useEffect, useState } from 'react';
import { DialogHead, openDialog, tell } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import type { IconName } from '../../../common/components/Icon/icons';
import { addMenu } from '../../../common/components/Popover';
import { cx } from '../../../common/cx';
import { KIT_TYPES } from '../kit/kit';
import {
  GROUPS,
  libraryItemToAssets,
  moduleHolds,
  placeOf,
  takeFromModule,
  uploadAsset,
  type AssetModule,
  type ModuleHolds,
} from './api';
import s from './Assets.module.css';

const ACCEPT = 'image/*,video/*,audio/*,.heic,.heif,.avif,.txt,.md,.docx,.pdf,.srt,.svg';

/** A small picture of a file: a picture's or a clip's still, else a glyph for a sound or words. */
export function Thumb({ url, kind, name = '' }: { url: string; kind: string; name?: string }) {
  if (kind === 'image' || kind === 'video')
    return <img src={url.replace(/\/file$/, '/poster')} alt={name} loading="lazy" draggable={false} />;
  return <Icon name={kind === 'audio' ? 'audio' : 'book'} />;
}

/** Choose files on this computer (several at once). */
function chooseFiles(): Promise<File[]> {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.multiple = true;
    input.accept = ACCEPT;
    input.onchange = () => resolve(Array.from(input.files || []));
    input.click();
  });
}

/** Upload files as assets (of `type`, or each one's guessed type). Resolves with how many came in. */
export async function uploadAssets(project: number, type = '') {
  const files = await chooseFiles();
  if (!files.length) return 0;
  const place = await placeOf(project);
  let done = 0;
  for (const file of files) {
    try {
      await uploadAsset(place.id, file, type);
      done++;
    } catch (e) {
      await tell(`${file.name} wasn't added`, (e as Error).message);
    }
  }
  return done;
}

/** The "Add assets" menu: Upload, From library, From a module. `done` is called after each that added something. */
export function addAssetsMenu(
  anchor: HTMLElement,
  project: number,
  modules: AssetModule[],
  done: () => void,
  type = '',
) {
  addMenu(anchor, [
    {
      icon: 'upload',
      label: 'Upload',
      hint: 'Pictures, clips, voices, scripts',
      run: () => void uploadAssets(project, type).then((n) => n && done()),
    },
    {
      icon: 'book',
      label: 'From library',
      hint: 'Files you already have',
      run: () =>
        void import('../agent/LibraryPick')
          .then(({ pickLibraryItem }) => pickLibraryItem())
          .then(async (item) => {
            if (!item) return;
            const place = await placeOf(project);
            await libraryItemToAssets(place.id, item, type);
            done();
          })
          .catch((e: Error) => tell(e.message)),
    },
    {
      icon: 'grid' as IconName,
      label: 'From a module',
      hint: 'Copies it; the module keeps its own',
      run: () => void chooseFromModule(project, modules, 0).then((n) => n && done()),
    },
  ]);
}

/** Pick files and NeuralCore entries of a module to become assets (Module 1 when `module` is 0). Resolves with how many
 *  were copied. */
export function chooseFromModule(project: number, modules: AssetModule[], module = 0) {
  return openDialog<number>(
    (close) => <ModuleChooser project={project} modules={modules} first={module} close={close} />,
    {
      size: 'l',
      label: 'Choose from a module',
    },
  ).then((n) => n || 0);
}

function ModuleChooser({
  project,
  modules,
  first,
  close,
}: {
  project: number;
  modules: AssetModule[];
  first: number;
  close: (n?: number | null) => void;
}) {
  const [module, setModule] = useState(first || modules[0]?.id || 0);
  const [found, setFound] = useState<{ holds?: ModuleHolds; error?: string }>({});
  const [items, setItems] = useState<number[]>([]);
  const [entries, setEntries] = useState<number[]>([]);
  const [type, setType] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    moduleHolds(project, module).then(
      (holds) => live && setFound({ holds }),
      (e: Error) => live && setFound({ error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [project, module]);
  const holds = found.holds;
  const name = holds?.module.name || modules.find((m) => m.id === module)?.name || 'the module';
  const toggle = (list: number[], set: (l: number[]) => void, id: number) =>
    set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const count = items.length + entries.length;
  const copy = async () => {
    setBusy(true);
    try {
      const done = await takeFromModule(project, module, items, entries, type);
      close(done.added.length || count);
    } catch (e) {
      setBusy(false);
      void tell((e as Error).message);
    }
  };
  return (
    <>
      <DialogHead title={`Choose from ${name}`} onClose={() => close()} />
      <p className={s.lead}>Pick the files that should become assets. They are copied: {name} doesn't change.</p>
      <div className={s.pickbar}>
        {modules.length > 1 && (
          <select
            aria-label="Module"
            value={module}
            onChange={(e) => {
              setFound({});
              setItems([]);
              setEntries([]);
              setModule(Number(e.target.value));
            }}
          >
            {modules.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        )}
        <select aria-label="Type of the files picked" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">Type: by the file</option>
          {KIT_TYPES.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label}
            </option>
          ))}
        </select>
      </div>
      {found.error ? (
        <p className="error">{found.error}</p>
      ) : !holds ? (
        <p className="muted">Loading…</p>
      ) : holds.items.length + holds.entries.length === 0 ? (
        <p className="muted">{`${name} has no files yet.`}</p>
      ) : (
        <div className={s.pickgrid} role="group" aria-label={`Files of ${name}`}>
          {holds.entries.map((e) => (
            <Choice
              key={'e' + e.id}
              name={e.name}
              sub={`${GROUPS.find((g) => g.tag === e.type || (g.tag === 'background' && e.type === 'location'))?.one || e.type} · NeuralCore`}
              url={`/api/kit/${e.id}/file`}
              kind={e.kind}
              picked={entries.includes(e.id)}
              onPick={() => toggle(entries, setEntries, e.id)}
            />
          ))}
          {holds.items.map((i) => (
            <Choice
              key={'i' + i.id}
              name={i.name}
              sub={i.kind}
              url={`/api/library/${i.id}/file`}
              kind={i.kind}
              picked={items.includes(i.id)}
              onPick={() => toggle(items, setItems, i.id)}
            />
          ))}
        </div>
      )}
      <div className={s.pickfoot}>
        <p className="grow">
          <Icon name="check" /> They are copied. {name} doesn't change.
        </p>
        <button className="btn" onClick={() => close()}>
          Cancel
        </button>
        <button className="btn primary" disabled={!count || busy} onClick={() => void copy()}>
          {busy ? 'Copying…' : count === 1 ? 'Copy 1 file' : `Copy ${count} files`}
        </button>
      </div>
    </>
  );
}

function Choice({
  name,
  sub,
  url,
  kind,
  picked,
  onPick,
}: {
  name: string;
  sub: string;
  url: string;
  kind: string;
  picked: boolean;
  onPick: () => void;
}) {
  return (
    <button type="button" className={cx(s.acard, picked && s.picked)} aria-pressed={picked} onClick={onPick}>
      <span className={s.thumb}>
        <Thumb url={url} kind={kind} name={name} />
        <span className={s.check} aria-hidden="true">
          {picked && <Icon name="check" />}
        </span>
      </span>
      <b>{name}</b>
      <span className={s.type}>{sub}</span>
    </button>
  );
}

// "From project assets": the project's assets offered in a module (its NeuralCore's Add menu, a reference slot's "+"
// menu, the canvas's Library). Each one used is copied into the module's NeuralCore, linked to where it came from; one
// the module has already is marked and not copied again. Copying costs nothing.

import { useEffect, useMemo, useState } from 'react';
import { DialogHead, openDialog, tell } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import { GROUPS, assetFile, assetsOf, copyIntoModule, type Asset, type Assets } from './api';
import { Thumb } from './add';
import s from './Assets.module.css';

/** What a slot of this kind can take (a video gives a picture slot its last frame, a voice slot its sound). */
const FITS: Record<string, string[]> = { image: ['image', 'video'], video: ['video'], audio: ['audio', 'video'] };

export type Picked = { id: number; name: string; kind: string; source: number };

/** Pick assets of the project for `module` and copy them in. `kind`: only those a reference slot of that kind takes,
 *  one at a time. Resolves with the module's copies (new or already there), or null when closed. */
export function pickProjectAssets({ module, kind = '' }: { module: number; kind?: string }) {
  return openDialog<Picked[]>((close) => <Picker module={module} kind={kind} close={close} />, {
    size: 'l',
    label: 'From project assets',
  });
}

function lookWords(a: Asset) {
  const n = a.looks.length + 1;
  if (a.tag === 'background') return n === 1 ? '1 time of day' : `${n} times of day`;
  if (a.kind === 'audio' || a.kind === 'text') return n === 1 ? '1 version' : `${n} versions`;
  return n === 1 ? '1 look' : `${n} looks`;
}

function Picker({ module, kind, close }: { module: number; kind: string; close: (picked?: Picked[] | null) => void }) {
  const [found, setFound] = useState<{ data?: Assets; error?: string }>({});
  const [q, setQ] = useState('');
  const [tag, setTag] = useState('');
  const [picked, setPicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    assetsOf(module, module).then(
      (data) => live && setFound({ data }),
      (e: Error) => live && setFound({ error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [module]);
  const data = found.data;
  const moduleName = data?.modules.find((m) => m.id === module)?.name || 'this module';
  const single = !!kind;
  const words = q.trim().toLowerCase();
  const shown = useMemo(
    () =>
      (data?.entries || []).filter(
        (a) =>
          (!kind || (FITS[kind] || [kind]).includes(a.kind)) &&
          (!tag || a.tag === tag) &&
          (!words || `${a.name} ${a.about}`.toLowerCase().includes(words)),
      ),
    [data, kind, tag, words],
  );
  const tags = GROUPS.filter((g) => data?.entries.some((a) => a.tag === g.tag));
  const add = async (ids: number[]) => {
    if (!ids.length) return;
    setBusy(true);
    try {
      const done = await copyIntoModule(data!.project.id, module, ids);
      close(done.entries);
    } catch (e) {
      setBusy(false);
      void tell((e as Error).message);
    }
  };
  const press = (a: Asset) => {
    if (single) return void add([a.id]);
    if (a.in_module) return;
    setPicked((list) => (list.includes(a.id) ? list.filter((x) => x !== a.id) : [...list, a.id]));
  };
  return (
    <>
      <DialogHead title="From project assets" onClose={() => close()} />
      <p className={s.lead}>{`Pick what ${moduleName} should use. Each one is copied into its NeuralCore.`}</p>
      <div className={s.pickbar}>
        <input
          type="search"
          className={s.search}
          placeholder="Search assets"
          aria-label="Search assets"
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <button type="button" className={s.chip} aria-pressed={!tag} onClick={() => setTag('')}>
          All
        </button>
        {tags.map((g) => (
          <button
            key={g.tag}
            type="button"
            className={s.chip}
            aria-pressed={tag === g.tag}
            onClick={() => setTag(tag === g.tag ? '' : g.tag)}
          >
            {g.label.split(' ')[0]}
          </button>
        ))}
      </div>
      {found.error ? (
        <p className="error">{found.error}</p>
      ) : !data ? (
        <p className="muted">Loading…</p>
      ) : !data.entries.length ? (
        <p className="muted">This project has no assets yet. Add them in Assets, on the project's page.</p>
      ) : !shown.length ? (
        <p className="muted">{kind ? 'No asset of the project fits here.' : 'No asset matches.'}</p>
      ) : (
        <div className={s.pickgrid} role="group" aria-label="Project assets">
          {shown.map((a) => {
            const had = !!a.in_module;
            const on = picked.includes(a.id);
            return (
              <button
                key={a.id}
                type="button"
                className={cx(s.acard, on && s.picked, had && s.had)}
                aria-pressed={single ? undefined : on || had}
                title={had && !single ? `Already in ${moduleName}` : a.name}
                onClick={() => press(a)}
                disabled={busy}
              >
                <span className={s.thumb}>
                  <Thumb url={assetFile(a.id)} kind={a.kind} name={a.name} />
                  {!single && (
                    <span className={s.check} aria-hidden="true">
                      {(on || had) && <Icon name="check" />}
                    </span>
                  )}
                  {had && (
                    <span className={s['had-tag']}>
                      <Icon name="check" /> Already in this module
                    </span>
                  )}
                </span>
                <b>{a.name}</b>
                <span
                  className={s.type}
                >{`${GROUPS.find((g) => g.tag === a.tag)?.one || a.type} · ${lookWords(a)}`}</span>
              </button>
            );
          })}
        </div>
      )}
      <div className={s.pickfoot}>
        <p className="grow">
          <Icon name="info" />{' '}
          {`Copies stay linked to the project's assets. ${moduleName} keeps its own copy. No credits.`}
        </p>
        <button className="btn" onClick={() => close()}>
          Cancel
        </button>
        {!single && (
          <button className="btn primary" disabled={!picked.length || busy} onClick={() => void add(picked)}>
            {busy ? 'Adding…' : picked.length === 1 ? 'Add 1 asset' : `Add ${picked.length} assets`}
          </button>
        )}
      </div>
    </>
  );
}

// A project's Assets: /project/<project's id>/assets. The characters, locations, props, outfits, styles, voices and
// scripts the project is made from, by type, apart from its modules: every module takes a copy of what it needs. It is
// never a module's canvas. An empty one offers Module 1's files ("Choose from Module 1"), copied, never moved.

import { useQueryClient } from '@tanstack/react-query';
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { api } from '../../../common/api';
import { ask, DialogHead, openDialog, tell } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { classesOf, cx } from '../../../common/cx';
import shared3 from '../../../common/components/Shared3.module.css';
import { ago, tabTitle } from '../../../common/format';
import { addAssetsMenu, chooseFromModule, Thumb, uploadAssets } from '../../features/assets/add';
import { assetsPath, useProjectAssets } from '../../features/assets/AssetsSection';
import { GROUPS, assetFile, placeOf, usedIn, type Asset, type Assets } from '../../features/assets/api';
import s from '../../features/assets/Assets.module.css';
import { KIT_TYPES, TypeSelect } from '../../features/kit/kit';
import { useCrumbs } from '../../layout/crumbs';
import { placePath, usePlaceId } from '../../place';
import { agentModule } from '../../routes';
import { prefs } from '../../../common/prefs';

// The Assets agent is the studio's own agent tabs (the canvas's), in the project's Assets: it makes assets only.
const AgentTabs = lazy(() => agentModule().then((found) => ({ default: found.AgentTabs })));
const AGENT_KEY = 'assets.agent'; // whether the Assets agent is open, kept in this browser

const css = classesOf(shared3);
const TYPE_OF_TAG: Record<string, string> = { background: 'location' };

function lookWords(a: Asset) {
  const n = a.looks.length + 1;
  if (a.tag === 'background') return n === 1 ? '1 time of day' : `${n} times of day`;
  if (a.kind === 'audio' || a.kind === 'text') return n === 1 ? '1 version' : `${n} versions`;
  return n === 1 ? '1 look' : `${n} looks`;
}

export default function AssetsPage() {
  const id = usePlaceId();
  const client = useQueryClient();
  const found = useProjectAssets(id);
  const data = found.data;
  const [q, setQ] = useState('');
  const [tag, setTag] = useState('');
  const [agentOpen, setAgentOpen] = useState(() => prefs.get(AGENT_KEY) !== 'closed');
  const showAgent = (on: boolean) => {
    setAgentOpen(on);
    prefs.set(AGENT_KEY, on ? 'open' : 'closed');
  };
  const reload = () => void client.invalidateQueries({ queryKey: ['assets', id] });
  // What the agent makes lands here as assets when its jobs finish: the page looks again as each one does.
  const running = useRef(0);
  const onJobs = (ids: string[]) => {
    if (ids.length < running.current) reload();
    running.current = ids.length;
  };
  useCrumbs(
    data
      ? [
          { label: 'Projects', href: '/projects' },
          { label: data.project.name, href: placePath('/project', data.project) },
          { label: 'Assets' },
        ]
      : null,
  );
  // Opening the Assets page is what makes the project's place (a GET never does): once, for someone who may add.
  const placeMissing = !!data && data.may_add && !data.place;
  useEffect(() => {
    if (placeMissing) void placeOf(id).then(reload, () => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when it is found missing
  }, [placeMissing, id]);
  useEffect(() => {
    if (!data) return;
    tabTitle('Assets · ' + data.project.name);
    const path = assetsPath(data.project.ref); // a module's address shows the project's
    if (path !== location.pathname) history.replaceState(history.state, '', path);
  }, [data]);

  if (found.isError) return <ErrorBanner error={found.error} onRetry={() => void found.refetch()} />;
  if (!data)
    return (
      <div className={s.page}>
        <Skeleton count={6} />
      </div>
    );
  const words = q.trim().toLowerCase();
  const shown = data.entries.filter(
    (a) => !words || `${a.name} ${a.about} ${a.use_note}`.toLowerCase().includes(words),
  );
  const groups = GROUPS.filter(
    (g) => (!tag || g.tag === tag) && (g.tag !== 'other' || shown.some((a) => a.tag === 'other')),
  );
  const open = (a: Asset) => void assetDialog(a, data).then((changed) => changed && reload());
  const agent = data.may_add && !!data.place && agentOpen;
  const page = (
    <div className={s.page}>
      <div className={s.pagehead}>
        <div className={s.grow}>
          <h1>Assets</h1>
          <p className={s.lead}>Characters, places, props and sounds that every module can use.</p>
        </div>
        {!!data.entries.length && (
          <input
            type="search"
            className={s.search}
            placeholder="Search assets"
            aria-label="Search assets"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        )}
        {data.may_add && !!data.place && !agentOpen && (
          <button className="btn" onClick={() => showAgent(true)}>
            <Icon name="gem" /> Assets agent
          </button>
        )}
        {data.may_add && !!data.entries.length && (
          <button
            className="btn primary"
            aria-haspopup="menu"
            onClick={(e) => addAssetsMenu(e.currentTarget, data.project.id, data.modules, reload)}
          >
            <Icon name="plus" /> Add
          </button>
        )}
      </div>
      {!data.entries.length ? (
        <Empty data={data} reload={reload} />
      ) : (
        <>
          <div className={s.chips} role="group" aria-label="Types">
            <button type="button" className={s.chip} aria-pressed={!tag} onClick={() => setTag('')}>
              {`All · ${data.entries.length}`}
            </button>
            {GROUPS.filter((g) => g.tag !== 'other').map((g) => (
              <button
                key={g.tag}
                type="button"
                className={s.chip}
                aria-pressed={tag === g.tag}
                onClick={() => setTag(tag === g.tag ? '' : g.tag)}
              >
                {g.label}
              </button>
            ))}
          </div>
          <div className={s.groups}>
            {groups.map((g) => {
              const list = shown.filter((a) => a.tag === g.tag);
              if (words && !list.length) return null;
              return (
                <section key={g.tag} className={s.group} aria-label={g.label}>
                  <div className={s.ghead}>
                    <Icon name={g.icon} />
                    <b>{g.label}</b>
                    <span className={s.n}>{list.length}</span>
                    {data.may_add && !!data.entries.length && (
                      <button
                        className="icon-btn"
                        title={`Add ${g.one === 'other' ? 'a file' : 'a ' + g.one}`}
                        aria-label={`Add to ${g.label}`}
                        onClick={() =>
                          void uploadAssets(data.project.id, TYPE_OF_TAG[g.tag] || g.tag).then((n) => n && reload())
                        }
                      >
                        <Icon name="plus" />
                      </button>
                    )}
                  </div>
                  <div className={s.cards}>
                    {list.length ? (
                      list.map((a) => (
                        <button key={a.id} type="button" className={s.acard} onClick={() => open(a)}>
                          <span className={s.thumb}>
                            <Thumb url={assetFile(a.id)} kind={a.kind} name={a.name} />
                            <span className={s.looks}>
                              <Icon name="layers" /> {lookWords(a)}
                            </span>
                          </span>
                          <b title={a.name}>{a.name}</b>
                          <span className={s.type}>{g.one[0].toUpperCase() + g.one.slice(1)}</span>
                          <span className={s.note}>
                            {a.about ||
                              a.use_note ||
                              (a.used_in.length ? 'Used in ' + usedIn(a.used_in, data.modules) : '')}
                          </span>
                        </button>
                      ))
                    ) : (
                      <div className={s['empty-tile']}>
                        <span>{`No ${g.many} yet`}</span>
                        {data.may_add && (
                          <button
                            className="btn small"
                            onClick={() =>
                              void uploadAssets(data.project.id, TYPE_OF_TAG[g.tag] || g.tag).then((n) => n && reload())
                            }
                          >
                            <Icon name="plus" /> Add
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
  if (!agent || !data.place) return page;
  return (
    <div className={s.withagent}>
      {page}
      <aside className={s.agentpanel} aria-label="Assets agent">
        <div className={s.agenthead}>
          <Icon name="gem" />
          <h2>Assets agent</h2>
          <button
            className="icon-btn"
            title="Close"
            aria-label="Close the Assets agent"
            onClick={() => showAgent(false)}
          >
            <Icon name="close" />
          </button>
        </div>
        <p className={s.agentnote}>
          <Icon name="info" />
          <span>
            <b>Makes assets only.</b> For videos, open a module.
          </span>
        </p>
        <div className={s.agentbody}>
          <Suspense>
            <AgentTabs
              project={data.place.id}
              selection={[]}
              pick={() => undefined}
              onUploaded={reload}
              onJobs={onJobs}
              onFocus={() => undefined}
              locate={() => null}
              onFull={() => undefined}
              focus={0}
            />
          </Suspense>
        </div>
      </aside>
    </div>
  );
}

/** An empty Assets: how to add the first ones, and Module 1's files to choose from (copied; Module 1 doesn't change). */
function Empty({ data, reload }: { data: Assets; reload: () => void }) {
  const first = data.modules[0];
  return (
    <div className={s.empty}>
      <div className={s.glyphs} aria-hidden="true">
        <span>
          <Icon name="people" />
        </span>
        <span>
          <Icon name="map" />
        </span>
        <span>
          <Icon name="audio" />
        </span>
      </div>
      <h2>No assets yet</h2>
      <p className={s.lead}>
        Add the characters, places, props, voices and scripts this project is made from. Every module can take them from
        here.
      </p>
      {data.may_add && (
        <div className={s.row}>
          <button
            className="btn primary"
            aria-haspopup="menu"
            onClick={(e) => addAssetsMenu(e.currentTarget, data.project.id, data.modules, reload)}
          >
            <Icon name="plus" /> Add assets
          </button>
        </div>
      )}
      {data.may_add && first && data.module_one.items > 0 && (
        <div className={s.offer}>
          <div className={s['offer-head']}>
            <span className={s.grow}>
              <b>{`Already made some in ${first.name}?`}</b>
              <span className={s.muted + ' small'} style={{ display: 'block' }}>
                {`${first.name} has ${data.module_one.items} ${data.module_one.items === 1 ? 'file' : 'files'}. Pick the ones that should become assets.`}
              </span>
            </span>
            <button
              className="btn"
              onClick={() => void chooseFromModule(data.project.id, data.modules, first.id).then((n) => n && reload())}
            >
              <Icon name="grid" /> {`Choose from ${first.name}`}
            </button>
          </div>
          <div className={s.strip} aria-hidden="true">
            {data.module_one.covers.slice(0, 5).map((c) => (
              <span key={c.id}>
                <Thumb url={`/api/library/${c.id}/file`} kind={c.kind} />
              </span>
            ))}
            {data.module_one.items > 5 && <span>{`+${data.module_one.items - 5}`}</span>}
          </div>
          <span className={s.muted + ' small'}>
            <Icon name="check" /> {`They are copied. ${first.name} doesn't change.`}
          </span>
        </div>
      )}
    </div>
  );
}

/** One asset: its picture, its looks, its name, type and note, the modules it is used in; Save and Delete for those
 *  who may change it. Resolves true when it changed. */
function assetDialog(asset: Asset, data: Assets) {
  return openDialog<boolean>((close) => <AssetDetail asset={asset} data={data} close={close} />, {
    size: 'l',
    label: asset.name,
  }).then(Boolean);
}

function AssetDetail({
  asset,
  data,
  close,
}: {
  asset: Asset;
  data: Assets;
  close: (changed?: boolean | null) => void;
}) {
  const versions = [asset, ...asset.looks];
  const [shown, setShown] = useState(asset);
  const [name, setName] = useState(asset.name);
  const [type, setType] = useState(asset.type);
  const [note, setNote] = useState(asset.about);
  const [error, setError] = useState('');
  const edit = data.may_add;
  const save = async () => {
    try {
      await api('/api/kit/' + asset.id, { method: 'PUT', json: { name, type, about: note } });
      close(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const remove = async () => {
    const sure = await ask({
      title: `Delete “${asset.name}” from Assets?`,
      danger: true,
      confirm: 'Delete asset',
      message: 'The modules that use it keep their copies.',
    });
    if (!sure) return;
    try {
      for (const v of versions.slice().reverse()) await api('/api/kit/' + v.id, { method: 'DELETE' });
      close(true);
    } catch (e) {
      void tell((e as Error).message);
    }
  };
  const used = data.modules.filter((m) => asset.used_in.includes(m.id));
  return (
    <>
      <DialogHead title={asset.name} onClose={() => close()} />
      <div className={s.detail}>
        <div>
          <div className={s.big}>
            {shown.kind === 'audio' ? (
              <audio controls src={assetFile(shown.id)} />
            ) : (
              <Thumb url={assetFile(shown.id)} kind={shown.kind} name={shown.name} />
            )}
          </div>
          {versions.length > 1 && (
            <div className={s.lookstrip} role="group" aria-label="Looks">
              {versions.map((v, i) => (
                <button key={v.id} type="button" className={cx(v.id === shown.id && s.on)} onClick={() => setShown(v)}>
                  <span className={s.thumb}>
                    <Thumb url={assetFile(v.id)} kind={v.kind} />
                  </span>
                  <b>{`v${i + 1}`}</b> {v.variant || ago(v.created)}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className={s.fields}>
          <label className="field">
            <span className="label">Name</span>
            <input type="text" maxLength={60} value={name} disabled={!edit} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span className="label">Type</span>
            {edit ? (
              <TypeSelect value={type} onChange={setType} />
            ) : (
              <span>{KIT_TYPES.find((t) => t.id === type)?.label || type}</span>
            )}
          </label>
          <label className="field">
            <span className="label">Note</span>
            <textarea
              rows={4}
              maxLength={600}
              value={note}
              disabled={!edit}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <div className="small">
            <span className="label">
              {used.length ? `Used in ${usedIn(asset.used_in, data.modules)}` : 'Not used in a module yet'}
            </span>
            {/* a plain link: the dialog is drawn outside the page's router (the studio follows it: LinkClicks) */}
            {used.map((m) => {
              // the version each module's copy has: "has v2, Update offered" while the asset is newer (Release B)
              const copy = asset.copies?.find((c) => c.module === m.id);
              const has = copy
                ? `has v${copy.version}` + (copy.newer ? (copy.offered ? ', Update offered' : ', kept') : '')
                : '';
              return (
                <a
                  key={m.id}
                  className={s.usedrow}
                  href={placePath('/canvas', m, data.project.ref)}
                  onClick={() => close()}
                >
                  <b>{m.name}</b>
                  {has && <span className={s.muted}>{` · ${has}`}</span>}
                  <Icon name="arrowright" />
                </a>
              );
            })}
          </div>
          <span
            className={s.muted + ' small'}
          >{`Added ${new Date(asset.created * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })}`}</span>
          <p className="error notice">{error}</p>
        </div>
      </div>
      <div className={css('dialog-buttons')}>
        {edit && (
          <button className="btn quiet danger" onClick={() => void remove()}>
            <Icon name="trash" /> Delete
          </button>
        )}
        <span style={{ flex: 1 }} />
        <button className="btn" onClick={() => close()}>
          {edit ? 'Cancel' : 'Close'}
        </button>
        {edit && (
          <button className="btn primary" onClick={() => void save()}>
            Save
          </button>
        )}
      </div>
    </>
  );
}

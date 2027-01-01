import { DirectorBar, DirectorPanel, TaskInfo, useDirector } from './Director';
import ds from './Director.module.css';
// A project's page: on the left its cover, its analytics, its details and what can be done with it; on the right its
// modules. A module is a canvas of its own, with its own agent tabs, inside the project; the project's own canvas is
// the first one, "Main". The page is /project/<project's id>; opening a module goes to its canvas.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, type KeyboardEvent, type MouseEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { approvedInIt } from '../../../common/media/approval';
import { ask, tell } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { Spill } from '../../../common/components/Spill';
import { Still } from '../../../common/components/Still';
import { ago, initials, tabTitle } from '../../../common/format';
import { projectDialog } from '../../features/projects/projectDialog';
import { movedToBin } from '../../features/trash/undoNote';
import { RequestBadge } from '../../features/share/RequestBadge';
import { shareDialog } from '../../features/share/shareDialog';
import { useCrumbs } from '../../layout/crumbs';
import { OlderNotice } from '../../orgDialogs';
import { placePath, usePlaceId } from '../../place';
import { useUser } from '../../session';
import s from '../projects/projects.module.css';
import mt from '../../../common/components/MediaTile.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from '../../../common/components/Shared4.module.css';
import css4 from '../Shared.module.css';
import css5 from './ProjectPage.module.css';
import css6 from '../projects/ProjectsPage.module.css';
import css7 from '../projects/projects.module.css';
import { userPrefs } from '../../userPrefs';
import { EmptyState, ErrorBanner, Loading, Skeleton } from '../../../common/components/States';
import { LimitBar, type Limits } from '../../features/credits/limits';
import { Segmented } from '../../../common/components/Segmented';
import { AssetsSection, useProjectAssets } from '../../features/assets/AssetsSection';
const css = classesOf(css0, css1, css2, css3, css4, css5, css6, css7);
const limitDialogs = () => import('../../features/credits/limitDialog');

// What the user's role in the project lets them do (the server checks it too: sharing.py).
const RANK: Record<string, number> = { viewer: 1, creator: 2, manager: 3, owner: 4 };
export const may = (role: string | null | undefined, need: string) => RANK[role || 'owner'] >= RANK[need];

// A module with nothing in it yet gets a colour of its own, from its number, instead of an empty frame: one of the
// six --module-tint-* gradients of the tokens.
const TINTS = 6;
const tint = (number: number) => `var(--module-tint-${(number % TINTS) + 1})`;

type Member = { user_id: number; name: string; email: string; role: string };
type Module = {
  id: number;
  ref: string;
  name: string;
  main?: boolean;
  items: number;
  approved?: number; // approved items in it, its modules' too for the project (Task 57)
  created: number;
  updated?: number;
  cover_id?: number | null;
  cover_kind?: string;
};
type Detail = {
  project: Module & {
    role: string;
    members: Member[];
    parent_ref?: string | null;
    requests?: number;
    older?: boolean;
    org?: { ref: string; name: string } | null;
  };
  modules: Module[];
  /** the credit limits (Task 14), for those who can make things here; null for a guest */
  limits?: Limits | null;
};

export default function ProjectPage() {
  const id = usePlaceId() || Number(new URLSearchParams(location.search).get('id')) || 0;
  const navigate = useNavigate();
  const client = useQueryClient();
  const user = useUser();
  // A film started on Home (Task 25): its brief, for the Scene Director to be given once (startFilm.ts)
  const here = useLocation();
  const handed = (here.state as { director?: unknown } | null)?.director;
  const brief = typeof handed === 'string' ? handed : undefined;
  const [docs, showDocs] = useState(false);
  const [typed, setTyped] = useState('');
  const [deleting, setDeleting] = useState(false); // while it is being deleted it is not asked for again
  const detail = useQuery({
    queryKey: ['library', 'project', id],
    queryFn: () => api<Detail>('/api/projects/' + id),
    enabled: !deleting,
  });
  const data = detail.data;
  const enabled = data?.project.role === 'owner';
  const director = useDirector(data?.project.id || 0, enabled);
  const documents = useQuery({
    queryKey: ['library', 'project', id, 'director-docs'],
    enabled: docs && enabled,
    queryFn: () =>
      api<{ items: { id: number; name: string }[] }>(
        '/api/library?project=' + data?.project.id + '&modules=1&kind=text',
      ),
  });
  const reload = () => void client.invalidateQueries({ queryKey: ['library', 'project', id] });
  // The project's Assets (Task 30): a place of its own, apart from the modules (features/assets)
  const assetsFound = useProjectAssets(data?.project.id || 0);
  const assetCount = assetsFound.data?.entries.length;

  useCrumbs(data ? [{ label: 'Projects', href: '/projects' }, { label: data.project.name }] : null);
  useEffect(() => {
    if (!data) return;
    tabTitle(data.project.name);
    // a module's address, or an old one, shows the project's id
    const path = placePath('/project', data.project);
    if (path !== location.pathname) history.replaceState(history.state, '', path + location.search);
  }, [data]);

  if (detail.isError) {
    return (
      <div className={css('empty')}>
        <ErrorBanner error={detail.error} onRetry={() => void detail.refetch()} />
        <Link className="btn" to="/projects">
          All projects
        </Link>
      </div>
    );
  }
  if (!data)
    return (
      <>
        <Spill />
        <div className={css('media-grid')}>
          <Skeleton count={6} />
        </div>
      </>
    );
  const p = data.project;
  const modules = data.modules.length - 1; // the extra modules: the first is the project's own canvas
  // the count shown counts the main canvas too, as All projects does
  const moduleCount = data.modules.length;
  const limits = data.limits ?? null;
  const setLimit = (m: Module) =>
    void limitDialogs()
      .then((d) => {
        const bar = limits?.modules[String(m.id)];
        return d.setLimitDialog(p.id, [{ id: m.id, name: m.name, used: bar?.used ?? 0, limit: bar?.limit ?? null }]);
      })
      .then((done) => done && reload());
  const words = typed.trim().toLowerCase();
  const shown = data.modules
    .map((m, i) => [m, i] as const)
    .filter(([m]) => !words || m.name.toLowerCase().includes(words));

  // A module opens on its canvas; the project's own canvas is "Main".
  const open = (module: Module, query = '') => {
    userPrefs.setStudio({ project: module.id });
    void navigate(placePath('/canvas', module, p.ref) + query);
  };
  const addModule = async () => {
    const made = await projectDialog({ parent: p, count: data.modules.length });
    if (made) open(made as Module);
  };
  const share = async () => {
    if (
      await shareDialog({
        projectId: p.id,
        projectName: p.name,
        me: user.id,
        admin: user.role === 'admin',
        publicUrl: user.public_url,
      })
    )
      reload();
  };
  const act = (fn: () => void) => (e: MouseEvent) => {
    e.stopPropagation();
    fn();
  };
  const fact = (label: string, value: string) => (
    <div className={s['proj-fact']}>
      <span>{label}</span>
      <b>{value}</b>
    </div>
  );

  return (
    <>
      {!enabled && <Spill id={p.cover_id} kind={p.cover_kind} />}
      <div
        className={
          s['proj-page'] + (enabled ? ' ' + ds.studio : '') + (enabled && director.open ? ' ' + ds.layout : '')
        }
      >
        <aside className={s['proj-side']}>
          {/* an older project (no organization) opens, but makes nothing until its owner moves it */}
          {p.older && <OlderNotice project={p} mayMove={p.role === 'owner'} />}
          <div className={s['proj-cover']}>
            {p.cover_id ? (
              <Still url={`/api/library/${p.cover_id}/file`} kind={p.cover_kind || 'image'} name={p.name} />
            ) : (
              <span>{initials(p.name)}</span>
            )}
            <div className={s['proj-title']}>
              <h1>{p.name}</h1>
              <span>
                {[
                  `${moduleCount} ${moduleCount === 1 ? 'module' : 'modules'}`,
                  assetCount ? `${assetCount} ${assetCount === 1 ? 'asset' : 'assets'}` : '',
                  `${p.items} items`,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </span>
            </div>
          </div>
          <Link className={s['proj-analytics'] + ' ' + ds.analytics} to={placePath('/analytics', p)}>
            <span className={s['proj-analytics-icon']}>
              <Icon name="bars" />
            </span>
            <span className="grow">
              <b>View analytics</b>
              <span className="muted small">Spend, generations, modules, assets</span>
            </span>
            <span className={s['proj-arrow']} aria-hidden="true">
              <Icon name="arrowright" />
            </span>
          </Link>
          <div className={s['proj-facts']}>
            {fact(
              'Created',
              new Date(p.created * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' }),
            )}
            {fact('Last updated', p.updated ? ago(p.updated) : 'Nothing made yet')}
            {fact('Modules', String(moduleCount))}
            {fact('Assets', String(assetCount ?? '–'))}
          </div>
          {/* Who is in the project: its owner first, then the people it is shared with, and Add for a manager or the owner. */}
          <div className={s['proj-owner']}>
            <div className={'row ' + s['proj-members-head']}>
              <span className="muted small grow">{`Members · ${p.members.length}`}</span>
              <button
                className="btn small quiet"
                onClick={() => void share()}
                title={may(p.role, 'manager') ? 'Add people to this project' : 'See who is in this project'}
              >
                <Icon name="people" />
                {may(p.role, 'manager') ? 'Add' : 'View'}
                <RequestBadge count={p.requests} />
              </button>
            </div>
            {p.members.slice(0, 6).map((m) => (
              <div key={m.user_id} className={s['proj-person']}>
                <span className={css('avatar')}>{initials(m.name || m.email)}</span>
                <span className="grow">
                  <b>{m.name + (m.user_id === user.id ? ' (you)' : '')}</b>
                  <span className="muted small">{m.email}</span>
                </span>
                <span className={css('owner-tag' + (m.role === 'owner' ? '' : ' member'))}>
                  {m.role[0].toUpperCase() + m.role.slice(1)}
                </span>
              </div>
            ))}
            {p.members.length > 6 && (
              <button className="btn small quiet" onClick={() => void share()}>
                {`and ${p.members.length - 6} more`}
              </button>
            )}
          </div>
          <div className={s['proj-side-actions']}>
            {may(p.role, 'manager') && (
              <button
                className="btn block"
                onClick={() => void projectDialog({ project: p }).then((ok) => ok && reload())}
              >
                <Icon name="pencil" />
                Edit details
              </button>
            )}
            {limits?.may_set && (
              <button
                className="btn block"
                onClick={() =>
                  void limitDialogs()
                    .then((d) => d.projectLimitsDialog(p.id, limits.project))
                    .then((done) => done && reload())
                }
              >
                <Icon name="bars" />
                Credit limits
              </button>
            )}
            {may(p.role, 'owner') && (
              <button
                className="btn block"
                onClick={(e) => {
                  e.currentTarget.disabled = true;
                  api<Module>(`/api/projects/${p.id}/duplicate`, { method: 'POST' }).then(
                    (copy) => navigate(placePath('/project', copy)),
                    (err: Error) => tell(err.message),
                  );
                }}
              >
                <Icon name="frame" />
                Duplicate project
              </button>
            )}
            {may(p.role, 'owner') && (
              <button
                className="btn block quiet danger"
                onClick={() =>
                  void ask({
                    title: `Delete "${p.name}"?`,
                    danger: true,
                    confirm: 'Delete project',
                    message: `Its main canvas${modules ? `, its ${modules} other ${modules === 1 ? 'module' : 'modules'}` : ''}, its ${p.items} items, its Assets and its NeuralCore go with it.${approvedInIt(p.approved)} You can restore it for 30 days from Recently deleted on All projects.`,
                  }).then(
                    (sure) =>
                      sure &&
                      (setDeleting(true),
                      void api('/api/projects/' + p.id, { method: 'DELETE' }).then(
                        () => {
                          void navigate('/projects');
                          client.removeQueries({ queryKey: ['library', 'project', id] });
                          movedToBin({
                            projects: [p.id],
                            done: () => void client.invalidateQueries({ queryKey: ['projects'] }),
                          });
                        },
                        (e: Error) => {
                          setDeleting(false);
                          return tell(e.message);
                        },
                      )),
                  )
                }
              >
                <Icon name="trash" />
                Delete project
              </button>
            )}
          </div>
        </aside>
        <div className={s['proj-main']}>
          <section className={s['proj-section']}>
            {enabled && (
              <div className={ds.toolbar}>
                <Segmented
                  choices={[
                    {
                      id: 'modules',
                      label: (
                        <>
                          <Icon name="grid" /> Overview
                        </>
                      ),
                    },
                    {
                      id: 'docs',
                      label: (
                        <>
                          <Icon name="book" /> Docs
                        </>
                      ),
                    },
                  ]}
                  current={docs ? 'docs' : 'modules'}
                  onPick={(id) => showDocs(id === 'docs')}
                />
                {!director.open && (
                  <button className="btn small" onClick={() => director.setOpen(true)}>
                    <Icon name="gem" /> Scene Director
                  </button>
                )}
              </div>
            )}
            {enabled && director.run && <DirectorBar d={director} />}
            {enabled && docs ? (
              <>
                <div className={ds.heading}>
                  <h2>Project documents</h2>
                </div>
                {documents.isError ? (
                  <ErrorBanner error={documents.error} onRetry={() => void documents.refetch()} />
                ) : documents.isLoading ? (
                  <Loading />
                ) : documents.data?.items.length ? (
                  documents.data.items.map((file) => (
                    <a className={ds.doc} key={file.id} href={'/api/library/' + file.id + '/file'} download>
                      <Icon name="book" /> {file.name} <Icon name="download" />
                    </a>
                  ))
                ) : (
                  <p className="muted">No documents yet. Add a script in Assets.</p>
                )}
              </>
            ) : (
              <>
                <AssetsSection project={p.id} projectRef={p.ref} />
                <div className={css('section-head')}>
                  <h2>Modules</h2>
                  <span style={{ flex: 1 }} />
                  <input
                    type="text"
                    className={s['proj-search']}
                    placeholder="Search modules…"
                    aria-label="Search modules"
                    value={typed}
                    onChange={(e) => setTyped(e.target.value)}
                  />
                  {/* a viewer only looks */}
                  <button
                    className={'btn primary add-module' + (may(p.role, 'creator') ? '' : ' hidden')}
                    onClick={() => void addModule()}
                  >
                    <Icon name="plus" />
                    Add module
                  </button>
                </div>
                <div className={s['pcard-grid'] + ' ' + s['proj-modules'] + ' ' + ds.modules}>
                  {shown.length ? (
                    shown.map(([m, number]) => (
                      <div key={m.id} className={s.pcard + ' ' + mt.host + ' ' + ds.tile} onClick={() => open(m)}>
                        {/* the cover is the card's button; Rename and Delete sit beside it, not in it */}
                        <div
                          className={s['pcard-cover'] + ' ' + mt.tile + ' ' + ds.thumb}
                          role="button"
                          tabIndex={0}
                          aria-label={'Open ' + m.name}
                          onKeyDown={(e: KeyboardEvent) =>
                            (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), open(m))
                          }
                        >
                          {m.cover_id ? (
                            <Still
                              url={`/api/library/${m.cover_id}/file`}
                              kind={m.cover_kind || 'image'}
                              name={m.name}
                            />
                          ) : (
                            <span
                              className={s['proj-tint']}
                              data-label={m.main ? 'MAIN' : 'M ' + String(number).padStart(2, '0')}
                              style={{ background: tint(number) }}
                            />
                          )}
                          {m.main && <span className={s['proj-badge']} data-label="Main" />}
                        </div>
                        <div className={s['pcard-info'] + ' ' + ds.meta}>
                          <b className={mt.title} title={m.name}>
                            {m.name}
                          </b>
                          <span className="muted small">{`${m.items === 1 ? '1 item' : `${m.items} items`} · ${ago(m.updated || m.created)}`}</span>
                          {limits?.modules[String(m.id)]?.limit != null && (
                            <LimitBar bar={limits.modules[String(m.id)]} label={`Credit limit of ${m.name}`} />
                          )}
                        </div>
                        {enabled && <TaskInfo d={director} id={m.id} />}
                        {(may(p.role, 'manager') || limits?.may_set) && (
                          <div className={s['pcard-actions']}>
                            {limits?.may_set && (
                              <button
                                className={mt.over}
                                title="Set credit limit"
                                aria-label={'Set credit limit of ' + m.name}
                                onClick={act(() => setLimit(m))}
                              >
                                <Icon name="bars" />
                              </button>
                            )}
                            {may(p.role, 'manager') && (
                              <button
                                className={mt.over}
                                title="Rename"
                                aria-label={'Rename ' + m.name}
                                onClick={act(
                                  () =>
                                    void projectDialog({ project: m, module: true, canvas: m.main }).then(
                                      (ok) => ok && reload(),
                                    ),
                                )}
                              >
                                <Icon name="pencil" />
                              </button>
                            )}
                            {!m.main && may(p.role, 'manager') && (
                              <button
                                className={mt.over}
                                title="Delete"
                                aria-label={'Delete ' + m.name}
                                onClick={act(
                                  () =>
                                    void ask({
                                      title: `Delete "${m.name}"?`,
                                      danger: true,
                                      confirm: 'Delete module',
                                      message: `Its ${m.items} ${m.items === 1 ? 'item goes' : 'items go'} with it, with its canvas and agent tabs.${approvedInIt(m.approved)} You can restore it for 30 days from Recently deleted on All projects.`,
                                    }).then(
                                      (sure) =>
                                        sure &&
                                        void api('/api/projects/' + m.id, { method: 'DELETE' }).then(
                                          () => (reload(), movedToBin({ projects: [m.id], done: reload })),
                                          (e: Error) => tell(e.message),
                                        ),
                                    ),
                                )}
                              >
                                <Icon name="trash" />
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    ))
                  ) : (
                    <EmptyState wide icon="search">
                      No module matches.
                    </EmptyState>
                  )}
                </div>
              </>
            )}
          </section>
        </div>
        {enabled && (
          <DirectorPanel
            key={p.id}
            d={director}
            brief={brief}
            // taken: out of the address's state, so a reload or Back does not send it again
            onHanded={() => void navigate(location.pathname + location.search, { replace: true, state: null })}
            onOpen={(id, query) => {
              if (id === p.id) {
                // Task 53: a line about the Main canvas
                userPrefs.setStudio({ project: p.id });
                return void navigate(placePath('/canvas', p) + (query || ''));
              }
              const module = data.modules.find((x) => x.id === id);
              if (module) open(module, query);
            }}
          />
        )}
      </div>
    </>
  );
}

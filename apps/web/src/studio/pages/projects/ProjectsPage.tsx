// The All projects page: every project as a card with its newest item as the thumbnail. Opening one goes to its page.

import { useQueryClient } from '@tanstack/react-query';
import { useState, type KeyboardEvent, type MouseEvent } from 'react';
import { useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { ask, tell } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { Spill } from '../../../common/components/Spill';
import { Still } from '../../../common/components/Still';
import { ago } from '../../../common/format';
import { EmptyCover } from '../../features/projects/ProjectCover';
import { projectDialog } from '../../features/projects/projectDialog';
import { inShown, useCurrentOrg } from '../../orgs';
import { placePath } from '../../place';
import { useProjects } from '../library/LibraryPage';
import { Welcome } from '../home/Welcome';
import s from './projects.module.css';
import mt from '../../../common/components/MediaTile.module.css';
import { classesOf, cx } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared4.module.css';
import css2 from './ProjectsPage.module.css';
import css3 from './projects.module.css';
import { userPrefs } from '../../userPrefs';
import { EmptyState, ErrorBanner, Skeleton } from '../../../common/components/States';
const css = classesOf(css0, css1, css2, css3);

type Project = NonNullable<ReturnType<typeof useProjects>['data']>[number] & {
  owner_name?: string | null;
  role: string;
  members?: number;
  modules?: number;
};

/** The newest item is the thumbnail. A project with nothing in it yet: a frame mark on a colour from its name (I7). */
export function Cover({ p }: { p: { cover_id?: number | null; cover_kind?: string; name: string } }) {
  return p.cover_id ? (
    <Still url={`/api/library/${p.cover_id}/file`} kind={p.cover_kind || 'image'} name={p.name} />
  ) : (
    <EmptyCover name={p.name} />
  );
}

export default function ProjectsPage() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const query = useProjects();
  const shownOrg = useCurrentOrg();
  const [typed, setTyped] = useState('');
  const words = typed.trim().toLowerCase();
  // the organization shown now (or the older projects): only a view, the server decides what each may open
  const projects = ((query.data ?? []) as Project[])
    .filter((p) => !p.parent_id && inShown(p, shownOrg))
    .sort((a, b) => (b.updated || b.created) - (a.updated || a.created));
  const lit = projects.find((p) => p.cover_id && p.cover_kind !== 'audio'); // the cover of the one worked on last
  const reload = () => void client.invalidateQueries({ queryKey: ['projects'] });

  // A project opens on its page (its kit and its modules); "Open all work" opens the canvas of everything.
  const open = (p: Project | null) => {
    if (p) return void navigate(placePath('/project', p));
    userPrefs.setStudio({ project: null });
    void navigate('/canvas');
  };
  // In an organization, work started outside a project goes into the person's Quick creations there (made on first use)
  const quick = async () => {
    if (!shownOrg.current) return;
    try {
      const made = await api<Project>(`/api/orgs/${shownOrg.current.ref}/quick`, { method: 'POST' });
      void navigate(placePath('/canvas', made));
    } catch (e) {
      void tell((e as Error).message);
    }
  };
  const create = async () => {
    const made = await projectDialog();
    if (made) open(made as Project); // a new project opens straight away
  };
  const rename = async (p: Project) => {
    if (await projectDialog({ project: p })) reload();
  };
  const remove = async (p: Project) => {
    const sure = await ask({
      title: `Delete "${p.name}"?`,
      danger: true,
      confirm: 'Delete project',
      message: `Its ${p.items} items, its modules and its NeuralCore are deleted with it, for good. This can't be undone.`,
    });
    if (sure) await api('/api/projects/' + p.id, { method: 'DELETE' }).then(reload, (e: Error) => tell(e.message));
  };
  const act = (fn: () => void) => (e: MouseEvent) => {
    e.stopPropagation(); // a button on a card must not also open the card
    fn();
  };

  // in no organization and nothing from before: Welcome, as on Home (Task 25)
  if (shownOrg.none && !shownOrg.older) return <Welcome />;
  let body;
  if (shownOrg.error) body = <ErrorBanner error={shownOrg.error} onRetry={shownOrg.retry} />;
  else if (query.isError) body = <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />;
  else if (!query.data)
    body = (
      <div className={s['pcard-grid']}>
        <Skeleton count={6} />
      </div>
    );
  else if (!projects.length && shownOrg.isOlder) body = <EmptyState icon="folder">No older projects.</EmptyState>;
  else if (!projects.length) {
    body = (
      <EmptyState
        icon="folder"
        className={css('first')}
        action={
          <button className="btn primary" onClick={() => void create()}>
            New project
          </button>
        }
      >
        <h2>Create your first project</h2>
        <p>A project keeps the shots and the canvas of one piece of work together.</p>
      </EmptyState>
    );
  } else {
    const shown = projects.filter((p) => p.name.toLowerCase().includes(words));
    body = shown.length ? (
      <div className={s['pcard-grid']}>
        {shown.map((p) => (
          <div key={p.id} className={cx(s.pcard, mt.host)} onClick={() => open(p)}>
            <div
              className={cx(s['pcard-cover'], mt.tile)}
              role="button"
              tabIndex={0}
              aria-label={'Open ' + p.name}
              onKeyDown={(e: KeyboardEvent) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), open(p))}
            >
              <Cover p={p} />
              {p.owner_name ? (
                <span
                  className={css(s['proj-badge'] + ' shared')}
                  title={`${p.owner_name}'s project, shared with you as ${p.role}`}
                  aria-hidden="true"
                >
                  <Icon name="people" />
                  Shared
                </span>
              ) : p.members ? (
                <span
                  className={css(s['proj-badge'] + ' shared')}
                  title={`Shared with ${p.members} ${p.members === 1 ? 'person' : 'people'}`}
                  aria-hidden="true"
                >
                  <Icon name="people" />
                  {String(p.members + 1)}
                </span>
              ) : null}
            </div>
            <div className={s['pcard-info']}>
              <b className={mt.title} title={p.name}>
                {p.name}
              </b>
              {p.older && <span className="muted small">Older project · move it to keep creating</span>}
              {p.owner_name && (
                <span className="muted small">{`${p.owner_name}'s · ${p.role[0].toUpperCase() + p.role.slice(1)}`}</span>
              )}
              <span>
                {[p.modules ? `${p.modules + 1} modules` : '', p.items === 1 ? '1 item' : `${p.items} items`]
                  .filter(Boolean)
                  .join(' · ')}
              </span>
              <span className="muted small">{ago(p.updated || p.created)}</span>
            </div>
            {/* Rename for its owner or a manager; Delete for its owner only (the server says the same: sharing.py). */}
            {(p.role === 'owner' || p.role === 'manager') && (
              <div className={s['pcard-actions']}>
                <button
                  className={mt.over}
                  title="Rename"
                  aria-label={'Rename ' + p.name}
                  onClick={act(() => void rename(p))}
                >
                  <Icon name="pencil" />
                </button>
                {p.role === 'owner' && (
                  <button
                    className={mt.over}
                    title="Delete"
                    aria-label={'Delete ' + p.name}
                    onClick={act(() => void remove(p))}
                  >
                    <Icon name="trash" />
                  </button>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    ) : (
      <EmptyState icon="search">{`No project matches "${words}".`}</EmptyState>
    );
  }

  return (
    <>
      <Spill id={lit?.cover_id} kind={lit?.cover_kind} />
      {shownOrg.none && shownOrg.older && <Welcome inline />}
      <div className={css('page-head')}>
        <h1>{shownOrg.isOlder ? 'Older projects' : shownOrg.current ? shownOrg.current.name : 'All projects'}</h1>
        <div className={'row' + (projects.length ? '' : ' hidden')}>
          <input
            type="text"
            style={{ width: 240, maxWidth: '100%', height: 34 }}
            placeholder="Search projects"
            aria-label="Search projects"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
          {shownOrg.isOlder ? (
            <button
              className="btn"
              title="What you made before organizations, in no project"
              onClick={() => open(null)}
            >
              Open older work
            </button>
          ) : (
            <>
              <button
                className="btn"
                title="Work started outside a project, in this organization"
                onClick={() => void quick()}
              >
                Quick creations
              </button>
              <button className="btn primary" onClick={() => void create()}>
                New project
              </button>
            </>
          )}
        </div>
      </div>
      <div>{body}</div>
    </>
  );
}

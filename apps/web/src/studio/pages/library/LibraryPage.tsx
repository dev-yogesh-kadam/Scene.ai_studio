// The Library page: everything the user has made, with search. Four views: All (every item), Projects (a folder for
// each project, opened to its items), Not in a project (items that belong to none) and Recently deleted (Task 55).
// Task 48: only the rows near the view are drawn (VirtualGrid); the cards come in three sizes (the person's choice,
// kept with their Studio preferences); the view, its filter and words, where each list was and the card with the focus
// are kept for this place in the tab's history, so Back from Create or a project lands where one was.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import type { ProjectRow } from '@scene/shared/types/api';
import { api } from '../../../common/api';
import { approvedInIt } from '../../../common/media/approval';
import { ask, askText, tell } from '../../../common/components/Dialog';
import { Segmented } from '../../../common/components/Segmented';
import { Still } from '../../../common/components/Still';
import { EmptyState, ErrorBanner, Skeleton } from '../../../common/components/States';
import { ago, initials } from '../../../common/format';
import { MediaCard } from '../../features/media/MediaCard';
import { RecentlyDeleted } from '../../features/trash/RecentlyDeleted';
import { movedToBin } from '../../features/trash/undoNote';
import { useLibraryPages } from '../../features/media/useLibraryPages';
import { VirtualGrid, type Spot } from '../../features/media/VirtualGrid';
import { tabPrefs } from '../../../common/prefs';
import { userPrefs, useUserPrefs } from '../../userPrefs';
import type { LibrarySize } from '@scene/shared/api/preferences';
import { OLDER, inShown, mayCreate, useCurrentOrg, visitingRef } from '../../orgs';
import { classesOf } from '../../../common/cx';
import mt from '../../../common/components/MediaTile.module.css';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../../../common/components/Shared4.module.css';
import css3 from '../Shared.module.css';
import css4 from '../projects/ProjectsPage.module.css';
import own from './LibraryPage.module.css';
import { Icon } from '../../../common/components/Icon/Icon';
const css = classesOf(css0, css1, css2, css3, css4);

type Project = ProjectRow & {
  items: number;
  updated?: number;
  cover_id?: number | null;
  cover_kind?: string;
  parent_name?: string | null;
};

const VIEWS = [
  { id: 'all', label: 'All work' },
  { id: 'projects', label: 'Projects' },
  { id: 'none', label: 'Not in a project' },
  { id: 'deleted', label: 'Recently deleted' },
] as const;
type View = (typeof VIEWS)[number]['id'];
const KINDS = [
  { id: '', label: 'All types' },
  { id: 'video', label: 'Videos' },
  { id: 'image', label: 'Images' },
  { id: 'audio', label: 'Audio' },
];
const SIZES: { id: LibrarySize; label: string }[] = [
  { id: 'compact', label: 'Compact' },
  { id: 'normal', label: 'Normal' },
  { id: 'large', label: 'Large' },
];
const SIZE_CLASS: Record<LibrarySize, string> = { compact: own.compact, normal: '', large: own.large };

/** Where the Library was, for one place in the tab's history (location.key): what Back comes back to. */
type Place = {
  tab?: View;
  open?: number | null;
  kind?: string;
  typed?: string;
  spots?: Record<string, Spot | null>; // each list seen (by its filter): the card on top of the view
  focus?: number | null; // the card that had the focus
};
const PLACES = 'scene.library.places';
const PLACES_KEPT = 12;
function readPlaces(): Record<string, Place> {
  try {
    const found = JSON.parse(tabPrefs.get(PLACES, '{}')) as unknown;
    return found && typeof found === 'object' ? (found as Record<string, Place>) : {};
  } catch {
    return {};
  }
}
function keepPlace(key: string, place: Place) {
  const all = readPlaces();
  delete all[key];
  const kept = Object.entries({ ...all, [key]: place }).slice(-PLACES_KEPT);
  tabPrefs.set(PLACES, JSON.stringify(Object.fromEntries(kept)));
}

export const useProjects = () =>
  useQuery({
    queryKey: ['projects'],
    queryFn: () =>
      api<{ projects: Project[] }>(
        '/api/projects' + (visitingRef() ? '?org=' + encodeURIComponent(visitingRef()) : ''),
      ).then((a) => a.projects),
  });

export default function LibraryPage() {
  const client = useQueryClient();
  const placeKey = useLocation().key;
  const [kept] = useState(() => readPlaces()[placeKey] ?? {});
  const [tab, setTab] = useState<View>(kept.tab ?? 'all');
  const [openId, setOpenId] = useState<number | null>(kept.open ?? null); // the project opened from the Projects view
  const [kind, setKind] = useState(kept.kind ?? '');
  const [typed, setTyped] = useState(kept.typed ?? '');
  const [q, setQ] = useState(kept.typed ?? '');
  const spots = useRef<Record<string, Spot | null>>({ ...kept.spots });
  const focus = useRef<number | null>(kept.focus ?? null);
  const firstGrid = useRef(true); // the focus goes back only to the list shown when the page is come back to
  const size = useUserPrefs().studio.library_size ?? 'normal';
  const projectsQuery = useProjects();
  const shownOrg = useCurrentOrg();
  // the organization shown now, or the older projects: only a view (the server decides what each may open)
  const projects = (projectsQuery.data ?? []).filter((p) => inShown(p, shownOrg));
  const orgFilter = shownOrg.isOlder ? OLDER : (shownOrg.current?.ref ?? '');
  const open = openId != null ? (projects.find((p) => p.id === openId) ?? null) : null; // renamed, counted again, or deleted

  useEffect(() => {
    const timer = setTimeout(() => setQ(typed), 250);
    return () => clearTimeout(timer);
  }, [typed]);

  const project = tab === 'none' ? ('none' as const) : tab === 'projects' && open ? open.id : undefined;
  const folders = tab === 'projects' && !open;
  const deleted = tab === 'deleted';
  // an opened project shows its modules' items too
  const filter = { kind, q, project, modules: tab === 'projects' && !!open, org: orgFilter };
  const items = useLibraryPages(
    ['library', 'page', filter],
    filter,
    !folders && !deleted && !projectsQuery.isPending && !shownOrg.loading,
  );
  const listKey = JSON.stringify(filter);

  // Kept for Back as it changes: the view, the filter and words, where each list is, the focus.
  const save = useCallback(
    () => keepPlace(placeKey, { tab, open: openId, kind, typed, spots: spots.current, focus: focus.current }),
    [placeKey, tab, openId, kind, typed],
  );
  useEffect(save, [save]);
  const saveSoon = useRef(0);
  const saveNow = useRef(save);
  useEffect(() => {
    saveNow.current = save;
  }, [save]);
  // leaving the page before the place moved to was written: it is written now (Back comes back to it)
  useEffect(
    () => () => {
      if (!saveSoon.current) return;
      clearTimeout(saveSoon.current);
      saveNow.current();
    },
    [],
  );
  const onSpot = useCallback(
    (spot: Spot | null) => {
      spots.current = { ...spots.current, [listKey]: spot };
      clearTimeout(saveSoon.current);
      saveSoon.current = window.setTimeout(() => {
        saveSoon.current = 0;
        save();
      }, 150);
    },
    [listKey, save],
  );
  const onFocusItem = useCallback(
    (id: number) => {
      focus.current = id;
      save();
    },
    [save],
  );
  // a list shown again goes back to where it was; the focus too when the page itself is come back to
  const restore = () => ({ spot: spots.current[listKey] ?? null, focus: firstGrid.current ? focus.current : null });
  useEffect(() => {
    if (items.items) firstGrid.current = false;
  }, [items.items]);

  const changed = () => {
    void client.invalidateQueries({ queryKey: ['projects'] });
    void client.invalidateQueries({ queryKey: ['library'] });
    void client.invalidateQueries({ queryKey: ['trash'] });
  };
  const run = (action: () => Promise<unknown>) => action().then(changed, (e: Error) => tell(e.message));
  const pick = (id: View) => {
    setTab(id);
    setOpenId(null);
  };

  return (
    <>
      <div className={css('page-head')}>
        <h1>
          Library
          {shownOrg.current || shownOrg.isOlder ? (
            <span className="muted"> · {shownOrg.isOlder ? 'Older projects' : shownOrg.current?.name}</span>
          ) : null}
        </h1>
        <input
          type="text"
          placeholder="Search Library…"
          style={{ maxWidth: 260 }}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
      </div>
      <p className="muted" style={{ margin: '0 0 14px' }}>
        Everything you have made, in one place. Reuse what is here instead of rebuilding it.
      </p>
      <div className="row" style={{ marginBottom: 14, gap: 12, flexWrap: 'wrap' }}>
        <div>
          <Segmented choices={VIEWS} current={tab} onPick={pick} />
        </div>
        {/* What kind of item is shown applies to items, not to the folders of the Projects view. */}
        <div>{!folders && !deleted && <Segmented choices={KINDS} current={kind} onPick={setKind} />}</div>
        <span style={{ flex: 1 }} />
        {!folders && !deleted && (
          <div role="group" aria-label="Card size">
            <Segmented choices={SIZES} current={size} onPick={(id) => userPrefs.setStudio({ library_size: id })} />
          </div>
        )}
      </div>
      <div className="row" style={{ marginBottom: 16 }}>
        {tab === 'projects' && open ? (
          <>
            <button className="btn small quiet" onClick={() => setOpenId(null)}>
              <Icon name="arrowleft" /> Projects
            </button>
            <b>{open.name}</b>
            <span className={css('slate-text')}>{open.items === 1 ? '1 item' : `${open.items} items`}</span>
            <span style={{ flex: 1 }} />
            <button
              className="btn small"
              onClick={() =>
                void askText({ title: 'Project name', value: open.name, confirm: 'Rename' }).then(
                  (name) => name && void run(() => api('/api/projects/' + open.id, { method: 'PUT', json: { name } })),
                )
              }
            >
              Rename
            </button>
            <button
              className="btn small quiet danger"
              onClick={() =>
                void ask({
                  title: `Delete "${open.name}"?`,
                  danger: true,
                  confirm: 'Delete project',
                  message: `Its ${open.items} items, its modules and its NeuralCore go with it.${approvedInIt(open.approved)} You can restore it for 30 days from Recently deleted on All projects.`,
                }).then(
                  (sure) =>
                    sure &&
                    void run(async () => {
                      await api('/api/projects/' + open.id, { method: 'DELETE' });
                      setOpenId(null);
                      movedToBin({ projects: [open.id], done: changed });
                    }),
                )
              }
            >
              Delete project
            </button>
          </>
        ) : tab === 'projects' && shownOrg.current && !shownOrg.isOlder && mayCreate(shownOrg.current.role) ? (
          <button
            className="btn small"
            onClick={() =>
              void askText({ title: 'Name of the new project', confirm: 'Create' }).then(
                (name) =>
                  name &&
                  void run(() => api('/api/projects', { method: 'POST', json: { name, org: shownOrg.current?.ref } })),
              )
            }
          >
            New project
          </button>
        ) : null}
      </div>
      {deleted ? (
        <RecentlyDeleted show="items" />
      ) : folders ? (
        <Folders projects={projects} q={q} onOpen={(p) => setOpenId(p.id)} />
      ) : items.items?.length && !items.isError ? (
        <VirtualGrid
          key={listKey}
          className={css('media-grid') + (SIZE_CLASS[size] ? ' ' + SIZE_CLASS[size] : '')}
          role="feed"
          label="Library"
          items={items.items}
          total={items.hasNextPage ? null : items.items.length}
          more={items.hasNextPage}
          busy={items.isFetchingNextPage}
          onMore={() => void items.fetchNextPage()}
          restore={restore}
          onSpot={onSpot}
          onFocusItem={onFocusItem}
          render={(item, cell) => (
            <MediaCard
              key={item.id}
              item={item}
              cell={cell}
              manage
              projects={projectsQuery.data ?? []}
              onChanged={changed}
            />
          )}
        />
      ) : (
        <div className={css('media-grid') + (SIZE_CLASS[size] ? ' ' + SIZE_CLASS[size] : '')}>
          {items.isError ? (
            <ErrorBanner error={items.error} onRetry={() => void items.refetch()} wide />
          ) : !items.items ? (
            <Skeleton count={12} />
          ) : (
            <EmptyState wide icon={q || project || kind ? 'search' : 'image'}>
              {q || project || kind ? 'Nothing matches.' : 'Nothing here yet. Make something on the Create page.'}
            </EmptyState>
          )}
        </div>
      )}
    </>
  );
}

/** The folders of the Projects view: the newest item of a project is its cover. */
function Folders({ projects, q, onOpen }: { projects: Project[]; q: string; onOpen: (p: Project) => void }) {
  const words = q.trim().toLowerCase();
  const shown = projects.filter((p) => !p.parent_id && (!words || p.name.toLowerCase().includes(words)));
  return (
    <div className={css('project-grid')}>
      {shown.length ? (
        shown.map((p) => (
          <button key={p.id} className={css('project') + ' ' + mt.host} onClick={() => onOpen(p)}>
            <div className={css('project-cover') + ' ' + mt.tile}>
              {p.cover_id ? (
                <Still url={`/api/library/${p.cover_id}/file`} kind={p.cover_kind || 'image'} name={p.name} />
              ) : (
                initials(p.name)
              )}
            </div>
            <b className={mt.title}>{p.name}</b>
            <span className={css('slate-text')}>
              {[p.items === 1 ? '1 item' : `${p.items} items`, ago(p.updated || p.created)].join(' · ')}
            </span>
          </button>
        ))
      ) : (
        <EmptyState wide icon={words ? 'search' : 'folder'}>
          {words ? 'No project matches.' : 'No projects yet. Use New project.'}
        </EmptyState>
      )}
    </div>
  );
}

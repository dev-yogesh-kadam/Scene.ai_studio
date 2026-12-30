// The library drawer: everything the user has made or brought in, to bring onto this canvas. A click on work of
// another project moves it here; on work already here, opens it. It closes by itself when the canvas is pressed or Esc
// is pressed (CanvasPage); its tab and search words are the page's, so they are still there when it opens again.
// Esc in the search box clears the words first. Only the rows near the view are drawn (VirtualGrid, Task 48); where
// the list was is kept for each tab and search while the canvas is open, so the drawer opens again at the same place.

import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { moveItem } from '@scene/shared/api/canvas';
import { Segmented } from '../../../common/components/Segmented';
import { Still } from '../../../common/components/Still';
import { cx } from '../../../common/cx';
import type { Item } from '../../../common/media/item';
import { useLibraryPages } from '../../features/media/useLibraryPages';
import { VirtualGrid, type Spot } from '../../features/media/VirtualGrid';
import { canvasKeys } from './useCanvasLayout';
import s from './Shelf.module.css';
import { Loading } from '../../../common/components/States';
import { classesOf } from '../../../common/cx';
import css0 from './Shared.module.css';
import { Icon } from '../../../common/components/Icon/Icon';
const css = classesOf(css0);

const KINDS = [
  { id: '', label: 'All' },
  { id: 'image', label: 'Images' },
  { id: 'video', label: 'Videos' },
  { id: 'audio', label: 'Audio' },
];

/** Where each list of the drawer was (by tab and words), while the page is open. */
const spots = new Map<string, Spot | null>();

type Props = {
  project: number;
  kind: string; // the tab: '', image, video, audio
  q: string; // the search words
  onKind: (kind: string) => void;
  onQ: (q: string) => void;
  onClose: () => void;
  onOpen: (item: Item) => void;
  onMoved: (item: Item) => void; // it is on this canvas now: selected there
  note: (text: string, error?: boolean) => void;
};

export function Shelf({ project, kind, q, onKind, onQ, onClose, onOpen, onMoved, note }: Props) {
  const client = useQueryClient();
  const [typed, setTyped] = useState(q); // asked of the server a moment after the typing stops
  useEffect(() => {
    const timer = setTimeout(() => setTyped(q), 250);
    return () => clearTimeout(timer);
  }, [q]);
  // The server finds the words in the prompt too; the drawer searches names, so it keeps only those (and asks for
  // more pages while what it keeps does not reach the end of the drawer).
  const all = useLibraryPages(['library', 'shelf', kind, typed], { kind, q: typed });
  const failed = all.error?.message;
  useEffect(() => {
    if (failed) note(failed, true);
  }, [failed, note]);
  const box = useRef<HTMLDivElement>(null);
  const listKey = kind + '|' + typed;
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (all.items ?? []).filter(
    (i) => (!kind || i.kind === kind) && words.every((w) => i.name.toLowerCase().includes(w)),
  );
  // none of what came fits the words yet: the next page (the grid asks for it itself once it has cards)
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = all;
  const none = !!all.items && !shown.length;
  useEffect(() => {
    if (none && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [none, hasNextPage, isFetchingNextPage, fetchNextPage]);
  const bring = async (item: Item) => {
    try {
      await moveItem(item.id, project);
      await client.invalidateQueries({ queryKey: canvasKeys.items(project) });
      await client.invalidateQueries({ queryKey: ['library', 'shelf'] });
      onMoved(item);
      note(`${item.name} is on the canvas.`);
    } catch (e) {
      note((e as Error).message, true);
    }
  };
  return (
    <div className={css(cx('float', s['canvas-library']))} role="dialog" aria-label="Library">
      <div className={s['library-head']}>
        <b>Library</b>
        <span style={{ flex: 1 }} />
        {!!project && (
          <button
            type="button"
            className="btn small quiet"
            title="Copy one of the project's assets into this module's NeuralCore"
            onClick={() =>
              void import('../../features/assets/pick')
                .then(({ pickProjectAssets }) => pickProjectAssets({ module: project }))
                .then(
                  (picked) => {
                    if (!picked?.length) return;
                    void client.invalidateQueries({ queryKey: ['kit', project] });
                    note(
                      picked.length === 1
                        ? `${picked[0].name} is in this module's NeuralCore.`
                        : `${picked.length} assets are in this module's NeuralCore.`,
                    );
                  },
                  (e: Error) => note(e.message, true),
                )
            }
          >
            <Icon name="layers" /> Project assets
          </button>
        )}
        <Link className="btn small quiet" to="/library">
          Open page
        </Link>
        <button className="icon-btn" aria-label="Close the library" title="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <Segmented choices={KINDS} current={kind} onPick={onKind} className={s.kinds} />
      <input
        type="text"
        placeholder="Search by name"
        aria-label="Search the library"
        value={q}
        onChange={(e) => onQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Escape' || !q) return; // with no words, Esc closes the Library (CanvasPage)
          e.preventDefault();
          e.stopPropagation();
          onQ('');
        }}
      />
      <div className={s['library-grid']} ref={box}>
        {shown.length ? (
          <VirtualGrid
            key={listKey}
            className={s['library-cards']}
            role="list"
            label="Library items"
            items={shown}
            total={all.hasNextPage ? null : shown.length}
            more={all.hasNextPage}
            busy={all.isFetchingNextPage}
            onMore={() => void all.fetchNextPage()}
            scroller={box}
            restore={() => ({ spot: spots.get(listKey) ?? null })}
            onSpot={(spot) => spots.set(listKey, spot)}
            render={(item, cell) => {
              const here = !project || item.project_id === project;
              return (
                <div key={item.id} role="listitem" {...cell}>
                  <button
                    type="button"
                    className={cx(s['library-tile'], here && s.here)}
                    title={
                      here
                        ? 'Open it'
                        : `In ${item.project_name || 'no project'}. Click to move it to this project's canvas.`
                    }
                    onClick={() => (here ? onOpen(item) : void bring(item))}
                  >
                    <span className={s['library-thumb']}>
                      <Still
                        url={`/api/library/${item.id}/file`}
                        kind={item.kind}
                        name={item.name}
                        width={item.context?.width}
                        height={item.context?.height}
                      />
                    </span>
                    <span className={s['library-name']}>{item.name}</span>
                    <span className={s['library-where']}>
                      {here ? (project ? 'On this canvas' : item.project_name || 'No project') : '+ Add to canvas'}
                    </span>
                  </button>
                </div>
              );
            }}
          />
        ) : all.items && !all.hasNextPage ? (
          <p className="muted small">
            {all.items.length || kind || typed ? 'Nothing matches.' : 'Your library is empty.'}
          </p>
        ) : (
          <Loading />
        )}
      </div>
    </div>
  );
}

// The bar of the selection: for one frame, icon buttons Info (the viewer), Re-run, Share and Download, and a "more"
// menu with Reuse seed and Add to NeuralCore; a viewer gets Info, Share and Download; several frames, their count and
// Download. The More menu also sets the frames' state (Task 57: Ready for review, Request changes, Approve, Set to
// Draft), what the person's project role allows, for one frame or several; two pictures or two videos get Compare. When every selected frame was moved freely, "Put back in its place" too (a NeuralCore file alone gets
// only that). It is part of the canvas, drawn in the world layer with the frames (Board.tsx), so pan and zoom carry it
// and nothing places it by script: one place, directly under the selected frame's line of facts (BAR_GAP below it), and
// one size, as wide as the frame (FRAME) and BAR_H high in canvas units, at every zoom. Several frames: under the
// lowest one (the leftmost of the lowest). Every row keeps that room free below it (BAR_ROOM, arrange.ts), so it lies
// on no other shot; a freely moved frame's bar may lie over what was put there. Below BAR_MIN_ZOOM it isn't shown.

import { useSyncExternalStore } from 'react';
import { Icon, type IconName } from '../../../common/components/Icon/Icon';
import { popover, s as pop } from '../../../common/components/Popover';
import { cx } from '../../../common/cx';
import { seedOf, type Item } from '../../../common/media/item';
import { ACTION, choices, type State } from '../../../common/media/approval';
import { KIT } from '../../words';
import type { Camera } from './camera';
import { BAR_MIN_ZOOM, barBox, barFrame, type Key, type Spot } from './geometry';
import s from './Toolbar.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
import css1 from './Shared.module.css';
const css = classesOf(css0, css1);

type Props = {
  camera: Camera;
  chosen: Item[]; // the selected items that are drawn
  keys: Key[]; // every selected frame that is drawn: the items and NeuralCore files
  spots: Map<number | string, Spot>;
  project: number;
  hidden: boolean; // while frames are dragged
  readOnly?: boolean; // a viewer: Info, Share and Download only
  onOpen: (item: Item) => void;
  onRerun: (item: Item) => void;
  onReuseSeed: (item: Item) => void;
  onDownload: (items: Item[]) => void;
  onKeep: (item: Item) => void;
  onShare: (item: Item) => void;
  onPutBack?: () => void; // not for a viewer
  role?: string; // the person's role in the project: which states the More menu offers (Task 57)
  onState?: (items: Item[], state: State) => void;
  onCompare?: (pair: [Item, Item]) => void;
};

const STATE_ICON: Record<State, IconName> = { draft: 'back', review: 'eye', changes: 'pencil', approved: 'check' };

/** Two pictures or two videos: what Compare shows side by side. */
export const comparable = (chosen: Item[]): chosen is [Item, Item] =>
  chosen.length === 2 &&
  chosen[0].kind === chosen[1].kind &&
  (chosen[0].kind === 'image' || chosen[0].kind === 'video');

const made = (item: Item) => !/^(edit|upload)\//.test(item.workflow);

function Tool({ icon, label, title, onClick }: { icon: IconName; label: string; title?: string; onClick: () => void }) {
  return (
    <button type="button" className={s['context-btn']} aria-label={label} title={title ?? label} onClick={onClick}>
      <Icon name={icon} />
    </button>
  );
}

type MoreRow = { icon: IconName; label: string; hint: string; title: string; run: () => void };

export function Selection({ camera, chosen, keys, spots, project, hidden, readOnly = false, role, ...act }: Props) {
  // only crossing BAR_MIN_ZOOM draws it again: pan and zoom move it with the world, not by script
  const near = useSyncExternalStore(camera.subscribe, () => camera.cam.k >= BAR_MIN_ZOOM - 1e-6);
  const placed = keys.map((key) => spots.get(key)).filter((spot) => spot !== undefined);
  // every one of them moved freely: they can be put back
  const back = !readOnly && !!act.onPutBack && placed.length > 0 && placed.every((spot) => spot.kept);
  const under = placed.length && (chosen.length || back) ? barFrame(placed) : undefined;
  const count = keys.length;
  if (!under || hidden || !near) return null;
  const box = barBox(under);
  const one = count === 1 && chosen.length === 1 ? chosen[0] : null;
  const seed = one ? seedOf(one) : null;
  const more: MoreRow[] = [];
  if (one && !readOnly && made(one) && seed != null)
    more.push({
      icon: 'branch',
      label: 'Reuse seed',
      hint: `Seed ${seed}`,
      title: `Seed ${seed}: open Create with the same settings and this seed, to make the same picture with a change (Draft to Final, a word of the prompt)`,
      run: () => act.onReuseSeed(one),
    });
  if (one && !readOnly && project)
    more.push({
      icon: 'memory',
      label: `Add to ${KIT}`,
      hint: '',
      title: `Keep it in this project's ${KIT} under a name`,
      run: () => act.onKeep(one),
    });
  const pair = comparable(chosen) ? chosen : null;
  if (pair && act.onCompare)
    more.push({
      icon: 'layers',
      label: 'Compare',
      hint: '',
      title: 'Side by side: zoom, pan and play together, and what differs between them',
      run: () => act.onCompare?.(pair),
    });
  if (project && act.onState)
    for (const state of choices(readOnly ? 'viewer' : role, chosen))
      more.push({
        icon: STATE_ICON[state],
        label: ACTION[state],
        hint: chosen.length > 1 ? String(chosen.length) : '',
        title:
          state === 'approved'
            ? 'Approve: the final take of its shot. Approved work is locked until a Manager unlocks it'
            : state === 'draft'
              ? 'Back to Draft (unlocks approved work)'
              : ACTION[state],
        run: () => act.onState?.(chosen, state),
      });
  const openMore = (anchor: HTMLElement) =>
    popover(anchor, (close) =>
      more.map((row, i) => (
        <button
          key={row.label}
          type="button"
          role="menuitem"
          autoFocus={i === 0}
          className={pop['pop-item']}
          title={row.title}
          onClick={() => {
            close();
            row.run();
          }}
        >
          <Icon name={row.icon} />
          <span className="grow">{row.label}</span>
          {row.hint && <span className={pop['menu-hint']}>{row.hint}</span>}
        </button>
      )),
    );
  return (
    <div
      className={css(cx('float', s['canvas-context']))}
      role="toolbar"
      aria-label={
        one
          ? `Actions for ${one.name}`
          : count === 1
            ? 'Actions for the selected file'
            : `Actions for ${count} selected`
      }
      data-selection-bar
      style={{ left: box.x, top: box.y, width: box.w, height: box.h }}
      // a press on the bar (the left button, a pen or a finger) is the bar's: it doesn't drag the frame, clear the
      // selection, draw or pan; the middle button still pans the board from over it
      onPointerDown={(e) => {
        if (e.button === 0) e.stopPropagation();
      }}
      onDoubleClick={(e) => e.stopPropagation()}
    >
      {!one && count > 1 && <span className={cx(css('slate-text'), s['context-count'])}>{`${count} selected`}</span>}
      {one && (
        <Tool
          icon="info"
          label="Info"
          title="Info: the prompt, the model and the details (Enter)"
          onClick={() => act.onOpen(one)}
        />
      )}
      {one && made(one) && !readOnly && (
        <Tool
          icon="retry"
          label="Re-run"
          title="Re-run: open Create with the same settings"
          onClick={() => act.onRerun(one)}
        />
      )}
      {one && one.kind === 'video' && <Tool icon="share" label="Share" onClick={() => act.onShare(one)} />}
      {one ? (
        <Tool icon="download" label="Download" title="Download (D)" onClick={() => act.onDownload(chosen)} />
      ) : chosen.length ? (
        <button
          type="button"
          className={cx('btn small quiet', s['context-wide'])}
          title="Download (D)"
          onClick={() => act.onDownload(chosen)}
        >
          {`Download ${chosen.length}`}
        </button>
      ) : null}
      {back && (
        <Tool
          icon="back"
          label="Put back in its place"
          title={count > 1 ? 'Put them back in their place' : 'Put back in its place'}
          onClick={() => act.onPutBack?.()}
        />
      )}
      {more.length > 0 && (
        <button
          type="button"
          className={s['context-btn']}
          aria-label="More"
          title={one ? 'More: reuse the seed, add to NeuralCore, review' : 'More: review, compare'}
          aria-haspopup="menu"
          onClick={(e) => openMore(e.currentTarget)}
        >
          <Icon name="more" />
        </button>
      )}
    </div>
  );
}

// The board: an endless stage the camera looks at, the world on it (the labels behind, the frames of the items, the
// NeuralCore's files and the jobs in progress), and what the pointer does there. The middle button drags the board (it
// carries on when flicked; a finger does too), the wheel scrolls it (with Ctrl or ⌘, zooms), files dropped on it are
// uploaded. The left button does what the tool says: with Move (the arrow) a frame is selected by a click (Shift adds)
// and dragged, any frame, from a shot or a board (a stack of takes as one): dropped on a shot (lit while it is over it)
// it joins that shot, on the line between two a new shot starts there, dropped on its own board it is put back, and
// anywhere else (or with Alt held) it stays where it is dropped, a free frame (marks.ts, free.ts). A finger on a
// selected frame drags it; elsewhere a finger pans. Texts and strokes (InkLayer.tsx) are selected and dragged the same way,
// with the frames when both are selected. With Pan (the hand, or Space held) the left button drags the board from
// anywhere, over frames too, and nothing on the board is selected, moved, opened or played. With Brush the left button,
// a pen or a finger draws (Shift: a straight line), or with the eraser takes away the strokes it goes over; with Text a
// click places a text there. The middle button, the wheel and Space still pan in every tool. Only the frames near the
// part of the world in view are drawn, so a canvas of hundreds of shots stays quick.

import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react';
import { tracker } from '../../../common/motion/spring';
import type { Item } from '../../../common/media/item';
import { dropInto, gapAt, type Arranged } from './arrange';
import { Camera, track } from './camera';
import { FileFrame, Frame } from './Frame';
import { dropTarget, keyOf } from './free';
import { FRAME, SLATE, SNAP, type Key, type Layout, type Row, type Spot, type Stack } from './geometry';
import { freeKey, stackFree } from './marks';
import { InkLayer, type Live } from './InkLayer';
import {
  inkId,
  isInk,
  moved,
  newId,
  onStroke,
  originOf,
  simplifyToFit,
  type InkMark,
  type StrokeMark,
  type TextMark,
} from './ink';
import { JobFrame } from './JobFrame';
import type { Tool } from './tools';
import { Labels } from './Labels';
import s from './Board.module.css';

const TILE = 512; // the drawn part of the world changes when the view crosses a tile of this many canvas units

const snap = (n: number) => Math.round(n / SNAP) * SNAP;

/** The frames a drag moves: the chosen ones that are drawn, with every take of a stack one of them is on. */
function movingOf(chosen: Iterable<Key>, spots: Map<Key, Spot>) {
  const keys = [...chosen].filter((key) => spots.has(key) && !String(key).startsWith('job:'));
  const stacks = new Set(
    keys.map((key) => spots.get(key)!).flatMap((spot) => (spot.stack && !spot.spread ? [spot.stack.key] : [])),
  );
  if (!stacks.size) return keys;
  const all = new Set(keys);
  for (const [key, spot] of spots) if (spot.stack && !spot.spread && stacks.has(spot.stack.key)) all.add(key);
  return [...all];
}

/** The key of the frame a press landed on, if any. */
const frameAt = (target: EventTarget | null): Key | null => {
  const found = target instanceof Element ? target.closest('[data-frame]')?.getAttribute('data-frame') : null;
  return found ? keyOf(found) : null;
};

/** A drag going on: the frames, how far the pointer went (dx, dy) and how far they all go (ddx, ddy: the grabbed frame
 *  snapped to the grid, the others by as much, so several keep their distances), and what they would land on (a new
 *  shot's gap, a shot's row, a board). */
type Drag = { ids: Key[]; dx: number; dy: number; ddx: number; ddy: number; gap: number; row?: number; card?: string };

/** Where frames go: a free key and its place, or null to put it back in its place in the layout. */
export type Places = Record<string, { x: number; y: number } | null>;

type Props = {
  camera: Camera;
  arranged: Arranged;
  items: Item[];
  byId: Map<number, Item>; // the items by id (the first of an id, as items.find gives)
  selected: Set<Key>;
  spotlight: { id: number; n: number };
  agentJobs: Set<string>;
  onSelect: (next: Set<Key>) => void;
  readOnly?: boolean; // a viewer's canvas: frames are selected and opened, never moved or dropped on
  tool: Tool; // what the left button does: Move (today's board) or Pan (Space held counts as Pan)
  onLayout: (next: Layout) => void;
  onPress?: () => void; // a left press (or a finger) on the board, before it does its own job (the Library closes)
  // frames moved freely or put back, marks moved, and the free frames that joined a shot (not undone)
  onPlaces: (places: Places, inks?: Record<string, InkMark>, joined?: string[]) => void;
  ink: Record<string, InkMark>; // the texts and strokes
  brush: { color: string; width: number; eraser: boolean };
  editing: { id: string; fresh?: TextMark } | null; // the text being typed
  onEdit: (id: string | null) => void;
  onInk: (patch: Record<string, InkMark | null>) => void; // texts and strokes added, changed or taken away
  onTextAt: (x: number, y: number) => void; // a click with Text: a new text there
  onRename: (row: Row, name: string) => void;
  onPickTake: (stack: Stack, key: Key) => void;
  onClickFrame: (item: Item) => boolean; // true when the click was taken (a frame was asked for)
  onOpen: (item: Item) => void;
  onAttach: (item: Item) => void;
  onShare: (item: Item) => void;
  onDragging: (dragging: boolean) => void;
  onFiles: (files: File[]) => void;
  onDropping: (over: boolean) => void;
  overlay?: ReactNode; // drawn on top of the world, moving with it: the selection's bar (Selection.tsx)
  dimmed?: Set<number>; // the items the state filter leaves out (Task 57): drawn faint where they are
};

/** The part of the world drawn: what is in view and most of a screen around it, out to whole tiles, so the frames are
 *  drawn again only when the view crosses into another tile. */
function useDrawn(camera: Camera) {
  const key = useSyncExternalStore(camera.subscribe, () => {
    const seen = camera.seen(0.75);
    return [
      Math.floor(seen.x / TILE) * TILE,
      Math.floor(seen.y / TILE) * TILE,
      Math.ceil(seen.right / TILE) * TILE,
      Math.ceil(seen.bottom / TILE) * TILE,
    ].join(':');
  });
  const [x, y, right, bottom] = key.split(':').map(Number);
  return { x, y, right, bottom };
}

/** The places on the canvas by the tiles they are on, and the order the frames are drawn in (the spots' order, and the
 *  items' for the library's frames: the one drawn later is on top), so a redraw goes over the places in view only. */
function tilesOf(spots: Map<Key, Spot>, items: Item[]) {
  const tiles = new Map<string, Key[]>();
  const order = new Map<Key, number>();
  let n = 0;
  for (const [key, spot] of spots) {
    order.set(key, n++);
    const right = Math.floor((spot.x + FRAME) / TILE);
    const bottom = Math.floor((spot.y + spot.h + SLATE) / TILE);
    for (let tx = Math.floor(spot.x / TILE); tx <= right; tx++)
      for (let ty = Math.floor(spot.y / TILE); ty <= bottom; ty++) {
        const at = tx + ':' + ty;
        const list = tiles.get(at);
        if (list) list.push(key);
        else tiles.set(at, [key]);
      }
  }
  const itemOrder = new Map<Key, number>();
  items.forEach((item, i) => itemOrder.has(item.id) || itemOrder.set(item.id, i));
  return { tiles, order, itemOrder };
}

/** Frames let go. Over a shot, or the line between two (a new shot there): the frames that can be in a shot join it at
 *  that place in its row (dropInto) and are no longer free; frames from a board can't, and stay where they were
 *  dropped. Over their own board: put back in their place there. Anywhere else, or with Alt held: free, where they
 *  were dropped. A stack of takes is placed as one. */
function drop(now: Props, all: Key[], grabbed: Key, at: Drag) {
  const { spots, bands, layout } = now.arranged;
  const inks: Record<string, InkMark> = {};
  for (const key of all) {
    if (!isInk(key)) continue;
    const mark = now.ink[inkId(key)];
    if (mark) inks[inkId(key)] = moved(mark, at.ddx, at.ddy);
  }
  const moving = all.filter((key) => spots.has(key));
  const places: Places = {};
  const placed = new Set<string>(); // stacks placed
  const to = (spot: Spot) => ({ x: spot.x + at.ddx, y: spot.y + at.ddy });
  const back = (key: Key, spot: Spot) => {
    places[freeKey(key)] = null;
    if (spot.stack && !spot.spread) places[stackFree(spot.stack)] = null;
  };
  const free = (key: Key, spot: Spot) => {
    if (!(spot.stack && !spot.spread)) return void (places[freeKey(key)] = to(spot));
    places[freeKey(key)] = null; // a take is placed with its stack
    const stack = stackFree(spot.stack);
    if (placed.has(stack)) return;
    placed.add(stack);
    const top = moving.map((k) => spots.get(k)!).find((s) => s.stack?.key === spot.stack!.key && !s.depth) ?? spot;
    places[stack] = to(top);
  };
  const intoShot = at.gap >= 0 || at.row != null;
  const rowable = intoShot ? moving.filter((k): k is number => typeof k === 'number' && !spots.get(k)!.board) : [];
  if (rowable.length) {
    const band = bands.find((b) => b.row.id === at.row);
    // the place in the row: where the grabbed frame was let go (or the first of them, when it can't be in a shot)
    const first = to(spots.get(rowable.includes(grabbed as number) ? grabbed : rowable[0])!);
    now.onLayout(dropInto(layout, bands, rowable, { x: first.x, middle: band ? band.y + band.h / 2 : 0 }, at.gap));
  }
  for (const key of moving) {
    const spot = spots.get(key)!;
    if (rowable.includes(key as number)) continue; // joined a shot: its free place goes (onPlaces, joined)
    if (at.card && spot.home === at.card) back(key, spot);
    else free(key, spot);
  }
  now.onPlaces(places, inks, rowable.map(freeKey));
}

/** A frame clicked (or tapped) without moving: while a panel asks for a frame ("From canvas") it gets this one; an
 *  earlier take of a stack goes on top. Otherwise it was only selected. */
function clickFrame(now: Props, id: Key) {
  const item = typeof id === 'number' ? now.byId.get(id) : undefined;
  if (item && now.onClickFrame(item)) return;
  const held = now.arranged.spots.get(id);
  if (held?.depth && held.stack) now.onPickTake(held.stack, id);
}

export const Board = memo(function Board(props: Props) {
  const { camera, arranged, items, selected, spotlight, agentJobs } = props;
  const stage = useRef<HTMLDivElement>(null);
  const world = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [glide, setGlide] = useState({ n: 0, dropped: new Set<Key>() });
  const [panning, setPanning] = useState(false);
  const latest = useRef(props);
  useLayoutEffect(() => {
    latest.current = props;
  });

  useLayoutEffect(() => {
    camera.attach(stage.current, world.current);
    return () => camera.attach(null, null);
  }, [camera]);

  // The wheel scrolls the board up and down (with Shift, sideways); with Ctrl or ⌘ it zooms where the pointer is, a
  // mouse's notch a step, a pinch (which comes with Ctrl) smoothly. Not passive: the page must not scroll.
  useEffect(() => {
    const node = stage.current;
    if (!node) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      camera.stop();
      if (e.ctrlKey || e.metaKey) {
        const step = Math.max(-1, Math.min(1, e.deltaY / 100)) * 0.15; // a notch is about 100: 15% a notch
        return camera.zoomAt(e.clientX, e.clientY, camera.cam.k * Math.exp(-step));
      }
      if (e.shiftKey && !e.deltaX) return camera.moveTo(camera.cam.x - e.deltaY, camera.cam.y);
      camera.moveTo(camera.cam.x - e.deltaX, camera.cam.y - e.deltaY);
    };
    node.addEventListener('wheel', wheel, { passive: false });
    return () => node.removeEventListener('wheel', wheel);
  }, [camera]);

  // The middle button (the wheel pressed) drags the board, from anywhere on it, over a frame too; so does a finger on a
  // touch screen, and, with Pan, the left button (the world takes no presses then, so a press on a frame lands here).
  // With Move the left button does not move it: a click on the empty board clears the selection. With Pan a click
  // without moving leaves the selection as it was.
  const pan = (e: ReactPointerEvent) => {
    if (e.button !== 0 && e.button !== 1) return;
    const middle = e.button === 1;
    const hand = latest.current.tool === 'pan';
    const tool = latest.current.tool;
    if (!middle && (tool === 'brush' || tool === 'text')) {
      if (latest.current.readOnly) return;
      return tool === 'brush' ? draw(e) : place(e);
    }
    if (!middle && !hand && e.pointerType === 'mouse') {
      if (latest.current.selected.size) latest.current.onSelect(new Set());
      return;
    }
    camera.stop();
    // a finger on a frame that is not selected pans too; let go without moving, it selects that frame
    const touched = e.pointerType === 'touch' && !middle && !hand ? frameAt(e.target) : null;
    const from = { x: e.clientX, y: e.clientY, cx: camera.cam.x, cy: camera.cam.y };
    const edge = camera.limits();
    const speed = tracker();
    speed.add(e.clientX, e.clientY);
    let moved = false;
    setPanning(true);
    track(
      (ev) => {
        speed.add(ev.clientX, ev.clientY);
        moved = moved || Math.abs(ev.clientX - from.x) + Math.abs(ev.clientY - from.y) > 3;
        let x = from.cx + ev.clientX - from.x;
        let y = from.cy + ev.clientY - from.y;
        if (edge) {
          x = Camera.soft(x, edge.minX, edge.maxX, edge.w);
          y = Camera.soft(y, edge.minY, edge.maxY, edge.h);
        }
        camera.moveTo(x, y);
      },
      () => {
        setPanning(false);
        if (moved) camera.throwWith(speed.velocity());
        else if (touched != null) {
          // a tap: what a click on it does
          latest.current.onSelect(new Set([touched]));
          clickFrame(latest.current, touched);
        } else if (!middle && !hand && latest.current.selected.size) latest.current.onSelect(new Set());
      },
    );
  };

  /** Where the pointer is, in canvas units. */
  const toWorld = (x: number, y: number) => {
    const r = camera.rect();
    const { cam } = camera;
    return { x: (x - r.left - cam.x) / cam.k, y: (y - r.top - cam.y) / cam.k };
  };

  // Brush: a stroke as the pointer goes (Shift: straight from where it started), kept when it is let go, simplified;
  // with the eraser, every stroke it goes over is taken away when it is let go.
  const [live, setLive] = useState<Live>(null);
  const [erasing, setErasing] = useState<Set<string>>(() => new Set());
  const draw = (e: ReactPointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    camera.stop();
    const now = latest.current;
    const k = camera.cam.k;
    const start = toWorld(e.clientX, e.clientY);
    if (now.brush.eraser) {
      const gone = new Set<string>();
      const strokes = Object.entries(now.ink).filter((m): m is [string, StrokeMark] => m[1].type === 'stroke');
      let last = start;
      // every stroke the eraser passed over since the last sample: a fast swipe skips none (points along the way,
      // closer together than the eraser is wide)
      const rub = (p: { x: number; y: number }) => {
        const steps = Math.max(1, Math.ceil(Math.hypot(p.x - last.x, p.y - last.y) / (6 / k)));
        let more = false;
        for (let i = 1; i <= steps; i++) {
          const x = last.x + ((p.x - last.x) * i) / steps;
          const y = last.y + ((p.y - last.y) * i) / steps;
          for (const [id, mark] of strokes)
            if (!gone.has(id) && onStroke(mark, x, y, 8 / k)) {
              gone.add(id);
              more = true;
            }
        }
        last = p;
        if (more) setErasing(new Set(gone));
      };
      rub(start);
      return track(
        (ev) => rub(toWorld(ev.clientX, ev.clientY)),
        () => {
          setErasing(new Set());
          if (gone.size) latest.current.onInk(Object.fromEntries([...gone].map((id) => [id, null])));
        },
      );
    }
    const { color, width } = now.brush;
    let points = [start.x, start.y];
    setLive({ points, color, width });
    track(
      (ev) => {
        const p = toWorld(ev.clientX, ev.clientY);
        if (ev.shiftKey) points = [start.x, start.y, p.x, p.y];
        else {
          const lx = points[points.length - 2];
          const ly = points[points.length - 1];
          if (Math.hypot(p.x - lx, p.y - ly) < 1 / k) return;
          points = [...points, p.x, p.y];
        }
        setLive({ points, color, width });
      },
      () => {
        setLive(null);
        const kept = simplifyToFit(points, 0.6 / k); // a very long line keeps its shape, less finely
        const stroke: StrokeMark = { type: 'stroke', points: kept, color, width, z: 0, at: Date.now() / 1000 };
        latest.current.onInk({ [newId()]: stroke });
      },
    );
  };

  // Text: a click (not a drag) places a new text there.
  const place = (e: ReactPointerEvent) => {
    if (e.button !== 0) return;
    const from = { x: e.clientX, y: e.clientY };
    let moved = false;
    track(
      (ev) => {
        moved = moved || Math.abs(ev.clientX - from.x) + Math.abs(ev.clientY - from.y) > 4;
      },
      () => {
        if (moved) return;
        const at = toWorld(from.x, from.y);
        latest.current.onTextAt(at.x, at.y);
      },
    );
  };

  // A frame pressed: selected (Shift adds or takes away), then, if the pointer moves, dragged with the others selected.
  const grab = useCallback(
    (e: ReactPointerEvent, id: Key) => {
      if (e.button !== 0) return;
      const now = latest.current;
      if (e.pointerType === 'touch' && !now.selected.has(id)) return; // a finger elsewhere pans (pan, above)
      e.stopPropagation();
      const chosen = new Set(now.selected);
      if (e.shiftKey) {
        if (chosen.has(id)) chosen.delete(id);
        else chosen.add(id);
      } else if (!chosen.has(id)) {
        chosen.clear();
        chosen.add(id);
      }
      now.onSelect(chosen);
      camera.stop();
      const { spots, bands, cards } = now.arranged;
      const from = { x: e.clientX, y: e.clientY };
      const k = camera.cam.k;
      const marks = [...chosen].filter((key) => isInk(key) && now.ink[inkId(key)]);
      const moving = now.readOnly ? [] : [...movingOf(chosen, spots), ...marks];
      const inkHeld = isInk(id) && now.ink[inkId(id)] ? originOf(now.ink[inkId(id)]) : undefined;
      const held = spots.get(id) ?? inkHeld;
      // Where the pointer is on the canvas: what it is over is where the frames land.
      const r = camera.rect();
      const start = { x: (from.x - r.left - camera.cam.x) / k, y: (from.y - r.top - camera.cam.y) / k };
      let moved = false;
      let last: Drag = { ids: moving, dx: 0, dy: 0, ddx: 0, ddy: 0, gap: -1 };
      // only frames that can be in a shot join one; only a board's own frames are put back on it
      const rowable = moving.some((key) => typeof key === 'number' && !spots.get(key)?.board);
      const aim = (dx: number, dy: number, alt: boolean): Drag => {
        const at = { x: start.x + dx, y: start.y + dy };
        const over = alt ? null : dropTarget(bands, cards, at, gapAt(bands, at.y));
        const card =
          over?.card && moving.some((key) => spots.get(key)?.home === over.card!.id) ? over.card.id : undefined;
        return {
          ids: moving,
          dx,
          dy,
          ddx: held ? snap(held.x + dx) - held.x : snap(dx),
          ddy: held ? snap(held.y + dy) - held.y : snap(dy),
          gap: rowable ? (over?.gap ?? -1) : -1,
          row: rowable ? over?.band?.row.id : undefined,
          card,
        };
      };
      track(
        (ev) => {
          const dx = (ev.clientX - from.x) / k;
          const dy = (ev.clientY - from.y) / k;
          if (!moved && Math.abs(dx) + Math.abs(dy) > 3 / k && moving.length) {
            moved = true;
            latest.current.onDragging(true);
          }
          if (!moved) return;
          last = aim(dx, dy, ev.altKey);
          setDrag(last);
        },
        (ev) => {
          if (!moved) return clickFrame(latest.current, id);
          latest.current.onDragging(false);
          setDrag(null);
          if (!held) return;
          last = aim(last.dx, last.dy, ev.altKey); // Alt held at the release: placed freely
          setGlide((g) => ({ n: g.n + 1, dropped: new Set(moving) }));
          drop(latest.current, moving, id, last);
        },
      );
    },
    [camera],
  );

  // the same object while nothing is dragged, so the layer of texts and strokes is not drawn again as the board pans
  const shift = useMemo(() => (drag ? { ids: drag.ids, ddx: drag.ddx, ddy: drag.ddy } : null), [drag]);
  const onMark = useCallback((id: string, mark: InkMark | null) => latest.current.onInk({ [id]: mark }), []);

  const seen = useDrawn(camera);
  const near = (spot: { x: number; y: number; h: number }) =>
    spot.x + FRAME > seen.x && spot.x < seen.right && spot.y + spot.h + SLATE > seen.y && spot.y < seen.bottom;

  const { spots, bands, cards, onBoard, jobs, layout } = arranged;
  const atOf = (id: Key, spot: { x: number; y: number }) =>
    drag && drag.ids.includes(id) ? { x: spot.x + drag.ddx, y: spot.y + drag.ddy } : spot;
  // the places in view (by their tiles, worked out once for each layout) and the frames held: selected, dragged or
  // shown with a ring. Drawn in the order they always were.
  const tiles = useMemo(() => tilesOf(spots, items), [spots, items]);
  const inView = new Set<Key>();
  const [left, top, right, bottom] = [seen.x, seen.y, seen.right, seen.bottom].map((n) => Math.floor(n / TILE));
  if (Number.isFinite(left + top + right + bottom) && (right - left + 1) * (bottom - top + 1) < spots.size) {
    for (let tx = left; tx <= right; tx++)
      for (let ty = top; ty <= bottom; ty++) for (const key of tiles.tiles.get(tx + ':' + ty) ?? []) inView.add(key);
  } else for (const key of spots.keys()) inView.add(key);
  for (const key of selected) inView.add(key);
  for (const key of drag?.ids ?? []) inView.add(key);
  inView.add(spotlight.id);
  const shownKeys = [...inView].filter((key) => spots.has(key));
  const files = shownKeys
    .filter(
      (key) =>
        String(key).startsWith('kit:') &&
        spots.get(key)!.entry &&
        (near(spots.get(key)!) || selected.has(key) || drag?.ids.includes(key)),
    )
    .sort((a, b) => tiles.order.get(a)! - tiles.order.get(b)!);
  const frames = shownKeys
    .filter((key) => typeof key === 'number' && tiles.itemOrder.has(key))
    .sort((a, b) => tiles.itemOrder.get(a)! - tiles.itemOrder.get(b)!)
    .map((key) => items[tiles.itemOrder.get(key)!]);
  return (
    <div
      ref={stage}
      className={s['canvas-stage'] + (props.tool === 'pan' ? ' ' + s.hand : '') + (panning ? ' ' + s.panning : '')}
      data-tool={props.tool}
      onPointerDownCapture={(e) => {
        // seen first, even by a press a frame or a stroke takes; not by one on the selection's bar (the Library stays)
        const onBar = e.target instanceof Element && e.target.closest('[data-selection-bar]');
        if (e.button === 0 && !onBar) latest.current.onPress?.();
      }}
      onPointerDown={pan}
      onMouseDown={(e) => {
        if (e.button === 1) e.preventDefault(); // no autoscroll circle under a middle-button drag
      }}
      onDragOver={(e) => {
        if (![...e.dataTransfer.types].includes('Files')) return;
        e.preventDefault();
        props.onDropping(true);
      }}
      onDragLeave={(e) => {
        if (e.target === stage.current) props.onDropping(false);
      }}
      onDrop={(e) => {
        if (!e.dataTransfer.files.length) return;
        e.preventDefault();
        props.onDropping(false);
        props.onFiles([...e.dataTransfer.files]);
      }}
    >
      <div ref={world} className={s['canvas-world']}>
        <div>
          <Labels
            cards={cards}
            bands={bands}
            rows={layout.rows}
            gap={drag?.gap ?? -1}
            over={drag?.row}
            board={drag?.card}
            onRename={props.onRename}
          />
        </div>
        <div>
          {files.map((key) => {
            const spot = spots.get(key)!;
            return (
              <FileFrame
                key={key}
                id={key}
                entry={spot.entry!}
                spot={spot}
                at={atOf(key, spot)}
                selected={selected.has(key)}
                lifted={!!drag?.ids.includes(key)}
                glide={glide.n}
                dropped={glide.dropped.has(key)}
                onGrab={grab}
              />
            );
          })}
        </div>
        <div>
          {frames.map((item) => {
            const spot = spots.get(item.id)!;
            const held = selected.has(item.id) || drag?.ids.includes(item.id) || spotlight.id === item.id;
            if (!held && !near(spot)) return null;
            return (
              <Frame
                key={item.id}
                item={item}
                spot={spot}
                at={atOf(item.id, spot)}
                boardName={onBoard.get(item.id)?.name}
                selected={selected.has(item.id)}
                lifted={!!drag?.ids.includes(item.id)}
                spotlight={spotlight.id === item.id ? spotlight.n : 0}
                glide={glide.n}
                dropped={glide.dropped.has(item.id)}
                onGrab={grab}
                onOpen={props.onOpen}
                onAttach={props.onAttach}
                onShare={props.onShare}
                onPickTake={props.onPickTake}
                dim={!!props.dimmed?.has(item.id)}
              />
            );
          })}
        </div>
        <div>
          {jobs.map((job) => {
            const spot = spots.get('job:' + job.id);
            return spot && near(spot) ? (
              <JobFrame key={job.id} job={job} spot={spot} byAgent={agentJobs.has(job.id)} />
            ) : null;
          })}
        </div>
        <InkLayer
          ink={props.ink}
          selected={selected}
          shift={shift}
          live={live}
          erasing={erasing}
          editing={props.editing}
          readOnly={!!props.readOnly}
          tool={props.tool}
          camera={camera}
          onGrab={grab}
          onEdit={props.onEdit}
          onChange={onMark}
        />
        {props.overlay}
      </div>
    </div>
  );
});

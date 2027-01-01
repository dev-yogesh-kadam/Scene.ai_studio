// A grid of cards with only the rows near the view in the page (Task 48): the rows on screen and two screens above and
// below. The rows of a grid have one height for a given width, so the space of the rows left out is kept as padding
// above and below: the scrollbar is right and nothing jumps. The grid's own CSS decides the columns (read back from
// it), so a size choice is only a class. It keeps the card on top of the view where it is when the list changes (a
// new item on top moves nothing one is looking at), can be sent back to a card it was at (`restore`), asks for the
// next page while the end is within two screens, and lets Tab go on to a card not drawn yet.

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';

/** A card near the top of the view: its id, its place in the list, and where its row starts below the top of the view
 *  (negative: above it). */
export type Spot = { id: number; index: number; offset: number };
/** What the card's outer element carries: its place, for the grid and for screen readers. */
export type Cell = { 'data-vi': number; 'aria-posinset': number; 'aria-setsize': number };

export const AROUND = 2; // screens drawn above and below the one seen
const FIRST = 24; // cards drawn before the grid has been measured
const FOCUSABLE = 'a[href], button:not([disabled]), input, [tabindex]:not([tabindex="-1"])';

/** Where a grid goes back to: the card that was on top of the view, and the card to give the focus. */
export type Back = { spot: Spot | null; focus?: number | null };
type Geometry = { cols: number; stride: number; gap: number };
type Props<T extends { id: number }> = {
  items: T[];
  render: (item: T, cell: Cell) => ReactNode;
  className: string;
  role: 'feed' | 'list';
  label: string;
  total?: number | null; // how many there are, when that is known
  more?: boolean; // more pages to ask for
  busy?: boolean; // a page is being asked for
  onMore?: () => void;
  scroller?: RefObject<HTMLElement | null>; // the box that scrolls (the page itself when none)
  restore?: () => Back | null; // asked once, when the grid is first drawn: where to go back to, when it is there
  onSpot?: (spot: Spot | null) => void; // where the view is, after it moved (null: at the top)
  onFocusItem?: (id: number) => void;
};

function view(scroller: HTMLElement | null | undefined) {
  return scroller
    ? { top: scroller.getBoundingClientRect().top, height: scroller.clientHeight }
    : { top: 0, height: window.innerHeight };
}

const scrolled = (scroller: HTMLElement | null | undefined) => (scroller ? scroller.scrollTop : window.scrollY);

/** Scrolls by so much at once; returns where the view is then. */
function scrollBy(scroller: HTMLElement | null | undefined, by: number) {
  if (by && scroller) scroller.scrollTop += by;
  else if (by) window.scrollTo({ top: window.scrollY + by, behavior: 'instant' });
  return scrolled(scroller);
}

const SETTLE_MS = 1000; // the longest a way back waits for the page to stop moving

/** Until the grid stops moving on screen: the short animations running on it and its parents (a page rising in moves
 *  every card, and a place measured then is off by what is left of it), at most a second. Endless or long ones (a
 *  spinner, a shimmer) are not waited for. */
function stopped(node: HTMLElement | null): Promise<unknown> {
  const running: Promise<unknown>[] = [];
  for (let n = node; n; n = n.parentElement)
    for (const a of n.getAnimations?.() ?? []) {
      const timing = a.effect?.getComputedTiming();
      if (a.playState !== 'running' || !timing || timing.iterations === Infinity) continue;
      if (Number(timing.endTime) > SETTLE_MS) continue;
      running.push(a.finished.catch(() => {}));
    }
  if (!running.length) return Promise.resolve();
  let timer = 0;
  const cap = new Promise((done) => (timer = window.setTimeout(done, SETTLE_MS)));
  return Promise.race([Promise.all(running), cap]).finally(() => clearTimeout(timer));
}

/** The columns and the row's height, read from the grid as drawn (null while it has no card to measure). */
function measure(grid: HTMLElement): Geometry | null {
  const style = getComputedStyle(grid);
  const cols = Math.max(1, style.gridTemplateColumns.split(' ').filter((t) => t && t !== 'none').length);
  const gap = parseFloat(style.rowGap) || 0;
  const card = grid.querySelector<HTMLElement>('[data-vi]');
  const height = card?.getBoundingClientRect().height ?? 0;
  return height > 0 ? { cols, stride: height + gap, gap } : null;
}

export function VirtualGrid<T extends { id: number }>(props: Props<T>) {
  const { items, render, className, role, label, total, more, busy, scroller } = props;
  const grid = useRef<HTMLDivElement>(null);
  const [geo, setGeo] = useState<Geometry | null>(null);
  const [range, setRange] = useState({ from: 0, to: 0 }); // rows drawn: from, up to (not with) to
  const spot = useRef<Spot | null>(null); // the card on top of the view, as last seen
  const seenItems = useRef(items);
  const [back] = useState(() => {
    const asked = props.restore?.();
    return asked && (asked.spot || asked.focus != null) ? asked : null;
  });
  const pending = useRef(back);
  const focusNext = useRef<{ index: number; reveal: boolean } | null>(null);
  const own = useRef<number | null>(null); // where the grid itself scrolled the view to (its card on top stays)
  const geoRef = useRef<Geometry | null>(null);
  const latest = useRef(props);
  useLayoutEffect(() => {
    latest.current = props;
  });

  /** Measure, find the rows near the view, and note the card on top (`keepSpot`: not when the list only changed, or
   *  when the view is where the grid put it: the card it keeps in place stays the one noted). */
  const update = useCallback((keepSpot = false) => {
    const node = grid.current;
    if (!node) return;
    const found = measure(node) ?? geoRef.current;
    if (!found) return;
    const { items: list, onSpot } = latest.current;
    const box = view(latest.current.scroller?.current);
    let top = node.getBoundingClientRect().top - box.top; // where the grid starts, below the top of the view
    const rows = Math.ceil(list.length / found.cols);
    const old = geoRef.current;
    if (!old || old.cols !== found.cols || old.stride !== found.stride) {
      geoRef.current = found;
      setGeo(found);
      // the rows changed size (the window, the card size, the font arriving): the card on top stays where it was
      const kept = spot.current;
      if (old && kept && !pending.current) {
        const index = list[kept.index]?.id === kept.id ? kept.index : list.findIndex((i) => i.id === kept.id);
        const by = index < 0 ? 0 : top + Math.floor(index / found.cols) * found.stride - kept.offset;
        if (Math.abs(by) >= 0.5) {
          const was = scrolled(latest.current.scroller?.current);
          own.current = scrollBy(latest.current.scroller?.current, by);
          top -= own.current - was;
          spot.current = { ...kept, index };
        }
      }
    }
    const from = Math.max(0, Math.floor((-top - AROUND * box.height) / found.stride));
    const to = Math.max(from, Math.min(rows, Math.ceil((-top + (AROUND + 1) * box.height) / found.stride)));
    const keep = focusNext.current; // a card Tab goes to is drawn whatever the scroll says
    const at = keep == null ? null : Math.floor(keep.index / found.cols);
    const next = { from: at == null ? from : Math.min(from, at), to: at == null ? to : Math.max(to, at + 1) };
    setRange((was) => (was.from === next.from && was.to === next.to ? was : next));
    const where = scrolled(latest.current.scroller?.current);
    if (keepSpot || (own.current != null && Math.abs(where - own.current) < 1)) return;
    own.current = null;
    const first = Math.min(rows - 1, Math.max(0, Math.floor(-top / found.stride)));
    const index = first * found.cols;
    const now = top < 0 && list[index] ? { id: list[index].id, index, offset: top + first * found.stride } : null;
    const moved = now?.id !== spot.current?.id || now?.offset !== spot.current?.offset;
    spot.current = now;
    if (moved && !pending.current) onSpot?.(now);
  }, []);

  // The view moves or changes size: drawn again on the next frame, at most once a frame.
  useEffect(() => {
    let frame = 0;
    const soon = () => {
      if (!frame)
        frame = requestAnimationFrame(() => {
          frame = 0;
          update();
        });
    };
    const target: HTMLElement | Window = scroller?.current ?? window;
    target.addEventListener('scroll', soon, { passive: true });
    window.addEventListener('resize', soon);
    const sized = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(soon);
    if (grid.current) sized?.observe(grid.current);
    return () => {
      cancelAnimationFrame(frame);
      target.removeEventListener('scroll', soon);
      window.removeEventListener('resize', soon);
      sized?.disconnect();
    };
  }, [scroller, update]);

  // The list changed: the card that was on top of the view stays where it was (a new item on top moves nothing).
  useLayoutEffect(() => {
    const before = seenItems.current;
    seenItems.current = items;
    const node = grid.current;
    const was = spot.current;
    const g = geoRef.current;
    if (node && was && g && before !== items && !pending.current) {
      const now = items[was.index]?.id === was.id ? was.index : items.findIndex((i) => i.id === was.id);
      if (now >= 0) {
        const top = node.getBoundingClientRect().top - view(scroller?.current).top;
        const by = top + Math.floor(now / g.cols) * g.stride - was.offset;
        if (by) own.current = scrollBy(scroller?.current, by);
        spot.current = { ...was, index: now };
        update(true);
        return;
      }
    }
    update();
  }, [items, scroller, update]);

  // Back to a card it was at, once that card is in the list (more pages are asked for until it is) and the fonts are
  // in (they change the rows' height), then the focus to the card that had it.
  const going = useRef(false);
  useEffect(() => {
    const want = pending.current;
    if (!want || !geo || going.current) return;
    const target = want.spot;
    if (target && items.findIndex((i) => i.id === target.id) < 0 && more && items.length <= target.index) {
      if (!busy) latest.current.onMore?.();
      return;
    }
    going.current = true;
    const fonts = typeof document.fonts?.ready?.then === 'function' ? document.fonts.ready : Promise.resolve();
    const ready = fonts.then(() => stopped(grid.current)); // the fonts in, then the page no longer moving
    void ready.then(() =>
      requestAnimationFrame(() => {
        going.current = false;
        pending.current = null;
        const node = grid.current;
        const g = node && (measure(node) ?? geoRef.current);
        if (!node || !g) return;
        const list = latest.current.items;
        const box = latest.current.scroller?.current;
        let at = target ? list.findIndex((i) => i.id === target.id) : -1;
        if (target && at < 0 && target.index < list.length) at = target.index; // gone: the card now in its place
        if (target && at >= 0) {
          const top = node.getBoundingClientRect().top - view(box).top;
          scrollBy(box, top + Math.floor(at / g.cols) * g.stride - target.offset);
        }
        const focus = want.focus != null ? list.findIndex((i) => i.id === want.focus) : -1;
        // the place first: it is not scrolled to; and only a card near the view (one scrolled far away had lost the
        // focus already, and drawing it would draw every row between)
        const near = view(box);
        const y = node.getBoundingClientRect().top - near.top + Math.floor(focus / g.cols) * g.stride;
        if (focus >= 0 && y + g.stride > -AROUND * near.height && y < (AROUND + 1) * near.height)
          focusNext.current = { index: focus, reveal: false };
        update();
      }),
    );
  }, [items, geo, more, busy, update]);

  // The card Tab (or a way back) goes to, focused once it is drawn.
  useLayoutEffect(() => {
    const next = focusNext.current;
    if (next == null) return;
    const cell = grid.current?.querySelector<HTMLElement>(`[data-vi="${next.index}"]`);
    if (!cell) return;
    focusNext.current = null;
    const target = cell.matches(FOCUSABLE) ? cell : cell.querySelector<HTMLElement>(FOCUSABLE);
    target?.focus({ preventScroll: true });
    if (!next.reveal) return;
    const box = view(scroller?.current);
    const at = cell.getBoundingClientRect();
    if (at.top < box.top) scrollBy(scroller?.current, at.top - box.top - 8);
    else if (at.bottom > box.top + box.height) scrollBy(scroller?.current, at.bottom - box.top - box.height + 8);
  });

  // The next page, while the end is within the rows drawn.
  const drawnEnd = geo ? range.to * geo.cols : FIRST;
  useEffect(() => {
    if (more && !busy && drawnEnd >= items.length - (geo?.cols ?? 0)) latest.current.onMore?.();
  }, [more, busy, drawnEnd, items.length, geo]);

  // Tab from the last card drawn goes on to the next one, drawn for it (Shift+Tab: the one before).
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key !== 'Tab' || e.altKey || e.ctrlKey || e.metaKey) return;
    const cell = (e.target as HTMLElement).closest<HTMLElement>('[data-vi]');
    if (!cell || !grid.current?.contains(cell)) return;
    const index = Number(cell.dataset.vi);
    const stops = [cell, ...cell.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
      (n) => n.matches(FOCUSABLE) && n.tabIndex >= 0,
    );
    const go = e.shiftKey ? index - 1 : index + 1;
    const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
    if (e.target !== edge || go < 0 || go >= items.length) return;
    if (grid.current.querySelector(`[data-vi="${go}"]`)) return; // drawn: the browser's own Tab finds it
    e.preventDefault();
    focusNext.current = { index: go, reveal: true };
    update();
  };

  const cols = geo?.cols ?? 1;
  const rows = Math.ceil(items.length / cols);
  const from = geo ? Math.min(range.from, rows) : 0;
  const to = geo ? Math.min(Math.max(range.to, from), rows) : 0;
  const shown = geo ? items.slice(from * cols, to * cols) : items.slice(0, FIRST);
  const start = geo ? from * cols : 0;
  const size = total ?? -1;
  return (
    <div
      ref={grid}
      className={className}
      role={role}
      aria-label={total != null ? `${label}, ${total === 1 ? '1 item' : `${total.toLocaleString('en')} items`}` : label}
      aria-busy={busy || undefined}
      onKeyDown={onKeyDown}
      onFocus={(e) => {
        const cell = (e.target as HTMLElement).closest<HTMLElement>('[data-vi]');
        const item = cell ? items[Number(cell.dataset.vi)] : undefined;
        if (item) props.onFocusItem?.(item.id);
      }}
      // overflow-anchor: the grid keeps its card in place itself (the browser's own anchoring would move it twice)
      style={
        geo
          ? {
              paddingTop: from * geo.stride,
              paddingBottom: Math.max(0, rows - to) * geo.stride,
              overflowAnchor: 'none',
            }
          : { overflowAnchor: 'none' }
      }
    >
      {shown.map((item, n) =>
        render(item, { 'data-vi': start + n, 'aria-posinset': start + n + 1, 'aria-setsize': size }),
      )}
    </div>
  );
}

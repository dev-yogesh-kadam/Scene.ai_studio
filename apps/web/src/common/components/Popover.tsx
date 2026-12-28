// A small menu by a button: below the button when it fits, else above; kept on screen. One at a
// time; a press outside it or Escape closes it (Escape gives the focus back to the button). It wears the studio's one
// menu style (Popover.module.css, .menu). A button inside an open window (the viewer) has its menu drawn inside that
// window, so it shows above it and can be used.

import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { reducedMotion } from '../hooks/useAppearance';
import { motion } from '../motion/tokens';
import { Icon, type IconName } from './Icon/Icon';
import { showOverlay } from './OverlayHost';
import s from './Popover.module.css';

export { s };

export type Pop = { close: () => void };

let openPop: Pop | null = null;

/** Where a menu goes: `around`, a larger box it is centred over (the agent panel), instead of the button's left edge.
 *  `dialog`: not a menu but a small panel of words and a few controls (the credit panel, Task 29), named by it. */
export type PopPlace = { around?: HTMLElement | null; dialog?: string };

/** Lets a shown menu go, faster than it came (Task 27, G2): it fades on --quick-out (Popover.module.css, data-leaving)
 *  and is taken away after that time. Meanwhile it takes no pointer and no focus and is out of the accessibility tree,
 *  so the page behaves as if it were gone. At once with calm motion, or where nothing animates (the unit tests' DOM). */
export function leaveSoftly(node: HTMLElement | null | undefined, gone: () => void) {
  if (!node || !node.isConnected || reducedMotion() || typeof node.animate !== 'function') return gone();
  node.dataset.leaving = '';
  node.inert = true;
  node.setAttribute('aria-hidden', 'true');
  window.setTimeout(gone, motion('quick-out').duration);
}

function Menu({
  anchor,
  className,
  content,
  close,
  place,
  keep,
}: {
  anchor: HTMLElement;
  className: string;
  content: (close: () => void) => ReactNode;
  close: () => void;
  place: PopPlace;
  keep: (node: HTMLDivElement | null) => void; // tells popover() which box is on screen, to let it go softly
}) {
  const box = useRef<HTMLDivElement>(null);
  const leave = useRef(close);
  const side = useRef<'below' | 'above' | null>(null);
  // a window the button is in: the menu is drawn inside it (a modal window keeps everything else under it, unusable)
  const host = anchor.closest('dialog');
  useLayoutEffect(() => {
    leave.current = close;
    const node = box.current;
    keep(node);
    if (!node) return;
    const at = anchor.getBoundingClientRect();
    // its size as laid out: the opening animation's scale must not make it seem smaller
    const room = { width: node.offsetWidth, height: node.offsetHeight };
    // the side is chosen once: a menu whose content grows (a new tab) grows away from its button, never off screen
    side.current ??= at.bottom + 6 + room.height < window.innerHeight ? 'below' : 'above';
    node.dataset.side = side.current;
    const around = place.around?.getBoundingClientRect();
    const left = Math.max(
      8,
      Math.min(around ? around.left + (around.width - room.width) / 2 : at.left, window.innerWidth - room.width - 8),
    );
    if (host) {
      // placed in the window's own box (it is the menu's containing block), from the same place on screen
      const frame = host.getBoundingClientRect();
      const top = side.current === 'below' ? at.bottom + 6 : Math.max(8, at.top - 6 - room.height);
      node.style.position = 'absolute';
      node.style.left = left - frame.left - host.clientLeft + host.scrollLeft + 'px';
      node.style.top = top - frame.top - host.clientTop + host.scrollTop + 'px';
      return;
    }
    node.style.left = left + 'px';
    if (side.current === 'below') {
      node.style.top = at.bottom + 6 + 'px';
      node.style.bottom = '';
    } else {
      node.style.top = '';
      node.style.bottom = window.innerHeight - at.top + 6 + 'px';
      node.style.maxHeight = Math.max(160, at.top - 14) + 'px';
    }
  });
  useEffect(() => {
    const leaving = () => box.current?.dataset.leaving !== undefined; // closed already, fading out: no say any more
    const outside = (e: PointerEvent) => {
      if (leaving()) return;
      if (!box.current?.contains(e.target as Node) && !anchor.contains(e.target as Node)) leave.current();
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || leaving()) return;
      e.stopPropagation();
      e.preventDefault(); // only the menu closes, not a window it is in
      leave.current();
      anchor.focus();
    };
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('keydown', escape, true);
    return () => {
      document.removeEventListener('pointerdown', outside, true);
      document.removeEventListener('keydown', escape, true);
    };
  }, [anchor]);
  const menu = (
    <div
      ref={box}
      className={s.menu + ' ' + s.pop + (className ? ' ' + className : '')}
      role={place.dialog ? 'dialog' : 'menu'}
      aria-label={place.dialog || undefined}
    >
      {content(close)}
    </div>
  );
  return host ? createPortal(menu, host) : menu;
}

export function popover(
  anchor: HTMLElement,
  content: (close: () => void) => ReactNode,
  className = '',
  place: PopPlace = {},
): Pop {
  openPop?.close();
  let open = true;
  let shown: HTMLDivElement | null = null;
  const pop: Pop = {
    close() {
      if (!open) return;
      open = false;
      if (openPop === pop) openPop = null;
      leaveSoftly(shown, take);
    },
  };
  const take = showOverlay(
    <Menu
      anchor={anchor}
      className={className}
      content={content}
      close={pop.close}
      place={place}
      keep={(node) => (shown = node)}
    />,
  );
  openPop = pop;
  return pop;
}

export type AddRow = { icon: IconName; label: string; hint?: string; run: () => void };

/** The "+" menu of a message box or a reference slot: where to take a file from. */
export function addMenu(anchor: HTMLElement, rows: AddRow[]) {
  return popover(
    anchor,
    (close) =>
      rows.map((row, i) => (
        <button
          key={row.label}
          type="button"
          autoFocus={i === 0}
          className={s['pop-item'] + ' ' + s['add-menu-item']}
          role="menuitem"
          onClick={() => {
            close();
            row.run();
          }}
        >
          <Icon name={row.icon} />
          <span className="grow">{row.label}</span>
          {row.hint && <span className={s['menu-hint']}>{row.hint}</span>}
        </button>
      )),
    s['add-menu'],
  );
}

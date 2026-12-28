// The menu under the logo while a project is open (its canvas): the project's places first (Home, its home, its
// modules, the module's analytics, who is in it), then the keyboard shortcuts, then the studio's pages. Modules opens a
// list of its own beside the menu: each module (the one open ticked) and New module. The module's name in the bar opens
// that same list on its own (ModuleSwitch), a quick switch (Task 29).
//
// The list stays open while the pointer goes to it: the 8px between the row and the list belong to the row (a bridge in
// the CSS), and a pointer heading for the list over the rows below Modules (inside the triangle from where it left the
// row to the list's two near corners) keeps it open. Anywhere else it closes after a short delay, or at once when a
// module is chosen, the logo menu closes, Escape, or a press outside. With a mouse a click on Modules only opens it; a
// tap (or Enter) toggles it.

import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import type { ProjectRow } from '@scene/shared/types/api';
import { Icon } from '../../common/components/Icon/Icon';
import { s as pop } from '../../common/components/Popover';
import { classesOf, cx } from '../../common/cx';
import { PAGES } from '../pages';
import { pageOf, placePath } from '../place';
import { shareLink } from '../links';
import { useUser } from '../session';
import { moduleName, useOpenProject } from './openProject';
import css0 from '../../common/components/Shared.module.css';
import css1 from '../../common/components/Shared2.module.css';
import css2 from './AppShell.module.css';
import s from './ProjectMenu.module.css';
const css = classesOf(css0, css1, css2);

// The project the address names and a module's name live apart (openProject.ts): the shell needs them on every page,
// this menu only on a project's canvas, where it is loaded.
export { moduleName, useOpenProject };

/** How long the list waits before closing once the pointer is off the row and the list (and not heading for it). */
export const CLOSE_DELAY = 300;

type Point = { x: number; y: number };
/** Is p inside the triangle a, b, c (edges count as inside)? */
export function inTriangle(p: Point, a: Point, b: Point, c: Point) {
  const side = (u: Point, v: Point) => (v.x - u.x) * (p.y - u.y) - (v.y - u.y) * (p.x - u.x);
  const d1 = side(a, b);
  const d2 = side(b, c);
  const d3 = side(c, a);
  return !((d1 < 0 || d2 < 0 || d3 < 0) && (d1 > 0 || d2 > 0 || d3 > 0));
}

/** Modules and its list (each module, the one open ticked, and New module), with the hover rules above. */
function ModulesItem({
  modules,
  hereId,
  canAdd,
  onGo,
  onNew,
}: {
  modules: ProjectRow[];
  hereId: number;
  canAdd: boolean;
  onGo: (path: string) => void;
  onNew: () => void;
}) {
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null); // the row and its list
  const listRef = useRef<HTMLDivElement>(null);
  const rowRef = useRef<HTMLButtonElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const from = useRef<Point | null>(null); // where the pointer was last, on its way to the list

  const stopTimer = () => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
  };
  /** Every way of opening it: a close still waiting (the pointer left a moment ago) is called off. */
  const show = () => {
    stopTimer();
    from.current = null;
    setOpen(true);
  };
  const close = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
    from.current = null;
    // the focus never gets lost with the list: from inside it, it goes back to the row
    if (listRef.current?.contains(document.activeElement)) rowRef.current?.focus();
    setOpen(false);
  }, []);
  /** Closes after the delay; `again` starts the delay over, else a delay already running goes on. */
  const closeSoon = useCallback(
    (again: boolean) => {
      if (timer.current !== undefined && !again) return;
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(close, CLOSE_DELAY);
    },
    [close],
  );

  // While open: the pointer heading for the list keeps it; a press outside, the logo button or Escape close it.
  useEffect(() => {
    if (!open) return;
    const move = (e: PointerEvent) => {
      const list = listRef.current;
      if (e.pointerType !== 'mouse' || !from.current || !list) return;
      if (boxRef.current?.contains(e.target as Node)) return; // over the row or the list: kept by the box's handlers
      const r = list.getBoundingClientRect();
      const p = { x: e.clientX, y: e.clientY };
      const heading =
        getComputedStyle(list).position === 'absolute' &&
        inTriangle(p, from.current, { x: r.left, y: r.top - 4 }, { x: r.left, y: r.bottom + 4 });
      if (heading) {
        from.current = p;
        closeSoon(true); // still on the way: it waits again, and closes if the pointer rests here
      } else closeSoon(false);
    };
    const press = (e: Event) => {
      if (!boxRef.current?.contains(e.target as Node)) close();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('click', press, true); // capture: the logo button stops its click from going further
    window.addEventListener('keydown', key);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('click', press, true);
      window.removeEventListener('keydown', key);
    };
  }, [open, close, closeSoon]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  // Many modules: the list ends above the window's bottom and scrolls inside. In a short window it moves up so at least
  // a few rows show. Done again when the window changes size.
  useLayoutEffect(() => {
    if (!open) return;
    const fit = () => {
      const el = listRef.current;
      if (!el) return;
      el.style.removeProperty('top');
      el.style.maxHeight = '';
      if (getComputedStyle(el).position !== 'absolute') return; // under 860px it opens inside the menu
      const margin = 12;
      const least = Math.min(160, window.innerHeight - 2 * margin);
      let top = el.getBoundingClientRect().top;
      const room = window.innerHeight - top - margin;
      if (room < least) {
        const up = Math.min(top - margin, least - room);
        el.style.setProperty('top', `${-8 - up}px`, 'important');
        top -= up;
      }
      el.style.maxHeight = `${Math.max(40, window.innerHeight - top - margin)}px`;
    };
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, [open]);

  return (
    <div
      ref={boxRef}
      className={cx(s.sub, open && s.open)}
      onPointerEnter={(e) => {
        if (e.pointerType !== 'mouse') return; // touch and pen open it with a tap
        show();
      }}
      onPointerMove={(e) => {
        if (e.pointerType !== 'mouse') return;
        stopTimer();
        from.current = { x: e.clientX, y: e.clientY };
      }}
      onPointerLeave={(e) => {
        if (e.pointerType !== 'mouse' || !open) return;
        from.current = { x: e.clientX, y: e.clientY };
        closeSoon(true);
      }}
    >
      <button
        ref={rowRef}
        type="button"
        role="menuitem"
        aria-haspopup="menu"
        aria-expanded={open}
        className={cx(pop['pop-item'], open && s.lit)}
        onClick={(e) => {
          e.stopPropagation();
          // the click's own pointer: '' (or no mouse press, detail 0) is a key
          const native = e.nativeEvent as Partial<PointerEvent>;
          const kind = native.pointerType ?? (e.detail === 0 ? '' : 'mouse');
          if (kind === 'mouse')
            show(); // the hover opened it: a click keeps it
          else if (open) close();
          else show();
        }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowRight') {
            e.preventDefault();
            show();
            // into the list, on its first module
            requestAnimationFrame(() => listRef.current?.querySelector<HTMLElement>('[role^="menuitem"]')?.focus());
          }
        }}
      >
        <Icon name="film" />
        <span className="grow">Modules</span>
        <Icon name="right" className={s.more} />
      </button>
      {open && (
        <div
          ref={listRef}
          className={cx(css('app-menu'), pop.menu, s.flyout)}
          role="menu"
          aria-label="Modules"
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft') {
              e.preventDefault();
              close(); // the focus goes back to the Modules row
            }
          }}
        >
          {modules.map((m) => (
            <button
              key={m.id}
              type="button"
              role="menuitemradio"
              aria-checked={m.id === hereId}
              className={pop['pop-item']}
              onClick={() => {
                close();
                onGo(placePath('/canvas', m));
              }}
            >
              <span className="grow">{moduleName(m)}</span>
              {m.id === hereId ? <Icon name="check" /> : null}
            </button>
          ))}
          {canAdd && (
            <>
              <div className={css('menu-sep')} />
              <button
                type="button"
                role="menuitem"
                className={pop['pop-item']}
                onClick={() => {
                  close();
                  onNew();
                }}
              >
                <Icon name="plus" />
                <span className="grow">New module</span>
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** The open project's modules (its own canvas first), going to one, and making a new one: for both menus. */
function useModules(onPick: () => void) {
  const { here, top, rows } = useOpenProject();
  const navigate = useNavigate();
  const client = useQueryClient();
  if (!here || !top) return null;
  const modules = [top, ...rows.filter((p) => p.parent_id === top.id).sort((a, b) => a.id - b.id)];
  const go = (path: string) => {
    onPick();
    void navigate(path);
  };
  const newModule = async () => {
    onPick();
    const { projectDialog } = await import('../features/projects/projectDialog'); // fetched when first used: not in every page's load
    const made = await projectDialog({ parent: top, count: modules.length - 1 });
    if (!made) return;
    await client.invalidateQueries({ queryKey: ['projects'] });
    void navigate(placePath('/canvas', { ref: made.ref, parent_ref: top.ref }));
  };
  return { here, top, modules, go, newModule, canAdd: ['owner', 'manager', 'creator'].includes(top.role) };
}

/** The module's name in the bar: only the project's modules (the open one ticked) and New module for those who may
 *  make one. The menu around it is the shell's (AppShell.tsx). */
export function ModuleSwitch({ onPick }: { onPick: () => void }) {
  const found = useModules(onPick);
  if (!found) return null;
  const { here, modules, go, newModule, canAdd } = found;
  return (
    <>
      {modules.map((m) => (
        <button
          key={m.id}
          type="button"
          role="menuitemradio"
          aria-checked={m.id === here.id}
          className={pop['pop-item']}
          onClick={() => go(placePath('/canvas', m))}
        >
          <span className="grow">{moduleName(m)}</span>
          {m.id === here.id ? <Icon name="check" /> : null}
        </button>
      ))}
      {canAdd && (
        <>
          <div className={css('menu-sep')} />
          <button type="button" role="menuitem" className={pop['pop-item']} onClick={() => void newModule()}>
            <Icon name="plus" />
            <span className="grow">New module</span>
          </button>
        </>
      )}
    </>
  );
}

export function ProjectMenu({ onPick }: { onPick: () => void }) {
  const found = useModules(onPick);
  const user = useUser();
  const location = useLocation();
  if (!found) return null;
  const { here, top, modules, go, newModule, canAdd } = found;
  const at = pageOf(location.pathname);
  const workspace = PAGES.filter((p) => p.group && p.label && !p.under && !p.menu);
  return (
    <>
      <Link to="/home" role="menuitem" className={pop['pop-item']} onClick={onPick}>
        <Icon name="home" />
        <span className="grow">Home</span>
      </Link>
      <Link to={placePath('/project', top)} role="menuitem" className={pop['pop-item']} onClick={onPick}>
        <Icon name="folder" />
        <span className="grow">Project home</span>
      </Link>
      <ModulesItem modules={modules} hereId={here.id} canAdd={canAdd} onGo={go} onNew={() => void newModule()} />
      <Link
        to={placePath('/canvas', here).replace(/^\/canvas/, '/analytics')}
        role="menuitem"
        className={cx(pop['pop-item'], at === '/analytics' && pop.on)}
        onClick={onPick}
      >
        <Icon name="bars" />
        <span className="grow">Module analytics</span>
      </Link>
      <button
        type="button"
        role="menuitem"
        className={pop['pop-item']}
        onClick={() => {
          onPick();
          void import('../features/share/shareDialog').then(({ shareDialog }) =>
            shareDialog({
              projectId: top.id,
              projectName: top.name,
              me: user.id,
              link: shareLink(placePath('/canvas', here), user.public_url),
              admin: user.role === 'admin',
              publicUrl: user.public_url,
            }),
          );
        }}
      >
        <Icon name="people" />
        <span className="grow">Manage collaborators</span>
      </button>
      <div className={css('menu-sep')} />
      <button
        type="button"
        role="menuitem"
        className={pop['pop-item']}
        onClick={() => {
          onPick();
          void import('../features/shortcuts/shortcutSheet').then(({ shortcutSheet }) => shortcutSheet());
        }}
      >
        <Icon name="keyboard" />
        <span className="grow">Shortcuts</span>
      </button>
      <div className={css('menu-sep')} />
      {workspace.map((p) => (
        <Link key={p.path} to={p.path} role="menuitem" className={pop['pop-item']} onClick={onPick}>
          {p.icon && <Icon name={p.icon} />}
          <span className="grow">{p.label}</span>
        </Link>
      ))}
    </>
  );
}

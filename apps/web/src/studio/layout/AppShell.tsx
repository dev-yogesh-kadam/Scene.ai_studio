// The studio around every page (the classic showApp). Task 23 (calm the frame): on every page in the menu (Home, All
// projects, Library, Skills, Guide, Create and the settings pages) the menu is a sidebar that is part of the window,
// full height and flush left: the organization shown at its top, the pages, and at its foot the balance and your
// account. The canvas, a project's page and its analytics keep the whole width under one quiet bar across the top:
// the logo, which is the menu's button (Task 29: on a project's canvas the project's menu, Home first, elsewhere the
// pages), then where you are (Project › Module, whose button switches between the project's modules), and on the right
// the page's own buttons and your account, which holds the organization and the balance there. Under 860px every page
// has that bar, the sidebar folded into the logo's menu.

import { Suspense, lazy, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Link, Outlet, useLocation } from 'react-router';
import { openBugReport } from '../features/bug-report/openBugReport';
import { Icon } from '../../common/components/Icon/Icon';
import { BrandMark } from '../../common/components/BrandMark/BrandMark';
import { s as pop } from '../../common/components/Popover';
import { Segmented } from '../../common/components/Segmented';
import { tabTitle } from '../../common/format';
import { MOTIONS, THEMES, useAppearance } from '../../common/hooks/useAppearance';
import { useJobs, useStudioLive } from '../live';
import { PAGES, SIDEBAR_PAGES } from '../pages';
import { CreditBadge } from '../features/credits/credits';
import { OrgButton, OrgCard, OrgLinks, OrgList } from '../orgs';
import { pageOf, placeIds, placePath } from '../place';
import { consoleAddress, opensConsole, useSession } from '../session';
import { Crumbs, CrumbsProvider, useTrailState } from './crumbs';
import { Announcer } from './Announcer';
import { moduleName, useOpenProject } from './openProject';
import menu from './ProjectMenu.module.css';
import { Announcement, ShellTopBars } from './ShellBars';
import { TOPBAR_SLOT } from './topbarSlot';
import { classesOf } from '../../common/cx';
import css0 from '../../common/components/Icon/Icon.module.css';
import css1 from '../../common/components/Shared.module.css';
import css2 from '../../common/components/Shared2.module.css';
import css3 from '../../common/components/Shared3.module.css';
import css4 from '../../common/components/Shared4.module.css';
import css5 from '../../common/components/Spill.module.css';
import css6 from '../../common/landing/Landing2.module.css';
import css7 from '../../console/ConsoleShell.module.css';
import css8 from './AppShell.module.css';
import css9 from './AppShell2.module.css';
import css10 from './crumbs.module.css';
import css11 from '../pages/guide/GuidePage.module.css';
import css12 from '../pages/projects/projects.module.css';
const css = classesOf(css0, css1, css2, css3, css4, css5, css6, css7, css8, css9, css10, css11, css12);
// The project's menu is needed only on a project's canvas (a page loaded when opened, like it).
const ProjectMenu = lazy(() => import('./ProjectMenu').then((found) => ({ default: found.ProjectMenu })));
const ModuleSwitch = lazy(() => import('./ProjectMenu').then((found) => ({ default: found.ModuleSwitch })));

type Open = 'pages' | 'modules' | 'account' | 'org' | null;

export function AppShell() {
  useStudioLive();
  const location = useLocation();
  const at = pageOf(location.pathname);
  const narrow = useNarrow();
  const { trail, setTrail } = useTrailState();
  const [chosen, setOpen] = useState<Open>(null);
  const [seenPath, setSeenPath] = useState(location.pathname);
  const pagesButton = useRef<HTMLButtonElement>(null);
  const accountButton = useRef<HTMLButtonElement>(null);
  const orgButton = useRef<HTMLButtonElement>(null);
  const modulesButton = useRef<HTMLButtonElement>(null);
  const modulesMenu = useRef<HTMLDivElement>(null);
  const menuWrap = useRef<HTMLDivElement>(null);
  const [modulesAt, setModulesAt] = useState(0); // where the modules' list opens: under the module's name
  const pagesMenu = useRef<HTMLDivElement>(null);
  const accountMenu = useRef<HTMLDivElement>(null);
  const orgMenu = useRef<HTMLDivElement>(null);
  const railed = SIDEBAR_PAGES.includes(at) && !narrow;
  const onCanvas = at === '/canvas';
  // The logo is the menu's button. On a project's canvas the menu is the project's (Home, its home, modules,
  // collaborators, shortcuts), then the pages; the module's name beside it only switches between the modules.
  const { here, top } = useOpenProject();
  const named = onCanvas && !!placeIds(location.pathname).project;
  const inProject = named && !!here && !!top;
  // Moving to a page closes the menus. With the sidebar shown the pages' dropdown has nothing to open; without it the
  // organization is in the account menu.
  if (seenPath !== location.pathname) {
    setSeenPath(location.pathname);
    setOpen(null);
  }
  const open: Open = (railed && chosen === 'pages') || (!railed && chosen === 'org') ? null : chosen;
  const active = useJobs().filter((j) => j.status === 'queued' || j.status === 'running').length;

  const panels: Record<Exclude<Open, null>, [RefObject<HTMLDivElement | null>, RefObject<HTMLElement | null>]> = {
    pages: [pagesMenu, pagesButton],
    modules: [modulesMenu, modulesButton],
    account: [accountMenu, accountButton],
    org: [orgMenu, orgButton],
  };
  const [panel, button] = panels[open ?? 'account'];
  useDropdown(open, setOpen, panel, button);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [location.pathname]);

  const toggle = (which: Open) => (e: React.MouseEvent) => {
    e.stopPropagation();
    setOpen((o) => (o === which ? null : which));
  };
  const close = () => setOpen(null);
  const openModules = (e: React.MouseEvent) => {
    const wrap = menuWrap.current?.getBoundingClientRect();
    const at = modulesButton.current?.getBoundingClientRect();
    // under the module's name, kept inside the window (the list is 240px wide)
    if (wrap && at) setModulesAt(Math.max(0, Math.min(at.left - wrap.left, window.innerWidth - 248 - wrap.left)));
    toggle('modules')(e);
  };

  const pagesList = (inMenu: boolean) => <PagesList active={active} inMenu={inMenu} onPick={close} />;
  const account = (
    <div className={css('account-wrap')}>
      <WhoChip buttonRef={accountButton} open={open === 'account'} onClick={toggle('account')} />
      <AccountMenu menuRef={accountMenu} open={open === 'account'} onPick={close} railed={railed} />
    </div>
  );
  const badge = <span className={css('app-menu-badge' + (active ? '' : ' hidden'))} aria-hidden="true" />;
  return (
    <CrumbsProvider onTrail={setTrail}>
      <div
        className={css('shell studio ' + (railed ? 'railed' : 'compact') + (onCanvas ? ' on-canvas' : ''))}
        data-layout={railed ? 'railed' : 'compact'}
      >
        {railed ? (
          <aside className={css('sidebar')} aria-label="Scene.ai">
            <div className={css('side-org')}>
              <OrgButton buttonRef={orgButton} open={open === 'org'} onClick={toggle('org')} />
              {open === 'org' && (
                <div
                  ref={orgMenu}
                  className={css('app-menu org-menu') + ' ' + pop.menu}
                  role="menu"
                  aria-label="Organization"
                >
                  {/* the same list as the account menu's card (Task 29) */}
                  <OrgList onPick={close} />
                </div>
              )}
            </div>
            {pagesList(false)}
            <div className={css('side-foot')}>
              <CreditBadge className={css('side-credits')} wordClass={css('credit-word')} plain />
              {account}
            </div>
          </aside>
        ) : (
          <header className={css('topbar')}>
            <div ref={menuWrap} className={css('app-menu-wrap')}>
              {/* the logo is the menu's button; its dot says that jobs are running */}
              <button
                ref={pagesButton}
                type="button"
                className={css('logo-btn')}
                aria-haspopup="menu"
                aria-expanded={open === 'pages'}
                title="Menu"
                aria-label="Open the menu"
                onClick={toggle('pages')}
              >
                <BrandMark className={css('bar-logo')} />
                <Icon name="down" />
                {badge}
              </button>
              {onCanvas ? (
                <CanvasCrumbs
                  project={inProject ? top : null}
                  module={inProject && here ? moduleName(here) : ''}
                  named={named}
                  buttonRef={modulesButton}
                  open={open === 'modules'}
                  onClick={openModules}
                />
              ) : (
                <Crumbs trail={trail} />
              )}
              <div
                ref={pagesMenu}
                className={
                  css('app-menu' + (open === 'pages' ? '' : ' hidden')) +
                  ' ' +
                  pop.menu +
                  (inProject ? ' ' + menu['holds-flyout'] : '')
                }
                role="menu"
                aria-label={inProject ? 'Project' : 'Pages'}
              >
                {inProject ? (
                  <Suspense fallback={null}>
                    <ProjectMenu onPick={close} />
                  </Suspense>
                ) : (
                  pagesList(true)
                )}
              </div>
              {inProject && (
                <div
                  ref={modulesMenu}
                  className={css('app-menu modules-menu' + (open === 'modules' ? '' : ' hidden')) + ' ' + pop.menu}
                  style={{ left: modulesAt }}
                  role="menu"
                  aria-label="Switch module"
                >
                  <Suspense fallback={null}>
                    <ModuleSwitch onPick={close} />
                  </Suspense>
                </div>
              )}
            </div>
            <div className={css('topbar-right')}>
              {/* a page's own buttons go first (the canvas: who is here, Share, the panel) */}
              <div id={TOPBAR_SLOT} className={css('topbar-slot')} />
              {/* the balance, always seen, just before the account (Task 29) */}
              <CreditBadge className={css('bar-credits')} wordClass={css('bar-credit-word')} />
              {account}
            </div>
          </header>
        )}
        {/* A new page settles in, rising a few pixels as it appears: only moving to a page does this. */}
        {/* the canvas fills the page: no margin round it, nothing scrolls */}
        <main className={css(onCanvas ? 'view entering full' : 'view entering')} key={location.pathname}>
          <PageTitle at={at} />
          <Outlet />
        </main>
      </div>
      <ShellTopBars />
      <Announcement />
      <Announcer />
    </CrumbsProvider>
  );
}

/** The name of the page on the browser tab, set before the page's own (a project's canvas puts its name there). */
function PageTitle({ at }: { at: string }) {
  useEffect(() => {
    tabTitle(PAGES.find((p) => p.path === at)?.label);
  }, [at]);
  return null;
}

/** Where you are on a canvas, beside the logo: the project (a link to its page) › the module, whose button opens the
 *  list of the project's modules, to switch (the whole menu is the logo's). The canvas of all work says so. */
function CanvasCrumbs({
  project,
  module,
  named,
  buttonRef,
  open,
  onClick,
}: {
  project: { name: string; ref?: string } | null;
  module: string;
  named: boolean; // the address names a project: until it is known, nothing (not "All work" for a moment)
  buttonRef: RefObject<HTMLButtonElement | null>;
  open: boolean;
  onClick: (e: React.MouseEvent) => void;
}) {
  if (!project)
    return named ? null : (
      <nav className={css('crumbs canvas-crumbs')} aria-label="Where you are">
        <b>All work</b>
      </nav>
    );
  return (
    <nav className={css('crumbs canvas-crumbs')} aria-label="Where you are">
      <Link
        className={css('crumb-project')}
        to={placePath('/project', project)}
        title="Open the project: its NeuralCore, its modules and who is in it"
      >
        {project.name}
      </Link>
      <span className={css('crumb-sep')} aria-hidden="true">
        <Icon name="right" />
      </span>
      <button
        ref={buttonRef}
        type="button"
        className={css('crumb-menu')}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Switch to another module of this project"
        onClick={onClick}
      >
        <span className="sr-only">Switch module: </span>
        <b>{module}</b>
        <Icon name="chevron" />
      </button>
    </nav>
  );
}

/** The pages and the queue: in the sidebar or the dropdown. */
function PagesList({ active, inMenu, onPick }: { active: number; inMenu: boolean; onPick: () => void }) {
  const location = useLocation();
  const at = PAGES.find((p) => p.path === pageOf(location.pathname));
  const shown = PAGES.filter((p) => !p.under && !p.menu);
  return (
    <>
      <nav className={inMenu ? undefined : css('nav')} aria-label="Pages" role={inMenu ? 'group' : undefined}>
        {shown.map((p, i) => (
          <PageLink key={p.path} page={p} lit={p.path === (at?.under || at?.path)} inMenu={inMenu} onPick={onPick}>
            {p.group && p.group !== shown[i - 1]?.group ? <div className={css('nav-label')}>{p.group}</div> : null}
          </PageLink>
        ))}
      </nav>
      <div className={css('menu-sep')} />
      {/* Says that something is being made; the whole queue is in the admin console. */}
      <span className={css('working' + (active ? '' : ' hidden'))}>
        <i className={css('cell-mark stepping')} />
        {active === 1 ? '1 job in the queue' : `${active} jobs in the queue`}
      </span>
    </>
  );
}

function PageLink({
  page,
  lit,
  inMenu,
  onPick,
  children,
}: {
  page: (typeof PAGES)[number];
  lit: boolean;
  inMenu: boolean; // in the dropdown, a menu's item; on the sidebar, a link
  onPick: () => void;
  children?: ReactNode;
}) {
  return (
    <>
      {children}
      <Link
        to={page.path}
        role={inMenu ? 'menuitem' : undefined}
        aria-current={lit ? 'page' : undefined}
        className={inMenu ? pop['pop-item'] + (lit ? ' ' + pop.on : '') : css(lit ? 'on' : '')}
        onClick={onPick}
      >
        {page.icon && <Icon name={page.icon} />}
        <span className="grow">{page.label}</span>
      </Link>
    </>
  );
}

function WhoChip({
  buttonRef,
  open,
  onClick,
}: {
  buttonRef: RefObject<HTMLButtonElement | null>;
  open: boolean;
  onClick: (e: React.MouseEvent) => void;
}) {
  const { user } = useSession();
  return (
    <button
      ref={buttonRef}
      type="button"
      className={css('who-chip')}
      aria-haspopup="menu"
      aria-expanded={open}
      onClick={onClick}
    >
      <span className={css('avatar')} aria-hidden="true">
        {(user.name[0] || '?').toUpperCase()}
      </span>
      <span className={css('who-name')}>{user.name}</span>
      <span className={css('unseen')}>: your account</span>
    </button>
  );
}

function AccountMenu({
  menuRef,
  open,
  onPick,
  railed,
}: {
  menuRef: RefObject<HTMLDivElement | null>;
  open: boolean;
  onPick: () => void;
  railed: boolean; // the sidebar holds the organization; without it, this menu does (the balance is in the bar)
}) {
  const { user, signOut } = useSession();
  const appearance = useAppearance();
  const location = useLocation();
  const settings = PAGES.filter((p) => p.menu);
  // Task 29: the card's switch button opens the list of organizations over this menu; Escape (or its first row) comes
  // back here, to the switch button. The menu closed, it opens on the card again.
  const [orgs, setOrgs] = useState(false);
  const switchButton = useRef<HTMLButtonElement>(null);
  const listed = useRef<HTMLDivElement>(null);
  const back = useRef(false);
  if (!open && orgs) setOrgs(false);
  useEffect(() => {
    if (orgs) {
      const list = listed.current;
      (
        list?.querySelector<HTMLElement>('[aria-checked="true"]') ?? list?.querySelector<HTMLElement>('button')
      )?.focus();
    } else if (back.current) {
      back.current = false;
      switchButton.current?.focus();
    }
  }, [orgs]);
  return (
    <div
      ref={menuRef}
      className={css('app-menu account-menu' + (open ? '' : ' hidden')) + ' ' + pop.menu}
      role="menu"
      aria-label="Account"
    >
      {orgs ? (
        <div ref={listed}>
          <OrgList
            onPick={onPick}
            onBack={() => {
              back.current = true;
              setOrgs(false);
            }}
          />
        </div>
      ) : (
        accountRows()
      )}
    </div>
  );

  function accountRows() {
    return (
      <>
        <div className={css('app-menu-who')}>
          <div className={css('avatar')}>{(user.name[0] || '?').toUpperCase()}</div>
          <div className={css('who')}>
            <b>{user.name}</b>
            <span>{user.email}</span>
          </div>
        </div>
        {/* the organization shown (only a view: the server never uses it for access or for who pays), as a card with a
          switch button, then its pages (Task 29) */}
        {!user.viewing && (
          <>
            <div className={css('menu-sep')} />
            <OrgCard onSwitch={() => setOrgs(true)} chip={!railed} switchRef={switchButton} />
            <OrgLinks onPick={onPick} />
          </>
        )}
        <div className={css('menu-sep')} />
        {settings.map((p) => (
          <Link
            key={p.path}
            to={p.path}
            role="menuitem"
            className={pop['pop-item'] + (pageOf(location.pathname) === p.path ? ' ' + pop.on : '')}
            onClick={onPick}
          >
            {p.icon && <Icon name={p.icon} />}
            <span className="grow">{p.label}</span>
          </Link>
        ))}
        {/* Studio accounts (was Manage team): every account and Studio invites, for Studio admins only. Organizations are
          run from their own settings, never from here. */}
        {user.role === 'admin' && !user.viewing && (
          <Link
            to="/settings/team"
            role="menuitem"
            className={pop['pop-item'] + (location.pathname.startsWith('/settings/team') ? ' ' + pop.on : '')}
            onClick={onPick}
          >
            <Icon name="people" />
            <span className="grow">Studio accounts</span>
          </Link>
        )}
        {/* The admin console is a site of its own, on its own port and sign-in: it opens in a tab of its own. */}
        {opensConsole(user) && (
          <a
            href={consoleAddress(user)}
            target="_blank"
            rel="noopener"
            role="menuitem"
            className={pop['pop-item']}
            onClick={onPick}
          >
            <Icon name="shield" />
            <span className="grow">Admin console</span>
          </a>
        )}
        {/* Report a bug from any page; none in an admin's read-only view (the server refuses it there too) */}
        {!user.viewing && (
          <button
            role="menuitem"
            className={pop['pop-item']}
            onClick={() => {
              onPick();
              openBugReport();
            }}
          >
            <Icon name="bug" />
            Report a bug
          </button>
        )}
        {/* the theme's choices are the menu's radio items (a menu holds no plain buttons), in a group named Theme */}
        <div className={css('menu-row')} role="group" aria-label="Theme">
          Theme
          <Segmented choices={THEMES} current={appearance.theme} onPick={appearance.setTheme} inMenu />
        </div>
        {/* Motion: Full (the default), Less (calm: nothing moves by itself, springs become short fades) or Auto (as this
          computer asks), kept in this browser like the theme (public/theme.js applies it before the page paints) */}
        <div className={css('menu-row')} role="group" aria-label="Motion">
          Motion
          <Segmented choices={MOTIONS} current={appearance.motion} onPick={appearance.setMotion} inMenu />
        </div>
        <button role="menuitem" className={pop['pop-item']} onClick={() => void signOut()}>
          <Icon name="logout" />
          Sign out
        </button>
      </>
    );
  }
}

/** One dropdown open at a time; a click outside it or Escape closes it (Escape gives the focus back to its button).
 *  Opening one puts the focus on its first item. */
function useDropdown(
  open: Open,
  setOpen: (o: Open) => void,
  panel: RefObject<HTMLElement | null>,
  button: RefObject<HTMLElement | null>,
) {
  useEffect(() => {
    if (!open) return;
    const items = panel.current ? [...panel.current.getElementsByTagName('*')] : [];
    (items.find((n) => n.tagName === 'A' || n.tagName === 'BUTTON') as HTMLElement | undefined)?.focus();
    const close = (e: Event) => {
      if (e.type === 'keydown' && (e as KeyboardEvent).key !== 'Escape') return;
      if (e.type === 'click' && panel.current && e.composedPath().includes(panel.current)) return;
      setOpen(null);
      if (e.type === 'keydown') button.current?.focus();
    };
    window.addEventListener('click', close);
    window.addEventListener('keydown', close);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('keydown', close);
    };
  }, [open, setOpen, panel, button]);
}

/** Below 860px the sidebar folds into the dropdown. */
function useNarrow() {
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 860px)').matches);
  useEffect(() => {
    const query = window.matchMedia('(max-width: 860px)');
    const change = () => setNarrow(query.matches);
    query.addEventListener('change', change);
    return () => query.removeEventListener('change', change);
  }, []);
  return narrow;
}

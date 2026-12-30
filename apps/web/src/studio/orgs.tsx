// Organizations on the page (api/orgs.py), the part every page needs: the person's organizations, the one the page
// shows now, the switcher and the sidebar's first row. The screens and windows (someone in none, New organization, an
// older project's notice and its move) are in orgDialogs.tsx, loaded only by the pages that show them.
//
// The organization shown is only a view, remembered per person in this browser (scene.org.<user id>): the server never
// uses it to decide access or who pays. Work started outside a project names it ("org"), and the server checks that
// the person is in it before it makes their Quick creations project there.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, useSyncExternalStore, type MouseEvent, type RefObject } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { api } from '../common/api';
import { Icon } from '../common/components/Icon/Icon';
import { BrandMark } from '../common/components/BrandMark/BrandMark';
import { s as pop } from '../common/components/Popover';
import { prefs } from '../common/prefs';
import s from './orgs.module.css';
import { useSession } from './session';

/** An organization role (Task 32): 'member' is the stored name of a Creator; an old 'admin' works as a Manager. */
export type OrgRole = 'owner' | 'manager' | 'member' | 'viewer' | 'admin';
export type Org = {
  ref: string;
  name: string;
  role: OrgRole;
  public_links: boolean;
  people: number;
  /** requests for a higher limit waiting for me to decide there (Task 6) */
  requests?: number;
  /** a Studio admin here as its Owner, not a member (opened from "All organizations") */
  as_admin?: boolean;
  /** Task 33: someone has made something there (once yes, it stays yes): Home shows the Screening Room, not the steps */
  started?: boolean;
};

/** Task 33 with Task 32's roles: a Viewer makes nothing, so has no first steps and no New project. */
export const isViewer = (org: { role: string } | null | undefined) => org?.role === 'viewer';
/** Task 33: Home's first steps, only while nobody has made anything in the organization, and never for a Viewer. */
export const showsFirstSteps = (org: { role: string; started?: boolean }) => !org.started && !isViewer(org);
type OrgList = { orgs: Org[]; older: boolean; studio_admin?: boolean };

export const ORGS = ['orgs'];
export const ROLE_LABEL: Record<OrgRole, string> = {
  owner: 'Owner',
  manager: 'Manager',
  member: 'Creator',
  viewer: 'Viewer',
  admin: 'Manager',
};
/** What each role may do, one line each (the same words as the Guide and the server's orgs.ABOUT). */
export const ROLE_ABOUT: Record<string, string> = {
  manager: 'Makes projects, manages the ones they made or are added to, adds Creators and Viewers.',
  member: 'Makes projects and generates; sees only the projects they made or are added to.',
  viewer: 'Only looks: sees the projects they are added to, plays and downloads.',
};
/** Whether this role makes and spends there (every role but Viewer). */
export const mayCreate = (role?: OrgRole | null) => !!role && role !== 'viewer';
/** The words a Viewer sees where making is hidden (the server says the same, orgs.VIEW_ONLY). */
export const viewOnly = (name: string) => `You can view projects in ${name}. Ask its owner if you need to create.`;
/** What the switcher's "Older projects" holds: projects and items from before organizations. */
export const OLDER = 'older';
export const OLDER_WORDS = 'Move this project to an organization to keep creating.';

export function useOrgList() {
  return useQuery<OrgList>({ queryKey: ORGS, queryFn: () => api<OrgList>('/api/orgs'), staleTime: 30_000 });
}

// ---------------------------------------------------------------- the organization shown, per person in this browser

const listeners = new Set<() => void>();
const keyOf = (userId: number) => `scene.org.${userId}`;
// A Studio admin's organization opened from "All organizations" (one they are not in): {ref, name}, per person
const visitKey = (userId: number) => `scene.org.visit.${userId}`;
type Visit = { ref: string; name: string };
const readVisit = (userId: number): Visit | null => {
  try {
    const found = JSON.parse(prefs.get(visitKey(userId)) || 'null') as Visit | null;
    return found && typeof found.ref === 'string' ? found : null;
  } catch {
    return null;
  }
};
let visitNow = ''; // the ref of the organization a Studio admin opened (not theirs), for the project list's address

/** A Studio admin opens an organization they are not in: it is shown as theirs (as its Owner), marked. */
export function visitOrg(userId: number, org: Visit) {
  visitNow = org.ref; // at once: the project list asked next names it
  prefs.set(visitKey(userId), JSON.stringify({ ref: org.ref, name: org.name }));
  prefs.set(keyOf(userId), org.ref);
  listeners.forEach((listener) => listener());
}

/** The organization a Studio admin opened from "All organizations" (its ref), or "" : /api/projects?org= asks for
 *  its projects (the server checks the admin). */
export const visitingRef = () => visitNow;
let shownNow = ''; // the ref the page shows now (or OLDER), for code outside React that names it (submitting a job)

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Show this organization (its ref), or the older projects (OLDER). Only a view. */
export function chooseOrg(userId: number, ref: string) {
  if (prefs.get(keyOf(userId)) === ref) return;
  prefs.set(keyOf(userId), ref);
  listeners.forEach((listener) => listener());
}

/** The organization the page shows now, for work started outside a project ("" for none, or the older projects). */
export const currentOrgRef = () => (shownNow === OLDER ? '' : shownNow);

export function useCurrentOrg() {
  const { user } = useSession();
  const list = useOrgList();
  const stored = useSyncExternalStore(subscribe, () => prefs.get(keyOf(user.id)));
  const visitText = useSyncExternalStore(subscribe, () => prefs.get(visitKey(user.id)));
  const orgs = list.data?.orgs ?? [];
  const older = !!list.data?.older;
  const studioAdmin = !!list.data?.studio_admin && !user.viewing;
  let current = orgs.find((o) => o.ref === stored) ?? null;
  const visit = visitText ? readVisit(user.id) : null;
  if (!current && studioAdmin && visit && visit.ref === stored)
    current = { ref: visit.ref, name: visit.name, role: 'owner', public_links: true, people: 0, as_admin: true };
  const visiting = current?.as_admin ? current.ref : '';
  let isOlder = stored === OLDER && older;
  if (!current && !isOlder) {
    current = orgs[0] ?? null;
    isOlder = !current && older;
  }
  const shownRef = current ? current.ref : isOlder ? OLDER : '';
  useEffect(() => {
    shownNow = shownRef;
    visitNow = visiting;
  }, [shownRef, visiting]);
  return {
    loading: list.isPending,
    error: list.isError ? list.error : null,
    retry: () => void list.refetch(),
    orgs,
    older,
    current,
    isOlder,
    /** the signed-in person is a Studio admin (not while viewing as someone): "All organizations" */
    studioAdmin,
    /** the ref of the organization a Studio admin opened that they are not in, or "" */
    visiting,
    /** In no organization: the page shows the screen to make or join one. */
    none: list.isSuccess && orgs.length === 0,
    choose: (ref: string) => chooseOrg(user.id, ref),
  };
}

/** Whether a project row belongs to what the page shows now. */
export function inShown(
  p: { org?: { ref: string } | null; older?: boolean },
  shown: { current: Org | null; isOlder: boolean },
) {
  if (shown.isOlder) return !p.org;
  return !!shown.current && p.org?.ref === shown.current.ref;
}

// ---------------------------------------------------------------- the switcher: the sidebar's first row, the account menu

const ORG_PAGE = '/settings/organization';
export type OrgPage = 'settings' | 'team' | 'analytics' | 'plan';
/** The organization's pages (Task 35), each at its own address, in the account menu under its card and in the settings
 *  side menu: Organization settings, Manage team, Analytics, Plan and credits. */
export const ORG_LINKS = [
  ['settings', ORG_PAGE, 'Organization settings', 'people'],
  ['team', '/settings/team', 'Manage team', 'addperson'],
  ['analytics', '/settings/analytics', 'Analytics', 'bars'],
  ['plan', '/settings/plan', 'Plan and credits', 'gem'],
] as const;
/** Which of them each role sees (Task 35, fix 18; the server's orgs.PAGES refuses the same): a Studio admin as the
 *  Owner. Plan and credits is everyone's. */
const PAGES: Record<OrgPage, readonly OrgRole[]> = {
  settings: ['owner'],
  team: ['owner', 'manager', 'admin'],
  analytics: ['owner'],
  plan: ['owner', 'manager', 'admin', 'member', 'viewer'],
};
/** The role someone acts with in an organization: the Owner's for a Studio admin (in it or not, never while viewing). */
export const actingRole = (org: Org | null, studioAdmin: boolean): OrgRole | null =>
  !org ? null : org.as_admin || studioAdmin ? 'owner' : org.role;
export const seesPage = (role: OrgRole | null, page: OrgPage) => !!role && PAGES[page].includes(role);
/** Whether "Leave organization" shows for it (Task 35, fix 18): anyone in it but its stored Owner, a Studio admin who
 *  is in it too (their stored role decides, never the Owner's rights they act with); never an organization a Studio
 *  admin only opened from All organizations (`as_admin`: not in it, nothing to leave). */
export const mayLeave = (org: Org | null) => !!org && !org.as_admin && org.role !== 'owner';

/** The organization's pages the person sees for the organization shown (none for the older projects or none). */
export function useOrgLinks() {
  const shown = useCurrentOrg();
  const role = shown.isOlder ? null : actingRole(shown.current, shown.studioAdmin);
  return ORG_LINKS.filter(([page]) => seesPage(role, page)).map(
    ([, to, label, icon]) => [to, label, icon] as [string, string, (typeof ORG_LINKS)[number][3]],
  );
}

const people = (n: number) => (n === 1 ? '1 member' : `${n.toLocaleString('en-US')} members`);
const waitingWords = (n: number) => `${n} waiting ${n === 1 ? 'request' : 'requests'}`;

/** An organization's tile: its first letter (a folder for the older projects). */
function Tile({ name }: { name: string | null }) {
  return (
    <span className={s.tile} aria-hidden="true">
      {name == null ? <Icon name="folder" /> : (name.trim()[0] || '?').toUpperCase()}
    </span>
  );
}

/** Task 29: the organization shown, as a card in the account menu under the name and email: its tile, name, role,
 *  members and a button to switch. The list (OrgList) replaces the menu's content, so the button opens no popup of its
 *  own: it has no aria-haspopup or aria-expanded, only its name. A click anywhere on the card opens the list too. `chip`: where
 *  there is no sidebar (the canvas, a narrow window) the card is where the page says which organization it shows. */
export function OrgCard({
  onSwitch,
  chip = false,
  switchRef,
}: {
  onSwitch: () => void;
  chip?: boolean;
  switchRef?: RefObject<HTMLButtonElement | null>;
}) {
  const shown = useCurrentOrg();
  if (shown.loading || shown.error) return null;
  const org = shown.isOlder ? null : shown.current;
  const name = org ? org.name : shown.isOlder ? 'Older projects' : 'No organization yet';
  const waiting = org?.requests || 0;
  return (
    <div className={s.card} role="group" aria-label="Organization">
      <div className={s.cardHead}>Organization</div>
      {/* the card itself opens the list for a pointer; the switch button is the one control for the keyboard */}
      <div className={s.cardBody} data-testid={chip ? 'org-chip' : 'org-card'} onClick={onSwitch} title={name}>
        <Tile name={shown.isOlder ? null : name} />
        <span className={s.cardWords}>
          <b className={s.chipName}>{name}</b>
          {org ? (
            <span className={s.cardMeta}>
              <span className={s.roleChip}>{org.as_admin ? 'Studio admin' : ROLE_LABEL[org.role]}</span>
              <span>{people(org.people)}</span>
            </span>
          ) : null}
        </span>
        {waiting ? (
          <span
            className={s.count}
            data-testid={chip ? 'org-chip-requests' : undefined}
            aria-label={waitingWords(waiting)}
            title="Requests for a higher limit wait for you"
          >
            {waiting}
          </span>
        ) : null}
        <button
          ref={switchRef}
          type="button"
          role="menuitem"
          className={s.switchBtn}
          aria-label="Switch organization"
          title="Switch organization"
          onClick={(e) => {
            e.stopPropagation();
            onSwitch();
          }}
        >
          <Icon name="switch" />
        </button>
      </div>
    </div>
  );
}

/** The organization's pages under the card, for the one shown (none for the older projects), with its waiting requests
 *  on Organization settings. */
export function OrgLinks({ onPick }: { onPick: () => void }) {
  const shown = useCurrentOrg();
  const links = useOrgLinks();
  if (shown.loading || shown.error || shown.isOlder || !shown.current) return null;
  const waiting = shown.current.requests || 0;
  return (
    <>
      {links.map(([to, label, icon]) => (
        <Link key={to} to={to} role="menuitem" className={pop['pop-item']} onClick={onPick}>
          <Icon name={icon} />
          <span className="grow">{label}</span>
          {to === ORG_PAGE && waiting ? (
            <span className={s.count} data-testid="org-requests-count" aria-label={waitingWords(waiting)}>
              {waiting}
            </span>
          ) : null}
        </Link>
      ))}
    </>
  );
}

/** Every organization (tile, name, role; the one shown ticked), Older projects where there are any, and New
 *  organization last. Choosing one shows it and goes to All projects, which lists its projects (the one already ticked
 *  too). The same list from the account menu's card (`onBack`: its first row goes back to the menu, as Escape does) and
 *  from the sidebar's first row. */
export function OrgList({ onPick, onBack }: { onPick: () => void; onBack?: () => void }) {
  const shown = useCurrentOrg();
  const { user } = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const client = useQueryClient();
  if (shown.loading || shown.error) return null;
  const go = (ref: string) => {
    shown.choose(ref); // set before All projects is drawn: the old organization's projects never show there
    onPick();
    void navigate('/projects', { replace: location.pathname === '/projects' });
  };
  return (
    <div
      role="group"
      aria-label="Organizations"
      className={s.list}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !onBack) return;
        e.stopPropagation(); // one step back: the account menu stays open
        e.preventDefault();
        onBack();
      }}
    >
      {onBack ? (
        <button type="button" role="menuitem" className={pop['pop-item'] + ' ' + s.back} onClick={onBack}>
          <Icon name="arrowleft" />
          <span className="grow">Organizations</span>
        </button>
      ) : (
        <div className={s.listHead}>Organizations</div>
      )}
      <div className={s.rows}>
        {(shown.current?.as_admin ? [shown.current, ...shown.orgs] : shown.orgs).map((o) => {
          const on = !shown.isOlder && shown.current?.ref === o.ref;
          return (
            <button
              key={o.ref}
              type="button"
              role="menuitemradio"
              aria-checked={on}
              className={pop['pop-item'] + ' ' + s.orgItem}
              title={o.name}
              onClick={() => go(o.ref)}
            >
              <Tile name={o.name} />
              <span className={s.itemName}>{o.name}</span>
              {o.requests ? (
                <span className={s.count} aria-label={waitingWords(o.requests)}>
                  {o.requests}
                </span>
              ) : null}
              <span className={s.role}>{o.as_admin ? 'Studio admin' : ROLE_LABEL[o.role]}</span>
              <span className={s.mark} aria-hidden="true">
                {on ? <Icon name="check" /> : null}
              </span>
            </button>
          );
        })}
        {shown.older && (
          <button
            type="button"
            role="menuitemradio"
            aria-checked={shown.isOlder}
            className={pop['pop-item'] + ' ' + s.orgItem}
            onClick={() => go(OLDER)}
          >
            <Tile name={null} />
            <span className={s.itemName}>Older projects</span>
            <span className={s.mark} aria-hidden="true">
              {shown.isOlder ? <Icon name="check" /> : null}
            </span>
          </button>
        )}
      </div>
      {shown.studioAdmin && (
        <AllOrgs
          onPick={(o) => {
            visitOrg(user.id, o);
            void client.invalidateQueries({ queryKey: ['projects'] });
            onPick();
            void navigate('/projects', { replace: location.pathname === '/projects' });
          }}
        />
      )}
      <div className={s.sep} />
      <button
        type="button"
        role="menuitem"
        className={pop['pop-item']}
        onClick={() => {
          onPick();
          void import('./orgDialogs').then(({ newOrgDialog }) =>
            newOrgDialog(user.id).then((made) => made && navigate('/projects')),
          );
        }}
      >
        <Icon name="plus" />
        New organization
      </button>
      {/* Task 35 (fix 18): anyone but its Owner leaves the organization shown from here (a Studio admin who is not
          in it has nothing to leave) */}
      {!shown.isOlder && mayLeave(shown.current) && (
        <button
          type="button"
          role="menuitem"
          className={pop['pop-item']}
          data-testid="leave-org"
          onClick={() => {
            const org = shown.current!;
            onPick();
            void leaveOrg(org, user.id).then((left) => {
              if (!left) return;
              void client.invalidateQueries();
              void navigate('/projects');
            });
          }}
        >
          <Icon name="arrowleft" />
          <span className="grow">Leave organization</span>
        </button>
      )}
    </div>
  );
}

/** Leave an organization (not its Owner), after asking: they lose its projects at once; what they made stays. */
async function leaveOrg(org: Org, userId: number) {
  const { ask } = await import('../common/components/Dialog');
  const yes = await ask({
    title: `Leave ${org.name}?`,
    message: `You lose every project of ${org.name} at once. What you made there stays in it. You can come back only with a new invite.`,
    confirm: 'Leave',
    danger: true,
  });
  if (!yes) return false;
  try {
    await api(`/api/orgs/${org.ref}/members/${userId}`, { method: 'DELETE' });
    return true;
  } catch (e) {
    await ask({ title: "Couldn't leave", message: (e as Error).message, confirm: 'OK', cancel: null });
    return false;
  }
}

/** A Studio admin's "All organizations": every organization, searched by name, after their own. Opening one shows all
 *  its projects, marked "You are here as Studio admin" (api/orgs.py, GET /api/orgs/all; the server checks the admin). */
function AllOrgs({ onPick }: { onPick: (org: { ref: string; name: string }) => void }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const found = useQuery<{ orgs: { ref: string; name: string; people: number }[] }>({
    queryKey: ['orgs-all', q],
    queryFn: () => api('/api/orgs/all?q=' + encodeURIComponent(q)),
    enabled: open,
    staleTime: 10_000,
  });
  return (
    <div className={s.allOrgs}>
      <div className={s.sep} />
      {!open ? (
        <button type="button" role="menuitem" className={pop['pop-item']} onClick={() => setOpen(true)}>
          <Icon name="search" />
          <span className="grow">All organizations</span>
        </button>
      ) : (
        <>
          <div className={s.listHead}>All organizations</div>
          <input
            type="search"
            className={s.allSearch}
            aria-label="Search all organizations"
            placeholder="Search by name"
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.stopPropagation()}
          />
          <div className={s.rows} data-testid="all-orgs">
            {(found.data?.orgs ?? []).map((o) => (
              <button
                key={o.ref}
                type="button"
                role="menuitem"
                className={pop['pop-item'] + ' ' + s.orgItem}
                title={o.name}
                onClick={() => onPick(o)}
              >
                <Tile name={o.name} />
                <span className={s.itemName}>{o.name}</span>
                <span className={s.role}>{people(o.people)}</span>
              </button>
            ))}
            {found.isSuccess && !found.data.orgs.length ? <p className={s.listHead}>None found.</p> : null}
          </div>
        </>
      )}
    </div>
  );
}

/** The organization shown now, as the first row of the sidebar: its name, "Organization" and an up/down chevron. It
 *  opens OrgList, the same list as the account menu's card (the menu is the shell's, AppShell.tsx). With requests for a higher limit waiting, their count. */
export function OrgButton({
  buttonRef,
  open,
  onClick,
}: {
  buttonRef: RefObject<HTMLButtonElement | null>;
  open: boolean;
  onClick: (e: MouseEvent) => void;
}) {
  const shown = useCurrentOrg();
  if (shown.loading || shown.error || (!shown.current && !shown.isOlder)) return null;
  const name = shown.isOlder ? 'Older projects' : shown.current!.name;
  const waiting = !shown.isOlder ? shown.current?.requests || 0 : 0;
  return (
    <button
      ref={buttonRef}
      type="button"
      className={s.orgRow}
      aria-haspopup="menu"
      aria-expanded={open}
      title={'Showing ' + name + '. Change it here.'}
      data-testid="org-chip"
      onClick={onClick}
    >
      <BrandMark className={s.orgMark} />
      <span className={s.orgWords}>
        <b className={s.chipName}>{name}</b>
        <span>Organization</span>
      </span>
      {waiting ? (
        <>
          <span className={s.count} data-testid="org-chip-requests" title="Requests for a higher limit wait for you">
            {waiting}
          </span>
          <span className="sr-only">{waiting === 1 ? ' request waiting' : ' requests waiting'}</span>
        </>
      ) : null}
      <Icon name="chevron" />
    </button>
  );
}

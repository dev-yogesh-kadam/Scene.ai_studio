// Organizations on the page (api/orgs.py), the part every page needs: the person's organizations, the one the page
// shows now, the switcher and the sidebar's first row. The screens and windows (someone in none, New organization, an
// older project's notice and its move) are in orgDialogs.tsx, loaded only by the pages that show them.
//
// The organization shown is only a view, remembered per person in this browser (scene.org.<user id>): the server never
// uses it to decide access or who pays. Work started outside a project names it ("org"), and the server checks that
// the person is in it before it makes their Quick creations project there.

import { useQuery } from '@tanstack/react-query';
import { useEffect, useSyncExternalStore, type MouseEvent, type RefObject } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { api } from '../common/api';
import { Icon } from '../common/components/Icon/Icon';
import { BrandMark } from '../common/components/BrandMark/BrandMark';
import { s as pop } from '../common/components/Popover';
import { prefs } from '../common/prefs';
import s from './orgs.module.css';
import { useSession } from './session';

export type OrgRole = 'owner' | 'admin' | 'member';
export type Org = {
  ref: string;
  name: string;
  role: OrgRole;
  public_links: boolean;
  people: number;
  /** requests for a higher limit waiting for me to decide there (Task 6) */
  requests?: number;
};
type OrgList = { orgs: Org[]; older: boolean };

export const ORGS = ['orgs'];
export const ROLE_LABEL: Record<OrgRole, string> = { owner: 'Owner', admin: 'Admin', member: 'Member' };
/** What the switcher's "Older projects" holds: projects and items from before organizations. */
export const OLDER = 'older';
export const OLDER_WORDS = 'Move this project to an organization to keep creating.';

export function useOrgList() {
  return useQuery<OrgList>({ queryKey: ORGS, queryFn: () => api<OrgList>('/api/orgs'), staleTime: 30_000 });
}

// ---------------------------------------------------------------- the organization shown, per person in this browser

const listeners = new Set<() => void>();
const keyOf = (userId: number) => `scene.org.${userId}`;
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
  const orgs = list.data?.orgs ?? [];
  const older = !!list.data?.older;
  let current = orgs.find((o) => o.ref === stored) ?? null;
  let isOlder = stored === OLDER && older;
  if (!current && !isOlder) {
    current = orgs[0] ?? null;
    isOlder = !current && older;
  }
  const shownRef = current ? current.ref : isOlder ? OLDER : '';
  useEffect(() => {
    shownNow = shownRef;
  }, [shownRef]);
  return {
    loading: list.isPending,
    error: list.isError ? list.error : null,
    retry: () => void list.refetch(),
    orgs,
    older,
    current,
    isOlder,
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
/** The organization's pages, in the account menu under its card and in the settings side menu. Manage team is a part
 *  of Organization settings (Task 6), not a page of its own. Usage is a part of it too, reached there (and by
 *  /settings/organization#usage), never from the account menu (Task 29, Fix 10: a project's own usage is in its
 *  analytics). */
export const ORG_LINKS = [
  [ORG_PAGE, 'Organization settings', 'people'],
  [ORG_PAGE + '#people', 'Manage team', 'addperson'],
  ['/settings/plan', 'Plan and credits', 'gem'],
] as const;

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
              <span className={s.roleChip}>{ROLE_LABEL[org.role]}</span>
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
  if (shown.loading || shown.error || shown.isOlder || !shown.current) return null;
  const waiting = shown.current.requests || 0;
  return (
    <>
      {ORG_LINKS.map(([to, label, icon]) => (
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
        {shown.orgs.map((o) => {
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
              <span className={s.role}>{ROLE_LABEL[o.role]}</span>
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

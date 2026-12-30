// What the organization's pages share (Task 35): Organization settings, Manage team and Analytics each have an address
// of their own and show only to the roles that see them (orgs.tsx's seesPage, the server's orgs.PAGES: the server
// refuses the others whatever the page shows). The frame says what to do in no organization or in the older
// projects, and tells a role a page is not for where to go instead.

import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router';
import { g } from '../../../common/components/Grouped';
import type { Notice } from '../../../common/components/NoticeLine';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { tabTitle } from '../../../common/format';
import { newOrgDialog } from '../../orgDialogs';
import { ORGS, ROLE_LABEL, actingRole, seesPage, useCurrentOrg, type OrgPage, type OrgRole } from '../../orgs';
import { useSession } from '../../session';
import type { OrgCredits } from './CreditsCard';
import s from './OrganizationPage.module.css';

export type Person = {
  user_id: number;
  name: string;
  email: string;
  role: OrgRole;
  joined: number;
  me: boolean;
  removable: boolean;
  /** the roles I may move them to (orgs.RULES): none for myself, the Owner, or someone above what I may change */
  roles_to: OrgRole[];
  /** what they spent in the whole organization (Task 35, fix 5), never per project */
  used_today: number;
  used_month: number;
};
export type Invite = {
  id: number;
  email: string;
  org_role: OrgRole;
  created: number;
  expires: number;
  expired: boolean;
  changeable: boolean;
  invited_by: string;
  projects: { id: number; name: string; role: string }[];
};
/** GET /api/orgs/{ref} (Organization settings) and /api/orgs/{ref}/team (Manage team) answer the same. */
export type Settings = {
  ref: string;
  name: string;
  role: OrgRole;
  /** a Studio admin here as its Owner, not a member */
  as_admin?: boolean;
  public_links: boolean;
  people: Person[];
  invites?: Invite[];
  days: number;
  credits: OrgCredits;
  /** the models it may use, in words ("ComfyUI models only", "Both"): read only here */
  models: string;
  may: {
    limits: boolean;
    rename: boolean;
    roles: boolean;
    hand_over: boolean;
    delete: boolean;
    invite: boolean;
    add_people: boolean;
    invite_roles: OrgRole[];
    public_links: boolean;
    leave: boolean;
  };
};

/** GET /api/orgs/{ref}/team (Manage team): only the people, roles, limits, spend and invites (Task 35 review): never the
 *  organization's own settings (public links, models, rename, hand over, delete). */
export type Team = Pick<Settings, 'ref' | 'name' | 'role' | 'as_admin' | 'people' | 'invites' | 'days'> & {
  credits: Pick<OrgCredits, 'limits' | 'lasts_days' | 'people'>;
  may: Pick<Settings['may'], 'roles' | 'invite' | 'add_people' | 'invite_roles' | 'limits' | 'leave'>;
};

export type Run = (work: () => Promise<Settings | Team | void>, ok?: string) => Promise<void>;

const PAGE_WORDS: Record<OrgPage, string> = {
  settings: 'Organization settings',
  team: 'Manage team',
  analytics: 'Analytics',
  plan: 'Plan and credits',
};

/** The frame of an organization's page: `children` gets the organization's ref once the person's role sees the page. */
export function OrgFrame({ page, children }: { page: OrgPage; children: (orgRef: string) => ReactNode }) {
  const shown = useCurrentOrg();
  const { user } = useSession();
  const title = PAGE_WORDS[page];
  useEffect(() => tabTitle(title), [title]);
  if (shown.loading)
    return (
      <div className={g.page} aria-busy="true">
        <Skeleton count={4} shape="line" />
      </div>
    );
  if (shown.error) return <ErrorBanner error={shown.error} onRetry={shown.retry} />;
  if (!shown.current)
    return (
      <div className={g.page}>
        <div className={g.pageHead}>
          <h1>{title}</h1>
        </div>
        <div className={s.none}>
          <p>
            {shown.isOlder
              ? 'Older projects belong to no organization, so there is nothing to set here.'
              : 'You are in no organization yet.'}
          </p>
          <button type="button" className="btn primary" onClick={() => void newOrgDialog(user.id)}>
            Create an organization
          </button>
        </div>
      </div>
    );
  const org = shown.current;
  const role = actingRole(org, shown.studioAdmin);
  if (!seesPage(role, page))
    return (
      <div className={g.page}>
        <div className={g.pageHead}>
          <h1>{title}</h1>
        </div>
        <div className={s.none} data-testid="org-page-refused">
          <p>{`As ${role ? ROLE_LABEL[role] : 'someone'} of ${org.name} you don't see ${title}. Ask its owner.`}</p>
          <Link to="/settings/plan" className="btn">
            Plan and credits
          </Link>
        </div>
      </div>
    );
  return <>{children(org.ref)}</>;
}

/** The page's notice line and the `run` that sets it: a change's answer (the settings again) replaces what is shown. */
export function useRun(key: readonly unknown[]) {
  const client = useQueryClient();
  const [notice, setNotice] = useState<Notice>(null);
  const run: Run = async (work, ok = '') => {
    setNotice(null);
    try {
      const data = await work();
      if (data) {
        client.setQueryData(key, data);
        void client.invalidateQueries({ queryKey: ORGS });
      }
      if (ok) setNotice({ ok: true, text: ok });
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };
  return { notice, run };
}

/** "You are a Manager here", or the Studio admin's mark. */
export function RoleLine({ org }: { org: Pick<Settings, 'as_admin' | 'role'> }) {
  return org.as_admin ? (
    <span className={s.adminMark} data-testid="studio-admin-mark">
      You are here as Studio admin
    </span>
  ) : (
    <span className="muted">You are {'a ' + ROLE_LABEL[org.role]} here</span>
  );
}

// Organization settings: requests to invite someone (Task 33, part 4). A Creator who adds people to a project they made
// can't add anyone to the organization; from the project's share window they press Ask to invite. The Owner, and the
// Managers who add people to that project, see the request here (and are told at once, live.ts): Add people... opens
// the organization's Add people with the email, the role and the project filled in, and adding them that way answers
// the request. Decline drops it. The server decides who sees and answers each (api/orgs.py, invite_asks.py).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { ago } from '../../../common/format';
import { Group, g } from '../../../common/components/Grouped';
import { useSession } from '../../session';
import type { OrgRole } from '../../orgs';
import { addPeopleDialog } from './AddPeople';
import s from './OrganizationPage.module.css';

type Ask = {
  id: number;
  project_id: number;
  project_name: string;
  email: string;
  role: string;
  org_role: OrgRole;
  created: number;
  asked_by_name: string;
};
type Asks = { asks: Ask[]; roles: OrgRole[]; days: number };
const PROJECT_ROLE: Record<string, string> = { viewer: 'Viewer', creator: 'Creator', manager: 'Manager' };

export const inviteAsksKey = (ref: string) => ['org', ref, 'invite-asks'];

export function InviteAsksCard({ orgRef, orgName }: { orgRef: string; orgName: string }) {
  const { user } = useSession();
  const client = useQueryClient();
  const [error, setError] = useState('');
  const found = useQuery<Asks>({
    queryKey: inviteAsksKey(orgRef),
    queryFn: () => api<Asks>(`/api/orgs/${orgRef}/invite-asks`),
  });
  const asks = found.data?.asks ?? [];
  if (!asks.length) return null;
  const reload = () => {
    void client.invalidateQueries({ queryKey: ['org', orgRef] });
  };
  return (
    <Group
      title="Requests to invite"
      aside={<span className={s.count}>{asks.length}</span>}
      data-testid="invite-asks"
      note="Creators ask here for someone not in the organization yet. Adding them with Add people also puts them in the project."
    >
      <ul className={g.list} aria-label="Requests to invite">
        {asks.map((a) => (
          <li key={a.id} className={s.person}>
            <span className={s.who}>
              <b>{a.email}</b>
              <span className={s.email}>
                {`${a.asked_by_name} asks, for ${a.project_name} as ${PROJECT_ROLE[a.role] ?? a.role} · ${ago(a.created)}`}
              </span>
            </span>
            <span className={s.headActions}>
              <button
                type="button"
                className="btn small primary"
                onClick={() =>
                  void addPeopleDialog({
                    orgRef,
                    orgName,
                    roles: found.data?.roles ?? [],
                    days: found.data?.days ?? 7,
                    publicUrl: user.public_url,
                    prefill: { email: a.email, role: a.org_role, projectId: a.project_id, projectRole: a.role },
                  }).then(reload)
                }
              >
                Add people...
              </button>
              <button
                type="button"
                className="btn small"
                onClick={() =>
                  void api(`/api/orgs/${orgRef}/invite-asks/${a.id}/decline`, { method: 'POST' }).then(
                    reload,
                    (e: Error) => setError(e.message),
                  )
                }
              >
                Decline
              </button>
            </span>
          </li>
        ))}
      </ul>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </Group>
  );
}

// The console's Users section: everyone with an account, by name or email (kept in the address), and the page of one
// person at /users/12 (Task 35A fix 8: it was a side panel; UserPage.tsx).

import { useLocation, useNavigate } from 'react-router';
import { Segmented } from '../../../common/components/Segmented';
import { useAddressFilters, useConsole, useSection } from '../shared/context';
import { ExportLink, Loaded, SearchBox, Table, ago, number } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { UserPage } from './UserPage';
import { allUsers } from './allUsers';
import { StudioInvites } from './StudioInvites';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
const css = classesOf(css0, css1, css2);

export type UserRow = {
  id: number;
  name: string;
  email: string;
  role: string;
  credits: number;
  spent: number;
  org_used: number;
  generations: number;
  jobs: number;
  last_job: number | null;
  created: number;
  disabled: number | boolean;
  /** two-step sign-in on (Task 35 fix 17, from Studio accounts) */
  mfa_enabled?: number | boolean;
  last_sign_in?: number | null;
};

export default function Users() {
  const location = useLocation();
  const id = location.pathname.split('/')[2];
  return id !== undefined && id !== '' ? <UserPage key={id} id={/^\d+$/.test(id) ? Number(id) : 0} /> : <UserList />;
}

function UserList() {
  const navigate = useNavigate();
  const { user } = useConsole();
  const [s, set, search] = useAddressFilters('users', { q: '', show: '' });
  const query = useSection('users', [s.q, s.show], () => allUsers<UserRow>({ q: s.q, show: s.show }));
  return (
    <Loaded query={query}>
      {(list) => (
        <>
          <div className={css('toolbar')}>
            <SearchBox placeholder="Search name or email" value={s.q} onChange={(q) => set({ q })} />
            <Segmented
              choices={[
                { id: '', label: 'All' },
                { id: 'admins', label: 'Staff' },
                { id: 'disabled', label: 'Disabled' },
              ]}
              current={s.show}
              onPick={(show) => set({ show })}
            />
            <span className="muted small" style={{ marginLeft: 'auto' }}>
              {`${list.length} user${list.length === 1 ? '' : 's'}`}
            </span>
            <ExportLink name="users" />
          </div>
          <div className={css('card')}>
            <Table
              head={[
                'User',
                'Role',
                'Used in organizations',
                'Old credits',
                'Items',
                'Jobs',
                'Last job',
                'Two-step',
                'Last sign-in',
                'Joined',
              ]}
              rows={list.map((u) => [
                <div key="u">
                  {u.name}
                  {u.disabled ? (
                    <span className={css('pill failed')} style={{ marginLeft: 6 }}>
                      Disabled
                    </span>
                  ) : null}
                  <div className="muted small">{u.email}</div>
                </div>,
                u.role,
                <b key="c">{shownCredits(u.org_used)}</b>,
                shownCredits(u.credits),
                number(u.generations),
                number(u.jobs),
                ago(u.last_job),
                u.mfa_enabled ? 'On' : 'Off',
                u.last_sign_in ? ago(u.last_sign_in) : 'Never',
                ago(u.created),
              ])}
              onRow={(i) => void navigate('/users/' + list[i].id, { state: { list: search } })}
              empty="No users match."
            />
          </div>
          <p className="muted small" style={{ marginTop: 10 }}>
            Select a user to open their page: their jobs, use and items, and the account. Nobody has credits of their
            own: credits are added to an organization, in Organizations.
          </p>
          {/* Task 35 (fix 17): Studio invite links, from Studio's old Studio accounts page; the Studio admin's only */}
          {user.role === 'admin' && <StudioInvites />}
        </>
      )}
    </Loaded>
  );
}

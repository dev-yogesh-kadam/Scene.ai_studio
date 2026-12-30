// Add people to an organization by email (Task 32), in the look of the project's share dialog: type or paste emails,
// a role for each (Manager, Creator or Viewer: a Manager is offered Creator and Viewer), optionally a project of the
// organization with a role there, then Add. Someone with an account is in at once; someone with none gets an invite
// link to copy (Studio sends no email). Each email comes back with its result; an added person's name shows beside
// the email, with Undo (emails aren't verified at sign-up). The server checks every rule again (api/orgs.py).
// `prefill`: a Creator's request to invite someone (Task 33, part 4) opens this with the email, the role and the project
// filled in; adding them that way answers the request.

import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { api } from '../../../common/api';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../../../common/components/Shared4.module.css';
import css3 from '../../features/share/shareDialog.module.css';
import { LinkRow, inviteLink } from '../../features/team/inviteDialog';
import { ROLE_ABOUT, ROLE_LABEL, type OrgRole } from '../../orgs';
import s from './OrganizationPage.module.css';
const css = classesOf(css0, css1, css2, css3);

const EMAIL = /[^\s,;<>()"']+@[^\s,;<>()"']+\.[^\s,;<>()"']+/g;

type Result = {
  email: string;
  result: 'added' | 'no_account' | 'already' | 'problem';
  name?: string;
  user_id?: number;
  role?: OrgRole;
  token?: string;
  problem?: string;
  project?: { added: boolean; problem: string | null };
};

export type Prefill = { email: string; role: OrgRole; projectId: number; projectRole: string };

/** Resolves true when anyone was added (the page loads the people again). */
export function addPeopleDialog({
  orgRef,
  orgName,
  roles,
  days,
  publicUrl,
  prefill,
}: {
  orgRef: string;
  orgName: string;
  roles: OrgRole[];
  days: number;
  publicUrl?: string;
  prefill?: Prefill;
}) {
  return openDialog<boolean>(
    (close) => (
      <AddPeople
        orgRef={orgRef}
        orgName={orgName}
        roles={roles}
        days={days}
        publicUrl={publicUrl}
        prefill={prefill}
        close={close}
      />
    ),
    { label: 'Add people to ' + orgName },
  ).then((changed) => !!changed);
}

function AddPeople({
  orgRef,
  orgName,
  roles,
  days,
  publicUrl,
  prefill,
  close,
}: {
  orgRef: string;
  orgName: string;
  roles: OrgRole[];
  days: number;
  publicUrl?: string;
  prefill?: Prefill;
  close: (changed?: boolean | null) => void;
}) {
  const start: OrgRole = roles.includes('member') ? 'member' : roles[0];
  const [pending, setPending] = useState<{ email: string; role: OrgRole }[]>(
    prefill ? [{ email: prefill.email, role: roles.includes(prefill.role) ? prefill.role : start }] : [],
  );
  const [typed, setTyped] = useState('');
  const [project, setProject] = useState(prefill ? String(prefill.projectId) : '');
  const [projectRole, setProjectRole] = useState(prefill?.projectRole ?? 'creator');
  const [results, setResults] = useState<Result[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [changed, setChanged] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);
  const projects = useQuery<{ projects: { id: number; name: string }[] }>({
    queryKey: ['org-projects', orgRef],
    queryFn: () => api(`/api/orgs/${orgRef}/projects`),
  });

  const take = (text: string) => {
    const found = (text.match(EMAIL) || []).map((e) => e.toLowerCase().replace(/[.]+$/, ''));
    EMAIL.lastIndex = 0;
    if (!found.length) {
      setError(`"${text.trim()}" is not an email address.`);
      return pending;
    }
    setError('');
    const next = [...pending];
    for (const email of found) if (!next.some((p) => p.email === email)) next.push({ email, role: start });
    setPending(next);
    setTyped('');
    return next;
  };

  const add = async () => {
    const people = typed.trim() ? take(typed) : pending;
    if (!people.length) return;
    setBusy(true);
    setError('');
    try {
      const answer = await api<{ results: Result[] }>(`/api/orgs/${orgRef}/people`, {
        method: 'POST',
        json: { people, ...(project ? { project_id: Number(project), project_role: projectRole } : {}) },
      });
      setResults(answer.results);
      setPending([]);
      if (answer.results.some((r) => r.result === 'added' || r.result === 'no_account')) setChanged(true);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  const undo = async (r: Result) => {
    try {
      await api(`/api/orgs/${orgRef}/members/${r.user_id}`, { method: 'DELETE' });
      setResults((list) => list.map((x) => (x === r ? { ...x, result: 'problem', problem: 'Undone: not added.' } : x)));
      setChanged(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <>
      <DialogHead title={'Add people to ' + orgName} onClose={() => close(changed)} />
      <div className={css('share-adder')}>
        <label className="label" htmlFor="org-add-emails">
          Email address(es)
        </label>
        <input
          id="org-add-emails"
          ref={input}
          type="text"
          placeholder="Type or paste email addresses"
          autoComplete="off"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (['Enter', ',', ';', ' '].includes(e.key) && typed.trim()) {
              e.preventDefault();
              take(typed);
            } else if (e.key === 'Backspace' && !typed && pending.length) setPending(pending.slice(0, -1));
          }}
          onPaste={(e) => {
            const text = e.clipboardData.getData('text');
            if (EMAIL.test(text)) {
              e.preventDefault();
              take(text);
            }
            EMAIL.lastIndex = 0;
          }}
          onBlur={() => typed.trim() && EMAIL.test(typed) && take(typed)}
        />
        <div className={css('share-pending')}>
          {pending.map((p) => (
            <div key={p.email} className={css('share-row')}>
              <span className={css('share-email grow')}>{p.email}</span>
              <select
                className={css('small share-role')}
                aria-label={'Role of ' + p.email}
                value={p.role}
                title={ROLE_ABOUT[p.role]}
                onChange={(e) =>
                  setPending(pending.map((x) => (x === p ? { ...x, role: e.target.value as OrgRole } : x)))
                }
              >
                {roles.map((r) => (
                  <option key={r} value={r} title={ROLE_ABOUT[r]}>
                    {ROLE_LABEL[r]}
                  </option>
                ))}
              </select>
              <button
                className="icon-btn"
                type="button"
                aria-label={'Remove ' + p.email}
                onClick={() => setPending(pending.filter((x) => x !== p))}
              >
                <Icon name="close" />
              </button>
            </div>
          ))}
        </div>
        <ul className={s.roleAbout} aria-label="What each role can do">
          {roles.map((r) => (
            <li key={r}>
              <b>{ROLE_LABEL[r]}</b>: {ROLE_ABOUT[r]}
            </li>
          ))}
        </ul>
        <div className={s.addProject}>
          <label>
            <span className="label">Also to a project (optional)</span>
            <select value={project} onChange={(e) => setProject(e.target.value)}>
              <option value="">No project</option>
              {(projects.data?.projects ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          {project && (
            <label>
              <span className="label">Role in the project</span>
              <select value={projectRole} onChange={(e) => setProjectRole(e.target.value)}>
                <option value="viewer">Viewer</option>
                <option value="creator">Creator</option>
                <option value="manager">Manager</option>
              </select>
            </label>
          )}
        </div>
        <p className={css('share-note muted small')}>
          Someone with a Studio account is in {orgName} at once, and told. Someone with no account yet gets an invite
          link with the same role to copy and send: Studio sends no email. Nobody gets credits.
        </p>
      </div>
      <div className="error notice" role={error ? 'alert' : undefined}>
        {error}
      </div>
      {results.length > 0 && (
        <div className={s.results} aria-live="polite" data-testid="add-results">
          {results.map((r) => (
            <div key={r.email} className={s.result}>
              <span className={s.who}>
                <b>{r.email}</b>
                {r.name ? <span className={s.email}>{r.name}</span> : null}
              </span>
              <span className={s.resultWords}>
                {r.result === 'added'
                  ? `Added as ${ROLE_LABEL[r.role ?? 'member']}` +
                    (r.project && !r.project.added ? ` (not to the project: ${r.project.problem})` : '')
                  : r.result === 'already'
                    ? `Already in this organization, as ${ROLE_LABEL[r.role ?? 'member']}.` +
                      (r.project
                        ? r.project.added
                          ? ' Added to the project.'
                          : ` Not added to the project: ${r.project.problem}`
                        : ' Change it in the list.')
                    : r.result === 'no_account'
                      ? 'No account yet: send this link'
                      : r.problem}
              </span>
              {r.result === 'added' && (
                <button type="button" className="btn small quiet" onClick={() => void undo(r)}>
                  Undo
                </button>
              )}
              {r.result === 'no_account' && r.token && (
                <LinkRow invite={r} link={inviteLink(r.token, publicUrl)} days={days} />
              )}
            </div>
          ))}
        </div>
      )}
      <div className={css('dialog-buttons')}>
        <button className="btn" type="button" onClick={() => close(changed)}>
          {results.length ? 'Done' : 'Cancel'}
        </button>
        <button
          className="btn primary"
          type="button"
          disabled={busy || (!pending.length && !typed.trim())}
          onClick={() => void add()}
        >
          {pending.length > 1 ? `Add ${pending.length} people` : 'Add'}
        </button>
      </div>
    </>
  );
}

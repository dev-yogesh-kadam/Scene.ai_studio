// Sharing a project: copy the link to the canvas that is open, add people by email with a role, and see, change or
// remove who is in it. Opened from the project's page and from its canvas. The server decides what each role may do
// (sharing.py); this only offers what the user's own role lets them change. Anyone in the project may copy the link: it
// opens only for people in the project.
//
// In an organization's project only people in the organization are added (Task 33, part 4). Anyone else comes back
// with "{name or email} is not in {organization}..." and one button: Add to organization (its Owner, a Manager, a
// Studio admin: into the organization and this project at once, by the organization's Add people route), Make invite
// link (the same, for an email with no account: the invite carries this project and role), or, for a Creator, Ask to
// invite (the Owner and Managers are told). People added from outside before keep their place and are marked so,
// with the same button. The others in the same window are added at once.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react';
import { api } from '../../../common/api';
import { ask, DialogHead, openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { ago, initials } from '../../../common/format';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../../../common/components/Shared4.module.css';
import css3 from './shareDialog.module.css';
import { CSV_MOST, CSV_TEMPLATE, readPeopleCsv, type CsvProblem } from './peopleCsv';
import { LinkRow, inviteLink } from '../team/inviteDialog';
const css = classesOf(css0, css1, css2, css3);

const EMAIL = /[^\s,;<>()"']+@[^\s,;<>()"']+\.[^\s,;<>()"']+/g;
const RANK: Record<string, number> = { viewer: 1, creator: 2, manager: 3, owner: 4 };
/** Whether what was typed is an email (else it is a name, to find among the suggestions). */
const looksLikeEmail = (text: string) => /^[^\s,;<>()"']+@[^\s,;<>()"']+\.[^\s,;<>()"']+$/.test(text.trim());

type Role = { id: string; label: string; about?: string };
// `stored`: the role given in the project, when the organization's rules make it another (`role`); `guest`: not in the
// organization (a viewer at most); `org`: its Owner, who opens every project of it (not removable here); `org_role`:
// their role in the organization (a Viewer there only looks, whatever is given here).
type Member = {
  user_id: number;
  name: string;
  email: string;
  role: string;
  stored?: string;
  guest?: boolean;
  org?: string;
  org_role?: string;
};
// `may_people`: whether I add and remove people here (Task 32: a Creator only in projects they made); `org`: the
// project's organization, my role there and the roles I may give someone not in it yet.
type Info = {
  members: Member[];
  roles: Role[];
  role: string | null;
  in_org?: boolean;
  org_open?: string | null;
  may_people?: boolean;
  org?: Org | null;
  asked?: string[]; // emails a request to invite waits for (Ask to invite)
};
type Org = { ref: string; name: string; role: string | null; give: string[] };
type Pending = { email: string; role: string };
type Problem = {
  email: string;
  problem: string;
  role?: string;
  name?: string;
  no_account?: boolean;
  not_in_org?: boolean;
  asked?: boolean;
};
const ORG_ROLE_LABEL: Record<string, string> = { manager: 'Manager', member: 'Creator', viewer: 'Viewer' };

/** Resolves true when anyone was added, changed or removed, so the page can show the new list. `link`: the address of
 *  the canvas that is open (links.ts, shareLink), offered to copy at the top. */
export function shareDialog({
  projectId,
  projectName,
  me,
  link,
  admin = false,
  publicUrl,
}: {
  projectId: number;
  projectName: string;
  me: number;
  link?: string;
  admin?: boolean; // an admin can invite someone with no account here (to the project's organization, Task 35)
  publicUrl?: string;
}) {
  return openDialog<boolean>(
    (close) => (
      <Share
        projectId={projectId}
        projectName={projectName}
        me={me}
        link={link}
        admin={admin}
        publicUrl={publicUrl}
        close={close}
      />
    ),
    { label: 'People in ' + projectName },
  ).then((changed) => !!changed);
}

function Share({
  projectId,
  projectName,
  me,
  link,
  admin,
  publicUrl,
  close,
}: {
  projectId: number;
  projectName: string;
  me: number;
  link?: string;
  admin: boolean;
  publicUrl?: string;
  close: (changed?: boolean | null) => void;
}) {
  const [info, setInfo] = useState<Info>({ members: [], roles: [], role: null }); // role: the user's own, once known
  const [pending, setPending] = useState<Pending[]>([]); // typed or pasted, not added yet
  const [typed, setTyped] = useState('');
  const [error, setError] = useState<ReactNode>('');
  const [busy, setBusy] = useState(false);
  const [changed, setChanged] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const changedNow = useRef(false); // for the click beside the window, which is heard outside React
  useEffect(() => {
    changedNow.current = changed;
  }, [changed]);

  useEffect(() => {
    if (!link) input.current?.focus(); // with a link, the dialog's first button (Copy link) has it
    // A click beside the window closes it, as a click outside a smaller dialog would.
    const dialog = input.current?.closest('dialog');
    const beside = (e: MouseEvent) => {
      if (e.target === dialog) close(changedNow.current);
    };
    dialog?.addEventListener('click', beside);
    api<Info>(`/api/projects/${projectId}/members`).then(setInfo, (e: Error) => setError(e.message));
    return () => dialog?.removeEventListener('click', beside);
  }, [projectId, close, link]);

  const mayManage = info.may_people ?? (info.role != null && RANK[info.role] >= RANK.manager);
  const [outside, setOutside] = useState<Problem[]>([]); // not in the organization: one button each (Task 33)
  const [notes, setNotes] = useState<string[]>([]); // "They are a Viewer in ..., so they can only look here."
  const givable = info.roles.filter((r) => r.id !== 'manager' || info.role === 'owner'); // only the owner makes managers
  const looker = !!info.role && !mayManage; // only seeing who is in it: nothing to add (shown until that is known)

  // People already worked with (an admin: every account), suggested as a name or email is typed.
  const query = typed.trim();
  const [asked, setAsked] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setAsked(query), 200);
    return () => clearTimeout(t);
  }, [query]);
  const suggested = useQuery({
    queryKey: ['people', asked],
    queryFn: () => api<{ people: { name: string; email: string }[] }>('/api/people?q=' + encodeURIComponent(asked)),
    enabled: mayManage && asked.length > 0,
    staleTime: 30_000,
  });
  const inIt = new Set([...info.members.map((m) => m.email), ...pending.map((p) => p.email)]);
  const suggestions = query ? (suggested.data?.people ?? []).filter((p) => !inIt.has(p.email)).slice(0, 6) : [];

  // A CSV of email,role: each good row becomes a chip; bad ones are listed with why. Nothing is added until Add.
  const [csvProblems, setCsvProblems] = useState<CsvProblem[]>([]);
  const fromCsv = async (file: File) => {
    if (file.size > 200_000) return setCsvProblems([{ line: 0, text: file.name, problem: 'The file is too large.' }]);
    const found = readPeopleCsv(await file.text());
    const next = [...pending];
    for (const person of found.people) {
      const role = person.role === 'manager' && info.role !== 'owner' ? 'creator' : person.role;
      if (!next.some((p) => p.email === person.email) && !info.members.some((m) => m.email === person.email))
        next.push({ email: person.email, role });
    }
    const room = next.slice(0, CSV_MOST);
    const over = next.length - room.length;
    setPending(room);
    setCsvProblems([
      ...found.problems,
      ...(found.people.some((p) => p.role === 'manager') && info.role !== 'owner'
        ? [{ line: 0, text: 'manager', problem: 'Only the owner makes managers: those rows are Creator.' }]
        : []),
      ...(over > 0 ? [{ line: 0, text: `${over} more`, problem: `At most ${CSV_MOST} people at a time.` }] : []),
    ]);
  };
  const downloadTemplate = () => {
    const url = URL.createObjectURL(new Blob([CSV_TEMPLATE], { type: 'text/csv' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'people.csv';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const take = (text: string) => {
    const found = (text.match(EMAIL) || []).map((e) => e.toLowerCase().replace(/[.]+$/, ''));
    EMAIL.lastIndex = 0;
    if (!found.length) {
      setError(`"${text.trim()}" is not an email address.`);
      return pending;
    }
    setError('');
    const next = [...pending];
    for (const email of found) if (!next.some((p) => p.email === email)) next.push({ email, role: 'creator' });
    setPending(next);
    setTyped('');
    return next;
  };

  const add = async () => {
    const people = typed.trim() ? take(typed) : pending;
    if (!people.length) return;
    setBusy(true);
    try {
      const found = await api<{
        members: Member[];
        added: unknown[];
        problems: Problem[];
        viewers?: { email: string; note: string }[];
      }>(`/api/projects/${projectId}/members`, {
        method: 'POST',
        json: { people },
      });
      setInfo((i) => ({ ...i, members: found.members }));
      setNotes((found.viewers ?? []).map((v) => `${v.email}: ${v.note}`));
      if (found.added.length) setChanged(true);
      const away = found.problems.filter((x) => x.not_in_org);
      setOutside((list) => [...list.filter((o) => !away.some((x) => x.email === o.email)), ...away]);
      // what could not be added stays in the box; someone outside the organization moves to their own row below
      setPending(people.filter((p) => found.problems.some((x) => x.email === p.email && !x.not_in_org)));
      setError(
        <>
          {found.problems
            .filter((x) => !x.not_in_org)
            .map((x) =>
              x.no_account ? (
                <NoAccount
                  key={x.email}
                  email={x.email}
                  admin={admin}
                  org={info.org ?? null}
                  onInvite={() => {
                    const role = people.find((p) => p.email === x.email)?.role ?? 'viewer';
                    const org = info.org;
                    if (!org) return;
                    // Task 35 (fix 17): the organization's invite, not a Studio invite (those are the console's now)
                    void import('../team/inviteDialog').then(({ orgInviteDialog }) =>
                      orgInviteDialog({
                        orgRef: org.ref,
                        orgName: org.name,
                        publicUrl,
                        email: x.email,
                        projectId,
                        role,
                      }).then((made) => {
                        if (made) setPending((list) => list.filter((p) => p.email !== x.email));
                      }),
                    );
                  }}
                />
              ) : (
                <div key={x.email}>{`${x.email}: ${x.problem}`}</div>
              ),
            )}
        </>,
      );
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  const change = async (member: Member, role: string) => {
    try {
      const done = await api<{ members: Member[] }>(`/api/projects/${projectId}/members/${member.user_id}`, {
        method: 'PUT',
        json: { role },
      });
      setInfo((i) => ({ ...i, members: done.members }));
      setChanged(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const remove = async (member: Member, leaving = false) => {
    const sure = await ask(
      leaving
        ? {
            title: `Leave ${projectName}?`,
            message: 'What you made there stays in the project. Its owner can add you again.',
            confirm: 'Leave',
            danger: true,
          }
        : {
            title: `Remove ${member.name}?`,
            message: 'They no longer see the project. What they made there stays in it.',
            confirm: 'Remove',
            danger: true,
          },
    );
    if (!sure) return;
    try {
      const done = await api<{ members: Member[] }>(`/api/projects/${projectId}/members/${member.user_id}`, {
        method: 'DELETE',
      });
      setChanged(true);
      if (leaving) return close(true);
      setInfo((i) => ({ ...i, members: done.members }));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const roleSelect = (current: string, onPick: (role: string) => void) => {
    const choices = givable.length ? givable : [{ id: 'creator', label: 'Creator' }];
    return (
      <select
        className={css('small share-role')}
        aria-label="Role"
        title={choices.find((r) => r.id === current)?.about || ''}
        value={current}
        onChange={(e) => onPick(e.target.value)}
      >
        {choices.map((r) => (
          <option key={r.id} value={r.id} title={r.about}>
            {r.label}
          </option>
        ))}
      </select>
    );
  };

  return (
    <>
      <DialogHead title={'Add to ' + projectName} onClose={() => close(changed)} />
      {link && <CopyLink link={link} />}
      {mayManage && (
        <Requests
          projectId={projectId}
          givable={givable}
          org={info.org}
          publicUrl={publicUrl}
          onDecided={(members) => {
            setInfo((i) => ({ ...i, members }));
            setChanged(true);
          }}
        />
      )}
      <div className={css('share-adder' + (looker ? ' hidden' : ''))}>
        <label className="label">Email address(es)</label>
        <input
          ref={input}
          type="text"
          placeholder="Type or paste email addresses"
          autoComplete="off"
          aria-label="Email addresses"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && typed.trim() && !looksLikeEmail(typed) && suggestions.length) {
              e.preventDefault();
              take(suggestions[0].email); // a name typed: the first person suggested
            } else if (['Enter', ',', ';', ' '].includes(e.key) && typed.trim()) {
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
          onBlur={() => looksLikeEmail(typed) && take(typed)}
          aria-describedby={suggestions.length ? 'share-suggestions' : undefined}
        />
        {suggestions.length > 0 && (
          <div
            id="share-suggestions"
            className={css('share-suggestions')}
            role="group"
            aria-label="People you work with"
          >
            {suggestions.map((p) => (
              <button
                key={p.email}
                type="button"
                className={css('share-suggestion')}
                onMouseDown={(e) => e.preventDefault()} // the box keeps the focus: no half-typed name is taken
                onClick={() => take(p.email)}
              >
                <span className={css('share-avatar')} aria-hidden="true">
                  {initials(p.name || p.email)}
                </span>
                <b>{p.name}</b>
                <span className="muted small">{p.email}</span>
              </button>
            ))}
          </div>
        )}
        <div className={css('share-csv')}>
          <label className="btn small quiet">
            <Icon name="upload" />
            Upload CSV
            <input
              type="file"
              accept=".csv,text/csv"
              hidden
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = '';
                if (file) void fromCsv(file);
              }}
            />
          </label>
          <button className="btn small quiet" type="button" onClick={downloadTemplate}>
            <Icon name="download" />
            Template
          </button>
          <span className="muted small">Columns: email,role</span>
        </div>
        {csvProblems.length > 0 && (
          <div className={css('share-csv-problems')} role="alert">
            {csvProblems.map((p, i) => (
              <div key={i} className="small">
                <b>{`Line ${p.line}: `}</b>
                {`${p.problem} (${p.text})`}
              </div>
            ))}
          </div>
        )}
        <div className={css('share-pending')}>
          {pending.length > 0 && (
            <div className="muted small">{pending.length === 1 ? '1 person' : `${pending.length} people`}</div>
          )}
          {pending.map((p) => (
            <div key={p.email} className={css('share-row')}>
              <span className={css('share-email grow')}>{p.email}</span>
              {roleSelect(p.role, (role) => setPending(pending.map((x) => (x === p ? { ...x, role } : x))))}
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
        <p className={css('share-note muted small')}>
          {'Selected people get added to the whole project '}
          <b>{projectName}</b>
          {info.in_org && info.org
            ? `, all its modules included. Only people in ${info.org.name} can open it.`
            : ', all its modules included. They need an account here.'}
        </p>
      </div>
      <div className="error notice">{error}</div>
      {info.org && outside.length > 0 && (
        <div className={css('share-outside')} data-testid="not-in-org">
          {outside.map((x) => (
            <div key={x.email} className={css('share-noaccount')} role="status">
              <span>{x.problem}</span>
              <Outsider
                projectId={projectId}
                org={info.org!}
                email={x.email}
                role={x.role ?? 'creator'}
                noAccount={!!x.no_account}
                asked={!!x.asked || !!info.asked?.includes(x.email)}
                publicUrl={publicUrl}
                onJoined={(members) => {
                  setInfo((i) => ({ ...i, members }));
                  setChanged(true);
                }}
              />
            </div>
          ))}
        </div>
      )}
      {notes.length > 0 && (
        <div className="notice small" role="status">
          {notes.map((n) => (
            <div key={n}>{n}</div>
          ))}
        </div>
      )}
      <div className={css('dialog-buttons')}>
        <button className="btn" type="button" onClick={() => close(changed)}>
          Cancel
        </button>
        <button
          className={'btn primary' + (looker ? ' hidden' : '')}
          type="button"
          disabled={busy || (!pending.length && !typed.trim())}
          onClick={() => void add()}
        >
          {pending.length > 1 ? `Add ${pending.length} people` : 'Add'}
        </button>
      </div>
      {info.in_org && (
        <label className={css('share-note')}>
          <span>Open to everyone in the organization </span>
          <select
            aria-label="Open to everyone in the organization"
            value={info.org_open ?? ''}
            disabled={info.role !== 'owner'} // the project's owner only (Task 32)
            onChange={(e) =>
              void api<{ org_open: string | null; members: Member[] }>(`/api/projects/${projectId}/org-open`, {
                method: 'PUT',
                json: { role: e.target.value || null },
              }).then(
                (done) => {
                  setInfo({ ...info, org_open: done.org_open, members: done.members });
                  setChanged(true);
                },
                (err: Error) => setError(err.message),
              )
            }
          >
            <option value="">No, only the people added</option>
            <option value="viewer">Yes, as Viewers</option>
            <option value="creator">Yes, as Creators</option>
          </select>
          <span className="muted small">
            {' '}
            Off unless the project&apos;s owner turns it on. It counts as adding everyone in the organization: they all
            see it (a Viewer only looks, a Manager manages it).
          </span>
        </label>
      )}
      <h3 className={css('share-sub')}>In this project</h3>
      <div className={css('share-people')}>
        {info.members.map((m) => {
          const self = m.user_id === me;
          const canChange =
            mayManage && !m.org && m.role !== 'owner' && !self && (info.role === 'owner' || m.role !== 'manager');
          const label =
            (info.roles.find((r) => r.id === m.role) || { label: 'Owner' }).label +
            (m.guest ? ' · guest' : m.org ? ' · organization Owner' : '');
          const onlyLooks =
            m.org_role === 'viewer' && !!m.stored && m.stored !== 'viewer' && info.org
              ? `They are a Viewer in ${info.org.name}, so they can only look here.`
              : '';
          // added from outside before Task 33: they keep their place, but their Studio doesn't show the project
          const away =
            m.guest && info.org ? `Not in ${info.org.name}: they can't see this project in their Studio` : '';
          return (
            <Fragment key={m.user_id}>
              <div className={css('share-row member')}>
                <span className={css('share-avatar')} aria-hidden="true">
                  {initials(m.name || m.email)}
                </span>
                <span className={css('grow share-who')}>
                  <b>{m.name + (self ? ' (you)' : '')}</b>
                  <span className="muted small">{m.email}</span>
                  {onlyLooks && <span className="muted small">{onlyLooks}</span>}
                  {away && (
                    <span className="muted small" data-testid="guest-mark">
                      {away}
                    </span>
                  )}
                  {away && mayManage && info.org && (
                    <Outsider
                      projectId={projectId}
                      org={info.org}
                      email={m.email}
                      role={m.stored ?? 'viewer'}
                      noAccount={false}
                      asked={!!info.asked?.includes(m.email)}
                      publicUrl={publicUrl}
                      onJoined={(members) => {
                        setInfo((i) => ({ ...i, members }));
                        setChanged(true);
                      }}
                    />
                  )}
                </span>
                {canChange ? (
                  roleSelect(m.stored ?? m.role, (role) => void change(m, role))
                ) : (
                  <span className={css('share-badge' + (m.role === 'owner' ? ' owner' : ''))}>{label}</span>
                )}
                {canChange && (
                  <button
                    className="icon-btn"
                    type="button"
                    title="Remove from the project"
                    aria-label={'Remove ' + m.email}
                    onClick={() => void remove(m)}
                  >
                    <Icon name="trash" />
                  </button>
                )}
                {self && m.role !== 'owner' && !m.org && (
                  <button className="btn small quiet" type="button" onClick={() => void remove(m, true)}>
                    Leave
                  </button>
                )}
              </div>
            </Fragment>
          );
        })}
      </div>
    </>
  );
}

/** The link to the canvas that is open (or to a video): Copy link, and Share... where the device has its own share
 *  menu (WhatsApp, Slack...). When copying is refused, the link is shown to select and copy by hand. */
export function CopyLink({
  link,
  note = 'Only people in this project can open it.',
  label = 'Link to this canvas',
  focus = true,
}: {
  link: string;
  note?: string;
  label?: string;
  focus?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  const canShare = typeof navigator !== 'undefined' && typeof navigator.share === 'function';
  useEffect(() => {
    if (failed) field.current?.select();
  }, [failed]);
  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(t);
  }, [copied]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setFailed(true);
    }
  };
  const share = async () => {
    try {
      await navigator.share({ title: 'Scene.ai Studio', url: link }); // the same words for every link: never its name
    } catch {
      // closing the device's share menu is not an error
    }
  };
  return (
    <div className={css('share-link')}>
      <div className={css('share-link-row')}>
        <button className="btn" type="button" onClick={() => void copy()} autoFocus={focus}>
          <Icon name={copied ? 'check' : 'copy'} />
          {copied ? 'Copied' : 'Copy link'}
        </button>
        {canShare && (
          <button className="btn quiet" type="button" onClick={() => void share()}>
            Share...
          </button>
        )}
        <span className={css('share-said')} aria-live="polite">
          {copied ? 'Link copied' : ''}
        </span>
      </div>
      {failed && (
        <input
          ref={field}
          className={css('share-link-field')}
          type="text"
          readOnly
          value={link}
          aria-label={label}
          onFocus={(e) => e.currentTarget.select()}
        />
      )}
      {note && <p className={css('share-note muted small')}>{note}</p>}
    </div>
  );
}

type AccessRequest = {
  id: number;
  name: string;
  email: string;
  note: string;
  created: number;
  account_created: number;
  module_name: string | null;
  item_id?: number | null;
  item_name?: string | null;
  not_in_org?: boolean; // in an organization's project, not in it (Task 33): added to it first, never approved straight
};

/** Requests for access sent from the project's links, for its owner and managers: who asks, their note, when their
 *  account was made, a role (Viewer to start with) and Approve or Decline. A request to watch one video says which,
 *  and is approved for "This video only" (the default) or "The whole project as Viewer". Emails aren't checked by the
 *  studio, so it says so. Kept current by the live connection (access_requests). `itemId`: only the requests for that
 *  video (its Share dialog). Someone not in the project's organization (`not_in_org`, Task 33) is approved to the
 *  whole project only by Add to organization (or a Creator's Ask to invite): that puts them in both, and the server
 *  approves their request. */
export function Requests({
  projectId,
  givable,
  onDecided,
  itemId,
  org,
  publicUrl,
}: {
  projectId: number;
  givable: Role[];
  onDecided: (members: Member[]) => void;
  itemId?: number;
  org?: Org | null;
  publicUrl?: string;
}) {
  const client = useQueryClient();
  const key = ['access-requests', projectId];
  const found = useQuery({
    queryKey: key,
    queryFn: () => api<{ requests: AccessRequest[] }>(`/api/projects/${projectId}/access-requests`),
  });
  const [roles, setRoles] = useState<Record<number, string>>({});
  const [scopes, setScopes] = useState<Record<number, string>>({}); // a video's request: 'item' or 'project'
  const [busy, setBusy] = useState(0);
  const [error, setError] = useState('');
  const list = (found.data?.requests ?? []).filter((r) => itemId == null || r.item_id === itemId);
  // the whole project for someone outside its organization: Add to organization first (one video stays Approve)
  const outside = (r: AccessRequest) =>
    !!r.not_in_org && !!org && (!r.item_id || (scopes[r.id] || 'item') === 'project');
  if (!list.length) return null;

  const decide = async (r: AccessRequest, decision: 'approve' | 'decline') => {
    setBusy(r.id);
    setError('');
    try {
      const done = await api<{ requests: AccessRequest[]; members: Member[] }>(
        `/api/projects/${projectId}/access-requests/${r.id}`,
        { method: 'POST', json: { decision, role: roles[r.id] || 'viewer', to: scopes[r.id] || 'item' } },
      );
      client.setQueryData(key, { requests: done.requests });
      void client.invalidateQueries({ queryKey: ['members'] });
      void client.invalidateQueries({ queryKey: ['video-share'] }); // a video's Share dialog lists who may watch it
      onDecided(done.members);
    } catch (e) {
      setError((e as Error).message);
      void found.refetch();
    }
    setBusy(0);
  };

  return (
    <section className={css('share-requests')} aria-labelledby="share-requests-title">
      <h3 id="share-requests-title" className={css('share-sub')}>{`Requests · ${list.length}`}</h3>
      <p className={css('share-note muted small')}>Emails aren't verified. Approve only people you were expecting.</p>
      {list.map((r) => (
        <div key={r.id} className={css('share-request')}>
          <div className={css('share-request-who')}>
            <b>{r.name}</b>
            <span className="muted small">{r.email}</span>
            <span className="muted small">
              {`Asked ${ago(r.created)} · account made ${ago(r.account_created)}`}
              {r.module_name ? ` · from ${r.module_name}` : ''}
            </span>
            {r.item_id ? (
              <span className={css('share-request-note')}>{`wants to watch ${r.item_name ?? 'a video'}`}</span>
            ) : null}
            {r.note && <span className={css('share-request-note')}>{r.note}</span>}
            {outside(r) && <span className="muted small">{`${r.name} is not in ${org!.name}.`}</span>}
          </div>
          <div className={css('share-request-actions')}>
            {r.item_id ? (
              <select
                className={css('small share-role')}
                aria-label={'What ' + r.email + ' gets'}
                value={scopes[r.id] || 'item'}
                onChange={(e) => setScopes({ ...scopes, [r.id]: e.target.value })}
              >
                <option value="item">This video only</option>
                <option value="project">The whole project as Viewer</option>
              </select>
            ) : (
              <select
                className={css('small share-role')}
                aria-label={'Role for ' + r.email}
                value={roles[r.id] || 'viewer'}
                onChange={(e) => setRoles({ ...roles, [r.id]: e.target.value })}
              >
                {givable.map((role) => (
                  <option key={role.id} value={role.id}>
                    {role.label}
                  </option>
                ))}
              </select>
            )}
            {outside(r) ? (
              <Outsider
                projectId={projectId}
                org={org!}
                email={r.email}
                role={r.item_id ? 'viewer' : roles[r.id] || 'viewer'}
                noAccount={false}
                asked={false}
                publicUrl={publicUrl}
                onJoined={(members) => {
                  void found.refetch();
                  void client.invalidateQueries({ queryKey: ['members'] });
                  onDecided(members);
                }}
              />
            ) : (
              <button
                className="btn small primary"
                type="button"
                disabled={busy === r.id}
                onClick={() => void decide(r, 'approve')}
              >
                Approve
              </button>
            )}
            <button
              className="btn small"
              type="button"
              disabled={busy === r.id}
              onClick={() => void decide(r, 'decline')}
            >
              Decline
            </button>
          </div>
        </div>
      ))}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

/** The one button for someone not in the project's organization (Task 33, part 4): Add to organization with a role
 *  there (whoever may add people to it), Make invite link when they have no account (the invite carries this project
 *  and `role`), or Ask to invite for a Creator. The server checks each again. */
function Outsider({
  projectId,
  org,
  email,
  role,
  noAccount,
  asked: askedBefore,
  publicUrl,
  onJoined,
}: {
  projectId: number;
  org: Org;
  email: string;
  role: string;
  noAccount: boolean;
  asked: boolean;
  publicUrl?: string;
  onJoined: (members: Member[]) => void;
}) {
  const mayAddToOrg = org.give.length > 0;
  const first =
    role === 'viewer' && org.give.includes('viewer') ? 'viewer' : org.give.includes('member') ? 'member' : org.give[0];
  const [orgRole, setOrgRole] = useState(first ?? 'member');
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');
  const [invite, setInvite] = useState<{ token: string; days: number } | null>(null);
  const [asked, setAsked] = useState(askedBefore);

  const join = async () => {
    setBusy(true);
    setError('');
    try {
      const done = await api<{
        results: {
          email: string;
          result: string;
          token?: string;
          problem?: string;
          project?: { added: boolean; problem: string | null };
        }[];
        days: number;
      }>(`/api/orgs/${org.ref}/people`, {
        method: 'POST',
        json: { people: [{ email, role: orgRole }], project_id: projectId, project_role: role },
      });
      const r = done.results[0];
      if (r?.result === 'no_account' && r.token) {
        setInvite({ token: r.token, days: done.days });
        setSaid(`Invite made: send this link. It adds them to ${org.name} and this project.`);
      } else if (r?.result === 'problem') setError(r.problem ?? 'Not added.');
      else if (r?.project && !r.project.added) setError(r.project.problem ?? 'Not added to the project.');
      else {
        setSaid(`Added to ${org.name} as ${ORG_ROLE_LABEL[orgRole] ?? orgRole}, and to this project.`);
        const found = await api<{ members: Member[] }>(`/api/projects/${projectId}/members`);
        onJoined(found.members);
      }
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  const askToInvite = async () => {
    setBusy(true);
    setError('');
    try {
      await api(`/api/projects/${projectId}/invite-asks`, { method: 'POST', json: { email, role } });
      setAsked(true);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  if (said)
    return (
      <span className={css('share-outsider')}>
        <span className="small" role="status">
          {said}
        </span>
        {invite && <LinkRow invite={{ email }} link={inviteLink(invite.token, publicUrl)} days={invite.days} />}
      </span>
    );
  return (
    <span className={css('share-outsider')}>
      {mayAddToOrg ? (
        <>
          <select
            className={css('small share-role')}
            aria-label={`Role in ${org.name} for ${email}`}
            value={orgRole}
            onChange={(e) => setOrgRole(e.target.value)}
          >
            {org.give.map((r) => (
              <option key={r} value={r}>
                {ORG_ROLE_LABEL[r] ?? r}
              </option>
            ))}
          </select>
          <button className="btn small primary" type="button" disabled={busy} onClick={() => void join()}>
            {noAccount ? 'Make invite link' : 'Add to organization'}
          </button>
        </>
      ) : asked ? (
        <span className="small" role="status">
          {`Asked: the Owner and Managers of ${org.name} see your request.`}
        </span>
      ) : (
        <button className="btn small" type="button" disabled={busy} onClick={() => void askToInvite()}>
          Ask to invite
        </button>
      )}
      {error && (
        <span className="error small" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}

/** Someone added by an email with no account here: an admin can invite them to the project's organization (an older
 *  project has none: Studio invites are made in the admin console's Users); anyone else is told what to do, by whether
 *  new accounts are open. */
function NoAccount({
  email,
  admin,
  org,
  onInvite,
}: {
  email: string;
  admin: boolean;
  org: { ref: string; name: string } | null;
  onInvite: () => void;
}) {
  const state = useQuery({
    queryKey: ['auth-state'],
    queryFn: () => api<{ signup_open: boolean }>('/api/auth/state'),
    enabled: !admin,
    staleTime: 60_000,
  }).data;
  return (
    <div className={css('share-noaccount')}>
      <b>{email}</b>
      {admin && org ? (
        <>
          <span>{' has no account yet. '}</span>
          <button className="btn small" type="button" onClick={onInvite}>
            {'Invite to ' + org.name}
          </button>
        </>
      ) : admin ? (
        <span>{": they don't have an account yet. Make a Studio invite for them in the admin console's Users."}</span>
      ) : (
        <span>
          {state && !state.signup_open
            ? ": they don't have an account yet. Ask an admin to invite them."
            : ": they don't have an account yet. Send them the link. They can create an account and request access."}
        </span>
      )}
    </div>
  );
}

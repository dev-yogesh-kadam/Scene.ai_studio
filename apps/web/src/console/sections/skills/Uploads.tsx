// Skills users uploaded (backend/scene/user_skills.py): the requests to publish one, reviewed here, and every one
// there is. Staff who may read Skills can look; only an admin publishes, declines or turns one off.

import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, Modal } from '../../../common/components/Dialog';
import { Person, Table, ago, failed, stamp, sure } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from './Dialogs.module.css';
import css3 from './Skills.module.css';
const css = classesOf(css0, css1, css2, css3);

export type Found = { kind: 'link' | 'code' | 'word' | 'hidden' | 'tool'; line: number; text: string };
export type Uploaded = {
  id: string; // my-<name>
  row: number;
  slug: string;
  title: string;
  desc: string;
  revision: number;
  status: 'private' | 'submitted' | 'published' | 'declined';
  admin_note: string;
  blocked: boolean;
  left_out: string[];
  scripts: boolean;
  published_id: string;
  owner: string;
  owner_email: string;
  submitted: number | null;
  updated: number;
  update: boolean;
  text?: string;
  look_at?: Found[];
  changes?: string;
  studio_changed?: boolean;
};

const KIND: Record<Found['kind'], string> = {
  link: 'Link',
  code: 'Code block',
  word: 'Word',
  hidden: 'Hidden character',
  tool: 'Tool name',
};
const STATUS: Record<Uploaded['status'], string> = {
  private: 'Only them',
  submitted: 'Waiting for approval',
  published: 'Published',
  declined: 'Not approved',
};
const base = (row: number) => `/api/admin/skills/uploaded/${row}`;

/** A request to publish an uploaded skill: read it whole, change what needs it, then publish it or decline it with a
 *  note the user sees. Publish sends the revision read here: a skill changed since is not published (409). */
export function UploadReview({
  skill,
  canPublish,
  onDone,
  onClose,
}: {
  skill: Uploaded;
  canPublish: boolean;
  onDone: () => void;
  onClose: () => void;
}) {
  const waiting = skill.status === 'submitted';
  const [id, setId] = useState(skill.published_id || skill.slug);
  const [title, setTitle] = useState(skill.title);
  const [desc, setDesc] = useState(skill.desc);
  const [text, setText] = useState(skill.text ?? '');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const finish = async (work: Promise<unknown>) => {
    try {
      await work;
      onClose();
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const publish = async () => {
    const overwrite = !!skill.studio_changed;
    if (
      overwrite &&
      !(await sure(
        `An admin changed the studio skill /${skill.published_id} after it was published. Publishing this replaces those changes. Go on?`,
      ))
    )
      return;
    await finish(
      api(base(skill.row) + '/publish', {
        method: 'POST',
        json: { revision: skill.revision, id, title, desc, text, overwrite },
      }),
    );
  };
  const decline = async () => {
    if (!note.trim()) {
      setError('Say why in the note: the user sees it.');
      return;
    }
    await finish(api(base(skill.row) + '/decline', { method: 'POST', json: { note, revision: skill.revision } }));
  };
  const editable = canPublish && waiting;
  return (
    <Modal className={css('skill-editor')} size="l" onClose={onClose} label={`Uploaded skill “${skill.title}”`}>
      <DialogHead title={waiting ? 'Waiting for approval' : 'Uploaded skill'} />
      <p className="muted small" style={{ marginBottom: 10 }}>
        {`/${skill.id} of ${skill.owner || 'a deleted user'}${skill.owner_email ? ' (' + skill.owner_email + ')' : ''}`}
        {skill.submitted ? `, sent ${stamp(skill.submitted)}` : ''}
        {`, revision ${skill.revision}. `}
        {skill.update
          ? `Published before as /${skill.published_id}: publishing replaces it and raises its version.`
          : 'Published, it becomes a studio skill everyone can use and read.'}
      </p>
      {skill.studio_changed && (
        <p className="notice small" role="note">
          An admin changed the studio skill /{skill.published_id} since it was published. Publishing replaces those
          changes.
        </p>
      )}
      {skill.left_out.length > 0 && (
        <p className="muted small">
          {skill.scripts ? 'It came with scripts, which the studio never runs. ' : ''}Files left out:{' '}
          {skill.left_out.join(', ')}
        </p>
      )}
      <div className={css('look-at')}>
        <b className="small">Look at these</b>
        <span className="muted small">
          {' '}
          Found by simple rules, not by reading it: a help, not a safety check. Read the whole skill.
        </span>
        {skill.look_at?.length ? (
          <ul className="small">
            {skill.look_at.map((f, i) => (
              <li key={i}>
                {`${KIND[f.kind]} on line ${f.line}: `}
                <code>{f.text}</code>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted small">Nothing the rules look for.</p>
        )}
      </div>
      {skill.update && skill.changes != null && (
        <Field label="What changed since it was published">
          <pre className={css('skill-diff')}>{skill.changes || '(the steps are the same; the details changed)'}</pre>
        </Field>
      )}
      <Field label="Id of the studio skill (the /command)">
        <input
          type="text"
          value={id}
          spellCheck={false}
          disabled={!editable || skill.update}
          onChange={(e) => setId(e.target.value)}
        />
      </Field>
      <Field label="Title">
        <input type="text" value={title} disabled={!editable} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      <Field label="Description">
        <input type="text" value={desc} disabled={!editable} onChange={(e) => setDesc(e.target.value)} />
      </Field>
      <Field label="Steps the agent follows">
        <textarea
          rows={14}
          spellCheck={false}
          value={text}
          readOnly={!editable}
          onChange={(e) => setText(e.target.value)}
        />
      </Field>
      {editable && (
        <Field label="Note to the user (when you decline)">
          <input type="text" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
        </Field>
      )}
      <p className={'notice' + (error ? ' error' : '')} role={error ? 'alert' : undefined}>
        {error}
      </p>
      <div className={css('dialog-buttons')}>
        <button type="button" className="btn" onClick={onClose}>
          {editable ? 'Cancel' : 'Close'}
        </button>
        {editable && (
          <>
            <button type="button" className="btn danger" onClick={() => void decline()}>
              Decline
            </button>
            <button type="button" className="btn primary" onClick={() => void publish()}>
              Publish
            </button>
          </>
        )}
      </div>
    </Modal>
  );
}

/** The two cards: the requests waiting, and every uploaded skill. */
export function UploadedCards({
  requests,
  all,
  canPublish,
  onChanged,
}: {
  requests: Uploaded[];
  all: Uploaded[] | null;
  canPublish: boolean;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState<Uploaded | null>(null);
  const view = async (row: number) => {
    try {
      setOpen((await api<{ skill: Uploaded }>(base(row))).skill);
    } catch (e) {
      failed(e);
    }
  };
  const turn = async (skill: Uploaded) => {
    const off = !skill.blocked;
    if (
      off &&
      !(await sure(`Turn off /${skill.id} of ${skill.owner_email}? It can't be used until it is turned on again.`))
    )
      return;
    await api(base(skill.row) + '/block', { method: 'POST', json: { blocked: off } }).then(onChanged, failed);
  };
  return (
    <>
      <div className={css('card')}>
        <div className={css('card-head')}>
          <h2 style={{ flex: 1 }}>{`Waiting for approval (${requests.length})`}</h2>
        </div>
        <p className="muted small" style={{ margin: '-6px 0 16px' }}>
          Skills users uploaded and asked to publish. Published, a skill is a studio skill everyone can use and read.
        </p>
        <Table
          head={['Skill', 'Sent by', 'Sent', '']}
          rows={requests.map((r) => [
            <div key="t">
              <b>{r.title}</b>
              {r.update && <span className="muted small">{` · an update of /${r.published_id}`}</span>}
              {r.desc && <div className="muted small">{r.desc}</div>}
            </div>,
            <Person key="p" name={r.owner} email={r.owner_email} />,
            r.submitted ? ago(r.submitted) : '—',
            <div key="a" className={css('skill-row-actions')}>
              <button className="btn small" onClick={() => setOpen(r)}>
                {canPublish ? 'Review' : 'View'}
              </button>
            </div>,
          ])}
          empty="Nothing is waiting."
        />
      </div>
      {all && (
        <div className={css('card')}>
          <div className={css('card-head')}>
            <h2 style={{ flex: 1 }}>{`All uploaded skills (${all.length})`}</h2>
          </div>
          <p className="muted small" style={{ margin: '-6px 0 16px' }}>
            Viewing a skill its owner kept to themselves is written in the audit log.
          </p>
          <Table
            head={['Skill', 'Owner', 'Status', 'Updated', '']}
            rows={all.map((r) => [
              <div key="t">
                <b>{r.title}</b>
                <div className="muted small">
                  <code>{'/' + r.id}</code>
                </div>
              </div>,
              <Person key="p" name={r.owner} email={r.owner_email} />,
              r.blocked ? 'Turned off' : STATUS[r.status],
              ago(r.updated),
              <div key="a" className={css('skill-row-actions')}>
                <button className="btn small" onClick={() => void view(r.row)}>
                  View
                </button>
                {canPublish && (
                  <button className={'btn small' + (r.blocked ? '' : ' danger')} onClick={() => void turn(r)}>
                    {r.blocked ? 'Turn on' : 'Turn off'}
                  </button>
                )}
              </div>,
            ])}
            empty="No one has uploaded a skill yet."
          />
        </div>
      )}
      {open && <UploadReview skill={open} canPublish={canPublish} onDone={onChanged} onClose={() => setOpen(null)} />}
    </>
  );
}

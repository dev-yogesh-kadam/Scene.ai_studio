// The skills a user uploads or writes (backend/scene/user_skills.py): theirs alone until an admin publishes one. A file
// is read on the server and shown before anything is kept; Save keeps it, ready to use at once. New skill (Task 37C)
// writes one here: name, "Use when" and steps; Edit changes all of them. Skill text is always shown as plain text,
// never as HTML.

import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState, type DragEvent, type FormEvent } from 'react';
import { useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { ask, DialogHead, Modal } from '../../../common/components/Dialog';
import { Loading } from '../../../common/components/States';
import { Icon } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import { userPrefs } from '../../userPrefs';
import s from './SkillsPage.module.css';

export type MySkill = {
  id: string; // my-<name>, the command without its slash
  row: number;
  title: string;
  desc: string;
  version: string;
  status: 'private' | 'submitted' | 'published' | 'declined';
  admin_note: string;
  blocked: boolean;
  source: string;
  published_id: string; // the studio skill a publish made of it, if any
  left_out: string[];
  scripts: boolean;
  text?: string;
  mine: true;
};

type Preview = {
  slug: string;
  command: string;
  title: string;
  desc: string;
  text: string;
  source: string;
  left_out: string[];
  scripts: boolean;
  characters: number;
};

export const ACCEPT = '.md,.markdown,.txt,.skill,.zip';
export const SCRIPTS_NOTE =
  "This skill came with scripts. Studio doesn't run them, so steps that need them won't work.";
export const PUBLISH_NOTE =
  'If approved, everyone in Studio can use this skill. Others see its name and description, not its text.';

/** The words of a skill's badge. */
export function badgeOf(skill: MySkill): { text: string; tone: 'quiet' | 'wait' | 'good' | 'bad' } {
  if (skill.blocked) return { text: 'Turned off by an admin', tone: 'bad' };
  if (skill.status === 'submitted') return { text: 'Waiting for approval', tone: 'wait' };
  if (skill.status === 'published') return { text: 'Published', tone: 'good' };
  if (skill.status === 'declined') return { text: 'Not approved', tone: 'bad' };
  return { text: 'Only you', tone: 'quiet' };
}

function useRefresh() {
  const client = useQueryClient();
  // ['skills'] is the page's list, ['skills', 'list'] the picker's: both are refreshed after any change
  return () => client.invalidateQueries({ queryKey: ['skills'] });
}

async function previewOf(file: File) {
  const form = new FormData();
  form.append('file', file);
  return api<Preview>('/api/skills/mine/preview', { method: 'POST', body: form });
}

/** The window that shows a file read as a skill, before it is kept: a new skill, or a new file for `replacing`. */
function UploadDialog({ file, replacing, onClose }: { file: File; replacing?: MySkill; onClose: () => void }) {
  const refresh = useRefresh();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [title, setTitle] = useState('');
  const [slug, setSlug] = useState('');
  const [desc, setDesc] = useState('');
  useEffect(() => {
    let live = true;
    previewOf(file)
      .then((found) => {
        if (!live) return;
        setPreview(found);
        setTitle(found.title);
        setSlug(found.slug);
        setDesc(found.desc);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [file]);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    const form = new FormData();
    form.append('file', file);
    try {
      if (replacing) {
        await api(`/api/skills/mine/${replacing.row}/file`, { method: 'POST', body: form });
      } else {
        form.append('title', title);
        form.append('slug', slug);
        form.append('desc', desc);
        await api('/api/skills/mine', { method: 'POST', body: form });
      }
      await refresh();
      onClose();
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };
  return (
    <Modal onClose={onClose} size="l" label={replacing ? 'Replace the skill file' : 'Upload a skill'}>
      <form onSubmit={save} className={s['upload-form']}>
        <DialogHead title={replacing ? `Replace the file of “${replacing.title}”` : 'Upload a skill'} />
        <p className="muted small">{file.name}</p>
        {!preview && !error && <Loading>Reading the file…</Loading>}
        {error && (
          <p className="notice small" role="alert">
            {error}
          </p>
        )}
        {preview && (
          <>
            {replacing ? (
              <p className="small">
                The steps are replaced. The name <b>{replacing.title}</b> and the command <code>/{replacing.id}</code>{' '}
                stay.
                {replacing.status === 'submitted' && ' This takes back your request to publish it.'}
              </p>
            ) : (
              <div className={s['upload-fields']}>
                <label>
                  <span>Name</span>
                  <input value={title} maxLength={120} required onChange={(e) => setTitle(e.target.value)} />
                </label>
                <label>
                  <span>Command</span>
                  <span className={s['command-field']}>
                    <code>/my-</code>
                    <input
                      value={slug}
                      maxLength={48}
                      required
                      pattern="[a-z0-9][a-z0-9-]*"
                      title="Lower-case letters, numbers and hyphens"
                      onChange={(e) => setSlug(e.target.value.toLowerCase())}
                    />
                  </span>
                </label>
                <label>
                  <span>Description</span>
                  <textarea value={desc} maxLength={300} rows={2} onChange={(e) => setDesc(e.target.value)} />
                </label>
              </div>
            )}
            <div className={s['upload-steps']}>
              <span className="muted small">Steps ({preview.characters.toLocaleString()} characters)</span>
              <pre className={s['skill-text']}>{preview.text}</pre>
            </div>
            {preview.left_out.length > 0 && (
              <div className="notice small" role="note">
                {preview.scripts && <p>{SCRIPTS_NOTE}</p>}
                <p>Files left out: {preview.left_out.join(', ')}</p>
              </div>
            )}
          </>
        )}
        <div className={s['upload-actions']}>
          <button type="button" className="btn small quiet" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn small primary" disabled={!preview || saving}>
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export const USE_STEP_NOTE =
  "A Studio skill's text stays in Studio. To use one, add a step such as “Use Script to Video”.";

/** The window to write a new skill (no `skill`) or edit one of mine: its name, command, "Use when" and its steps. */
export function WriteDialog({ skill, onClose }: { skill?: MySkill; onClose: () => void }) {
  const refresh = useRefresh();
  const [title, setTitle] = useState(skill?.title ?? '');
  const [slug, setSlug] = useState(skill ? skill.id.replace(/^my-/, '') : '');
  const [slugTouched, setSlugTouched] = useState(!!skill);
  const [desc, setDesc] = useState(skill?.desc ?? '');
  const [text, setText] = useState(skill?.text ?? '');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const canEditSteps = !skill || skill.text != null;
  const named = (value: string) => {
    setTitle(value);
    if (!slugTouched)
      setSlug(
        value
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, '-')
          .replace(/^-+|-+$/g, '')
          .replace(/^(my-)+/, '')
          .slice(0, 48),
      );
  };
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (
      skill?.status === 'submitted' &&
      !(await ask({
        title: 'Take back the request?',
        message: 'Changing this skill takes back your request to publish it. You can ask again afterwards.',
        confirm: 'Change it',
      }))
    )
      return;
    setSaving(true);
    setError('');
    try {
      if (skill) {
        const json: Record<string, string> = { title, slug, desc };
        if (canEditSteps) json.text = text;
        await api(`/api/skills/mine/${skill.row}`, { method: 'PATCH', json });
      } else {
        await api('/api/skills/mine/new', { method: 'POST', json: { title, slug, desc, text } });
      }
      await refresh();
      onClose();
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };
  const label = skill ? 'Edit the skill' : 'New skill';
  return (
    <Modal onClose={onClose} size="l" label={label}>
      <form onSubmit={save} className={s['upload-form']}>
        <DialogHead title={skill ? `Edit “${skill.title}”` : 'New skill'} />
        <div className={s['upload-fields']}>
          <label>
            <span>Name</span>
            <input value={title} maxLength={120} required onChange={(e) => named(e.target.value)} />
          </label>
          <label>
            <span>Command</span>
            <span className={s['command-field']}>
              <code>/my-</code>
              <input
                value={slug}
                maxLength={48}
                required
                pattern="[a-z0-9][a-z0-9-]*"
                title="Lower-case letters, numbers and hyphens"
                onChange={(e) => {
                  setSlugTouched(true);
                  setSlug(e.target.value.toLowerCase());
                }}
              />
            </span>
          </label>
          <label>
            <span>Use when</span>
            <textarea
              value={desc}
              maxLength={300}
              rows={2}
              placeholder="Use when I ask for a 20-second cafe reel."
              onChange={(e) => setDesc(e.target.value)}
            />
          </label>
          {canEditSteps && (
            <label>
              <span>Steps</span>
              <textarea
                value={text}
                rows={12}
                required
                placeholder={
                  '1. Ask for the cafe’s name.\n2. Plan three shots, portrait.\n3. End on the name as a title.'
                }
                onChange={(e) => setText(e.target.value)}
              />
            </label>
          )}
        </div>
        <p className="muted small">
          {USE_STEP_NOTE} Only you can use this skill. Skills are text: nothing in one is run.
        </p>
        {error && (
          <p className="notice small" role="alert">
            {error}
          </p>
        )}
        <div className={s['upload-actions']}>
          <button type="button" className="btn small quiet" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn small primary" disabled={saving}>
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** A file picked or dropped, as the window that previews it. */
export function useUpload() {
  const [open, setOpen] = useState<{ file: File; replacing?: MySkill } | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const replacing = useRef<MySkill | undefined>(undefined);
  const choose = (skill?: MySkill) => {
    replacing.current = skill;
    picker.current?.click();
  };
  const input = (
    <input
      ref={picker}
      type="file"
      accept={ACCEPT}
      hidden
      aria-hidden="true"
      tabIndex={-1}
      onChange={(e) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (file) setOpen({ file, replacing: replacing.current });
      }}
    />
  );
  const dropped = (e: DragEvent) => {
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    e.preventDefault();
    setOpen({ file });
  };
  const dialog = open && <UploadDialog file={open.file} replacing={open.replacing} onClose={() => setOpen(null)} />;
  return { choose, input, dropped, dialog };
}

/** One of my skills, with what can be done to it. */
export function MySkillCard({
  skill,
  onReplace,
  editNow = false,
}: {
  skill: MySkill;
  onReplace: (skill: MySkill) => void;
  editNow?: boolean; // opened from the chat's "Edit it" (/skills?edit=<row>)
}) {
  const refresh = useRefresh();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(editNow);
  const [said, setSaid] = useState('');
  const badge = badgeOf(skill);
  const use = async () => {
    if (userPrefs.studio().project) {
      void navigate('/canvas?skill=' + encodeURIComponent(skill.id));
      return;
    }
    try {
      await navigator.clipboard.writeText('/' + skill.id);
      setSaid('Copied /' + skill.id + '. Paste it in the agent box of a project.');
    } catch {
      setSaid('Type /' + skill.id + ' in the agent box of a project.');
    }
  };
  const askToPublish = async () => {
    if (
      !(await ask({
        title: `Ask to publish “${skill.title}”?`,
        message: PUBLISH_NOTE + ' You can go on using it yourself while it waits.',
        confirm: 'Ask to publish',
      }))
    )
      return;
    try {
      await api(`/api/skills/mine/${skill.row}/submit`, { method: 'POST' });
      setSaid('Sent to the admins. You can take it back while it waits.');
    } catch (e) {
      setSaid((e as Error).message);
    }
    await refresh();
  };
  const takeBack = async () => {
    try {
      await api(`/api/skills/mine/${skill.row}/withdraw`, { method: 'POST' });
      setSaid('');
    } catch (e) {
      setSaid((e as Error).message);
    }
    await refresh();
  };
  const remove = async () => {
    if (
      !(await ask({
        title: `Delete “${skill.title}”?`,
        message: 'It is gone for good. A conversation using it stops following it.',
        confirm: 'Delete',
        danger: true,
      }))
    )
      return;
    try {
      await api(`/api/skills/mine/${skill.row}`, { method: 'DELETE' });
    } catch (e) {
      setSaid((e as Error).message);
    }
    await refresh();
  };
  return (
    <details className={s['skill-item']} open={editNow || undefined}>
      <summary>
        <span className={s['skill-mark']} aria-hidden="true">
          <Icon name="skill" />
        </span>
        <span className={s['skill-name']}>{skill.title}</span>
        <code className={s['skill-id']}>{'/' + skill.id}</code>
        <span className={cx(s.badge, s['badge-' + badge.tone])}>{badge.text}</span>
      </summary>
      <div className={s['skill-body']}>
        {skill.desc && <p className="small">{skill.desc}</p>}
        {skill.status === 'declined' && skill.admin_note && (
          <p className="notice small" role="note">
            Not approved: {skill.admin_note}
          </p>
        )}
        {skill.published_id && (
          <p className="muted small">
            {skill.status === 'published'
              ? `Published for everyone as /${skill.published_id}. Changes you make here stay yours until you ask again.`
              : `Published earlier as /${skill.published_id}. Your changes since are yours alone.`}
          </p>
        )}
        {skill.left_out.length > 0 && (
          <p className="muted small">
            {skill.scripts && SCRIPTS_NOTE + ' '}Files left out: {skill.left_out.join(', ')}
          </p>
        )}
        <div className={s['skill-actions']}>
          <button type="button" className="btn small primary" disabled={skill.blocked} onClick={() => void use()}>
            Use
          </button>
          {skill.status === 'submitted' ? (
            <button type="button" className="btn small quiet" onClick={() => void takeBack()}>
              Take back request
            </button>
          ) : (
            skill.status !== 'published' &&
            !skill.blocked && (
              <button
                type="button"
                className="btn small quiet"
                title={PUBLISH_NOTE}
                onClick={() => void askToPublish()}
              >
                Ask to publish
              </button>
            )
          )}
          <button type="button" className="btn small quiet" onClick={() => setEditing(true)}>
            <Icon name="pencil" /> Edit
          </button>
          <button type="button" className="btn small quiet" onClick={() => onReplace(skill)}>
            <Icon name="upload" /> Replace file
          </button>
          <a className="btn small quiet" href={`/api/skills/mine/${skill.row}/download`} download>
            <Icon name="download" /> Download as .md
          </a>
          <button type="button" className="btn small quiet danger" onClick={() => void remove()}>
            <Icon name="trash" /> Delete
          </button>
        </div>
        {said && (
          <p className="muted small" role="status">
            {said}
          </p>
        )}
      </div>
      {skill.text != null && <pre className={s['skill-text']}>{skill.text}</pre>}
      {editing && <WriteDialog skill={skill} onClose={() => setEditing(false)} />}
    </details>
  );
}

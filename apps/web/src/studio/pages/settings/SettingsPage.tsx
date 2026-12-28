// Settings: the signed-in user's own account. Installation settings are in the admin console. One centred column of
// grouped lists (Task 26, A4 and F4); changing the password opens in a window from its line.

import { useEffect, useState, type FormEvent } from 'react';
import { agentAccount, setDefaultAccount, type AgentAccount } from '@scene/shared/api/agent';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, Modal } from '../../../common/components/Dialog';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import { creditsText } from '../../../common/format';
import { consoleAddress, opensConsole, useUser } from '../../session';
import { userPrefs, useUserPrefs } from '../../userPrefs';
import { TwoStep } from './TwoStep';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0);

import { NoticeLine, type Notice } from '../../../common/components/NoticeLine';
export { NoticeLine, type Notice };

/** The Claude account the person's new chats take: shown only to someone with more than one to pick from (the owner
 * of a Claude subscription, when there is also an API key, or of two). */
function AgentAccountCard() {
  const [data, setData] = useState<AgentAccount | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  useEffect(() => {
    agentAccount(null, 0).then(setData, () => setData(null));
  }, []);
  if (!data || data.accounts.length < 2) return null;
  const save = async (value: string) => {
    try {
      const got = await setDefaultAccount(value ? Number(value) : null);
      setData({ ...data, default: got.default });
      setNotice({ ok: true, text: 'Saved. New chats start on it; a chat you have open stays on its own account.' });
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };
  return (
    <Group title="Agent account" data-testid="agent-account-default">
      <div className={g.list}>
        <FieldRow label="New chats run on">
          <select
            aria-label="New chats run on"
            value={data.default == null ? '' : String(data.default)}
            onChange={(e) => void save(e.target.value)}
          >
            {data.accounts.map((a) => (
              <option key={a.id} value={String(a.id)}>
                {a.label} ({a.kind === 'subscription' ? 'your Claude subscription' : 'Anthropic API key'})
              </option>
            ))}
          </select>
        </FieldRow>
      </div>
      <NoticeLine notice={notice} />
    </Group>
  );
}

/** The canvas: whether a frame plays when the pointer rests on it (Task 13), kept for the person. */
function CanvasCard() {
  const { studio } = useUserPrefs();
  const on = studio.hover_play !== false;
  return (
    <Group
      title="Canvas"
      note="A video plays silently while the pointer rests on its frame; a sound plays. The play button always works."
    >
      <div className={g.list}>
        <label className={g.row}>
          <span className={g.name}>Play frames when I point at them</span>
          <input
            type="checkbox"
            role="switch"
            className="switch"
            checked={on}
            onChange={(e) => userPrefs.setStudio({ hover_play: e.target.checked })}
          />
        </label>
      </div>
    </Group>
  );
}

/** Changing the password: the two boxes in a window. It closes when the password is changed; a refusal stays in it. */
function PasswordDialog({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const [notice, setNotice] = useState<Notice>(null);
  const changePassword = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    try {
      await api('/api/auth/password', { method: 'PUT', json: { current: data.get('current'), new: data.get('new') } });
      form.reset();
      onChanged();
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };
  return (
    <Modal onClose={onClose} label="Change password">
      <form onSubmit={(e) => void changePassword(e)}>
        <DialogHead title="Change password" />
        <Field label="Current password">
          <input name="current" type="password" autoComplete="current-password" required />
        </Field>
        <Field label="New password">
          <input name="new" type="password" autoComplete="new-password" required minLength={8} />
        </Field>
        <NoticeLine notice={notice} />
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" type="submit">
            Change password
          </button>
        </div>
      </form>
    </Modal>
  );
}

export default function SettingsPage() {
  const user = useUser();
  const [notice, setNotice] = useState<Notice>(null);
  const [changing, setChanging] = useState(false);

  return (
    <div className={g.page}>
      <div className={g.pageHead}>
        <h1>Settings</h1>
      </div>
      <Group title="Account">
        <div className={g.list}>
          <div className={g.row}>
            <span className={g.name}>Name</span>
            <span className={g.value}>{user.name}</span>
          </div>
          <div className={g.row}>
            <span className={g.name}>Email</span>
            <span className={g.value}>{user.email}</span>
          </div>
          <div className={g.row}>
            <span className={g.name}>Role</span>
            <span className={g.value}>{user.role}</span>
          </div>
          <div className={g.row}>
            <span className={g.name}>Credits</span>
            <span className={g.value}>{creditsText(user.credits)}</span>
          </div>
          <div className={g.row}>
            <span className={g.name}>Password</span>
            <button
              type="button"
              className={g.link}
              aria-label="Change your password"
              aria-haspopup="dialog"
              onClick={() => {
                setNotice(null);
                setChanging(true);
              }}
            >
              Change…
            </button>
          </div>
        </div>
        <NoticeLine notice={notice} />
      </Group>
      {changing && (
        <PasswordDialog
          onClose={() => setChanging(false)}
          onChanged={() => {
            setChanging(false);
            setNotice({ ok: true, text: 'Password changed. Other devices were signed out.' });
          }}
        />
      )}
      <CanvasCard />
      <TwoStep />
      <AgentAccountCard />
      {opensConsole(user) && (
        <Group
          title="Administration"
          note="Users, credits, the model providers and every job are managed in the admin console. It is a site of its own, with its own sign-in."
        >
          <div className={g.list}>
            <div className={g.row}>
              <span className={g.name}>Admin console</span>
              <a className="btn small" href={consoleAddress(user)} target="_blank" rel="noopener">
                Open admin console
              </a>
            </div>
          </div>
        </Group>
      )}
    </div>
  );
}

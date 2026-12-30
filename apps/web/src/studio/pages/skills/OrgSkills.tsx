// Organization skills (Task 37D, backend/scene/org_skills.py): a skill of mine shared with an organization I make
// things in, approved by its Owner or a Manager, then used by its members as /org-<name> in its projects. The server
// checks every role; this page only shows what the answer of GET /api/skills/org allows. Skill text is plain text.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { Skeleton } from '../../../common/components/States';
import { classesOf, cx } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../../../common/components/Shared4.module.css';
import type { MySkill } from './MySkills';
import s from './SkillsPage.module.css';
import css3 from './SkillsPage2.module.css';
const css = classesOf(css0, css1, css2, css3);

type OrgSkill = {
  id: string; // org-<name>
  share: number;
  title: string;
  desc: string;
  version: string;
  shared_by: string;
  text?: string;
};
type Waiting = {
  id: number;
  state: 'waiting' | 'update_waiting';
  title: string;
  desc: string;
  command: string;
  text?: string;
  revision: number;
  sharer: string;
  changes?: string;
};
type Org = {
  ref: string;
  name: string;
  role: string;
  may_share: boolean;
  may_approve: boolean;
  skills: OrgSkill[];
  waiting?: Waiting[];
};
type Share = {
  id: number;
  skill: number;
  org: string;
  org_name: string;
  state: 'waiting' | 'update_waiting' | 'approved' | 'declined';
  command: string;
  note: string;
};

const STATE: Record<Share['state'], { text: string; tone: string }> = {
  waiting: { text: 'Waiting for approval', tone: 'wait' },
  update_waiting: { text: 'Change waiting for approval', tone: 'wait' },
  approved: { text: 'Approved', tone: 'good' },
  declined: { text: 'Not approved', tone: 'bad' },
};

function WaitingCard({ org, item, onDone }: { org: Org; item: Waiting; onDone: () => Promise<unknown> }) {
  const [note, setNote] = useState('');
  const [said, setSaid] = useState('');
  const act = async (what: 'approve' | 'decline') => {
    try {
      await api(`/api/orgs/${org.ref}/skills/${item.id}/${what}`, {
        method: 'POST',
        json: what === 'approve' ? { revision: item.revision } : { revision: item.revision, note },
      });
      setSaid('');
    } catch (e) {
      setSaid((e as Error).message);
    }
    await onDone();
  };
  return (
    <details className={s['skill-item']} data-testid="org-waiting">
      <summary>
        <span className={s['skill-mark']} aria-hidden="true">
          <Icon name="skill" />
        </span>
        <span className={s['skill-name']}>{item.title}</span>
        <code className={s['skill-id']}>{item.command}</code>
        <span className={cx(s.badge, s['badge-wait'])}>
          {item.state === 'update_waiting' ? 'Changed: waiting' : 'Waiting'} · {item.sharer}
        </span>
      </summary>
      <div className={s['skill-body']}>
        {item.desc && <p className="small">{item.desc}</p>}
        <p className="muted small">
          Read it before you approve: everyone who makes things in {org.name} will be able to use it.
        </p>
        {item.changes && <pre className={s['skill-text']}>{item.changes}</pre>}
        <div className={s['skill-actions']}>
          <button type="button" className="btn small primary" onClick={() => void act('approve')}>
            Approve
          </button>
          <input
            aria-label="Why not (the sharer sees it)"
            placeholder="Why not (optional)"
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
          />
          <button type="button" className="btn small quiet" onClick={() => void act('decline')}>
            Decline
          </button>
        </div>
        {said && (
          <p className="notice small" role="alert">
            {said}
          </p>
        )}
      </div>
      {item.text != null && <pre className={s['skill-text']}>{item.text}</pre>}
    </details>
  );
}

function OrgCard({
  org,
  mine,
  shares,
  onDone,
}: {
  org: Org;
  mine: MySkill[];
  shares: Share[];
  onDone: () => Promise<unknown>;
}) {
  const [pick, setPick] = useState('');
  const [choosing, setChoosing] = useState(false); // the list of my skills shows only once asked for
  const [said, setSaid] = useState('');
  const sharedHere = new Set(shares.filter((x) => x.org === org.ref && x.state !== 'declined').map((x) => x.skill));
  const offer = mine.filter((x) => !x.blocked && !sharedHere.has(x.row));
  const shareIt = async () => {
    if (!pick) return;
    try {
      const answer = await api<{ share: Share }>(`/api/skills/mine/${pick}/share`, {
        method: 'POST',
        json: { org: org.ref },
      });
      setSaid(
        answer.share.state === 'approved'
          ? `Shared: everyone who makes things in ${org.name} can use ${answer.share.command}.`
          : `Sent to the Owner and Managers of ${org.name}. You can take it back while it waits.`,
      );
      setPick('');
      setChoosing(false);
    } catch (e) {
      setSaid((e as Error).message);
    }
    await onDone();
  };
  const remove = async (skill: OrgSkill) => {
    if (
      !(await ask({
        title: `Remove “${skill.title}” from ${org.name}?`,
        message: 'Nobody in the organization can use it from now on. The person who shared it keeps their own copy.',
        confirm: 'Remove',
        danger: true,
      }))
    )
      return;
    try {
      await api(`/api/orgs/${org.ref}/skills/${skill.share}`, { method: 'DELETE' });
    } catch (e) {
      setSaid((e as Error).message);
    }
    await onDone();
  };
  return (
    <div className={s['skills-list']} data-testid="org-skills" data-org={org.ref}>
      <h3 className="small">{org.name}</h3>
      {org.may_approve && (org.waiting?.length ?? 0) > 0 && (
        <>
          <p className="muted small">Waiting for your approval</p>
          {org.waiting!.map((item) => (
            <WaitingCard key={item.id} org={org} item={item} onDone={onDone} />
          ))}
        </>
      )}
      {org.skills.length === 0 ? (
        <p className="muted small">No skills shared here yet.</p>
      ) : (
        org.skills.map((skill) => (
          <details key={skill.share} className={s['skill-item']}>
            <summary>
              <span className={s['skill-mark']} aria-hidden="true">
                <Icon name="skill" />
              </span>
              <span className={s['skill-name']}>{skill.title}</span>
              <code className={s['skill-id']}>{'/' + skill.id}</code>
              <span className="muted small">by {skill.shared_by}</span>
            </summary>
            <div className={s['skill-body']}>
              {skill.desc && <p className="small">{skill.desc}</p>}
              {org.may_approve && (
                <div className={s['skill-actions']}>
                  <button type="button" className="btn small quiet danger" onClick={() => void remove(skill)}>
                    <Icon name="trash" /> Remove from {org.name}
                  </button>
                </div>
              )}
            </div>
            {skill.text != null && <pre className={s['skill-text']}>{skill.text}</pre>}
          </details>
        ))
      )}
      {org.may_share && offer.length > 0 && !choosing && (
        <div className={s['skill-actions']}>
          <button type="button" className="btn small quiet" onClick={() => setChoosing(true)}>
            Share a skill with {org.name}
          </button>
        </div>
      )}
      {org.may_share && offer.length > 0 && choosing && (
        <div className={s['skill-actions']}>
          <select
            aria-label={`My skill to share with ${org.name}`}
            value={pick}
            onChange={(e) => setPick(e.target.value)}
          >
            <option value="">Share one of my skills…</option>
            {offer.map((x) => (
              <option key={x.row} value={x.row}>
                {x.title}
              </option>
            ))}
          </select>
          <button type="button" className="btn small" disabled={!pick} onClick={() => void shareIt()}>
            Share with {org.name}
          </button>
        </div>
      )}
      {said && (
        <p className="muted small" role="status">
          {said}
        </p>
      )}
    </div>
  );
}

/** The Organization skills card of the Skills page. */
export function OrgSkills({ mine }: { mine: MySkill[] }) {
  const client = useQueryClient();
  const found = useQuery({
    queryKey: ['skills', 'org'],
    queryFn: () => api<{ orgs: Org[]; shares: Share[] }>('/api/skills/org'),
  });
  const refresh = () => client.invalidateQueries({ queryKey: ['skills'] });
  const takeBack = async (x: Share) => {
    await api(`/api/skills/mine/${x.skill}/unshare`, { method: 'POST', json: { org: x.org } }).catch(() => undefined);
    await refresh();
  };
  if (found.isPending) return <Skeleton count={2} shape="line" />;
  if (found.isError || !found.data.orgs.length) return null;
  const titleOf = (row: number) => mine.find((x) => x.row === row)?.title ?? 'My skill';
  return (
    <section className={css('card')} aria-labelledby="org-skills">
      <div className={s['group-head']}>
        <h2 id="org-skills">Organization skills</h2>
      </div>
      <p className="muted small">
        Skills people shared with an organization. Its Owner or a Manager approves each one; then everyone who makes
        things there can use it in its projects with its /org- command.
      </p>
      {found.data.orgs.map((org) => (
        <OrgCard key={org.ref} org={org} mine={mine} shares={found.data.shares} onDone={refresh} />
      ))}
      {found.data.shares.length > 0 && (
        <div className={s['skills-list']} data-testid="my-shares">
          <h3 className="small">My shared skills</h3>
          {found.data.shares.map((x) => (
            <div key={x.id} className={s['skill-actions']}>
              <span className="small">
                {titleOf(x.skill)} · {x.org_name}
              </span>
              <span className={cx(s.badge, s['badge-' + STATE[x.state].tone])}>{STATE[x.state].text}</span>
              {x.state === 'declined' && x.note && <span className="muted small">{x.note}</span>}
              <button type="button" className="btn small quiet" onClick={() => void takeBack(x)}>
                Take back
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

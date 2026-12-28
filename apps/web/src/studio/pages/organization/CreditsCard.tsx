// Organization settings: its credits and spending limits (Task 5). The balance (only a Studio admin adds credits), what
// is left of my own limits, the daily and monthly limits of Members and Admins (empty is no limit, 0 a real limit), and
// the "would last about N days" line. Each person's own limit is set from the People list (PersonLimits).

import { useState } from 'react';
import { api } from '../../../common/api';
import { creditWord, creditsText, shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { type LowBalance } from '../../features/credits/credits';
import { LowNote, leftWords } from '../../features/credits/panel';
import type { OrgRole } from '../../orgs';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import s from './OrganizationPage.module.css';

type Limits = {
  member_day: number | null;
  member_month: number | null;
  admin_day: number | null;
  admin_month: number | null;
};
export type PersonCredits = {
  day_rule: 'role' | 'none' | 'own';
  day_own: number | null;
  month_rule: 'role' | 'none' | 'own';
  month_own: number | null;
  day_limit: number | null;
  month_limit: number | null;
  used_today: number;
  used_month: number;
  may_set: boolean;
};
export type OrgCredits = {
  balance: number;
  switched_off: boolean;
  limits: Limits;
  lasts_days: number | null;
  low?: LowBalance | null;
  mine: {
    left_today: number | null;
    left_month: number | null;
    day_limit: number | null;
    month_limit: number | null;
    used_today: number;
    used_month: number;
  } | null;
  people?: Record<string, PersonCredits>;
};

const shown = (v: number | null) => (v == null ? 'No limit' : creditsText(v));
/** A limit typed in credits (one decimal) as stored units (Task 8); empty is no limit; saved unchanged, what was stored. */
const typed = (v: string, was?: number | null) => {
  const found = unitsFromTyped(v, { was });
  if (found.error) throw new Error(found.error);
  return found.units == null ? null : Math.max(0, found.units);
};
const boxOf = (v: number | null | undefined) => (v == null ? '' : creditsInput(v));

export function CreditsCard<T>({
  orgRef,
  role,
  credits,
  run,
}: {
  orgRef: string;
  role: OrgRole;
  credits: OrgCredits;
  run: (work: () => Promise<T | void>, ok?: string) => Promise<void>;
}) {
  const l = credits.limits;
  const [box, setBox] = useState(() => ({
    member_day: boxOf(l.member_day),
    member_month: boxOf(l.member_month),
    admin_day: boxOf(l.admin_day),
    admin_month: boxOf(l.admin_month),
  }));
  const owner = role === 'owner';
  const may = role === 'owner' || role === 'admin';
  const editable = (k: keyof Limits) => owner || (role === 'admin' && k.startsWith('member'));
  const none = Object.values(l).every((v) => v == null);
  const save = () =>
    run(
      () =>
        api<T>(`/api/orgs/${orgRef}/limits`, {
          method: 'PUT',
          json: Object.fromEntries(
            (Object.keys(box) as (keyof Limits)[]).filter(editable).map((k) => [k, typed(box[k], l[k])]),
          ),
        }),
      'Limits saved.',
    );
  const field = (k: keyof Limits, label: string) => (
    <FieldRow
      key={k}
      label={label}
      short
      // 0 is a real limit (Task 15 section 4): said under the label
      hint={box[k].trim() !== '' && Number(box[k]) === 0 ? 'Nobody with this role can spend.' : undefined}
    >
      <input
        type="text"
        inputMode="decimal"
        placeholder="No limit"
        value={box[k]}
        disabled={!editable(k)}
        aria-describedby="limits-help"
        onChange={(e) => setBox({ ...box, [k]: e.target.value })}
      />
    </FieldRow>
  );
  const fact = (label: string, value: string) => (
    <div className={g.row}>
      <span className={g.name}>{label}</span>
      <span className={g.value}>{value}</span>
    </div>
  );
  return (
    <>
      <Group
        title="Credits"
        note="Credits belong to the organization, never to a person. Only the Studio admin adds them. Everyone here spends from this balance, within their own limits."
      >
        <div className={g.list}>
          <div className={g.row}>
            <span className={g.name}>Balance</span>
            <span className={s.balance}>
              <b>{shownCredits(credits.balance)}</b> {creditWord(credits.balance)}
            </span>
          </div>
          {credits.mine && (
            <>
              {fact(
                'You, today',
                `${shownCredits(credits.mine.used_today)} used · ${credits.mine.day_limit == null ? 'no limit' : `${leftWords(credits.mine.left_today, credits.mine.day_limit)} left`}`,
              )}
              {fact(
                'You, this month',
                `${shownCredits(credits.mine.used_month)} used · ${credits.mine.month_limit == null ? 'no limit' : `${leftWords(credits.mine.left_month, credits.mine.month_limit)} left`}`,
              )}
            </>
          )}
        </div>
        {credits.switched_off ? (
          <p className={'error ' + s.alert}>This organization is switched off for now. Ask the Studio admin.</p>
        ) : credits.balance <= 0 ? (
          <p className={'error ' + s.alert}>
            {owner ? 'No credits left. Ask the Studio admin to add credits.' : 'No credits left. Ask its owner.'}
          </p>
        ) : null}
        {credits.low && <LowNote ref_={orgRef} low={credits.low} />}
      </Group>
      <Group
        title="Spending limits"
        note={
          <>
            {may && <p>How much each person can spend from the organization&apos;s shared credits.</p>}
            {may && (
              <p id="limits-help">
                {owner
                  ? 'Empty is no limit; 0 means nobody with that role can spend. The Owner has no limit. A day starts at midnight, a month on the 1st (India time); unused credits don’t carry over.'
                  : 'You set the Members’ limits; the Owner sets the Admins’. Empty is no limit; 0 means they can’t spend.'}
              </p>
            )}
            {credits.lasts_days != null && (
              <p>
                {`If everyone used their full daily limit, this balance would last about ${Number(credits.lasts_days || 0).toLocaleString()} ${
                  credits.lasts_days === 1 ? 'day' : 'days'
                }.`}
              </p>
            )}
          </>
        }
      >
        {may && none && (
          <p className={s.ask} role="note">
            Both limits start at No limit: anyone here could use the whole balance. Set a daily and a monthly limit for
            Members and Admins.
          </p>
        )}
        {may ? (
          <form
            className={g.list}
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            {field('member_day', 'Members, each day')}
            {field('member_month', 'Members, each month')}
            {field('admin_day', 'Admins, each day')}
            {field('admin_month', 'Admins, each month')}
            <div className={g.row + ' ' + g.actions}>
              <button className="btn small" type="submit">
                Save limits
              </button>
            </div>
          </form>
        ) : (
          <div className={g.list}>
            {fact('Members, each day', shown(l.member_day))}
            {fact('Members, each month', shown(l.member_month))}
          </div>
        )}
      </Group>
    </>
  );
}

/** A person's use and limit in the People list, and (Owner, or an Admin for a Member) their own limit. */
export function PersonLimits<T>({
  orgRef,
  userId,
  name,
  info,
  run,
}: {
  orgRef: string;
  userId: number;
  name: string;
  info: PersonCredits;
  run: (work: () => Promise<T | void>, ok?: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [day, setDay] = useState({ rule: info.day_rule, limit: boxOf(info.day_own) });
  const [month, setMonth] = useState({
    rule: info.month_rule,
    limit: boxOf(info.month_own),
  });
  const of = (used: number, limit: number | null) =>
    limit == null ? `${shownCredits(used)} · no limit` : `${shownCredits(used)} of ${shownCredits(limit)}`;
  const pick = (
    label: string,
    value: { rule: 'role' | 'none' | 'own'; limit: string },
    set: (v: { rule: 'role' | 'none' | 'own'; limit: string }) => void,
  ) => (
    <fieldset className={s.rule}>
      <legend>{label}</legend>
      <select
        aria-label={`${label} limit of ${name}`}
        value={value.rule}
        onChange={(e) => set({ ...value, rule: e.target.value as 'role' | 'none' | 'own' })}
      >
        <option value="role">Use the role&apos;s limit</option>
        <option value="none">No limit</option>
        <option value="own">A number</option>
      </select>
      {value.rule === 'own' && (
        <input
          type="text"
          inputMode="decimal"
          aria-label={`${label} credits for ${name}`}
          value={value.limit}
          onChange={(e) => set({ ...value, limit: e.target.value })}
        />
      )}
    </fieldset>
  );
  return (
    <span className={s.use}>
      <span className="muted small">{`Today ${of(info.used_today, info.day_limit)} · Month ${of(info.used_month, info.month_limit)}`}</span>
      {info.may_set && (
        <button type="button" className="btn small quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
          Set limit
        </button>
      )}
      {open && (
        <form
          className={s.ruleForm}
          onSubmit={(e) => {
            e.preventDefault();
            void run(
              () =>
                api<T>(`/api/orgs/${orgRef}/members/${userId}/limits`, {
                  method: 'PUT',
                  json: {
                    day: { rule: day.rule, limit: day.rule === 'own' ? typed(day.limit, info.day_own) : null },
                    month: {
                      rule: month.rule,
                      limit: month.rule === 'own' ? typed(month.limit, info.month_own) : null,
                    },
                  },
                }),
              `${name}'s limits saved.`,
            ).then(() => setOpen(false));
          }}
        >
          {pick('Daily', day, setDay)}
          {pick('Monthly', month, setMonth)}
          <button className="btn small" type="submit">
            Save
          </button>
        </form>
      )}
    </span>
  );
}

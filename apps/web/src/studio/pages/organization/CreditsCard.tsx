// Manage team's "Set limits" (Task 5, Task 35 fix 2): the daily and monthly limits of Creators and Managers (empty is
// no limit, 0 a real limit; only the Owner sets them, a Manager sees them) and the "would last about N days" line.
// Each person's own limit is set from the people list (PersonLimitsForm). The balance is Organization settings'.

import { useState } from 'react';
import { api } from '../../../common/api';
import { creditsText, shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { type LowBalance } from '../../features/credits/credits';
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
  credits: Pick<OrgCredits, 'limits' | 'lasts_days' | 'people'>;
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
  const may = owner; // only the Owner (or a Studio admin there) sets limits (Task 32)
  const editable = (_k: keyof Limits) => owner;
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
        title="Set limits"
        data-testid="set-limits"
        note={
          <>
            {may && <p>How much each person can spend from the organization&apos;s shared credits.</p>}
            {may && (
              <p id="limits-help">
                {owner
                  ? 'Empty is no limit; 0 means nobody with that role can spend. The Owner has no limit. A day starts at midnight, a month on the 1st (India time); unused credits don’t carry over.'
                  : 'Only the Owner sets limits. Empty is no limit; 0 means they can’t spend.'}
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
            Creators and Managers. Viewers spend nothing.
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
            {field('member_day', 'Creators, each day')}
            {field('member_month', 'Creators, each month')}
            {field('admin_day', 'Managers, each day')}
            {field('admin_month', 'Managers, each month')}
            <div className={g.row + ' ' + g.actions}>
              <button className="btn small" type="submit">
                Save limits
              </button>
            </div>
          </form>
        ) : (
          <div className={g.list}>
            {fact('Creators, each day', shown(l.member_day))}
            {fact('Creators, each month', shown(l.member_month))}
            {fact('Managers, each day', shown(l.admin_day))}
            {fact('Managers, each month', shown(l.admin_month))}
          </div>
        )}
      </Group>
    </>
  );
}

/** One person's own daily and monthly limits (the Owner; never one's own), from the person's menu on Manage team. */
export function PersonLimitsForm<T>({
  orgRef,
  userId,
  name,
  info,
  run,
  done,
}: {
  orgRef: string;
  userId: number;
  name: string;
  info: PersonCredits;
  run: (work: () => Promise<T | void>, ok?: string) => Promise<void>;
  done: () => void;
}) {
  const [day, setDay] = useState({ rule: info.day_rule, limit: boxOf(info.day_own) });
  const [month, setMonth] = useState({
    rule: info.month_rule,
    limit: boxOf(info.month_own),
  });
  const of = (limit: number | null) => (limit == null ? 'no limit' : shownCredits(limit));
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
    <form
      className={s.ruleForm}
      aria-label={`Limits of ${name}`}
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
        ).then(done);
      }}
    >
      <span className="muted small">{`Now: ${of(info.day_limit)} a day, ${of(info.month_limit)} a month`}</span>
      {pick('Daily', day, setDay)}
      {pick('Monthly', month, setMonth)}
      <button className="btn small" type="submit">
        Save
      </button>
      <button className="btn small quiet" type="button" onClick={done}>
        Cancel
      </button>
    </form>
  );
}

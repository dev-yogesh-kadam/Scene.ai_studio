// The console's add-or-take-credits window, for one organization: credits belong to organizations (Task 5), and only a
// Studio admin adds them, here. The change, its note and who made it go to the credit log and the audit log.
//
// Task 29 Fix 7: adding is a free amount or "From a plan" (the active credit plans). Picking a plan fills the amount
// (its credits and bonus) and the note, both shown before saving; saving gives the plan: its credits are added and it
// becomes the organization's current plan, in one transaction (org_plan.py). A free amount, or taking credits, leaves the
// current plan as it is. The window sends the plan number it saw (`plan_seq`), so a second click, or another admin at
// the same moment, gives the plan once.

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, Modal } from '../../../common/components/Dialog';
import { Segmented } from '../../../common/components/Segmented';
import { creditsText, rupees, shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from './CreditsDialog.module.css';
import css3 from '../shared/Console.module.css';
const css = classesOf(css0, css1, css2, css3);

/** The plan an organization has, as the console gets it (org_plan.console_row): null for none. `id` is null once
 *  that plan was deleted in Pricing; the rest is as it was the day it was given. */
export type OrgPlan = {
  id: number | null;
  name: string;
  credits: number;
  bonus_credits: number;
  price_inr: number;
  given: number;
  /** the day it was given, in the studio's time zone ("27 December 2026") */
  given_words: string;
} | null;

export type OrgForCredits = {
  ref: string;
  name: string;
  credits: number;
  plan?: OrgPlan;
  plan_seq?: number;
  /** which models it may use (Task 31): on "comfyui", giving a plan offers to open the paid models too (Task 34) */
  model_source?: 'both' | 'comfyui' | 'paid';
};

/** A plan on offer, as the console lists it for "From a plan" (GET /api/admin/pricing/packages/active). */
type OfferedPlan = { id: number; name: string; price_inr: number; credits: number; bonus_credits: number };

/** "Team, given on 27 December 2026", or "No plan yet". */
export const planWords = (plan: OrgPlan | undefined) =>
  plan ? `${plan.name}, given on ${plan.given_words}` : 'No plan yet';

/** Amounts to pick, in stored units; each shows (and fills the field) in credits. */
function Chips({ amounts, onPick }: { amounts: number[]; onPick: (n: number) => void }) {
  return (
    <div className={css('chips')}>
      {amounts.map((n) => (
        <button key={n} type="button" className="btn small" onClick={() => onPick(n)}>
          {shownCredits(n)}
        </button>
      ))}
    </div>
  );
}

export function OrgCreditsDialog({
  org,
  onClose,
  after,
}: {
  org: OrgForCredits;
  onClose: () => void;
  after: () => void;
}) {
  const [mode, setMode] = useState<'give' | 'take'>('give');
  const [source, setSource] = useState<'amount' | 'plan'>('amount');
  const [picked, setPicked] = useState<OfferedPlan | null>(null);
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  // Task 34: an organization on ComfyUI models only can have its paid models opened with the plan, in the same save
  const [openModels, setOpenModels] = useState(true);
  const fromPlan = mode === 'give' && source === 'plan';
  const canOpen = fromPlan && org.model_source === 'comfyui';
  const offered = useQuery({
    queryKey: ['console', 'active-plans'],
    queryFn: () => api<{ plans: OfferedPlan[] }>('/api/admin/pricing/packages/active').then((a) => a.plans),
    enabled: fromPlan,
  });
  // typed in credits (one decimal), sent in stored units (Task 8): typing 50 adds 500 units, 50 credits
  const typed = unitsFromTyped(amount);
  const value = fromPlan ? (picked ? picked.credits + picked.bonus_credits : 0) : Math.max(0, typed.units ?? 0);
  const now = org.credits;
  const next = mode === 'give' ? now + value : Math.max(0, now - value);
  const warned =
    mode === 'take' && value > now && now > 0 ? `It only has ${shownCredits(now)}, so the balance goes to 0.` : '';
  const pick = (plan: OfferedPlan) => {
    setPicked(plan);
    setAmount(creditsInput(plan.credits + plan.bonus_credits));
    setNote(`${plan.name} plan`);
    setError('');
  };
  const choose = (way: 'amount' | 'plan') => {
    setSource(way);
    setPicked(null);
    setAmount('');
    setNote('');
    setError('');
  };
  const save = async () => {
    setSending(true);
    try {
      await api(`/api/admin/organizations/${org.ref}/credits`, {
        method: 'POST',
        json:
          fromPlan && picked
            ? {
                plan: picked.id,
                expect: org.plan_seq ?? 0,
                amount: value,
                price_inr: picked.price_inr,
                note,
                ...(canOpen ? { open_models: openModels } : {}),
              }
            : { amount: mode === 'give' ? value : -value, note },
      });
      after();
    } catch (e) {
      setError((e as Error).message);
      setSending(false);
    }
  };
  const plans = offered.data ?? [];
  let planChoice = null;
  if (fromPlan)
    planChoice = (
      <div className="field">
        <div className="label" id="plan-choice-label">
          Plan
        </div>
        {offered.isError ? (
          <p className="error">{(offered.error as Error).message}</p>
        ) : !offered.data ? (
          <p className="muted">Loading the plans…</p>
        ) : !plans.length ? (
          <p className="muted" data-testid="dialog-no-plans">
            No plans on offer. Add them in Pricing, Credit packages.
          </p>
        ) : (
          <div className={css('plan-choices')} role="radiogroup" aria-labelledby="plan-choice-label">
            {plans.map((p) => (
              <label key={p.id} className={css('plan-choice')}>
                <input type="radio" name="plan" checked={picked?.id === p.id} onChange={() => pick(p)} />
                <b>{p.name}</b>
                <span className="muted">{rupees(p.price_inr)}</span>
                <span className={css('plan-choice-credits')}>{creditsText(p.credits + p.bonus_credits)}</span>
              </label>
            ))}
          </div>
        )}
      </div>
    );
  return (
    <Modal onClose={onClose} size="s">
      <DialogHead title={mode === 'give' ? 'Add credits' : 'Take credits'} />
      <p className="muted">
        {org.name}. The change is applied at once and recorded, with its note, in the credit log and the audit log. Its
        people see the new balance straight away.
      </p>
      <p className={css('current-plan')} data-testid="dialog-current-plan">
        <span className="muted">Current plan: </span>
        <b>{planWords(org.plan)}</b>
      </p>
      <div className="field">
        <Segmented
          choices={[
            { id: 'give', label: 'Add credits' },
            { id: 'take', label: 'Take credits' },
          ]}
          current={mode}
          onPick={(m) => {
            setMode(m);
            choose('amount');
          }}
        />
      </div>
      {mode === 'give' ? (
        <div className="field">
          <Segmented
            radio="How to add"
            choices={[
              { id: 'amount', label: 'Free amount' },
              { id: 'plan', label: 'From a plan' },
            ]}
            current={source}
            onPick={choose}
          />
        </div>
      ) : null}
      {planChoice}
      <Field label="Amount">
        <input
          type="text"
          inputMode="decimal"
          value={amount}
          aria-label="Amount"
          readOnly={fromPlan}
          className={fromPlan ? css('amount-fixed') : undefined}
          placeholder={fromPlan ? 'Pick a plan' : undefined}
          style={{ width: '100%' }}
          onChange={(e) => setAmount(e.target.value)}
        />
        {fromPlan ? (
          picked && picked.bonus_credits > 0 ? (
            <p className="muted small">{`${shownCredits(picked.credits)} credits and ${shownCredits(picked.bonus_credits)} bonus`}</p>
          ) : null
        ) : (
          <Chips amounts={[1000, 5000, 10000, 50000]} onPick={(n) => setAmount(creditsInput(n))} />
        )}
      </Field>
      <Field label="Note">
        <input
          type="text"
          maxLength={200}
          placeholder='Shown in the credit log, for example "December top-up"'
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </Field>
      <div className={css('balance')}>
        <span className="muted">{`${org.name} has ${shownCredits(now)} now`}</span>
        <span>
          <span className="muted">New balance </span>
          <b>{shownCredits(next)}</b>
        </span>
      </div>
      <p className={'muted small ' + css('plan-effect')} data-testid="dialog-plan-effect">
        {fromPlan
          ? `${picked ? picked.name : 'The plan picked'} becomes its current plan.`
          : 'The current plan stays as it is.'}
      </p>
      {canOpen && (
        <label className={css('open-models')} data-testid="dialog-open-models">
          <input type="checkbox" checked={openModels} onChange={(e) => setOpenModels(e.target.checked)} />
          <span>Also open paid models (change to Both)</span>
        </label>
      )}
      <p className="error notice" role="alert">
        {(fromPlan ? '' : typed.error) || error || warned}
      </p>
      <div className={css('dialog-buttons')}>
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn primary"
          disabled={
            sending ||
            (fromPlan ? !picked : !!typed.error) ||
            value < 1 ||
            (mode === 'take' && now === 0) ||
            !note.trim()
          }
          onClick={() => void save()}
        >
          {fromPlan && picked
            ? `Give ${picked.name}: ${creditsText(value)}`
            : mode === 'give'
              ? `Add ${creditsText(value)}`
              : `Take ${creditsText(Math.min(value, now))}`}
        </button>
      </div>
    </Modal>
  );
}

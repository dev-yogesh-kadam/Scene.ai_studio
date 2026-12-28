// A credit limit for each module (Task 14): the dialogs the organization's Owner and Admins set them with, from a
// module's card on the project page, from Analytics (one row, or several or all at once), and the project's own limits
// (the whole project, and the limit each new module starts with). A limit is not a balance: nothing is moved or
// reserved. The server checks who may set them. Loaded only when one is opened.

import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { classesOf } from '../../../common/cx';
import { shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0, css1);

import type { Limits } from './limits';

export type LimitTarget = { id: number; name: string; used: number; limit: number | null };

const NOT_A_BALANCE =
  'A limit is not a balance: setting one moves and reserves no credits, and the limits of all modules together may be more than the organization has.';

/** One number or "No limit": the field both dialogs use. '' with `none` unticked is not valid. */
function LimitField({
  label,
  value,
  none,
  setValue,
  setNone,
  noneLabel = 'No limit',
}: {
  label: string;
  value: string;
  none: boolean;
  setValue: (v: string) => void;
  setNone: (v: boolean) => void;
  noneLabel?: string;
}) {
  return (
    <>
      <Field label={label}>
        <input
          type="text"
          inputMode="decimal"
          required={!none}
          value={none ? '' : value}
          onChange={(e) => {
            setValue(e.target.value);
            setNone(false); // a number typed: a limit again
          }}
        />
      </Field>
      <label className="row small">
        <input type="checkbox" checked={none} onChange={(e) => setNone(e.target.checked)} /> {noneLabel}
      </label>
    </>
  );
}

// typed in credits (one decimal), sent in stored units (Task 8); a field saved unchanged sends what was stored
const typed = (value: string, was?: number | null) => unitsFromTyped(value, { was });
const unitsOf = (value: string, was?: number | null) => typed(value, was).units ?? null;
const problemOf = (value: string, was?: number | null) => {
  const found = typed(value, was);
  return found.error ?? (found.units != null && found.units < 0 ? 'A limit is 0 or more credits.' : '');
};
const valid = (value: string, was?: number | null) => value.trim() !== '' && !problemOf(value, was);

/** Set the credit limit of one module, or of several at once (the same limit for each). `projectId`: any id of the
 *  project. Resolves with the project's limits after, or null when closed. */
export function setLimitDialog(projectId: number, targets: LimitTarget[]) {
  return openDialog<Limits>((close) => <SetLimit projectId={projectId} targets={targets} close={close} />, {
    label: 'Set credit limit',
    size: 's',
  });
}

function SetLimit({
  projectId,
  targets,
  close,
}: {
  projectId: number;
  targets: LimitTarget[];
  close: (done?: Limits | null) => void;
}) {
  const one = targets.length === 1 ? targets[0] : null;
  const [value, setValue] = useState(one?.limit != null ? creditsInput(one.limit) : '');
  const [none, setNone] = useState(false); // opened to set a number; "No limit" is ticked to take one away
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const limit = none ? null : unitsOf(value, one?.limit);
  const over = limit == null ? [] : targets.filter((t) => t.used > limit);
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setError('');
        api<Limits>(`/api/projects/${projectId}/credit-limits`, {
          method: 'PUT',
          json: { modules: targets.map((t) => t.id), limit },
        }).then(close, (err: Error) => {
          setError(err.message);
          setBusy(false);
        });
      }}
    >
      <DialogHead title="Set credit limit" onClose={() => close()} />
      <p className="muted">
        {one
          ? `${one.name}: the most it may use in total, over all time and by everybody together. Used so far: ${shownCredits(one.used)} credits.`
          : `The same limit for each of these ${targets.length} modules: the most each may use in total, over all time and by everybody together.`}
      </p>
      <LimitField
        label={one ? 'Credit limit' : 'Credit limit for each'}
        value={value}
        none={none}
        setValue={setValue}
        setNone={setNone}
      />
      {over.length > 0 && (
        <p className="error notice" role="note">
          {one
            ? `This module has already used ${shownCredits(one.used)}. New work will stop now.`
            : `${over.length} of them have already used more. New work will stop there now.`}{' '}
          Work already running finishes.
        </p>
      )}
      <p className="muted small">{`${NOT_A_BALANCE} 0 means nothing more can be made there.`}</p>
      <p className="error notice" role={error || (!none && problemOf(value, one?.limit)) ? 'alert' : undefined}>
        {(!none && problemOf(value, one?.limit)) || error}
      </p>
      <div className={css('dialog-buttons')}>
        <button type="button" className="btn" onClick={() => close()}>
          Cancel
        </button>
        <button type="submit" className="btn primary" disabled={busy || (!none && !valid(value, one?.limit))}>
          Save
        </button>
      </div>
    </form>
  );
}

/** The project's own limits: the whole project (its own canvas and all its modules together), and the limit each new
 *  module starts with. Resolves with the project's limits after, or null when closed. */
export function projectLimitsDialog(projectId: number, limits: Limits['project']) {
  return openDialog<Limits>((close) => <ProjectLimits projectId={projectId} limits={limits} close={close} />, {
    label: 'Credit limits',
    size: 's',
  });
}

function ProjectLimits({
  projectId,
  limits,
  close,
}: {
  projectId: number;
  limits: Limits['project'];
  close: (done?: Limits | null) => void;
}) {
  const [whole, setWhole] = useState(limits.limit != null ? creditsInput(limits.limit) : '');
  const [wholeNone, setWholeNone] = useState(limits.limit == null);
  const [fresh, setFresh] = useState(limits.new_modules != null ? creditsInput(limits.new_modules) : '');
  const [freshNone, setFreshNone] = useState(limits.new_modules == null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const project = wholeNone ? null : unitsOf(whole, limits.limit);
  const problem =
    (!wholeNone && problemOf(whole, limits.limit)) || (!freshNone && problemOf(fresh, limits.new_modules)) || '';
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setError('');
        api<Limits>(`/api/projects/${projectId}/credit-limits`, {
          method: 'PUT',
          json: { project, new_modules: freshNone ? null : unitsOf(fresh, limits.new_modules) },
        }).then(close, (err: Error) => {
          setError(err.message);
          setBusy(false);
        });
      }}
    >
      <DialogHead title="Credit limits" onClose={() => close()} />
      <p className="muted">{`The whole project, its own canvas and all its modules together. Used so far: ${shownCredits(limits.used)} credits.`}</p>
      <LimitField
        label="Project credit limit"
        value={whole}
        none={wholeNone}
        setValue={setWhole}
        setNone={setWholeNone}
      />
      {project != null && limits.used > project && (
        <p className="error notice" role="note">
          {`This project has already used ${shownCredits(limits.used)}. New work will stop now. Work already running finishes.`}
        </p>
      )}
      <LimitField
        label="Limit for new modules"
        value={fresh}
        none={freshNone}
        setValue={setFresh}
        setNone={setFreshNone}
        noneLabel="New modules start with no limit"
      />
      <p className="muted small">{`Each new module starts with it; modules made before keep theirs. ${NOT_A_BALANCE}`}</p>
      <p className="error notice" role={error || problem ? 'alert' : undefined}>
        {problem || error}
      </p>
      <div className={css('dialog-buttons')}>
        <button type="button" className="btn" onClick={() => close()}>
          Cancel
        </button>
        <button
          type="submit"
          className="btn primary"
          disabled={
            busy || (!wholeNone && !valid(whole, limits.limit)) || (!freshNone && !valid(fresh, limits.new_modules))
          }
        >
          Save
        </button>
      </div>
    </form>
  );
}

/** Beside a module's (or the project's) limit that stopped an Owner or Admin: set it, with its use now. */
export async function setLimitForStop(projectId: number, name: string, period: 'module' | 'project') {
  const found = await api<Limits>(`/api/projects/${projectId}/credit-limits`);
  if (period === 'project') return projectLimitsDialog(projectId, found.project);
  const bar = found.modules[String(projectId)];
  return setLimitDialog(projectId, [{ id: projectId, name, used: bar?.used ?? 0, limit: bar?.limit ?? null }]);
}

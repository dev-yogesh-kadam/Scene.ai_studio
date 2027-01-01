// The settings of a step waiting for approval, as pills always shown under its pictures (no need to open the row):
// its model, ratio, sound, resolution and length, those that apply to what it makes. A pill with one choice, or a
// setting the model does not let change (a sound it always makes, the shape of the picture a shot starts on), is
// plain words. Each menu ends with "Use for all … in this plan". The server builds the step again and prices it
// (cardChanges.ts, backend/scene/api/step_card.py); the model menu says what each model would cost for this step.
// Every pill is a button with its name ("Sound: Silent"); its menu takes the arrow keys and opens above when there is
// no room below (Popover).

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { stepMenu } from '@scene/shared/api/agent';
import { CreditMark, Icon, type IconName } from '../../../common/components/Icon/Icon';
import { shownCredits } from '../../../common/format';
import { popover, s as pop } from '../../../common/components/Popover';
import { cx } from '../../../common/cx';
import { openLocked } from '../jobs/LockedModel';
import { changeOf, changeStep, forAllWords, ratioOf, ratiosOf, applyToAll, type CardKey } from './cardChanges';
import type { AgentChat } from './chat';
import { modelName, secs } from './shots';
import type { Run, Step } from './types';
import s from './PlanStep.module.css';

/** A menu's items, moved through with the arrow keys (Home, End too); the one chosen has the focus when it opens. */
function MenuKeys({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const items = box.current ? [...box.current.querySelectorAll<HTMLElement>('[role^="menuitem"]')] : [];
    (items.find((x) => x.getAttribute('aria-checked') === 'true') ?? items[0])?.focus();
  }, []);
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const items = [...e.currentTarget.querySelectorAll<HTMLElement>('[role^="menuitem"]')];
    const at = items.indexOf(document.activeElement as HTMLElement);
    const to =
      e.key === 'ArrowDown' || e.key === 'ArrowRight'
        ? (at + 1) % items.length
        : e.key === 'ArrowUp' || e.key === 'ArrowLeft'
          ? (at - 1 + items.length) % items.length
          : e.key === 'Home'
            ? 0
            : e.key === 'End'
              ? items.length - 1
              : -1;
    if (to < 0 || !items.length) return;
    e.preventDefault();
    items[to].focus();
  };
  return (
    <div ref={box} className={s['menu-keys']} onKeyDown={move}>
      {children}
    </div>
  );
}

/** A setting of a step: a pill that opens a menu of its choices, or plain words when there is nothing to choose. */
function Pill({
  name,
  label,
  glyph,
  title,
  said,
  open,
}: {
  name: string;
  label: string;
  glyph: IconName;
  title?: string;
  said?: string; // why it can't be changed, for screen readers too
  open?: (b: HTMLElement) => void;
}) {
  if (!open)
    return (
      <span
        className={cx(s['agent-pill'], s['pill-plain'])}
        title={title || name}
        role="note"
        aria-label={`${name}: ${label}${said ? `, ${said}` : ''}`}
      >
        <Icon name={glyph} />
        <span>{label}</span>
      </span>
    );
  return (
    <button
      type="button"
      className={s['agent-pill']}
      title={title || name}
      aria-label={`${name}: ${label}`}
      aria-haspopup="menu"
      onClick={(e) => open(e.currentTarget)}
    >
      <Icon name={glyph} />
      <span>{label}</span>
      <span className={s['pill-caret']} aria-hidden="true">
        ⌄
      </span>
    </button>
  );
}

/** A small box of a ratio's shape, for its menu. */
function ShapeMark({ ratio }: { ratio: string }) {
  const [w, h] = ratio.split(':').map(Number);
  const side = 40;
  const width = w >= h ? side : Math.round((side * w) / h);
  const height = w >= h ? Math.round((side * h) / w) : side;
  return (
    <i
      className={pop['shape-mark']}
      style={{ width, height, margin: `${(44 - height) / 2}px ${(44 - width) / 2}px` }}
    />
  );
}

const SOUND_GLYPH: Record<string, IconName> = {
  on: 'volume',
  off: 'mute',
  own_voice: 'audio',
  always: 'volume',
  never: 'mute',
};
const resolutionLabel = (r: number | string) => (/\d$/.test(String(r)) ? `${r}p` : String(r));

/** The model menu of a card, opened: the models of the step's kind, those that can't make it greyed with why, and
 *  each priced for the step as it is now, asked of the studio when it opens (POST /api/agent/step/menu). */
function ModelMenu({
  step,
  pick,
  close,
  children,
  project,
}: {
  step: Step;
  pick: (id: string) => void;
  close: () => void;
  children: ReactNode;
  project: number | null;
}) {
  const [found, setFound] = useState<Record<string, { credits?: number | null; why?: string }> | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    stepMenu(step)
      .then((said) => live && setFound(said.models))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [step]);
  return (
    <MenuKeys>
      <div className={pop['pop-title']}>All models</div>
      {[
        ...(step.menu?.workflows || []).filter((w) => !w.locked),
        ...(step.menu?.workflows || []).filter((w) => w.locked), // Task 34: the locked ones last
      ].map((w) => {
        if (w.locked)
          return (
            <button
              key={w.id}
              type="button"
              role="menuitemradio"
              className={cx(pop['pop-item'], s['model-off'], s['model-locked'])}
              aria-checked={false}
              title="Needs purchased credits"
              data-locked=""
              onClick={() => {
                close();
                // locked when the card was made; no longer locked now: chosen as any model (the server decides)
                void openLocked(w.title, null, project).then((shown) => !shown && pick(w.id));
              }}
            >
              <Icon name={w.kind === 'image' ? 'image' : w.kind === 'audio' ? 'audio' : 'video'} />
              <span>
                <b>{w.title}</b>
              </span>
              <Icon name="lock" />
            </button>
          );
        const on = w.id === step.settings?.workflow;
        const now = found?.[w.id];
        const why = now ? now.why : w.why;
        const off = !on && !!why;
        const credits = on ? step.credits : now?.credits;
        return (
          <button
            key={w.id}
            type="button"
            role="menuitemradio"
            className={cx(pop['pop-item'], on && pop.on, off && s['model-off'])}
            aria-checked={on}
            aria-disabled={off || undefined}
            title={why || undefined}
            onClick={() => {
              if (off) return;
              if (on) close();
              else pick(w.id);
            }}
          >
            <Icon name={w.kind === 'image' ? 'image' : w.kind === 'audio' ? 'audio' : 'video'} />
            <span>
              <b>{w.title}</b>
              {off && <small className={s['model-why']}>{why}</small>}
            </span>
            {!off &&
              (typeof credits === 'number' ? (
                <span className={s['model-price']}>
                  {shownCredits(credits)}
                  <CreditMark label="credits" />
                </span>
              ) : !found && !failed ? (
                <span className={cx(s['model-price'], s['model-pricing'])} aria-label="Working out the price">
                  …
                </span>
              ) : null)}
          </button>
        );
      })}
      {children}
    </MenuKeys>
  );
}

export function Settings({ chat, run, step }: { chat: AgentChat; run: Run; step: Step }) {
  const index = run.steps.indexOf(step);
  const menu = step.menu;
  if (!menu || !step.settings) return null;
  const current = step.current || {};
  const can = !chat.readOnly; // another member's conversation: its settings are shown, not changed
  const change = (key: CardKey, value: string | number) =>
    void changeStep(chat, run, index, changeOf(key, value), { hand: true });
  const forAll = forAllWords(run, step);
  // the last item of each menu: this step's value of the setting, for every other step of its kind
  const forAllItem = (key: CardKey, close: () => void) =>
    forAll ? (
      <button
        type="button"
        role="menuitem"
        className={cx(pop['pop-item'], s['use-all'])}
        onClick={() => {
          close();
          applyToAll(chat, run, index, key);
        }}
      >
        <Icon name="copy" />
        <span>{forAll}</span>
      </button>
    ) : null;
  const choose = (
    button: HTMLElement,
    key: CardKey,
    items: { id: string | number; content: ReactNode; label: string }[],
    picked: unknown,
    className: string,
  ) =>
    popover(
      button,
      (close) => (
        <MenuKeys>
          {items.map((item) => {
            const on = String(item.id) === String(picked);
            return (
              <button
                key={String(item.id)}
                type="button"
                role="menuitemradio"
                className={cx(pop['pop-choice'], on && pop.on)}
                aria-checked={on}
                aria-label={item.label}
                onClick={() => {
                  close();
                  if (!on) change(key, item.id);
                }}
              >
                {item.content}
              </button>
            );
          })}
          {forAllItem(key, close)}
        </MenuKeys>
      ),
      className,
    );

  const pills: ReactNode[] = [];
  // The model: each priced for this step as it is now, or greyed with why it can't make it.
  const models = menu.workflows.filter((w) => !w.locked); // a locked model is no choice (Task 34)
  const listed = menu.workflows;
  pills.push(
    <Pill
      key="model"
      name="Model"
      label={modelName(step)}
      glyph="bars"
      open={
        can && (models.length > 1 || listed.length > models.length)
          ? (b) =>
              popover(
                b,
                (close) => (
                  <ModelMenu
                    step={step}
                    pick={(id) => {
                      close();
                      change('workflow', id);
                    }}
                    close={close}
                    project={chat.env.project() || null}
                  >
                    {forAllItem('workflow', close)}
                  </ModelMenu>
                ),
                cx(pop['pop-models'], s['pop-card-models']),
              )
          : undefined
      }
    />,
  );
  // The ratio: the model's own; a shot that starts on a picture keeps that picture's shape.
  const ratios = ratiosOf(step);
  const ratio = ratioOf(step);
  let keptShape = '';
  if (ratio && (menu.shapes || ratios.length)) {
    const fixed = !!(step.start || step.after);
    keptShape = !fixed
      ? ''
      : step.start
        ? "kept from the picture it starts on, so it isn't stretched"
        : `kept from step ${(step.after?.step ?? 0) + 1}, which it starts from`;
    pills.push(
      <Pill
        key="ratio"
        name="Aspect ratio"
        label={ratio}
        glyph="frame"
        title={fixed ? `Aspect ratio: ${keptShape}` : 'Aspect ratio'}
        said={fixed ? keptShape : undefined}
        open={
          can && !fixed && ratios.length > 1
            ? (b) =>
                choose(
                  b,
                  'ratio',
                  ratios.map((r) => ({
                    id: r,
                    label: r,
                    content: (
                      <>
                        <ShapeMark ratio={r} />
                        <span>{r}</span>
                      </>
                    ),
                  })),
                  ratio,
                  cx(pop['pop-shapes'], s['pop-ratios']),
                )
            : undefined
        }
      />,
    );
  }
  // The sound: a switch, or what the model always does, in words.
  const sound = menu.sound;
  if (sound && current.sound) {
    const label =
      sound.mode === 'switch'
        ? (sound.choices.find((c) => c.id === current.sound)?.label ?? current.sound)
        : sound.label;
    pills.push(
      <Pill
        key="sound"
        name="Sound"
        label={label}
        glyph={SOUND_GLYPH[current.sound] ?? 'volume'}
        open={
          can && sound.mode === 'switch' && sound.choices.length > 1
            ? (b) =>
                popover(
                  b,
                  (close) => (
                    <MenuKeys>
                      {sound.choices.map((c) => {
                        const on = c.id === current.sound;
                        return (
                          <button
                            key={c.id}
                            type="button"
                            role="menuitemradio"
                            className={cx(pop['pop-item'], on && pop.on)}
                            aria-checked={on}
                            onClick={() => {
                              close();
                              if (!on) change('sound', c.id);
                            }}
                          >
                            <Icon name={SOUND_GLYPH[c.id] ?? 'volume'} />
                            <span>{c.label}</span>
                          </button>
                        );
                      })}
                      {forAllItem('sound', close)}
                    </MenuKeys>
                  ),
                  s['pop-sound'],
                )
            : undefined
        }
      />,
    );
  }
  // The resolution: those an admin left on; one size only is said.
  if (current.resolution && menu.resolutions.length) {
    pills.push(
      <Pill
        key="resolution"
        name="Resolution"
        label={resolutionLabel(current.resolution)}
        glyph="gem"
        open={
          can && menu.resolutions.length > 1
            ? (b) =>
                choose(
                  b,
                  'resolution',
                  menu.resolutions.map((r) => ({ id: r, label: resolutionLabel(r), content: resolutionLabel(r) })),
                  current.resolution,
                  pop['pop-row'],
                )
            : undefined
        }
      />,
    );
  } else if (current.resolution_text) {
    pills.push(<Pill key="resolution" name="Resolution" label={current.resolution_text} glyph="gem" />);
  }
  // The length: every length the model takes (a long list scrolls).
  if (current.duration && menu.durations.length) {
    pills.push(
      <Pill
        key="duration"
        name="Duration"
        label={secs(current.duration)}
        glyph="clock"
        open={
          can && menu.durations.length > 1
            ? (b) =>
                choose(
                  b,
                  'duration',
                  menu.durations.map((d) => ({ id: d, label: `${d} seconds`, content: d + 's' })),
                  current.duration,
                  cx(pop['pop-row'], s['pop-lengths']),
                )
            : undefined
        }
      />,
    );
  }
  const notes = [
    ...(keptShape ? [`Aspect ratio ${keptShape}.`] : []),
    ...(step.adjusted || []),
    ...(step.cardNote ? [step.cardNote] : []),
    ...(step.silent_words ? ["This shot is silent: the words in its prompt won't be heard."] : []),
  ];
  return (
    <div className={s['card-settings']}>
      <div className={s['agent-pills']} role="group" aria-label={`Settings of step ${index + 1}`}>
        {pills}
      </div>
      {step.down && (
        <Down step={step} film={run.steps.filter((x) => x.kind === 'video').length > 1} can={can} change={change} />
      )}
      {notes.length > 0 && (
        <div className={s['card-notes']}>
          {notes.map((note) => (
            <p key={note}>{note}</p>
          ))}
        </div>
      )}
    </div>
  );
}

/** Task 54: the step's model cannot run now. Two ways on: wait for it (Approve as it is), or make it with the nearest
 *  usable model, on a click only (the picture would look different). In a film, shots of two models may not match. */
export function Down({
  step,
  film,
  can,
  change,
}: {
  step: Step;
  film: boolean;
  can: boolean;
  change: (key: CardKey, value: string) => void;
}) {
  const down = step.down!;
  const near = down.nearest;
  return (
    <div className={s['card-notes']} role="status" data-testid="model-down">
      <p>
        <b>{down.said}</b>{' '}
        {near
          ? `Wait for it, or make it with ${near.title} (${shownCredits(near.credits)} credits${near.time ? `, ${near.time}` : ''}).`
          : 'Wait for it: no other model here can make this step as it is.'}
        {near && film ? ' Shots made with two models may not match.' : ''}
      </p>
      {near && can && (
        <p>
          <button type="button" className="btn small" onClick={() => change('workflow', near.id)}>
            Make it with {near.title}
          </button>
        </p>
      )}
    </div>
  );
}

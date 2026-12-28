// The Scene Director's mode on Home's prompt (Lite, Pro, Ultra): the same choice as the model button in the Director's
// panel (useDirectorModel), kept on this device. Hidden while the studio offers no model for it.

import { useRef } from 'react';
import { Icon } from '../../../common/components/Icon/Icon';
import { popover, s as pop } from '../../../common/components/Popover';
import { PRESETS, presetChoice } from '../../features/agent/Pickers';
import { useDirectorModel } from '../project/Director';
import s from './Screening.module.css';

export function ModeButton() {
  const brain = useDirectorModel();
  const button = useRef<HTMLButtonElement>(null);
  const offered = PRESETS.flatMap((p) => {
    const choice = presetChoice(p, brain.chat.models.list);
    return choice ? [{ preset: p, choice }] : [];
  });
  if (!offered.length) return null;
  const current = offered.find((o) => o.choice.name === brain.model && o.choice.effort === brain.effort)?.preset;
  const label = current?.label ?? 'Custom';
  return (
    <button
      ref={button}
      type="button"
      className={s.pill}
      aria-haspopup="menu"
      aria-label={`Director mode: ${label}`}
      title="The Scene Director's mode"
      onClick={() =>
        button.current &&
        popover(button.current, (close) => (
          <div className={s.menu}>
            {offered.map(({ preset, choice }) => (
              <button
                key={preset.id}
                type="button"
                role="menuitemradio"
                aria-checked={current?.id === preset.id}
                className={pop['pop-item'] + ' ' + s.menuRow}
                onClick={() => {
                  brain.chat.setModel(choice.name);
                  brain.chat.setEffort(choice.effort);
                  close();
                }}
              >
                <span>
                  <b>{preset.label}</b>
                  <span>{preset.about}</span>
                </span>
                {current?.id === preset.id && <Icon name="check" />}
              </button>
            ))}
          </div>
        ))
      }
    >
      {label}
      <Icon name="down" />
    </button>
  );
}

// A row of choices, one of them on: the theme, the motion, a view. The one segmented control of the studio and the
// console (base.css .seg): a neutral raised thumb sits under the choice that is on and slides to a new one on --snappy.

import { useLayoutEffect, useRef, type ReactNode } from 'react';

export type Choice<T extends string | number> = { id: T; label: ReactNode; hint?: string };

export function Segmented<T extends string | number>({
  choices,
  current,
  onPick,
  className,
  inMenu = false,
  radio,
}: {
  choices: readonly Choice<T>[];
  current: T;
  onPick: (id: T) => void;
  className?: string;
  inMenu?: boolean; // inside a menu (the account's Theme): its choices are the menu's radio items, the one on checked
  radio?: string; // a radio group with this name (each choice a radio, the one on checked) instead of pressed buttons
}) {
  const box = useRef<HTMLDivElement>(null);
  const on = choices.findIndex((c) => String(c.id) === String(current));

  // Put the thumb under the choice that is on: at once the first time and whenever the row changes size (its words'
  // font arrives, it is first shown), sliding when the choice changes.
  useLayoutEffect(() => {
    const row = box.current;
    if (!row) return;
    const place = (slide: boolean) => {
      const button = row.querySelectorAll<HTMLButtonElement>(':scope > button')[on];
      if (!button || !button.offsetWidth) {
        delete row.dataset.placed;
        return;
      }
      if (!slide) delete row.dataset.placed;
      // the button's box, measured from the row's padding edge, as the thumb's
      row.style.setProperty('--seg-x', button.offsetLeft + 'px');
      row.style.setProperty('--seg-y', button.offsetTop + 'px');
      row.style.setProperty('--seg-w', button.offsetWidth + 'px');
      row.style.setProperty('--seg-h', button.offsetHeight + 'px');
      if (row.dataset.placed === undefined) {
        void row.offsetWidth; // take the new place before the slide is turned on
        row.dataset.placed = '';
      }
    };
    place(true);
    if (typeof ResizeObserver === 'undefined') return;
    const watch = new ResizeObserver(() => place(false));
    watch.observe(row);
    return () => watch.disconnect();
  }, [on, choices.length]);

  return (
    <div
      ref={box}
      className={className ? 'seg ' + className : 'seg'}
      role={radio ? 'radiogroup' : undefined}
      aria-label={radio || undefined}
    >
      <span className="seg-thumb" aria-hidden="true" />
      {choices.map((c, i) => {
        const isOn = i === on;
        return (
          <button
            key={String(c.id)}
            type="button"
            role={inMenu ? 'menuitemradio' : radio ? 'radio' : undefined}
            className={isOn ? 'on' : undefined}
            title={c.hint || ''}
            aria-pressed={inMenu || radio ? undefined : isOn}
            aria-checked={inMenu || radio ? isOn : undefined}
            onClick={() => onPick(c.id)}
          >
            {c.label}
          </button>
        );
      })}
    </div>
  );
}

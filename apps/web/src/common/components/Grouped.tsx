// Settings as grouped lists (Task 26, F4) on a narrow page centred in one column (A4): Settings, Organization
// settings, Plan and credits and Studio accounts. A Group is a small title, what is in it (usually one rounded list of
// lines, `g.list` with `g.row` lines) and a short note under it. FieldRow is one line with a box to type in or pick
// from, its label on the left. The classes are exported (`g`) for lines that need more than these.

import { cloneElement, isValidElement, useId, type HTMLAttributes, type ReactElement, type ReactNode } from 'react';
import g from './Grouped.module.css';

export { g };

/** A group: its small title (an h2, so the page's outline stays), what is in it, and a note under it. `aside` sits
 *  at the right of the title (a count). Other attributes (id, tabIndex, data-testid) go on the section. */
export function Group({
  title,
  titleId,
  aside,
  note,
  noteId,
  children,
  className,
  ...rest
}: {
  title: ReactNode;
  titleId?: string;
  aside?: ReactNode;
  note?: ReactNode;
  noteId?: string;
  children?: ReactNode;
} & Omit<HTMLAttributes<HTMLElement>, 'title'>) {
  const made = useId();
  const id = titleId ?? made;
  return (
    <section className={g.group + (className ? ' ' + className : '')} aria-labelledby={id} {...rest}>
      <div className={g.head}>
        <h2 id={id} className={g.title}>
          {title}
        </h2>
        {aside}
      </div>
      {children}
      {note ? (
        <div className={g.note} id={noteId}>
          {note}
        </div>
      ) : null}
    </section>
  );
}

/** One line with a box: the label on the left (a hint under it), the box on the right (`after` beside it: a button).
 *  The box is given the label's id and the line's look; a component as the box passes id and className on. */
export function FieldRow({
  label,
  hint,
  after,
  short = false,
  children,
}: {
  label: ReactNode;
  hint?: ReactNode;
  after?: ReactNode;
  short?: boolean;
  children: ReactElement<{ id?: string; className?: string }>;
}) {
  const made = useId();
  const box = isValidElement(children) ? children : null;
  const id = box?.props.id ?? made;
  const look = g.control + (short ? ' ' + g.short : '') + (box?.props.className ? ' ' + box.props.className : '');
  return (
    <div className={g.row + ' ' + g.field}>
      <span className={g.name}>
        <label htmlFor={id}>{label}</label>
        {hint ? <span className={g.sub}>{hint}</span> : null}
      </span>
      {box ? cloneElement(box, { id, className: look }) : children}
      {after}
    </div>
  );
}

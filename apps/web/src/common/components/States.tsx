// What a page shows while its data loads, when there is none, and when it could not be had: one look for every page of
// the studio (U5, Task 26 F5), as the phone site's EmptyState, Skeleton and Banner. `wide`: the whole row of the grid it
// is in. One spinner (Spinner), one way to say "Loading…" (Loading), one empty state: an icon in a soft circle, one
// line and one action.

import type { CSSProperties, ReactNode } from 'react';
import { Icon, type IconName } from './Icon/Icon';
import { classesOf, cx } from '../cx';
import css0 from './Shared2.module.css';
import s from './States.module.css';
const css = classesOf(css0);

/** Nothing here yet: an icon in a soft circle, the line that says so, and the one thing to do about it. */
export function EmptyState({
  children,
  icon = 'layers',
  action,
  wide = false,
  className,
}: {
  children: ReactNode;
  icon?: IconName;
  action?: ReactNode;
  wide?: boolean;
  className?: string;
}) {
  return (
    <div className={cx(css('empty'), wide && s.wide, className)}>
      <span className={s.mark} aria-hidden="true">
        <Icon name={icon} />
      </span>
      <div className={s.line}>{children}</div>
      {action ? <div className={s.action}>{action}</div> : null}
    </div>
  );
}

/** The studio's one spinner: a ring turning, in the colour of the words around it. Still with calm motion. */
export function Spinner({ size = 16, className }: { size?: number; className?: string }) {
  return (
    <span
      className={cx(s.spinner, className)}
      style={{ '--spin-size': size + 'px' } as CSSProperties}
      aria-hidden="true"
    />
  );
}

/** Something on its way, said once: the spinner and "Loading…" (or what is being done). */
export function Loading({ children = 'Loading…', className }: { children?: ReactNode; className?: string }) {
  return (
    <p className={cx(s.loading, className)} role="status">
      <Spinner />
      <span>{children}</span>
    </p>
  );
}

/** Grey places for what is coming, as cells of the grid it is put in; said as "Loading" once. */
export function Skeleton({ count = 6, shape = 'tile' }: { count?: number; shape?: 'tile' | 'line' }) {
  return (
    <>
      <span className={s.said} aria-live="polite">
        Loading…
      </span>
      {Array.from({ length: count }, (_, i) => (
        <span key={i} className={cx(s.bone, shape === 'line' ? s['bone-line'] : s.tile)} aria-hidden="true" />
      ))}
    </>
  );
}

/** Why it could not be loaded, read out at once, with a way to try again. */
export function ErrorBanner({
  error,
  onRetry,
  wide = false,
}: {
  error: unknown;
  onRetry?: () => void;
  wide?: boolean;
}) {
  const text = error instanceof Error ? error.message : String(error || 'Something went wrong.');
  return (
    <p className={cx('error', wide && s.wide)} role="alert">
      {text}
      {onRetry && (
        <button type="button" className={cx('btn small quiet', s.again)} onClick={onRetry}>
          Try again
        </button>
      )}
    </p>
  );
}

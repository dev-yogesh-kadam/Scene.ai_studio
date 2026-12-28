// How many requests for access wait in a project: a small count on Share and on the project's page, for its owner and
// managers (the server sends the number to them only).

import s from './RequestBadge.module.css';

export function RequestBadge({ count }: { count?: number }) {
  if (!count) return null;
  return (
    <span className={s.badge} aria-label={count === 1 ? '1 request for access' : `${count} requests for access`}>
      {count > 9 ? '9+' : count}
    </span>
  );
}

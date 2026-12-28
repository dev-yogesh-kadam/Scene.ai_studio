// A credit limit for each module (Task 14): what the pages show of them. A thin bar with "18,168 of 18,600" (or "No
// limit"), always for all time, and words as well as colour: "Almost used" from 80%, "Limit reached" at the limit.
// The dialogs that set them are in limitDialog.tsx, loaded when one is opened.

import { shownCredits } from '../../../common/format';
import s from './limits.module.css';

export type Bar = {
  limit: number | null;
  used: number;
  left: number | null;
  state: 'none' | 'ok' | 'almost' | 'reached';
};
export type Limits = {
  may_set: boolean;
  project: Bar & { new_modules: number | null };
  modules: Record<string, Bar>;
};

/** "18,168 of 18,600" and the words beside the colour: "Almost used" from 80%, "Limit reached" at the limit. */
export function barWords(bar: Bar) {
  if (bar.limit == null) return { text: 'No limit', state: '' };
  return {
    text: `${shownCredits(bar.used)} of ${shownCredits(bar.limit)}`,
    state: bar.state === 'reached' ? 'Limit reached' : bar.state === 'almost' ? 'Almost used' : '',
  };
}

/** A thin budget bar with its words. Always for all time. */
export function LimitBar({ bar, label, className }: { bar: Bar; label: string; className?: string }) {
  const words = barWords(bar);
  const share = bar.limit ? Math.min(1, bar.used / bar.limit) : bar.limit === 0 ? 1 : 0;
  return (
    <span className={s.bar + ' ' + (className ?? '')} data-state={bar.state} data-testid="limit-bar">
      <span className={s.words + ' small'}>
        <b>{words.text}</b>
        {words.state && <span className={s.state}>{` · ${words.state}`}</span>}
        <span className="muted">{bar.limit != null ? ' · all time' : ''}</span>
      </span>
      {bar.limit != null && (
        <span
          className={s.track}
          role="meter"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={bar.limit}
          aria-valuenow={Math.min(bar.used, bar.limit)}
          aria-valuetext={`${words.text}${words.state ? ', ' + words.state : ''}`}
        >
          <span className={s.fill} style={{ width: `${Math.round(share * 100)}%` }} />
        </span>
      )}
    </span>
  );
}

// A line icon (24px grid, drawn with the text colour): 1.6px stroke with rounded ends and corners. Drawn as elements
// from data (icons.ts), never as HTML text.

import { createElement } from 'react';
import { ICONS, type IconName } from './icons';
import { classesOf } from '../../cx';
import css0 from './Icon.module.css';
import css1 from '../../../studio/features/agent/Message.module.css';
import css2 from '../../../studio/features/agent/Plan.module.css';
const css = classesOf(css0, css1, css2);

export type { IconName };

export function Icon({ name, className = '' }: { name: IconName | string; className?: string }) {
  const parts = ICONS[name as IconName] ?? [];
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className ? `icon ${className}` : 'icon'}
      aria-hidden="true"
    >
      {parts.map(([tag, attrs], i) => createElement(tag, { key: i, ...attrs }))}
    </svg>
  );
}

/** The credit mark: the studio's Viewfinder on its own (two corners and the dot, drawn bolder than in the logo's tile
 *  since it is shown small), in the colour of the text around it, so it is white on the dark canvas and black inside a
 *  light button. */
export function CreditMark({ label = '' }: { label?: string }) {
  return (
    <svg
      viewBox="0 0 48 48"
      fill="none"
      className={css('credit-token')}
      {...(label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': true })}
    >
      <path
        d="M7.2 20.64V12.8Q7.2 7.2 12.8 7.2H20.64"
        stroke="currentColor"
        strokeWidth="5.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M40.8 27.36V35.2Q40.8 40.8 35.2 40.8H27.36"
        stroke="currentColor"
        strokeWidth="5.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="24" cy="24" r="6.6" fill="currentColor" />
    </svg>
  );
}

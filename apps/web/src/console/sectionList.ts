// The console's sections, one per address (/overview, /users, /jobs…), as Task 35A left them. `live`: how often the
// section is asked again while it is open, in ms. `group` is the heading it sits under in the sidebar. Each section's
// code is a file of its own, loaded when it is opened (section()).

import { createElement, lazy, type ComponentType } from 'react';
import type { IconName } from '../common/components/Icon/Icon';
import { loadQueryHost } from './query';

type Loader = () => Promise<{ default: ComponentType }>;

// Each lazy file's load (a section's, search's, the alert notes', the sign-in page's): whether the person opened it
// (rendered) and whether it is still being fetched.
const loads: { opened: boolean; pending: boolean }[] = [];

/** Whether every file being fetched now was only fetched ahead (the pointer rested on a menu item, search fetched while
 *  the console is idle) and none was opened: a failure then is not one the person met (preloadError.ts lets it go). */
export const onlyPreloading = () => loads.some((l) => l.pending) && !loads.some((l) => l.pending && l.opened);

/** A part of the console loaded only when it is drawn (Task 45), or ahead by preload. Asked once; a failed load is
 *  asked again the next time. A failure of a part the person opened reloads the console (preloadError.ts). */
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- any props, as React's lazy() takes them
export function part<C extends ComponentType<any>>(loader: () => Promise<{ default: C }>) {
  const state = { opened: false, pending: false };
  loads.push(state);
  let asked: Promise<{ default: C }> | null = null;
  const load = () => {
    if (asked) return asked;
    state.pending = true;
    asked = loader().then(
      (found) => {
        state.pending = false;
        return found;
      },
      (e: unknown) => {
        state.pending = false;
        asked = null; // asked again next time (a lost connection, a file of an older build)
        throw e;
      },
    );
    return asked;
  };
  return {
    Component: lazy(() => {
      state.opened = true;
      return load();
    }),
    preload: () => void load().catch(() => {}),
  };
}

/** A section loaded only when it is opened (Task 45: the console's first load carries the shell and the one section
 *  under the address; the others are fetched when the pointer rests on their menu item, preload). The query client
 *  comes with it (query.ts): the first load stays without the query library. */
export function section(loader: Loader) {
  return part(() =>
    Promise.all([loader(), loadQueryHost()]).then(([found, host]) => {
      const Shown = found.default;
      return { default: () => createElement(host.QueryHost, null, createElement(Shown)) };
    }),
  );
}

export type Section = {
  id: string;
  label: string;
  icon: IconName;
  Component: ComponentType;
  preload: () => void; // fetch its code now (the pointer rests on its menu item)
  live?: number;
  group: string;
};

export const SECTIONS: Section[] = [
  {
    id: 'overview',
    label: 'Overview',
    icon: 'home',
    ...section(() => import('./sections/overview/Overview')),
    live: 15000,
    group: 'Live',
  },
  {
    id: 'jobs',
    label: 'Jobs',
    icon: 'clock',
    ...section(() => import('./sections/jobs/Jobs')),
    live: 5000,
    group: 'Live',
  },
  {
    id: 'system',
    label: 'System',
    icon: 'bolt',
    ...section(() => import('./sections/system/System')),
    live: 10000,
    group: 'Live',
  },
  { id: 'users', label: 'Users', icon: 'eye', ...section(() => import('./sections/users/Users')), group: 'People' },
  {
    id: 'organizations',
    label: 'Organizations',
    icon: 'people',
    ...section(() => import('./sections/organizations/Organizations')),
    group: 'People',
  },
  {
    id: 'moderation',
    label: 'Moderation',
    icon: 'shield',
    ...section(() => import('./sections/moderation/Moderation')),
    group: 'People',
  },
  {
    id: 'pricing',
    label: 'Pricing',
    icon: 'sliders',
    ...section(() => import('./sections/pricing/Pricing')),
    group: 'Money',
  },
  {
    id: 'economics',
    label: 'Economics',
    icon: 'bars',
    ...section(() => import('./sections/economics/Economics')),
    group: 'Money',
  },
  {
    id: 'workflows',
    label: 'Models',
    icon: 'frame',
    ...section(() => import('./sections/workflows/Workflows')),
    group: 'Studio',
  },
  { id: 'agent', label: 'Agent', icon: 'chat', ...section(() => import('./sections/agent/Agent')), group: 'Studio' },
  {
    id: 'skills',
    label: 'Skills',
    icon: 'skill',
    ...section(() => import('./sections/skills/Skills')),
    group: 'Studio',
  },
  {
    id: 'sitemedia',
    label: 'Site media',
    icon: 'film',
    ...section(() => import('./sections/sitemedia/SiteMedia')),
    group: 'Studio',
  },
  {
    id: 'endpoints',
    label: 'APIs & servers',
    icon: 'server',
    ...section(() => import('./sections/servers/Servers')),
    group: 'Studio',
  },
  { id: 'roles', label: 'Roles', icon: 'people', ...section(() => import('./sections/roles/Roles')), group: 'Records' },
  {
    id: 'audit',
    label: 'Audit log',
    icon: 'book',
    ...section(() => import('./sections/audit/Audit')),
    group: 'Records',
  },
  {
    id: 'settings',
    label: 'Settings',
    icon: 'wrench',
    ...section(() => import('./sections/settings/Settings')),
    group: 'Records',
  },
];

/** The addresses of the sections that went (Task 35A), and where each opens now: Credits is the Organizations section's
 *  Credit log tab, the Home page the Site media section's Home tab, Sessions the Agent section's Sessions tab (one
 *  session, /sessions/SES..., still opens at its own address), Library and Projects' work is seen in Users,
 *  Moderation and Organizations. "servers" is what an older alert names APIs & servers by. */
export const MOVED: Record<string, string> = {
  credits: '/organizations?tab=log',
  showcase: '/sitemedia?tab=home',
  sessions: '/agent?tab=sessions',
  library: '/users',
  projects: '/organizations',
  servers: '/endpoints',
};

/** Where a section that went opens now, or '' (its own words only: never a word every object has). */
export const movedTo = (id: string) => (Object.prototype.hasOwnProperty.call(MOVED, id) ? MOVED[id] : '');

export const FIRST = '/overview';

/** The section an address opens (a section's own, one of its pages, a Claude session's: Agent), or undefined. */
export const sectionAt = (path: string) => {
  const first = path.split('/')[1] || '';
  return SECTIONS.find((s) => s.id === (first === 'sessions' && path.split('/')[2] ? 'agent' : first));
};

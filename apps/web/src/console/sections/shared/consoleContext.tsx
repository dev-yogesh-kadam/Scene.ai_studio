// What the console's shell and sections share while it is open: who is signed in, the period, each section's filters,
// and how a section is drawn again (its queries asked again) or another one opened with some of its filters changed.
// Apart from context.tsx (Task 45) so the shell's first load doesn't carry the query library: refresh reaches the query
// client through query.ts.

import { createContext, useContext, useMemo, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router';
import { refreshSections } from '../../query';

export type ConsoleUser = {
  id: number;
  name: string;
  email: string;
  role: string;
  role_label?: string;
  sections?: string[];
  /** the areas this person's role may read (staff.reads): a section shows only those parts (Task 35A) */
  areas?: string[];
  studio: { port: number };
};

type Filters = Record<string, Record<string, string | number>>;

const FIRST_FILTERS: Filters = {
  users: { q: '', show: '' },
  jobs: { status: 'active', q: '', offset: 0 },
  organizations: { sort: 'balance', q: '' },
  audit: { q: '' },
  workflows: { show: '' },
  agent: { days: 7 },
  moderation: { show: 'review' },
  sessions: { q: '', state: '' },
};

type Console = {
  user: ConsoleUser;
  days: number;
  setDays: (days: number) => void;
  filters: Filters;
  setFilters: (section: string, changes: Record<string, string | number>) => void;
  refresh: () => Promise<void>;
  go: (section: string, changes?: Record<string, string | number>) => void;
};

const Context = createContext<Console | null>(null);

export function useConsole() {
  const value = useContext(Context);
  if (!value) throw new Error('useConsole outside the console');
  return value;
}

export function ConsoleProvider({ user, children }: { user: ConsoleUser; children: ReactNode }) {
  const navigate = useNavigate();
  const [days, setDays] = useState(30);
  const [filters, set] = useState(FIRST_FILTERS);
  const value = useMemo<Console>(
    () => ({
      user,
      days,
      setDays,
      filters,
      setFilters: (section, changes) => set((was) => ({ ...was, [section]: { ...was[section], ...changes } })),
      refresh: refreshSections,
      go: (section, changes) => {
        if (changes) set((was) => ({ ...was, [section]: { ...was[section], ...changes } }));
        void navigate('/' + section);
      },
    }),
    [user, days, filters, navigate],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

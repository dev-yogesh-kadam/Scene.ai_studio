// What the console's sections share while it is open: who is signed in, the period, each section's filters, and how a
// section is drawn again (its queries asked again) or another one opened with some of its filters changed. The shell's
// part (who, the period, the filters, refresh, go) is in consoleContext.tsx, the rest here.

import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { useConsole } from './consoleContext';

export { ConsoleProvider, useConsole, type ConsoleUser } from './consoleContext';

/** A section's filters, kept while the console is open, and how to change them. */
export function useFilters<T extends Record<string, string | number>>(section: string) {
  const { filters, setFilters } = useConsole();
  return [
    filters[section] as T,
    (changes: Partial<T>) => setFilters(section, changes as Record<string, string | number>),
  ] as const;
}

/** Whether the signed-in person's role may read this area of the console (staff.py), to show a part only to those the
 *  server serves it to. An older server that doesn't say: the sections it lists decide, as before. */
export function useReads() {
  const { user } = useConsole();
  return (area: string) => user.role === 'admin' || (user.areas ? user.areas.includes(area) : false);
}

/** "?status=failed&org=ORG...": the values that differ from the defaults, "" when none do. Words of the address
 *  that aren't these filters (`others`: another part's on the same page) are kept, before them. */
export function searchOf<T extends Record<string, string>>(value: T, defaults: T, others = '') {
  const found = new URLSearchParams(others);
  for (const k of Object.keys(defaults)) found.delete(k);
  for (const k of Object.keys(defaults)) if (value[k] !== defaults[k]) found.set(k, value[k] ?? '');
  const text = found.toString();
  return text ? '?' + text : '';
}

/** The same address words, whatever their order. */
const sameSearch = (a: string, b: string) => {
  const sorted = (text: string) =>
    [...new URLSearchParams(text).entries()]
      .map((e) => e.join('='))
      .sort()
      .join('&');
  return sorted(a) === sorted(b);
};

/** A section's filters kept in its address (Task 35A: refresh, Back and a new tab keep them), and while the console
 *  is open: what the address says, else what the section last had (`go` sets that), else the defaults. Changing one
 *  replaces the address, keeping its history entry's state (a page's link back). The third value is the search.
 *  `sync` false: the address is only read, never written by itself (a page at an address of its own). */
export function useAddressFilters<T extends Record<string, string>>(section: string, defaults: T, sync = true) {
  const { filters, setFilters } = useConsole();
  const location = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(location.search);
  const kept = filters[section] || {};
  const value = Object.fromEntries(
    Object.keys(defaults).map((k) => [k, params.has(k) ? (params.get(k) ?? '') : String(kept[k] ?? defaults[k])]),
  ) as T;
  const search = searchOf(value, defaults, location.search);
  // What the section had, said in the address too when it was opened without one (the menu's link)
  useEffect(() => {
    if (sync && !sameSearch(search, location.search))
      void navigate({ search }, { replace: true, state: location.state });
  }, [sync, search, location.search, location.state, navigate]);
  const set = (changes: Partial<T>) => {
    const next = { ...value, ...changes };
    setFilters(section, next);
    void navigate({ search: searchOf(next, defaults, location.search) }, { replace: true, state: location.state });
  };
  return [value, set, searchOf(value, defaults)] as const;
}

/** What a section shows: asked again whenever the section is drawn again, the last answer staying until the new one. */
export function useSection<T>(section: string, key: unknown[], ask: () => Promise<T>) {
  return useQuery({ queryKey: ['console', section, ...key], queryFn: ask, placeholderData: keepPreviousData });
}

/** Runs `work`, then says the result on a line of the form: {text, ok} for its notice. */
export function useNotice() {
  const [notice, setNotice] = useState<{ text: string; ok: boolean }>({ text: '', ok: false });
  const busy = useRef(false);
  const run = async (work: () => Promise<string | void>) => {
    if (busy.current) return;
    busy.current = true;
    try {
      const said = await work();
      if (said) setNotice({ text: said, ok: true });
    } catch (e) {
      setNotice({ text: (e as Error).message, ok: false });
    }
    busy.current = false;
  };
  return { notice, setNotice, run };
}

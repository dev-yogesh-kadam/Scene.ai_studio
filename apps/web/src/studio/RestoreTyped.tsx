// Text kept at the last idle sign-out (typedText.ts) put back into the page's boxes, with one line saying so and
// Discard. Loaded by IdleWatch only when some text is kept in this browser.

import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import { dropTypedText, openKeptTabs, purgeKeptText, restoreTypedText, unfill } from './typedText';
import s from './IdleWatch.module.css';

/** Text kept at the last idle sign-out (idle.keepTypedText) goes back into this page's boxes, as they appear: tried for
 *  15 seconds after the page opens (its boxes load with it, and may be drawn anew), until every box has held its text
 *  for 2 seconds, then the kept text is dropped. When something was put back, one line says so, with Discard. */
export default function RestoreTyped({ user }: { user: number }) {
  const { pathname } = useLocation();
  // what was put back on which page: shown only while that page is open
  const [back, setBack] = useState<{ path: string; put: { el: HTMLElement; text: string }[] }>({ path: '', put: [] });
  const put = back.path === pathname ? back.put : [];
  const setPut = (list: { el: HTMLElement; text: string }[]) => setBack({ path: pathname, put: list });
  const stop = useRef<() => void>(() => {});
  useEffect(() => purgeKeptText(user), [user]); // signed in: nobody else's words wait in this browser
  useEffect(() => {
    let tries = 0;
    let steady = 0; // checks in a row that found every box holding its text
    let timer: ReturnType<typeof setTimeout> | undefined;
    const filled: { el: HTMLElement; text: string }[] = [];
    const told = (el: HTMLElement, text: string) => {
      const was = filled.findIndex((f) => f.el === el);
      if (was >= 0) filled.splice(was, 1);
      filled.push({ el, text });
      setBack({ path: pathname, put: [...filled] });
    };
    let open: Set<string> | undefined; // the tabs that answered: a crashed one's text is taken at once
    let live = true;
    void openKeptTabs(pathname).then(
      (found) => {
        if (live) open = found;
      },
      () => {},
    );
    const attempt = () => {
      steady = restoreTypedText(user, pathname, document, true, { filled: told, open }) === 0 ? steady + 1 : 0;
      if (steady >= 4 || ++tries >= 30) return dropTypedText(pathname);
      timer = setTimeout(attempt, 500);
    };
    timer = setTimeout(attempt, 300);
    stop.current = () => clearTimeout(timer);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [user, pathname]);
  if (!put.length) return null;
  const discard = () => {
    stop.current();
    dropTypedText(pathname);
    for (const { el, text } of put) unfill(el, text);
    setPut([]);
  };
  return (
    <div className={s.restored} role="status" data-idle-skip="">
      <span>Your unsent text was put back</span>
      <button type="button" className="btn small quiet" onClick={discard}>
        Discard
      </button>
      <button type="button" className="btn small quiet" aria-label="Close" onClick={() => setPut([])}>
        ×
      </button>
    </div>
  );
}

// The bars on top of every page, outside the shell (in <body>, as the classic page put them): an update to the studio,
// the admins' message to everyone, and "Viewing as" when an admin looks at the studio as this user. "Viewing as" and
// the update share one stack at the top centre, one under the other, so they never land on each other (A5). The
// message sits at the bottom; its height is on the page (--announce-h) so what sits at the bottom rises above it.

import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { Announcement as News } from '@scene/shared/types/api';
import { api } from '../../common/api';
import { Icon } from '../../common/components/Icon/Icon';
import { tabPrefs } from '../../common/prefs';
import { useStatus } from '../live';
import { useSession } from '../session';
import { useUserPrefs, userPrefs } from '../userPrefs';
import { classesOf } from '../../common/cx';
import css0 from '../../console/sections/overview/Cards.module.css';
import css1 from './ShellBars.module.css';
const css = classesOf(css0, css1);

/** "Viewing as" and the update, stacked at the top centre: both can be there at once. */
export function ShellTopBars() {
  return createPortal(
    <div className={css('top-bars')}>
      <ViewingBar />
      <UpdateBar />
    </div>,
    document.body,
  );
}

/** A tab opened before the studio was updated runs the old page: it says so once, and Reload brings the new one. The
 *  version this tab loaded is the first one the server reports; a later, higher one is an update. */
function UpdateBar() {
  const status = useStatus();
  const [loaded, setLoaded] = useState<number | null>(null);
  const [dismissed, setDismissed] = useState(false);
  if (status.page && loaded === null) setLoaded(status.page);
  const newer = loaded !== null && !!status.page && status.page > loaded;
  if (!newer || dismissed) return null;
  return (
    <div className={css('update-bar')} role="status">
      <span>Scene.ai has been updated.</span>
      <button className="btn small primary" onClick={() => location.reload()}>
        Reload
      </button>
      <button className="icon-btn" title="Later" aria-label="Later" onClick={() => setDismissed(true)}>
        <Icon name="close" />
      </button>
    </div>
  );
}

/** The message an admin set for everyone, floating at the top of the studio until it ends or is closed. Closing it
 *  hides that message for this browser session; a new message shows again. */
export function Announcement() {
  const [closed, setClosed] = useState(() => tabPrefs.get('scene.announce.closed'));
  const news = useQuery({
    queryKey: ['announcement'],
    queryFn: () => api<News>('/api/announcement'),
    refetchInterval: 60_000,
  }).data;
  const show = news?.text && closed !== news.text;
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // how much of the bottom it takes, for the canvas's way back and Create's bar to sit above it (A5)
    const node = wrap.current;
    if (!node) return;
    const root = document.documentElement;
    const measure = () => {
      const box = node.getBoundingClientRect();
      root.style.setProperty('--announce-h', box.height ? `${Math.ceil(window.innerHeight - box.top)}px` : '0px');
    };
    const watch = new ResizeObserver(measure);
    watch.observe(node);
    measure();
    return () => {
      watch.disconnect();
      root.style.removeProperty('--announce-h');
    };
  }, []);
  return createPortal(
    <div ref={wrap} className={css('announce-wrap')} role="status">
      <CreditNotice />
      {show && (
        <div className={css('announce ' + (news.level || ''))}>
          <Icon name={news.level === 'warning' ? 'bolt' : 'chat'} />
          <span>{news.text}</span>
          <button
            className="icon-btn"
            title="Close"
            aria-label="Close the message"
            onClick={() => {
              tabPrefs.set('scene.announce.closed', news.text || '');
              setClosed(news.text || '');
            }}
          >
            <Icon name="close" />
          </button>
        </div>
      )}
    </div>,
    document.body,
  );
}

const CREDIT_NOTICE = 'credits-org-1-rupee';

/** Task 8: said once to an account made before credits moved to organizations (the server's credit_notice); closing it
 *  keeps it closed on the server (the "seen" choices), so it is not shown again on another computer. */
function CreditNotice() {
  const { user } = useSession();
  const { studio } = useUserPrefs();
  if (!user.credit_notice || user.viewing || studio.seen.includes(CREDIT_NOTICE)) return null;
  return (
    <div className={css('announce')} data-testid="credit-notice">
      <Icon name="chat" />
      <span>Credits now belong to organizations, and 1 credit = ₹1. Old personal credits have ended.</span>
      <button
        className="icon-btn"
        title="Close"
        aria-label="Close the notice about credits"
        onClick={() => userPrefs.setStudio({ seen: [...studio.seen, CREDIT_NOTICE] })}
      >
        <Icon name="close" />
      </button>
    </div>
  );
}

/** An admin viewing the studio as this user (from the admin console): read only, and said so on every page. */
function ViewingBar() {
  const { user, signOut } = useSession();
  if (!user.viewing) return null;
  return (
    <div className={css('viewing-bar')} role="status">
      <span>
        <b>{`Viewing as ${user.name}`}</b>
        {` · read only · opened by ${user.viewing.by}`}
      </span>
      <button className="btn small" onClick={() => void signOut()}>
        Stop viewing
      </button>
    </div>
  );
}

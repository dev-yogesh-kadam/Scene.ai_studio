// Welcome (Task 25, I2): Home and All projects for someone in no organization. A full-screen moment: a slowly drifting
// wall of stills made on this studio behind a glass card, with the two ways in (make an organization, or join one with
// the invite link someone sent). Shared videos, shared canvases and the settings still open; older projects are a
// quiet link when there are some. `inline`: the card alone, above the older projects on All projects. The whole-window
// face is put over the studio's frame (in the page's body, above its sidebar and bars, under its menus and windows),
// with the Guide, Settings and signing out quietly under the card.

import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { Link, useNavigate } from 'react-router';
import { Icon } from '../../../common/components/Icon/Icon';
import { BrandMark } from '../../../common/components/BrandMark/BrandMark';
import { joinDialog, newOrgDialog } from '../../orgDialogs';
import { useCurrentOrg } from '../../orgs';
import { LANDING } from '../../pages';
import { useSession } from '../../session';
import { usePlace } from '../../../common/siteMedia';
import { WALL_DEFAULTS } from './homeMedia';
import { firstName } from './kinds';
import s from './Welcome.module.css';

const COLUMNS = 7;
const ROWS = 8;

export function Welcome({ inline = false }: { inline?: boolean }) {
  const { user, signOut } = useSession();
  const navigate = useNavigate();
  const shown = useCurrentOrg();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!inline) heading.current?.focus();
  }, [inline]);
  const first = firstName(user.name);
  const Heading = inline ? 'h2' : 'h1'; // on All projects the page has its own heading
  const card = (
    <div className={s.card}>
      <BrandMark className={s.logo} />
      <Heading id="welcome-title" ref={heading} tabIndex={-1}>
        {first ? `Welcome to Scene.ai, ${first}` : 'Welcome to Scene.ai'}
      </Heading>
      <p className={s.line}>
        Your films live in an organization: one shared place for your team, its projects and its credits.
      </p>
      <div className={s.choices}>
        <button
          type="button"
          className={s.create}
          // a new organization: First Steps on Home, wherever it was made from
          onClick={() => void newOrgDialog(user.id).then((made) => made && navigate(LANDING))}
        >
          <Icon name="people" />
          <b>Create an organization</b>
          <span>For you or your team. Invite people whenever you like.</span>
        </button>
        <button type="button" className={s.join} onClick={() => void joinDialog()}>
          <Icon name="attachment" />
          <b>Join with an invite link</b>
          <span>Paste the link someone sent you.</span>
        </button>
      </div>
      <p className={s.after}>
        Anything already shared with you is waiting inside.
        {shown.older && !inline && (
          <>
            {' '}
            <Link to="/projects">Older projects</Link>
          </>
        )}
      </p>
    </div>
  );
  if (inline)
    return (
      <section className={s.inline} aria-labelledby="welcome-title" data-testid="no-org">
        {card}
      </section>
    );
  return createPortal(
    <section className={s.screen} aria-labelledby="welcome-title" data-testid="no-org">
      <Wall />
      {card}
      <nav className={s.corner} aria-label="Your account">
        <Link to="/guide">Guide</Link>
        <Link to="/settings">Settings</Link>
        <button type="button" onClick={() => void signOut()}>
          Sign out
        </button>
      </nav>
    </section>,
    document.body,
  );
}

/** The stills, a few times over, tilted and drifting (still under the calm Motion setting). */
function Wall() {
  // what an admin uploaded for Welcome (Site media), else the bundled stills; a clip shows its poster
  const wall = usePlace('welcome', WALL_DEFAULTS);
  return (
    <div className={s.wall} aria-hidden="true">
      {Array.from({ length: COLUMNS }, (_, column) => (
        <div key={column} className={s.column}>
          {Array.from({ length: ROWS }, (_, row) => {
            const still = wall[(column * 3 + row * 5) % wall.length];
            return <img key={row} src={still.poster} alt="" decoding="async" draggable={false} />;
          })}
        </div>
      ))}
    </div>
  );
}

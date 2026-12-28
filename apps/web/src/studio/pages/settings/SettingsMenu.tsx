// The settings pages' one side menu (Task 15), around each of them (/settings, /settings/organization, /settings/plan,
// /settings/team), in two groups: Organization (its settings, Manage team, Plan and credits) and Account (what the
// account menu had before). On a phone it folds up under one button. Only entries Studio has: nothing empty.

import { useState } from 'react';
import { Link, Outlet, useLocation } from 'react-router';
import { Icon, type IconName } from '../../../common/components/Icon/Icon';
import { ORG_LINKS } from '../../orgs';
import { useUser } from '../../session';
import s from './SettingsMenu.module.css';

type Entry = readonly [to: string, label: string, icon: IconName];

export default function SettingsMenu() {
  const user = useUser();
  const { pathname, hash } = useLocation();
  const [open, setOpen] = useState(false);
  const account: Entry[] = [['/settings', 'Settings', 'sliders']];
  // Studio accounts (was Manage team) are the Studio admin's, as in the account menu
  if (user.role === 'admin' && !user.viewing) account.push(['/settings/team', 'Studio accounts', 'people']);
  const groups: [string, readonly Entry[]][] = [
    ['Organization', ORG_LINKS],
    ['Account', account],
  ];
  const here = (to: string) => {
    const [path, part] = to.split('#');
    return path === pathname.replace(/\/$/, '') && (part ? hash === '#' + part : !hash || hash === '#usage');
  };
  const current = groups.flatMap(([, entries]) => entries).find(([to]) => here(to));
  return (
    <div className={s.frame}>
      <nav className={s.menu} aria-label="Settings">
        <button
          type="button"
          className={s.fold}
          aria-expanded={open}
          aria-controls="settings-menu-list"
          onClick={() => setOpen(!open)}
        >
          <span>{current ? current[1] : 'Settings'}</span>
          <Icon name="chevron" />
        </button>
        <div id="settings-menu-list" className={s.list + (open ? ' ' + s.open : '')}>
          {groups.map(([title, entries]) => (
            <div key={title} role="group" aria-labelledby={'settings-group-' + title}>
              <div className={s.title} id={'settings-group-' + title}>
                {title}
              </div>
              {entries.map(([to, label, icon]) => (
                <Link
                  key={to}
                  to={to}
                  className={s.item}
                  aria-current={here(to) ? 'page' : undefined}
                  onClick={() => setOpen(false)}
                >
                  <Icon name={icon} />
                  <span>{label}</span>
                </Link>
              ))}
            </div>
          ))}
        </div>
      </nav>
      <div className={s.body}>
        <Outlet />
      </div>
    </div>
  );
}

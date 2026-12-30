// The settings pages' one side menu (Task 15), around each of them (/settings, /settings/organization, /settings/team,
// /settings/analytics, /settings/plan), in two groups: Organization (the pages the person's role sees there, Task 35)
// and Account. On a phone it folds up under one button. Only entries Studio has: nothing empty.

import { useState } from 'react';
import { Link, Outlet, useLocation } from 'react-router';
import { Icon, type IconName } from '../../../common/components/Icon/Icon';
import { useOrgLinks } from '../../orgs';
import s from './SettingsMenu.module.css';

type Entry = readonly [to: string, label: string, icon: IconName];

export default function SettingsMenu() {
  const { pathname, hash } = useLocation();
  const [open, setOpen] = useState(false);
  const orgLinks = useOrgLinks();
  const account: Entry[] = [['/settings', 'Settings', 'sliders']];
  const groups: [string, readonly Entry[]][] = [
    ...(orgLinks.length ? [['Organization', orgLinks] as [string, readonly Entry[]]] : []),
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

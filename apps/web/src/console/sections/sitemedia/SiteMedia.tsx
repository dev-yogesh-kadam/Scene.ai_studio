// Site media (Task 28): the clips and pictures the landing page and Home show, uploaded here by an admin and never taken
// from anyone's library (backend/scene/site_media.py). One group per place, in the pages' order; a place with uploads
// shows only them, in this order, and an empty one the page's own built-in media. The pages read them with usePlace
// (common/siteMedia.ts).

import { api } from '../../../common/api';
import type { SitePlace } from '../../../common/siteMedia';
import { useConsole, useSection } from '../shared/context';
import { Loaded, failed, sure } from '../shared/ui';
import { PlaceGroup, type PlaceActions } from './PlaceGroup';
import { BASE, PLACES, RULES, type Data } from './siteMediaData';
import { classesOf } from '../../../common/cx';
import css0 from './SiteMedia.module.css';
const css = classesOf(css0);

export function SiteMediaView({
  data,
  studio,
  changed,
  confirm = sure,
  fail = failed,
}: {
  data: Data;
  /** the studio's address, for "Preview the landing" */
  studio: string;
  /** after a change is saved: the section is asked again */
  changed: () => Promise<unknown>;
  confirm?: (text: string) => Promise<boolean>;
  fail?: (e: unknown) => void;
}) {
  const send = (path: string, init: Parameters<typeof api>[1]) => {
    api<Data>(path, init).then(changed, fail);
  };
  const room = Object.fromEntries(
    PLACES.map((p) => [p.id, (data.places[p.id]?.length ?? 0) < (data.limits[p.id] ?? 0)]),
  ) as Partial<Record<SitePlace, boolean>>;

  return (
    <>
      <div className={css('sm-intro')}>
        <p className="muted">
          The landing page and Home show only what you upload here, never anyone&apos;s library. A place with uploads
          shows only them, in this order; an empty place shows the page&apos;s built-in media. {RULES}
        </p>
        <a className="btn small" href={`${studio}/`} target="_blank" rel="noopener">
          Preview the landing
        </a>
      </div>
      <div className={css('sm-groups')}>
        {PLACES.map((place) => {
          const actions: PlaceActions = {
            save: (item, changes) => send(`${BASE}/${item.key}`, { method: 'PUT', json: changes }),
            order: (keys) => send(`${BASE}/order`, { method: 'PUT', json: { place: place.id, keys } }),
            moveTo: (item, to) => send(`${BASE}/${item.key}`, { method: 'PUT', json: { place: to } }),
            remove: (item, name) => {
              void confirm(
                `Delete "${name}" from ${place.title}? Its files are deleted too. Visitors who already opened ` +
                  'the page may keep a copy in their browser. ' +
                  (data.places[place.id]?.length === 1 ? place.empty.replace(/^Empty: /, 'Then ') : ''),
              ).then((yes) => {
                if (yes) send(`${BASE}/${item.key}`, { method: 'DELETE' });
              });
            },
            uploaded: changed,
          };
          return (
            <PlaceGroup
              key={place.id}
              place={place}
              items={data.places[place.id] ?? []}
              limit={data.limits[place.id] ?? 0}
              room={room}
              actions={actions}
            />
          );
        })}
      </div>
    </>
  );
}

export default function SiteMedia() {
  const { user, refresh } = useConsole();
  const query = useSection('sitemedia', ['list'], () => api<Data>(BASE));
  const studio = `${window.location.protocol}//${window.location.hostname}:${user.studio.port}`;
  return <Loaded query={query}>{(data) => <SiteMediaView data={data} studio={studio} changed={refresh} />}</Loaded>;
}

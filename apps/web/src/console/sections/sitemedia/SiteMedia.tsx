// Site media (Task 28): the clips and pictures the landing page and Home show, uploaded here by an admin and never taken
// from anyone's library (backend/scene/site_media.py). One group per place, in the pages' order; a place with uploads
// shows only them, in this order, and an empty one the page's own built-in media. The pages read them with usePlace
// (common/siteMedia.ts).
// Task 35A fix 14: the Home page section came in here. Two tabs, each at its address: Landing (its places and the
// sign-in background) and Home (the film on top, the Welcome wall, First Steps, and "Made on Scene.ai" with its sections:
// Showcase.tsx). Every place is filled by upload only, says where it shows, and has a Preview. A role sees the parts of
// the areas it reads: site-media (an admin's only) and showcase (the Home page, as before).

import { api } from '../../../common/api';
import type { SitePlace } from '../../../common/siteMedia';
import { useAddressFilters, useConsole, useReads, useSection } from '../shared/context';
import { Loaded, Tabs, failed, sure } from '../shared/ui';
import Showcase from '../showcase/Showcase';
import { PlaceGroup, type PlaceActions } from './PlaceGroup';
import { BASE, HOME_PLACES, LANDING_PLACES, PLACES, RULES, type Data } from './siteMediaData';
import { classesOf } from '../../../common/cx';
import css0 from './SiteMedia.module.css';
const css = classesOf(css0);

export function SiteMediaView({
  data,
  studio,
  changed,
  confirm = sure,
  fail = failed,
  only,
}: {
  /** the places shown (a tab's), all when left out */
  only?: SitePlace[];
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
      </div>
      <div className={css('sm-groups')}>
        {PLACES.filter((place) => !only || only.includes(place.id)).map((place) => {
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
              preview={studio + place.page}
            />
          );
        })}
      </div>
    </>
  );
}

function Places({ only }: { only: SitePlace[] }) {
  const { user, refresh } = useConsole();
  const query = useSection('sitemedia', ['list'], () => api<Data>(BASE));
  const studio = `${window.location.protocol}//${window.location.hostname}:${user.studio.port}`;
  return (
    <Loaded query={query}>
      {(data) => <SiteMediaView data={data} studio={studio} changed={refresh} only={only} />}
    </Loaded>
  );
}

export default function SiteMedia() {
  const reads = useReads();
  const places = reads('site-media');
  const showcase = reads('showcase');
  const tabs = [
    ...(places ? [{ id: 'landing', label: 'Landing' }] : []),
    ...(places || showcase ? [{ id: 'home', label: 'Home' }] : []),
  ];
  const [t, setTab] = useAddressFilters('sitemedia-tab', { tab: tabs[0]?.id ?? 'home' });
  const tab = tabs.some((x) => x.id === t.tab) ? t.tab : tabs[0]?.id;
  return (
    <>
      <div className={css('sm-tabs')}>
        <Tabs choices={tabs} current={tab ?? ''} onPick={(id) => setTab({ tab: id })} />
      </div>
      {tab === 'landing' && <Places only={LANDING_PLACES} />}
      {tab === 'home' && (
        <>
          {places && <Places only={HOME_PLACES} />}
          {showcase && <Showcase />}
        </>
      )}
    </>
  );
}

// What the Site media section reads and sends (backend/scene/site_media.py, Task 28): the places in the order the pages
// show them, what each place is called and shows while it is empty, the words each place's items carry, the files
// taken, and the upload, sent with its progress told (fetch can't tell an upload's).

import { reasonOf, unauthorized } from '@scene/shared/api/client';
import type { SiteItem, SitePlace } from '../../../common/siteMedia';

export const BASE = '/api/admin/site-media';

export type AdminItem = SiteItem & { name?: string; added?: number };
export type Data = {
  version: string;
  places: Partial<Record<SitePlace, AdminItem[]>>;
  limits: Record<SitePlace, number>;
};
export type Field = 'title' | 'sentence' | 'label' | 'note';
export type FieldInfo = { field: Field; label: string; hint: string };
/** `page`: the studio's page it shows on (its Preview), `shows`: where, in words (Task 35A fix 14). */
export type PlaceInfo = {
  id: SitePlace;
  title: string;
  empty: string;
  fields: FieldInfo[];
  page: '/' | '/home' | '/signin';
  shows: string;
};

/** How long each word may be: the server cuts anything longer (site_media.FIELDS). */
export const FIELD_MOST: Record<Field, number> = { title: 80, sentence: 600, label: 80, note: 120 };

// In the order of the pages: the landing from the top, the sign-in card, then Home. The console shows them in two tabs
// (Task 35A): Landing (the landing and the sign-in background) and Home.
export const PLACES: PlaceInfo[] = [
  {
    id: 'landing-hero',
    page: '/',
    shows: "The landing page, at the top: the hero's scenes.",
    title: 'Landing · hero scenes',
    empty: 'Empty: the landing shows its built-in hero scenes.',
    fields: [
      { field: 'title', label: 'Scene name', hint: 'Night market' },
      { field: 'sentence', label: 'Example for "Make this"', hint: 'A night market in the rain, neon on wet stone' },
      { field: 'label', label: 'Take card', hint: 'Shot 02 · Take 3' },
      { field: 'note', label: 'Camera readout', hint: '24MM · T2.8 · 3200K' },
    ],
  },
  {
    id: 'landing-plan',
    page: '/',
    shows: 'The landing page, How it works: the shots of the plan.',
    title: "Landing · How it works: the plan's shots",
    empty: 'Empty: How it works shows its built-in plan shots.',
    fields: [
      { field: 'title', label: 'Shot', hint: 'Wide' },
      { field: 'label', label: 'Model and length', hint: 'MiniMax H3 · 12 s' },
    ],
  },
  {
    id: 'landing-takes',
    page: '/',
    shows: 'The landing page, How it works: the takes of one shot.',
    title: 'Landing · How it works: takes of one shot',
    empty: 'Empty: How it works shows its built-in takes.',
    fields: [
      { field: 'title', label: 'Take', hint: 'Take 1' },
      { field: 'note', label: 'Verdict', hint: 'Kept, or Rejected · face' },
    ],
  },
  {
    id: 'landing-same-face',
    page: '/',
    shows: 'The landing page: the same face in three shots.',
    title: 'Landing · the same face in three shots',
    empty: 'Empty: the landing shows its built-in three shots of one face.',
    fields: [{ field: 'title', label: 'Title', hint: 'Close-up' }],
  },
  {
    id: 'landing-wall',
    page: '/',
    shows: 'The landing page, near the end: the Made on Scene.ai wall.',
    title: 'Landing · Made on Scene.ai wall',
    empty: 'Empty: the wall shows its built-in examples.',
    fields: [
      { field: 'title', label: 'Title', hint: 'Coffee ad' },
      { field: 'sentence', label: 'Prompt for "Make one like this"', hint: 'A 15 s coffee ad, morning light' },
    ],
  },
  {
    id: 'signin',
    page: '/signin',
    shows: 'Behind the sign-in and sign-up cards.',
    title: 'Sign-in and sign-up · background',
    empty: 'Empty: sign-in and sign-up show their built-in background.',
    fields: [],
  },
  {
    id: 'home-hero',
    page: '/home',
    shows: 'Home, at the top: the film of the Screening Room, for everyone signed in.',
    title: 'Home · Screening Room hero',
    empty: "Empty: Home's Screening Room shows its built-in films.",
    fields: [
      { field: 'title', label: 'Title', hint: 'The last ferry' },
      { field: 'sentence', label: 'Sentence', hint: 'A microdrama in six shots' },
      { field: 'note', label: 'Eyebrow', hint: 'Films' },
    ],
  },
  {
    id: 'welcome',
    page: '/home',
    shows: 'Home: the Welcome wall a new person sees.',
    title: 'Home · Welcome wall',
    empty: 'Empty: the Welcome wall shows its built-in pictures and clips.',
    fields: [],
  },
  {
    id: 'first-steps',
    page: '/home',
    shows: 'Home: the First Steps example cards.',
    title: 'Home · First Steps examples',
    empty: 'Empty: First Steps shows its built-in example cards.',
    fields: [
      { field: 'title', label: 'Title', hint: 'A product ad' },
      { field: 'note', label: 'One line', hint: 'From one photo to a 10 s ad' },
      { field: 'sentence', label: 'Prompt', hint: 'Make a 10 s ad of this bottle on a beach' },
    ],
  },
];

export const MB = 1024 * 1024;
export const MAX_VIDEO = 300 * MB;
export const MAX_PICTURE = 30 * MB;
export const MAX_SECONDS = 30;
export const VIDEO_TYPES = ['.mp4', '.mov', '.webm'];
export const PICTURE_TYPES = ['.jpg', '.jpeg', '.png', '.webp'];
export const ACCEPT = [
  ...VIDEO_TYPES,
  ...PICTURE_TYPES,
  'video/mp4',
  'video/quicktime',
  'video/webm',
  'image/jpeg',
  'image/png',
  'image/webp',
].join(',');
export const RULES =
  'Videos: mp4, mov or webm, up to 300 MB and 30 s; made muted and web-ready. Pictures: jpg, png or webp, up to 30 MB.';

const typeOf = (name: string) => (/\.[^./\\]+$/.exec(name.toLowerCase()) || [''])[0];

/** Why a file can't be uploaded, said before it is sent ('' when it can be). The server checks again, length too. */
export function problemOf(file: { name: string; size: number }) {
  const type = typeOf(file.name);
  const video = VIDEO_TYPES.includes(type);
  if (!video && !PICTURE_TYPES.includes(type))
    return `${file.name} can't be used: upload an mp4, mov, webm, jpg, png or webp file.`;
  if (!file.size) return `${file.name} is empty.`;
  const most = video ? MAX_VIDEO : MAX_PICTURE;
  if (file.size > most)
    return `${file.name} is larger than ${most / MB} MB, the most a ${video ? 'video' : 'picture'} may be.`;
  return '';
}

/** The kind and length an item's card says: "Video · 6.2 s", "Picture". */
export const kindWords = (item: SiteItem) =>
  item.kind === 'video' ? `Video · ${(item.duration ?? 0).toFixed(1).replace(/\.0$/, '')} s` : 'Picture';

export const sizeWords = (item: SiteItem) => (item.width && item.height ? `${item.width} × ${item.height}` : '');

export function moved<T>(list: T[], at: number, by: number) {
  const next = [...list];
  const [item] = next.splice(at, 1);
  next.splice(Math.max(0, Math.min(next.length, at + by)), 0, item);
  return next;
}

/** Send one file to a place: `onProgress` hears the share sent (0 to 1), `onSent` when it is all sent and the server
 *  converts it. Resolves with the section's data, the new item at the end of its place. */
export function uploadFile(
  file: File,
  place: SitePlace,
  onProgress: (share: number) => void,
  onSent: () => void,
): Promise<Data> {
  const form = new FormData();
  form.append('place', place);
  form.append('file', file, file.name);
  return new Promise<Data>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    // the place in the address too: a full one is refused before the file is sent on
    xhr.open('POST', `${BASE}?place=${encodeURIComponent(place)}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total) onProgress(e.loaded / e.total);
    };
    xhr.upload.onload = () => onSent();
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        // not JSON: a proxy's own page (one that refuses large uploads)
      }
      if (xhr.status === 200 && body) return resolve(body as Data);
      if (xhr.status === 401) unauthorized(BASE);
      if (xhr.status === 413 && !body)
        return reject(new Error(`${file.name} is too large for the way this console is reached.`));
      reject(
        new Error(body ? reasonOf(xhr.status, body) : `${file.name} was not uploaded (${xhr.status}). Try again.`),
      );
    };
    xhr.onerror = () => reject(new Error("Can't reach the studio. Check your connection and try again."));
    xhr.send(form);
  });
}

/** The places of each tab of the Site media section (Task 35A fix 14). */
export const LANDING_PLACES = PLACES.filter((p) => p.page !== '/home').map((p) => p.id);
export const HOME_PLACES = PLACES.filter((p) => p.page === '/home').map((p) => p.id);

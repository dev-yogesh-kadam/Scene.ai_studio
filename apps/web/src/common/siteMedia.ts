// The pictures and clips an admin uploads for the landing page and Home (console → Site media, Task 28). The landing
// reads them while signed out, so the call is public. A place with no items is left out: the page then shows its
// no-media look. Never fill a place from anyone's library.

import { useQuery } from '@tanstack/react-query';

export type SitePlace =
  | 'landing-hero'
  | 'landing-plan'
  | 'landing-takes'
  | 'landing-same-face'
  | 'landing-wall'
  | 'signin'
  | 'home-hero'
  | 'welcome'
  | 'first-steps';

export type SiteItem = {
  key: string;
  kind: 'video' | 'image';
  /** the file: an mp4 for a video, a webp for a picture */
  src: string;
  /** a webp still: a video's poster, or the picture itself */
  poster: string;
  width: number;
  height: number;
  duration?: number;
  title?: string;
  sentence?: string;
  label?: string;
  note?: string;
};

export type SiteMedia = { version: string; places: Partial<Record<SitePlace, SiteItem[]>> };

export const SITE_MEDIA_KEY = ['site-media'] as const;

const EMPTY: SiteMedia = { version: '', places: {} };

/** GET /api/site-media: public, works signed out. Any failure reads as "nothing uploaded yet". */
export async function fetchSiteMedia(): Promise<SiteMedia> {
  try {
    const answer = await fetch('/api/site-media', { credentials: 'same-origin' });
    if (!answer.ok) return EMPTY;
    const data = (await answer.json()) as SiteMedia;
    return data && typeof data === 'object' && data.places ? data : EMPTY;
  } catch {
    return EMPTY;
  }
}

export function useSiteMedia() {
  return useQuery({ queryKey: SITE_MEDIA_KEY, queryFn: fetchSiteMedia, staleTime: 5 * 60_000 });
}

/** The items of one place, in the admin's order. Until an admin uploads any for this place, the page's own bundled
 *  defaults (`fallback`, the pictures and clips the user chose in the UI review) are shown instead. */
export function usePlace(place: SitePlace, fallback: SiteItem[] = []): SiteItem[] {
  const uploaded = useSiteMedia().data?.places[place];
  return uploaded && uploaded.length ? uploaded : fallback;
}

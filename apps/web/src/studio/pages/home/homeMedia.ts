// What Home shows until an admin uploads media for its places (console → Site media, Task 28; common/siteMedia.ts):
// the pictures and clips the user chose in the UI review, made on this studio (art/index.ts lists their sources),
// shaped as the places' items. An upload for a place replaces that place's defaults.

import type { SiteItem } from '../../../common/siteMedia';
import { STILLS, WALL } from './art';
import heroBirthdayPoster from './art/hero-birthday.webp';
import heroBirthdaySmall from './art/hero-birthday-small.mp4';
import heroBirthday from './art/hero-birthday.mp4';
import heroJet from './art/hero-jet.webp';
import heroLanternsPoster from './art/hero-lanterns.webp';
import heroLanternsSmall from './art/hero-lanterns-small.mp4';
import heroLanterns from './art/hero-lanterns.mp4';
import heroNightPoster from './art/hero-night.webp';
import heroNightSmall from './art/hero-night-small.mp4';
import heroNight from './art/hero-night.mp4';

const still = (key: string, src: string, more: Partial<SiteItem> = {}): SiteItem => ({
  key,
  kind: 'image',
  src,
  poster: src,
  width: 960,
  height: 540,
  ...more,
});

/** A bundled hero film may carry a lighter clip (960 px) for phones and data saving; an uploaded one has only `src`. */
export type HeroItem = SiteItem & { srcSmall?: string };

/** The Screening Room's hero: title, sentence (what "Make one like this" puts in the prompt), note (the eyebrow's
 *  section) and label (the meta line, for these only: an uploaded clip is a few seconds of a longer film). */
export const HERO_DEFAULTS: HeroItem[] = [
  {
    key: 'hero-jet',
    kind: 'image',
    src: heroJet,
    poster: heroJet,
    width: 1600,
    height: 893,
    title: 'Above the clouds',
    note: 'Films',
    label: 'A still · golden hour',
    sentence:
      'A fighter jet skims just above a sea of clouds at sunrise, the sun flaring off its canopy, the camera tracking alongside, then it banks away into the light',
  },
  {
    key: 'hero-lanterns',
    kind: 'video',
    src: heroLanterns,
    srcSmall: heroLanternsSmall,
    poster: heroLanternsPoster,
    width: 1600,
    height: 900,
    duration: 7,
    title: 'Sky lanterns',
    note: 'Films',
    label: '9 shots · 1:00',
    sentence:
      'Hundreds of paper lanterns rise over a mountain valley at night, one of them glowing with a little fire fox inside, the camera drifting up with them',
  },
  {
    key: 'hero-birthday',
    kind: 'video',
    src: heroBirthday,
    srcSmall: heroBirthdaySmall,
    poster: heroBirthdayPoster,
    width: 1600,
    height: 914,
    duration: 8,
    title: 'The birthday',
    note: 'Films',
    label: '8 shots · period drama',
    sentence:
      'A birthday in an old manor: a girl in a white gown startles at the candles on her cake while her cousin watches, warm candlelight, 35mm film look',
  },
  {
    key: 'hero-night',
    kind: 'video',
    src: heroNight,
    srcSmall: heroNightSmall,
    poster: heroNightPoster,
    width: 1600,
    height: 900,
    duration: 4,
    title: 'Night run',
    note: 'Films',
    label: '6 shots · 0:33',
    sentence:
      'A man in a wet jacket sprints through a narrow alley at night with a steel case, rain on the cobbles, orange street lamps and blue shop shutters, handheld camera close behind him',
  },
];

/** Welcome's wall. */
export const WALL_DEFAULTS: SiteItem[] = WALL.map((src, i) => still('wall-' + i, src));

/** First Steps' examples: title, note (its line) and sentence (the prompt a click puts in the box). */
export const EXAMPLE_DEFAULTS: SiteItem[] = [
  still('first-night', STILLS.nightAlley, {
    title: 'A rainy night chase',
    note: 'A man on the run through wet neon alleys',
    sentence:
      'A man in a wet jacket sprints through a narrow alley at night with a steel case, rain on the cobbles, orange street lamps and blue shop shutters, handheld camera close behind him',
  }),
  still('first-lanterns', STILLS.lanternRelease, {
    title: 'Sky lanterns',
    note: 'A girl lets her lantern go over the valley',
    sentence:
      'A girl in a yellow sweater lets a glowing paper lantern rise over a valley of pine trees at night, hundreds of lanterns drifting up around her, warm light on her face',
  }),
  still('first-birthday', STILLS.birthdayCake, {
    title: 'A period birthday',
    note: 'Candles, a manor garden and a toast',
    sentence:
      'A grand birthday at an old manor at dusk: maids carry a tall cake with lit candles across the garden, guests in period gowns turn to watch, lanterns along the terrace',
  }),
  still('first-jet', STILLS.jetClouds, {
    title: 'Above the clouds',
    note: 'A jet skims a sea of clouds at sunrise',
    sentence:
      'A fighter jet skims just above a sea of clouds at sunrise, the sun flaring off its canopy, the camera tracking alongside, then it banks away into the light',
  }),
];

/** The kind of film each bundled example is (a studio skill, kinds.ts); an uploaded one has none: the Director decides. */
export const EXAMPLE_KINDS: Record<string, string> = {
  'first-night': 'film',
  'first-lanterns': 'film',
  'first-birthday': 'film',
  'first-jet': 'film',
};

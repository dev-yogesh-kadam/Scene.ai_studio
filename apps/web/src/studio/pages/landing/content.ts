// What the landing page shows and says. Every picture and take on it is real: made on this studio from the owner's own
// projects (common/landing/takes/, cut to short muted loops), each with the sentence that could make it. They are the
// defaults of the places an admin can fill in the console (Site media): an upload for a place replaces them there.

import heroNight from '../../../common/landing/takes/hero-night.mp4';
import heroNightPoster from '../../../common/landing/takes/hero-night.webp';
import heroLantern from '../../../common/landing/takes/hero-lantern.mp4';
import heroLanternPoster from '../../../common/landing/takes/hero-lantern.webp';
import heroBirthday from '../../../common/landing/takes/hero-birthday.mp4';
import heroBirthdayPoster from '../../../common/landing/takes/hero-birthday.webp';
import heroWinter from '../../../common/landing/takes/hero-winter.mp4';
import heroWinterPoster from '../../../common/landing/takes/hero-winter.webp';
import heroNightSmall from '../../../common/landing/takes/hero-night-sm.mp4';
import heroLanternSmall from '../../../common/landing/takes/hero-lantern-sm.mp4';
import heroBirthdaySmall from '../../../common/landing/takes/hero-birthday-sm.mp4';
import heroWinterSmall from '../../../common/landing/takes/hero-winter-sm.mp4';
import nightWide from '../../../common/landing/takes/night-wide.mp4';
import nightWidePoster from '../../../common/landing/takes/night-wide.webp';
import nightTrack from '../../../common/landing/takes/night-track.mp4';
import nightTrackPoster from '../../../common/landing/takes/night-track.webp';
import nightClose from '../../../common/landing/takes/night-close.mp4';
import nightClosePoster from '../../../common/landing/takes/night-close.webp';
import lanternWide from '../../../common/landing/takes/lantern-wide.mp4';
import lanternWidePoster from '../../../common/landing/takes/lantern-wide.webp';
import lanternTrack from '../../../common/landing/takes/lantern-track.mp4';
import lanternTrackPoster from '../../../common/landing/takes/lantern-track.webp';
import lanternClose from '../../../common/landing/takes/lantern-close.mp4';
import lanternClosePoster from '../../../common/landing/takes/lantern-close.webp';
import birthdayWide from '../../../common/landing/takes/birthday-wide.mp4';
import birthdayWidePoster from '../../../common/landing/takes/birthday-wide.webp';
import birthdayClose from '../../../common/landing/takes/birthday-close.mp4';
import birthdayClosePoster from '../../../common/landing/takes/birthday-close.webp';
import winterWide from '../../../common/landing/takes/winter-wide.mp4';
import winterWidePoster from '../../../common/landing/takes/winter-wide.webp';
import winterTrack from '../../../common/landing/takes/winter-track.mp4';
import winterTrackPoster from '../../../common/landing/takes/winter-track.webp';
import winterClosePoster from '../../../common/landing/takes/winter-close.webp';
import wallLanterns from '../../../common/landing/takes/wall-lanterns.mp4';
import wallLanternsPoster from '../../../common/landing/takes/wall-lanterns.webp';
import wallFlyover from '../../../common/landing/takes/wall-flyover.mp4';
import wallFlyoverPoster from '../../../common/landing/takes/wall-flyover.webp';
import coreCar from '../../../common/landing/takes/core-car.webp';
import take1 from '../../../common/landing/takes/take-1.webp';
import take2 from '../../../common/landing/takes/take-2.webp';
import take3 from '../../../common/landing/takes/take-3.webp';
import take4 from '../../../common/landing/takes/take-4.webp';
import type { SiteItem } from '../../../common/siteMedia';

/** A bundled take, shaped as what an admin uploads in the console (Site media, Task 28): until a place has uploads of
 *  its own, these are what the landing shows there (`usePlace(place, defaults)`). */
const video = (key: string, src: string, poster: string, width: number, height: number, more: Partial<HeroItem> = {}) =>
  ({ key, kind: 'video', src, poster, width, height, duration: 4, ...more }) satisfies SiteItem;
const still = (key: string, src: string, width: number, height: number, more: Partial<SiteItem> = {}) =>
  ({ key, kind: 'image', src, poster: src, width, height, ...more }) satisfies SiteItem;

/** The hero (Director's Cut, place landing-hero): one full-screen take (1600 × 900) per scene. title: the scene's
 *  name, then after " · " what the take card adds; sentence: the example "Make this" carries; label: the take card's
 *  shot and take; note: the camera's readout (lens · stop · colour temperature). */
export type HeroItem = SiteItem & {
  /** the same loop 960 px wide (about a third of the bytes), for phones and Save-Data; an upload has none */
  srcSmall?: string;
};

export const HERO_DEFAULTS: HeroItem[] = [
  video('hero-night', heroNight, heroNightPoster, 1600, 900, {
    srcSmall: heroNightSmall,
    title: 'Night run · the same runner',
    sentence: 'A courier runs a rain-soaked alley at night, a steel case chained to his wrist.',
    label: 'Shot 03 · Take 1',
    note: '24mm · T2.8 · 3200K',
  }),
  video('hero-lantern', heroLantern, heroLanternPoster, 1600, 900, {
    srcSmall: heroLanternSmall,
    duration: 5,
    title: 'Sky lanterns · the same lake at dawn',
    sentence: 'A paper lantern rises off a misty lake at dawn, dark pines on the hills behind.',
    label: 'Shot 01 · Take 1',
    note: '50mm · T2.0 · 5200K',
  }),
  video('hero-birthday', heroBirthday, heroBirthdayPoster, 1600, 900, {
    srcSmall: heroBirthdaySmall,
    duration: 4.4,
    title: 'A period birthday · the same gold mask',
    sentence: 'By candlelight, a woman in a gold half-mask leans in to blow out her birthday candles.',
    label: 'Shot 04 · Take 1',
    note: '85mm · T1.8 · 2700K',
  }),
  video('hero-winter', heroWinter, heroWinterPoster, 1600, 900, {
    srcSmall: heroWinterSmall,
    duration: 4.6,
    title: 'Winter · the same courthouse steps',
    sentence: 'Sunrise on snowy courthouse steps: she waits as he wheels his bike down past her.',
    label: 'Shot 05 · Take 2',
    note: '35mm · T4.0 · 6500K',
  }),
];

// How it works, told with the winter film as it was made here: its plan, its takes and its cut. The four steps are
// the guide's (docs/guide.md, section 2), shortened.
export const STEPS: [string, string][] = [
  ['Write it', 'Type the scene, or tell the agent about the whole film. Add pictures if you have them.'],
  ['Approve the plan', 'Every shot comes with its model and its length. Nothing runs until you approve.'],
  ['Every take is checked', 'A wrong face or a soft take is flagged, and made again with a new seed.'],
  ['Get the cut', 'The shots in order, music under them, titles on top: one finished video.'],
];

/** The winter film's plan (place landing-plan): its three shots as they were made. title: the shot; label: its model
 *  and length; duration: its length on the cut's timeline. */
export const PLAN_DEFAULTS: SiteItem[] = [
  still('plan-1', winterWidePoster, 960, 534, {
    title: 'The courthouse steps',
    label: 'MiniMax H3 · 12 s',
    duration: 12,
  }),
  still('plan-2', winterTrackPoster, 960, 534, { title: 'Through the snow', label: 'MiniMax H3 · 12 s', duration: 12 }),
  still('plan-3', winterClosePoster, 960, 534, { title: 'The gavel falls', label: 'MiniMax H3 · 14 s', duration: 14 }),
];
export const PLAN_PROMPT = 'A winter morning: she waits on the courthouse steps, he rides off through the snow.';

/** Four real takes of the winter film's second shot, as the take report shows them (place landing-takes). title: the
 *  take; note: its verdict ("Kept" marks the one kept). */
export const TAKES_DEFAULTS: SiteItem[] = [
  still('take-1', take1, 480, 266, { title: 'Take 1', note: 'Rejected · face' }),
  still('take-2', take2, 480, 266, { title: 'Take 2', note: 'Soft focus' }),
  still('take-3', take3, 480, 266, { title: 'Take 3', note: 'Kept' }),
  still('take-4', take4, 480, 266, { title: 'Take 4', note: 'New seed' }),
];

/** NeuralCore: the same man in three shots of the night run (place landing-same-face), and what the project keeps. */
export const SAME_FACE_DEFAULTS: SiteItem[] = [
  still('face-1', nightTrackPoster, 960, 540, { title: 'The alley · Tracking' }),
  still('face-2', nightClosePoster, 960, 540, { title: 'The rain · Close-up' }),
  still('face-3', coreCar, 640, 360, { title: 'The car · Close-up' }),
];
export const CORE: [string, [string, string][]][] = [
  [
    'Cast',
    [
      ['Arjun', 'Green field jacket, the steel case · in every shot'],
      ['Man in grey', 'The buyer · in the car'],
    ],
  ],
  ['Places', [['Monsoon alley', 'Wet stone, shutters, sodium lamps']]],
  ['Voices', [['Arjun · low', 'Hindi and English']]],
];

/** Made on Scene.ai (place landing-wall): real takes in their own shapes. title: what it is; sentence: a sentence
 *  that could make it, carried to the sign-up form by "Make one like this". */
export const WALL_DEFAULTS: SiteItem[] = [
  video('wall-1', lanternTrack, lanternTrackPoster, 540, 946, {
    title: 'Sky lanterns',
    sentence: 'Sky lanterns rising over the valley at night, slow tilt up, warm light.',
  }),
  video('wall-2', nightTrack, nightTrackPoster, 960, 540, {
    title: 'Night run',
    sentence: 'Tracking back as a courier sprints down a wet alley at night, a steel case.',
  }),
  video('wall-3', birthdayClose, birthdayClosePoster, 960, 548, {
    title: 'A period birthday',
    sentence: 'A woman in a gold half-mask blows out her candles, a garden party behind.',
  }),
  video('wall-4', winterWide, winterWidePoster, 960, 534, {
    title: 'Winter',
    sentence: 'Sunrise on snowy courthouse steps: she waits as he rides down the stairs.',
  }),
  video('wall-5', wallLanterns, wallLanternsPoster, 540, 946, {
    title: 'Sky lanterns',
    sentence: 'Hundreds of lanterns over the mountains; one carries a fox painted in light.',
  }),
  video('wall-6', nightWide, nightWidePoster, 960, 540, {
    title: 'Night run',
    sentence: 'A man leaps between monsoon rooftops at night, the city lights behind.',
  }),
  video('wall-7', birthdayWide, birthdayWidePoster, 960, 548, {
    title: 'A period birthday',
    sentence: 'Morning sun in a Georgian parlour; a maid ties a mask on a small girl.',
  }),
  video('wall-8', wallFlyover, wallFlyoverPoster, 960, 540, {
    title: 'Night run',
    sentence: 'Two bikes race over an empty flyover in heavy rain, headlights in the haze.',
  }),
  video('wall-9', lanternWide, lanternWidePoster, 540, 946, {
    title: 'Sky lanterns',
    sentence: 'A girl lets a paper lantern go from a hillside, the valley full of lights.',
  }),
  video('wall-10', winterTrack, winterTrackPoster, 960, 534, {
    title: 'Winter',
    sentence: 'Tracking beside a cyclist through a snowy suburb at dawn, breath in the air.',
  }),
  video('wall-11', nightClose, nightClosePoster, 960, 540, {
    title: 'Night run',
    sentence: 'Close on his face in the rain as he lifts the steel case into frame.',
  }),
  video('wall-12', lanternClose, lanternClosePoster, 540, 946, {
    title: 'Sky lanterns',
    sentence: 'A spark in a paper lantern grows into a small fox made of fire.',
  }),
];

// Questions before signing up, answered from what the studio does.
export const FAQ: [string, string][] = [
  [
    'Do I need to know AI tools or own a GPU?',
    'No. The studio runs the models for you: you write, look and choose, with nothing to install.',
  ],
  [
    'Which models?',
    'The studio runs the best video, picture, voice and music models for you and picks one for each shot, or you choose.',
  ],
  [
    'Will my character look the same from shot to shot?',
    'Yes. Keep a face, an outfit, a place or a voice once in NeuralCore, and every later shot uses it.',
  ],
  [
    'What if a take comes out wrong?',
    'Each take is checked and a retake is offered when something is off. A job that fails gives its credits back.',
  ],
  [
    'Can my team work in the same project?',
    'Yes. A project has members with roles and one memory, so anyone on it can carry on the work.',
  ],
];

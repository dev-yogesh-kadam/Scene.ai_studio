// Stills made on this studio, from the owner's own account (Task 25): frames of its films as 960 px WebP (the studio's
// ffmpeg, quality 74), imported so the build gives them hashed names. Welcome's wall and First Steps' examples show
// them. Each from C:\Scene\Outputs\<owner account>\, a frame at the second given:
//   night-alley      Project Nov 20 (37)\Module 1\Alley_sprint_20261120_132812.mp4 at 1.2
//   night-umbrellas  Project Nov 20 (37)\Module 1\Cornered_20261120_133307.mp4 at 1.0
//   night-flyover    Project Nov 20 (37)\Module 1\Flyover_pursuit_20261120_132512.mp4 at 1.0
//   night-rooftop    Project Nov 20 (37)\Module 1\Rooftop_leap_20261120_132743.mp4 at 0.8
//   lantern-sky      Project Nov 22 (38)\Module 2 (39)\Brightest_lantern_20261123_095934.mp4 at 1.0
//   lantern-release  Project Nov 22 (38)\Module 2 (39)\She_lets_it_go_20261123_100034.mp4 at 1.0
//   lantern-valley   Project Nov 22 (38)\Module 2 (39)\Stars_smile_20261123_100028.mp4 at 1.0
//   lantern-hands    Project Nov 22 (38)\Module 2 (39)\One_more_please_20261123_095909.mp4 at 1.0
//   birthday-cake    Project Nov 12 (34)\Module 1\Cake_and_candles_20261112_223946.mp4 at 1.5
//   birthday-fans    Project Nov 12 (34)\Module 1\Whispering_guests_20261112_223944.mp4 at 1.0
//   birthday-toast   Project Nov 12 (34)\Module 1\The_toast_20261112_223942.mp4 at 1.0
//   birthday-lake    Project Nov 12 (34)\Module 1\Lantern_at_dawn_20261112_215942.mp4 at 1.0
//   birthday-candles Project Nov 22 (38)\Module 1\Clip_2_birthday_flashback_20261122_121100.mp4 at 2.0
//   snow-ride        Project Nov 4 (28)\Module 1\Clip_6_ride_away_20261104_205307.mp4 at 1.5
//   snow-street      Project Nov 4 (28)\Module 1\Street_location_20261104_200945.png
//   jet-clouds       Project Nov 13 (36)\Module 1\Fighter_jet_sky_20261226_074037.png
// The Screening Room's hero (1600 px: H.264 CRF 22, +faststart, no sound; a WebP poster from 1 s in):
//   hero-jet         Project Nov 13 (36)\Module 1\Fighter_jet_sky_20261226_074037.png (a still)
//   hero-lanterns    Project Nov 22 (38)\Module 2 (39)\Brightest_lantern_20261123_095934.mp4, 7 s, a 16:9 band
//   hero-birthday    Project Nov 11 (33)\Module 1\Flashback_the_stool_20261111_195910.mp4, 8 s
//   hero-night       Project Nov 20 (37)\Module 1\Alley_sprint_20261120_132812.mp4, 4 s
// and each clip again at 960 px for phones and data saving (-small, H.264 CRF 24 to 26 so each stays under 700 KB).

import birthdayCake from './birthday-cake.webp';
import birthdayCandles from './birthday-candles.webp';
import birthdayFans from './birthday-fans.webp';
import birthdayLake from './birthday-lake.webp';
import birthdayToast from './birthday-toast.webp';
import jetClouds from './jet-clouds.webp';
import lanternHands from './lantern-hands.webp';
import lanternRelease from './lantern-release.webp';
import lanternSky from './lantern-sky.webp';
import lanternValley from './lantern-valley.webp';
import nightAlley from './night-alley.webp';
import nightFlyover from './night-flyover.webp';
import nightRooftop from './night-rooftop.webp';
import nightUmbrellas from './night-umbrellas.webp';
import snowRide from './snow-ride.webp';
import snowStreet from './snow-street.webp';

export const STILLS = {
  birthdayCake,
  birthdayCandles,
  birthdayFans,
  birthdayLake,
  birthdayToast,
  jetClouds,
  lanternHands,
  lanternRelease,
  lanternSky,
  lanternValley,
  nightAlley,
  nightFlyover,
  nightRooftop,
  nightUmbrellas,
  snowRide,
  snowStreet,
};

/** Welcome's wall, in the order it is laid: neighbours from different films. */
export const WALL = [
  lanternSky,
  nightAlley,
  birthdayCake,
  snowStreet,
  jetClouds,
  nightUmbrellas,
  lanternRelease,
  birthdayFans,
  nightRooftop,
  lanternHands,
  birthdayCandles,
  snowRide,
  lanternValley,
  birthdayToast,
  nightFlyover,
  birthdayLake,
];

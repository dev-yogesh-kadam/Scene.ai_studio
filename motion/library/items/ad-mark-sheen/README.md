# Mark Sheen

Logo. The mark is the logo picture or, with no logo, the name set as a wordmark, treated as metal. It opens by a clip
from its centre outward while it settles from 1.04 to 1; then ONE sheen crosses it on a diagonal; then it holds still.
Words get a metal gradient clipped to their letters (the sheen is a light band in the same fill); a picture gets a mild
grey or sepia treatment per metal, and the sheen is a brightened copy of the picture masked to a moving band (screen
blend), so only the logo's own pixels catch it.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`; a
  picture or clip gets a quiet scrim behind the mark), `logo` (a logo picture with a see-through ground; default: the
  name in text).
- **Variables:** `name` (up to 32 characters, one line fitted to 80% of the width), `metal` (gold, silver, copper,
  graphite), `angle` (of the sheen), `sheen_at` (never before 0.75 s, when the mark has opened), `ground`, `font`
  (Cormorant Garamond, Playfair Display, Fraunces, Bebas Neue, Montserrat, Archivo Black).
- **Timing:** reveal 0.15-0.95 s, settle to 1.25 s, sheen `sheen_at` + 1.1 s; IN = 2.2 s by default, then a still
  hold. A shorter mount shrinks the whole move to fit. 2.5 to 7 s.
- **Shapes:** 16:9, 9:16, 1:1.
- **Note:** graphite reads best on a light `ground` or a bright plate; gold and silver on dark ones.
- **Use:** `motion_use {"item": "ad-mark-sheen", "slots": {"plate": "end-plate.mp4", "logo": "logo.png"},
  "values": {"metal": "silver"}, "duration": 3.5}`.

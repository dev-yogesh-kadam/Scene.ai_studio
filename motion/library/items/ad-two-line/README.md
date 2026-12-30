# Two Line

Type. A two-line statement: the first line (lighter weight, smaller) rises in its mask; the second (heavy, larger,
in the accent colour if wanted) lands `gap` seconds later with a stronger move (further travel, expo ease). The pair
holds still.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`). A quiet
  scrim sits on the side the words are on: dark under light ink, light under dark ink.
- **Variables:** `first`, `second` (the words), `font_first` (Inter, Montserrat, Space Grotesk, Fraunces, Playfair
  Display), `font_second` (Archivo Black, Bebas Neue, Montserrat, Syne, DM Serif Display), `ink`, `accent`,
  `accent_second` (second line in the accent), `ground`, `align` (left, center), `place` (top, middle, bottom),
  `scrim` (0 to 0.8), `at` (when line one starts), `gap` (the beat before line two).
- **Timing:** IN = `at` + `gap` + 0.8 s (1.4 s by default), then a still hold. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1 (each line wraps inside 80% of the width).
- **Use:** `motion_use {"item": "ad-two-line", "slots": {"plate": "pour.mp4"},
  "values": {"first": "The first cold one of the season", "second": "Clear. Crisp. Now."}, "duration": 3.5}`

# Mark Draw

Logo. A mark given as SVG path data is drawn as one line (its `stroke-dashoffset` on a `pathLength="1"` path), then,
with `fill_after`, its fill rises inside the drawn line (a clip from the bottom, never a fade), then the optional name
rises under the mark in a mask. After that everything holds still.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`; a
  picture or clip gets a quiet scrim behind the mark).
- **Variables:** `mark` (SVG path data as plain text, up to 2000 characters: only path letters, numbers, spaces,
  commas, dots and signs; anything else falls back to the studio's own mark, a disc with a leaf cut out), `viewbox`
  (four numbers, e.g. "0 0 100 100"; a bad one falls back to that), `stroke` (line width as % of the mark's size),
  `ink` (the line and the name), `accent` (the fill), `ground`, `fill_after`, `name` (blank hides it), `font`
  (Montserrat, Inter, Space Grotesk, Fraunces, Cormorant Garamond, Syne), `draw_at`, `draw_seconds`.
- **Timing:** IN = `draw_at` + `draw_seconds` + 0.55 s (fill) + 0.45 s (name): 2.8 s by default; then a still hold.
  A shorter mount shrinks the whole move to fit. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1. The mark sits in a 40 cqmin square (kept in its own proportions).
- **Getting path data:** from the brand's SVG logo, the `d` of its paths joined with spaces (one colour, nonzero
  fill). A path with several parts draws them all at once or one after another, depending on the browser's dashing.
- **Use:** `motion_use {"item": "ad-mark-draw", "slots": {"plate": "end-plate.mp4"},
  "values": {"mark": "M10 90L50 10L90 90Z", "viewbox": "0 0 100 100", "name": "AUREL"}, "duration": 4}`.

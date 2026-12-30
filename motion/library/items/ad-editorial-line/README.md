# Editorial Line

Type. One line of words in a serif arrives with its tracking closing from wide (0.45em) to set (0.02em) while each
word rises in its own mask. An optional kicker rises above it first, and a thin rule draws to the line's width under
it. Then it lands and holds; nothing drifts after.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`). A quiet
  scrim sits on the side the words are on: dark under light ink, light under dark ink.
- **Variables:** `line` (the words), `kicker` (small caps above; empty hides it), `font` (Cormorant Garamond, Playfair
  Display, Fraunces, DM Serif Display, Inter), `ink`, `accent` (the rule), `ground`, `place` (top, middle, bottom),
  `align` (left, center), `rule` (on/off), `scrim` (0 to 0.8), `at` (when the words start), `seconds` (length of the
  move).
- **Timing:** IN = `at` + `seconds` (2.1 s by default), then a still hold. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1 (the line wraps inside 80% of the width; in 9:16 a long line takes two or three rows).
  The rows are set once, balanced, at the final tracking and never change while the tracking closes; when a row would
  not fit at 0.45em the opening tracking is narrowed for every row.
- **Use:** `motion_use {"item": "ad-editorial-line", "slots": {"plate": "closing-shot.mp4"},
  "values": {"line": "Made slowly, worn for years", "kicker": "Since 1962", "place": "bottom"}, "duration": 4}`

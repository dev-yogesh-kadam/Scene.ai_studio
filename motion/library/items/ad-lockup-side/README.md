# Lockup Side

The product on one side, its words on the other: a small kicker, a thin accent rule that draws, the name, the line
and an optional small legal line. In a frame taller than wide (9:16) a container query on `#root`
(`@container (aspect-ratio < 1)`) puts the product above and the words below, centred. The product settles in
(scale 1.04 to 1, rising a little), the words rise in line masks one after another; then everything holds still.

- **Slots:** `plate` (the film's shot, full bleed; default: a plain studio ground in `ground`), `product` (a cut-out
  picture; default: a plain carton drawn in the page), `logo` (optional small picture above the kicker; empty = none,
  arrives by a mask wipe).
- **Variables:** `kicker`, `name`, `line`, `legal` (each empty hides it, except `name`), `side` (left, right: where the
  product stands), `font` (Playfair Display, Fraunces, DM Serif Display, Inter, Montserrat, Space Grotesk), `ink`,
  `accent` (the rule and the drawn product), `ground` (default plate and the scrim on the words' side), `at`.
- **Timing:** IN = `at` + 1.65 s (1.85 s by default): settle 1.2 s, logo +0.2, kicker +0.3, rule +0.45, name +0.6,
  line +0.85, legal +1.05; then a still hold. 3 to 8 s.
- **Shapes:** 16:9 and 1:1 side by side (product 44% of the width), 9:16 stacked. Name 7.2 cqmin, line 4.2, kicker
  3.8, legal 3 cqmin.
- **Use:** `motion_use {"item": "ad-lockup-side", "slots": {"plate": "end-plate.mp4", "product": "bottle.png"},
  "values": {"side": "right", "legal": "Contains caffeine."}, "duration": 4}`.

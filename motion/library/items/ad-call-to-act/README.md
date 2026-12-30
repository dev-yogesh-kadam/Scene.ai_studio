# Call To Act

The closing ask of an ad: a button shape with words around it. The words above rise in, the button's outline draws
(an SVG rounded rect with `pathLength` and `stroke-dashoffset`), its fill floods from the left, the label rises in,
the plain words under it follow, then ONE soft press (scale 0.97 and back) and everything holds still.

- **Slots:** `plate` (the film's shot, full bleed; default: a plain studio ground in `ground`), `logo` (optional small
  picture above the words; empty = none; arrives by a mask wipe).
- **Variables:** `action` (order, visit, call, book, shop, download: "Order now", "Visit us", "Call now", "Book now",
  "Shop now", "Get the app"), `label` (overrides the action's words), `line` (words above the button), `detail` (plain
  words under it: a site name, a phone number, a handle; a link's `https://` is dropped), `shape` (pill, rounded,
  square), `font` (Inter, Montserrat, Space Grotesk, Archivo Black, Syne, Fraunces), `accent` (the button),
  `label_ink` (the button's words), `ink` (the other words), `ground`, `at`.
- **Timing:** IN = `at` + 2.4 s (2.6 s by default): logo +0, line +0.15, outline +0.45 (0.75 s), flood +1.0, label
  +1.25, detail +1.45, press +2.0 to +2.38; then a still hold. 3 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1. Button 14 cqmin high, label 6 cqmin (smaller only for a long label), line 6.4, detail 4.
- **Use:** `motion_use {"item": "ad-call-to-act", "slots": {"plate": "end-plate.mp4", "logo": "logo.png"},
  "values": {"action": "call", "detail": "98200 12345", "shape": "rounded"}, "duration": 4}`.

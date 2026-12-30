# Lockup Hero

The end card of an ad: the product with its name and line. In `stack` the product stands large in the upper part and
the name and line sit centred under it; in `over` the product fills the frame and the words sit over the lower third
on a quiet scrim. The product settles in (scale 1.04 to 1, rising a little), an optional logo arrives by a mask wipe,
the name rises in a line mask and the line follows; then everything holds still.

- **Slots:** `plate` (the film's shot, full bleed; default: a plain studio ground in `ground` with a floor line),
  `product` (a cut-out picture with a see-through ground; default: a plain bottle drawn in the page),
  `logo` (optional, a small picture above the name; empty = no logo).
- **Variables:** `name`, `line` (empty hides it), `layout` (stack, over), `font` (Fraunces, Playfair Display,
  DM Serif Display, Cormorant Garamond, Inter, Montserrat), `ink` (the words), `accent` (the drawn product's cap and
  label band), `ground` (the default plate and the scrim behind the words), `at` (when the move starts).
- **Timing:** IN = `at` + 1.45 s (1.65 s by default): product settle 1.2 s, logo wipe at +0.3, name at +0.45,
  line at +0.75; then a still hold. 3 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1 (name 9 cqmin, 10 in over; line 4.4 cqmin; words wrap inside 80 cqw).
- **Use:** `motion_use {"item": "ad-lockup-hero", "slots": {"plate": "end-plate.mp4", "product": "bottle.png",
  "logo": "logo.png"}, "values": {"layout": "over", "name": "Aurel Cold Brew"}, "duration": 4}`.

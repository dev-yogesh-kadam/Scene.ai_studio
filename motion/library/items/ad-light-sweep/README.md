# Light Sweep

Product reveal. The product stands underexposed on the film's own plate; one band of light crosses its shape (only
the product's pixels catch it), the key light comes up, and the product settles by a few percent and holds still.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`),
  `product` (a cut-out picture with a see-through ground; default: a plain bottle).
- **Variables:** `light` (the band's colour), `ground`, `place` (center, left, right: leave room for words),
  `size` (product height, % of the frame), `angle`, `dark` (how dark before the light), `sweep_at`, `sweep_seconds`,
  `shadow`.
- **Timing:** IN = `sweep_at` + `sweep_seconds` + 0.3 s (2.1 s by default), then a still hold. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1.
- **Use:** `motion_use {"item": "ad-light-sweep", "slots": {"plate": "end-plate.mp4", "product": "bottle.png"},
  "values": {"place": "left"}, "duration": 4}`; a lockup's words go over it with `ad-lockup-side`.

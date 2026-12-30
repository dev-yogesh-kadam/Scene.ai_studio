# Silhouette Reveal

Product reveal. The product starts as a pure dark silhouette (`brightness(0)`) against a backlit plate (a soft pool of
the `light` colour behind it, there from the first frame). A thin rim of light appears around its edge (a
`drop-shadow` in the `light` colour), then the front light rises and the product's own colours come up while it
settles from 1.03 to 1; then it holds still, the rim softened.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground` with a
  floor), `product` (a cut-out picture with a see-through ground; default: a plain jar).
- **Variables:** `light` (backlight and rim colour), `ground`, `place` (center, left, right: leave room for words),
  `size` (product height, % of the frame), `dark_seconds` (how long it stays a plain silhouette), `reveal_at` (when
  the front light starts; never before the rim has landed), `reveal_seconds`, `rim` (off: straight from silhouette to
  lit).
- **Timing:** silhouette to `dark_seconds`, rim over 0.6 s, front light from `reveal_at` over `reveal_seconds`;
  IN = `reveal_at` + `reveal_seconds` + 0.2 s (2.8 s by default), then a still hold. A shorter mount shrinks the whole
  move to fit. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1.
- **Note:** the silhouette reads best on a mid or light ground or a bright plate; on a very dark plate keep `rim` on.
- **Use:** `motion_use {"item": "ad-silhouette-reveal", "slots": {"plate": "studio.mp4", "product": "perfume.png"},
  "values": {"place": "right", "light": "#ffe1b0"}, "duration": 4}`; words go beside it with `ad-lockup-side`.

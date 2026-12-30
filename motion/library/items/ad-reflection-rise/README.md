# Reflection Rise

Product reveal. The product rises up through a floor line onto a glossy surface; under the line its mirror image (a
flipped copy, faded by a gradient mask and a little blurred) comes down in step. It lifts 2.5% past its mark, lands
with a short settle and holds still. The floor is a quiet line and gradient in the `ground` colour, not a glow.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`; the
  floor surface lies over the plate's lower part), `product` (a cut-out picture with a see-through ground; default: a
  plain bottle; a clip gets no reflection).
- **Variables:** `ground` (ground and floor), `floor` (height of the floor line, % of the frame from the bottom),
  `place` (center, left, right: leave room for words), `size` (product height, % of the frame; capped so its top
  stays in the action-safe box), `rise_at`, `rise_seconds`, `reflection` (0 to 0.6; 0 hides the mirror).
- **Timing:** IN = `rise_at` + `rise_seconds` + 0.35 s settle (1.95 s by default), then a still hold. A shorter mount
  shrinks the whole move to fit. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1.
- **Use:** `motion_use {"item": "ad-reflection-rise", "slots": {"plate": "studio.mp4", "product": "watch.png"},
  "values": {"place": "left", "ground": "#1f2226", "reflection": 0.3}, "duration": 4}`.

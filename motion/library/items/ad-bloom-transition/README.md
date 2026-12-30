# Bloom Transition

Transition. Warm light carries one shot into the next: the `from` shot over-exposes (brightness up, a warm wash
rising) while a soft warm light grows from one point; at the middle the frame is near warm white; then the `to` shot
comes out of the bloom, its exposure coming down to normal, and holds. Motivated light: soft, warm, no flare rings.

- **Slots:** `from`, `to` (each a picture or a clip of the film, full bleed; defaults: two plain grounds in different
  hues with a horizon line, so a still mid-move shows both). A `to` clip plays from the mount's start, so give it a
  clip whose first second can sit under the bloom.
- **Variables:** `warmth` (the light's colour), `x`, `y` (where the light starts, % of the frame), `at` (when the
  bloom starts), `seconds` (length of the bloom, 0.6 to 2.5).
- **Timing:** IN = `at` + `seconds` (1.6 s by default; the peak at `at` + `seconds`/2), then a still hold on `to`.
  1 to 4 s.
- **Shapes:** 16:9, 9:16, 1:1.
- **Use:** `motion_use {"item": "ad-bloom-transition", "slots": {"from": "shot-3.mp4", "to": "shot-4.mp4"},
  "values": {"x": 70, "y": 30}, "duration": 2}`; set `x`, `y` on the shot's own light source (a window, a lamp, the sun).

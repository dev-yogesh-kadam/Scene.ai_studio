# Liquid Wipe

Transition. The `to` shot is revealed behind a wavy, liquid edge that rises (or crosses) the frame; the wave's shape
changes as it moves and swells mid-way. A second edge a little ahead, in the `accent` colour, gives the liquid a lip.
It ends with `to` fully shown and still.

- **Slots:** `from`, `to` (each a picture or a clip of the film, full bleed; defaults: two plain grounds in different
  hues with a horizon line, so a still mid-move shows both). A `to` clip plays from the mount's start.
- **Variables:** `direction` (up, left, right: the way the liquid moves), `accent` (the lip), `lip` (on/off), `waves`
  (2 to 6 across the edge), `at` (when the wipe starts), `seconds` (0.5 to 2.5).
- **How:** 15 polygons of 64 edge points each, from a fixed sine sum; the clip-path string is tweened from each to the
  next in short even steps whose spacing follows a sine in-out curve. Deterministic, seek-safe.
- **Timing:** IN = `at` + `seconds` (1.5 s by default), then a still hold on `to`. 1 to 4 s.
- **Shapes:** 16:9, 9:16, 1:1 (the wave height is a % of the travel axis).
- **Use:** `motion_use {"item": "ad-liquid-wipe", "slots": {"from": "glass.mp4", "to": "pour.mp4"},
  "values": {"direction": "up", "accent": "#f6e7c8"}, "duration": 2}`; a drinks cut from glass to pour.

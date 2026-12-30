# Match Wipe

Transition. One straight edge travels across the frame in `direction` and reveals the `to` shot behind it. The edge
turns while it travels (from `angle` - 6 to `angle` + 6 degrees) and can carry a thin line in the `accent` colour. The
`to` shot pushes in from about 3.5% back along the travel and lands still; the `from` shot moves on a little the same
way. Line the edge up with a shape that crosses both shots (a door frame, a pole, a horizon) for a match cut.

- **Slots:** `from`, `to` (each a picture or a clip of the film, full bleed; defaults: two plain grounds in different
  hues with a horizon line, so a still mid-move shows both). A `to` clip plays from the mount's start.
- **Variables:** `direction` (left, right, up, down: the way the edge travels), `angle` (-30 to 30), `accent`, `line`
  (on/off), `at` (when the wipe starts), `seconds` (0.4 to 2).
- **How:** a clip-path polygon on the `to` layer whose points are calc()s of two custom properties (`--amw-p` where
  the edge is, `--amw-a` its angle, read through CSS `tan()`); the timeline tweens only those two numbers.
- **Timing:** IN = `at` + `seconds` (1.2 s by default), then a still hold on `to`. 1 to 4 s.
- **Shapes:** 16:9, 9:16, 1:1 (the off-frame margin is worked out per axis, so a tilted edge starts and ends fully out).
- **Use:** `motion_use {"item": "ad-match-wipe", "slots": {"from": "shot-2.mp4", "to": "shot-3.mp4"},
  "values": {"direction": "right", "angle": -10}, "duration": 1.5}`

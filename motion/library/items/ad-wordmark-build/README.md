# Wordmark Build

Logo. The name is built from its own letters: each letter first rises as its own outline (in `accent`, see-through)
inside its own box, then a filled copy of the same letter rises inside that outline from the bottom, letter by letter.
Then an optional line rises under the name in a mask. An optional logo picture stands above the name and arrives by a
wipe from the bottom (never a fade). After the build everything holds still.

- **Slots:** `plate` (a shot or a picture of the film, full bleed; default: a plain studio ground in `ground`; a
  picture or clip gets a quiet scrim behind the words), `logo` (a logo picture with a see-through ground; empty by
  default, then only the name is built).
- **Variables:** `name` (the wordmark, up to 40 characters; words stay whole and wrap in 9:16), `line` (blank hides
  it), `font` (Fraunces, Playfair Display, DM Serif Display, Bebas Neue, Montserrat, Syne), `ink` (the filled letters
  and the line), `accent` (the outline), `ground`, `case` (as typed, upper), `stagger` (time between letters; capped
  so all letters start within 1.6 s), `at` (when the build starts).
- **Timing:** IN = `at` (+0.35 s with a logo) + (letters - 1) x `stagger` + 0.95 s, +0.45 s with a line (1.9 s for
  "AUREL" with its line), then a still hold. A shorter mount shrinks the whole build to fit. 2.5 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1. The name is sized so its longest word fits 80% of the width.
- **Note:** names in scripts that join letters (Devanagari and the like) are built word by word, never split.
- **Use:** `motion_use {"item": "ad-wordmark-build", "slots": {"plate": "end-plate.mp4", "logo": "logo.png"},
  "values": {"name": "Aurel", "line": "Since 1998", "font": "Playfair Display"}, "duration": 4}`.

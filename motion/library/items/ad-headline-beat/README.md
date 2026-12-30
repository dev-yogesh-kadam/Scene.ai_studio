# Headline Beat

A headline that lands word by word on the beat. Each word cuts on (it is there at once, no fade) with a short 0.12 s
settle from scale 1.08. The words wrap centred and large; the size comes from the word count and the longest word in
cqmin, so the headline fits a 9:16 frame too. The last word can take the accent colour. After the last word
everything holds still.

- **Slots:** `plate` (the film's shot, full bleed, under a quiet scrim in `ground` shaped by `place`; default: a plain
  ground).
- **Variables:** `words` (the headline, up to 14 words), `beat` (seconds between words), `beats` (optional word times
  in seconds from the mount's start, "0.3, 0.8, 1.2"; used only when every entry is a number >= 0 and each is later
  than the one before; they win over `at` and `beat`; words past the list keep `beat` from the last time),
  `accent_last`, `case` (as typed, upper), `place` (top, middle, bottom), `font` (Archivo Black, Bebas Neue,
  Montserrat, Inter, Syne, Playfair Display), `ink`, `accent` (the last word), `ground`, `at` (the first word; 0 = on
  frame 0).
- **Timing:** IN = the last word's time + 0.12 s (1.32 s for the default four words at 0.4 s); then a still hold.
  A mount shorter than IN shrinks every beat to fit. 2 to 8 s.
- **Shapes:** 16:9, 9:16, 1:1. Size 20 cqmin for 1-2 words down to 9 for 10+, capped by the longest word, never
  under 6 cqmin.
- **Use:** `motion_use {"item": "ad-headline-beat", "slots": {"plate": "pour.mp4"}, "values": {"words": "Made slow.
  Poured fast.", "beats": "0.2, 0.6, 1.1, 1.5", "case": "upper"}, "duration": 3}`.

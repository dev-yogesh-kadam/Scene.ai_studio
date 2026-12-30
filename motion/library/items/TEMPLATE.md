# The studio's own library items

Each folder here is one item: `<name>.html`, `registry-item.json` and this `README.md` shape. The library
(`backend/scene/library.py`) reads them beside HyperFrames' registry; `scripts/test_motion_library.py` tests each one
and writes how it did in `motion/library/index.json`; `python scripts/fetch_motion_library.py --only own --write-lock`
pins every file's SHA-256 in `motion/library.lock.json` (a file that differs from its pin is not approved).
`README.md` and `TEMPLATE.md` never go into a render.

## The page

- A mountable sub-composition: `<html data-composition-id data-composition-duration data-composition-variables>`, the
  markup inside `<template>`, `#root` filling the host box (`position: absolute; inset: 0; container-type: size`),
  every size in `cqw`, `cqh` or `cqmin`, so one page works at 16:9, 9:16 and 1:1.
- One paused GSAP timeline registered under the literal id (`window.__timelines["<name>"]`). Nothing random, no
  timers, nothing fetched. Fixed IN, a still HOLD, an OUT only when a variable asks; a mount shorter than IN shrinks
  the move to fit.
- Words, colours, media and timing are variables (`getVariables()`), media by `data-slot` (a picture or a clip of the
  film; a plain default drawn in the page when the slot is empty). A font is an enum of the studio's families, each
  option named in the page's CSS so the render has it.
- Reads at 360 px wide: key words at least 5 cqmin, nothing under 2.8 cqmin. Inside the 90% action-safe box.
- Never another company's look, never a web font from outside, never a logo that only fades in, never a dark ground
  with glows for no reason, nothing that drifts after it lands.

## registry-item.json

`name`, `type` (`hyperframes:component`), `title`, `description` (one line the agent reads), `tags`, `duration`,
`license`, `variables`, `files`, and for finding:

| Field | What |
|---|---|
| `families` | product reveal, logo, lockup, type, transition |
| `fits` | subjects: drinks, food, beauty, tech, fashion, finance, events... |
| `needs` | a product picture, a logo, a video plate, words |
| `seconds` | [shortest, longest] it reads well at |
| `shapes` | the frames it was tested in: 16:9, 9:16, 1:1 |

`cost` (render seconds a second of film) is written by the test, in the index.

## README.md

One per item: what it does, its slots, its variables (and what each is for), its timing, the shapes, and a mount
example for motion_use.

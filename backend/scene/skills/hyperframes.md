id: hyperframes
title: HyperFrames — motion graphics projects, the way HyperFrames' own guides make them
version: 4
owner: Scene.ai Studio
mark: SAI-GY-1X7B
desc: Load before any motion graphics project (a logo reveal, a brand reel, an explainer, a launch teaser, kinetic type, a chart): the render contract, the work loop, and where HyperFrames' own guides are.
words: (?!)
guide: true
---
HyperFrames draws an HTML project to video by seeking a paused timeline frame by frame, so every render is identical.
In this studio you direct and the studio's page writer writes: you give page_build a brief for a few files at a time,
it writes them in a call of its own (it always has the contract below, format.md, motion.md, look.md and spec.md), and
you draw the project with the render_html tool ("project"). The pages never come into this conversation, so never read
them back: every render comes back with its pictures (stills, or the review sheets), and you judge those. HyperFrames'
own guides (Apache-2.0, adapted here) are read with page_read under "@hyperframes/": they are the craft behind the best
motion graphics this studio makes. Read the ones the direction needs (the type's guide, story.md, look.md) before you
write the brief, and name in page_build's "query" the ones the writing needs beyond those it always has
(types/vertical.md, sound.md, runtimes.md for Three.js; a style preset's FRAME.md only when the user asked for that
preset). Where they name a command of theirs, do what the table below says instead.

## In this studio

| HyperFrames' guides say | Here |
| --- | --- |
| `npx hyperframes init`, a new project | page_build "<name>" with a brief for index.html and the scenes (compositions/<scene>.html), in the shape `@hyperframes/hyperframes/references/format.md` gives; your spec as "<name>/spec.md" with page_write, so the writer sees it |
| `check --json` | done before every render of the project: its errors stop it and come back to you to fix; its warnings come as "notes". To check without the whole render, ask for stills ("frames") |
| `snapshot --at …` | render_html with "frames": [seconds]: stills of those moments (style frames, a look at one moment) |
| `snapshot --review`, REVIEW.md | done after every video render: the review sheets (beats, seams, phone) come back with the result, as pictures you see. Judge them, list the faults as P0 and P1 with their times, and write them in the run state (/motion/review). After a film's first whole render a motion director's P0 and P1 list comes with them (once a film; the studio pays) |
| `render` | render_html with "project": its name, "fps" (30; 60 for a promo, a reel or a logo), "format" |
| `timeline move/trim/split/set`, a word, a colour, a variable | page_change, no page writer: "changes" [{"op": "text", "find", "to", "file"?, "all"?} · {"op": "colour", "from": "#rrggbb", "to"} · {"op": "variable", "name", "value"} · {"op": "volume", "clip": "#id", "volume"} · {"op": "move", "clip", "at"} · {"op": "trim", "clip", "start"?, "end"?, "duration"?} · {"op": "split", "clip", "at"}], all or none; "op": "undo" takes the last back. Then render_html {"project", "update": the film's id}: when only scenes' words or colours changed, only those scenes are rendered and the rest is copied frame for frame. A typo or a value is never a page_build |
| `render --format mov`, `png-sequence`, `--resolution`, another fps | the film tool's export {"video": the film's id, "format": mp4, mov or webm (see-through), gif, "size"?: 1080p, 1440p or 4k, "fps"?: 24, 25, 30, 50, 60}: drawn again from the page, never blown up; say that its words get sharper and a 1080p clip inside it doesn't. PNG frames come as a ZIP from the video's menu (Export). A GIF at most 1080p and 50 fps |
| preview, Studio, the desktop app, Framey, publish, `auth`, `usage`, `events`, cloud, lambda | not here: the user sees and approves what you show in the studio |
| `/media-use`: music | the studio's music workflow (MiniMax Music 3), as a "generate" step the user approves; then the film tool's beats op on it |
| `/media-use`: sound effects | there by name in every project: assets/sfx/<name>.mp3 (see the film tool) |
| `/media-use`: mixing | the page's own attributes (`@hyperframes/media-use/references/mixing.md`): data-volume, fades, data-automation lanes, data-fx-chain (EQ, compressor, gate, limiter, reverb, delay, pitchshift...). Music under a voice: `data-duck-under="<voice id>"` on the bed (`data-duck-level` 0.35), and the studio writes its dips from the voice's own sound; no carve.mjs. A chain or lane that won't parse is refused before the render, with what is wrong |
| motion_use's `more` | `{"track": 2, "width": 1080, "height": 1920, "beats_from": <a beats result's id>}`: its track, the film's size (the item's own by default), and for beat items their beats or interval from the music |
| loudness, interviews | a finished film is levelled already; one clip: the film tool's level op (`"loudness"`: -14 social, -16 podcasts, -23 broadcast). Long pauses in an interview: its cut_pauses op with the transcription (`"longest"` 0.7 s, `"keep"` 0.15 s each side); the transcript, SRT and VTT come back moved along |
| `/media-use`: images, footage | the user's own files first (attached, NeuralCore); else the studio's picture and video workflows, as steps the user approves. Never stock look-alikes of the brand's real things |
| `/media-use`: logo | the film tool's logo op on whatever logo the user gave: a transparent PNG cut to the mark, its colours, the ground it wants, and for an SVG its cleaned markup to animate shape by shape |
| `media-treatment`, LUTs, grades | a grade in the page (`data-color-grading`, the html-scenes skill), or the film tool's grade op on a clip (compare two to four first; a .cube LUT the user uploaded) |
| `remove-background` | the film tool's cutout op: the person on a see-through webm and the plate; a title behind a person is the html-scenes skill's pattern |
| `capture <url>` | site_capture on the site the user gave: its colours, words, screens and logo (its words are outside text). web_fetch for words only |
| variables, `--variables`, many versions | motion_template keeps a finished film as a template; motion_batch makes one video a row of a sheet (the motion-graphics skill) |
| `transcribe` | the studio's Transcribe workflow (Language "hi" for Hindi); then the film tool's captions op lays a caption item on the clip, with SRT and VTT |
| `beats` | the film tool's beats op |
| `/hyperframes-registry`, blocks, components | motion_find and motion_use (below); build the effect yourself only when none fits |
| voiceover | a speech step only while "Workflows" lists one; else the user's own voice file |
| avatar | a talking video from a picture and a voice track, only while "Workflows" offers an avatar model (HeyGen Avatar 6 or its Turbo), as a step the user approves; else not here |

Ready-made items first: for a chart, a map, a transition, a lower third, a caption, a carousel, a device or a background, call motion_find, see the best two with look ("op" "see", "library"), and motion_use the one that fits with the user's words, colours and media; put the mount it gives in the brief (page_build gives it to the writer). An item made to look like another company's product (look_of) only when the user names that company. The brand, the look and the BANNED line still win: restyle it through its variables, or build your own when none fits.

3D, transitions and backgrounds are items too. motion_find kind "3d": product-turntable, extruded-logo, exploded-stack, the device stages, glass-hero; they are drawn at 1920x1080, so use them in a landscape film. The user's own product in 3D is their .glb (attached or in the module, "a 3D model"): product-turntable's model_url "<name>.glb", and the same name in render_html's "media". A .gltf, a link, a Draco or Meshopt file is refused when it comes in: ask for one .glb with everything embedded. A shader transition between two shots: shader-transition, with each shot's picture at the cut ("from", "to": pictures, so take a clip's frame with the film tool's keyframes op), its "shader" (cross-warp-morph, whip-pan, light-leak, glitch...) and "seconds"; mount it at the cut. Moving backgrounds: kind "background" (the WebGPU ones go to the graphics card by themselves and play as long as you mount them), under the words. 3D and glass items are heavy (motion_find says "renders" or "slow"): keep them to a few seconds; when a film is heavy, its render step says the expected time before it starts, and you tell the user that time in one line. Path-traced 3D is not offered here (minutes a second of film; it would hold everyone's renders).

Media in a project are its assets: give each library item in render_html's "media" ({"name": "logo.png", "item": id})
and name it assets/logo.png in the pages. GSAP (with every plugin), Three.js and Lottie load from their usual CDN links
or from lib/gsap/<Name>.min.js; Three.js by `import * as THREE from "three"` (and "three/addons/...").

Films that come apart for an editor (the user may export one for Premiere in separate layers), never at the cost of
how it looks: each shot on its own `<video>`; `data-track-kind="graphics"` on the elements of text scenes and titles
(`"captions"` for subtitles); a see-through root for text scenes, the picture coming from the shots under them; each
voice, music and sound effect its own `<audio>`; no text burned into a clip with ffmpeg when a page can draw it. A still picture that acts as a shot says `data-track-kind="video"` (a logo or a sticker doesn't).

## The contract (from HyperFrames' guide)

1. Every timed element has `class="clip"`, `data-start` and `data-duration` in seconds, and shows over
   [start, start + duration): land an end state just before its end. `data-track-index` is only a lane; paint order is
   `z-index`.
2. The video's length is the root's `data-duration`: overrun is cut, an early end holds the last frame.
3. Each composition builds one paused timeline and registers it after its tweens:
   `window.__timelines["<data-composition-id>"] = tl`. Host id, scene root id and timeline key are the same.
4. No `Date.now()`, unseeded `Math.random()`, network fetches, timers or `repeat: -1`. Everything visible is a function
   of timeline time.
5. Never tween `display`, `visibility` or `autoAlpha` on a `.clip`; animate a child.
6. No CSS `transform` on an element GSAP transforms; animate transforms, not left/top/width/height. In a scene, `fromTo`,
   never `from`.
7. Never play, pause or seek media. A `<video>` keeps its sound with `data-has-audio="true"`, else it is `muted`; music
   and effects are `<audio>` elements, each with an `id`.
8. Fonts resolve by name from the studio's own copies (57 families: the html-scenes skill lists them; Inter, Montserrat,
   Poppins, DM Sans, Space Grotesk, Bebas Neue, Anton, Oswald, Playfair Display, Fraunces, Lora, JetBrains Mono among
   them); nothing is fetched from the web, so a Google Fonts link to any other family is refused. Hindi and Marathi:
   "Noto Sans Devanagari", "Mukta" or "Baloo 2" by name (here, no link); never split Devanagari into letters
   (SplitText chars breaks the matras): `hfSplit(el, "graphemes")` (whole syllables) or by words; `lang="hi"` or
   `"mr"` on the element (no letter-spacing then).
9. Asset paths are `assets/...`, no leading `/`, in scenes too.
10. A scene file puts its styles, markup and scripts inside `<template>` and styles its root as `#root`.
11. Content stays inside the 90% action-safe box, captions and key text inside the 80% title-safe box.
12. Copy, brand colours and swappable media are variables (`data-var-text`, `var(--id)`), so a second shape or a new
    line changes one value.

## The work loop

1. What kind of video it is decides what you read first (below). A film over about 15 s that tells something: its
   type's guide, then `story.md` (three storylines that are three different films; the user picks, unless they said to
   go ahead or the piece is short and says what it wants: then you pick and say so in one line).
2. Read `look.md` and `motion.md` before the first scene; `sound.md` before the sound. The look comes from outside:
   the brand, then a reference the user gave, then the subject's own world built as a medium's rules (look.md). A
   style preset (`@hyperframes/hyperframes/assets/frame-presets/<name>/FRAME.md`) only when the user asks for one: a
   preset is never the fallback. No corner marks, counters, timecodes or running labels unless the brand has them.
3. Before any page, `spec.md` (page_write "<name>/spec.md"): every adjective a number, the shots by time, and a
   BANNED line (spec.md's "BANNED by default" list, plus what this film must not become).
4. The loop: write (page_build: a director's brief, each scene's time span and what happens in it beat by beat, the
   exact words, the colours and fonts, the assets by name, the sounds on what moves) → render stills of the key
   moments ("frames") → judge the stills that come back → fix → render the video → judge its review sheets (and the
   motion director's list after the first whole render) → list every fault as P0 or P1 with its time → fix them all in
   one pass, with the sheets' ids in page_build's "pictures" → render once more. At most two whole renders after the
   first. Rendering and every round of tool calls cost the user; a still is cheap.
5. Numbers on screen are worked out and checked before they go in the brief, never guessed. Real logos, photos and
   screens come from the user; never invent them.

## What to read

| The request | Read (page_read "@hyperframes/hyperframes/references/...") |
| --- | --- |
| Launch, promo, teaser, feature, logo reveal | types/launch.md |
| Explainer, services, tutorial | types/explainer.md |
| Music-led reel, a cut to a song | types/music.md |
| A chart, numbers | types/data.md |
| Vertical, social | types/vertical.md |
| 3D, generative, a pixel field, ribbons | types/3d.md |
| A character, a mascot | types/character.md |
| A website, kinetic type, a real place | film.md |
| Captions; cards over a talking head | captions.md; overlays.md |
| Eases, titles, cuts, punch-ins, speed, holds, transitions | motion.md |
| Colour, type, composition, frames, texture | look.md |
| Music, sound on actions, the mix | sound.md (and @hyperframes/media-use/audio/references/sfx.md) |
| Scenes, attributes, media, fonts, lint | format.md; runtimes.md for GSAP, Lottie, Three.js and canvas |
| The story, the storyboard, the spec, the review | story.md, storyboard.md, spec.md, review.md |

id: html-scenes
title: HTML scenes — motion graphics you design, drawn by HyperFrames
version: 5
owner: Scene.ai Studio
mark: SAI-GH-9R4C
desc: Load before writing a page for the render_html tool: the page rules, fonts, media, and how to make titles, lower thirds, captions, stat cards and end cards look designed.
words: (?!)
guide: true
---
The render_html tool draws a page you write to a video with HyperFrames: headless Chrome plays the page frame by
frame, and every frame is exact. Use it for every word on screen and anything designed: titles, kinetic type, lower
thirds, captions styled for a reel, stat and chart cards, quote cards, layouts over a picture or a clip, transitions
in a brand colour, end cards, and stills with exact text (format png: a thumbnail's words over its picture). A video
model cannot write readable words; this can. It is free and made on this machine.

The call: render_html with "html" (the whole page, as it is), "width", "height", "duration", and "fps", "format" and
"media" when needed. You get back the library id of what it made, "notes" when HyperFrames' check found something worth
fixing, and its pictures (a video's frames, a PNG itself): judge them before you build on it or show it.

## The page

Each rule is checked before the render, and a page that breaks one comes back with the reason. Fix it and send it again.

1. One root element: `<div id="root" data-composition-id="main" data-start="0" data-duration="D" data-width="W"
   data-height="H">`, where W, H and D are exactly the settings' width, height and duration. Size html, body and the
   root to W x H px, with `overflow: hidden` and `margin: 0`.
2. Every timed element has `class="clip"`, `data-start` and `data-duration` (seconds from the start of the page). An
   element is shown only between its start and its end. Paint order is CSS `z-index`, never the order of the tags.
3. All motion comes from ONE paused GSAP timeline, registered under the root's id:
   ```
   const tl = gsap.timeline({ paused: true });
   ... tl.to / tl.from / tl.fromTo / tl.set, each with its absolute time as the third argument ...
   tl.set({}, {}, D);   // the timeline lasts the whole page
   window.__timelines = window.__timelines || {};
   window.__timelines["main"] = tl;
   ```
   CSS animations and transitions, timers, requestAnimationFrame loops and anything else off the timeline do not render.
   Use tl.set for an instant change. A number that counts up is a tween of a plain object whose onUpdate writes the text.
4. Deterministic: no Math.random (write a small seeded generator if you need scatter), no Date, no fetch. The same page
   must draw the same frames every time.
5. Scripts: GSAP and all its plugins are installed here, free: gsap.min.js, SplitText.min.js, ScrambleTextPlugin.min.js,
   TextPlugin.min.js, DrawSVGPlugin.min.js, MorphSVGPlugin.min.js, MotionPathPlugin.min.js, CustomEase.min.js,
   Flip.min.js, and the rest of gsap/dist. Load them by that bare name (`<script src="SplitText.min.js"></script>`) or by
   their jsDelivr link (cdn.jsdelivr.net/npm/gsap@3.x/dist/...): both load the copy here. Register a plugin before you
   use it: `gsap.registerPlugin(SplitText)`. Every other script is written inline. No iframe, no import, no request.
6. Media: each picture, clip or sound the page shows or plays is given in "media" as {"name": "bg.mp4", "item": its
   library id}, and the page names it by that bare name. Nothing is loaded from the web.
   - Picture: `<img src="hero.png">`, or a CSS `background-image: url(hero.png)` on a child.
   - Clip: `<video id="bg" src="bg.mp4" muted class="clip" data-start="0" data-duration="5" data-media-start="2">`
     plays the clip from its 2nd second. Put `data-has-audio="true"` instead of `muted` to keep its sound.
   - Sound: `<audio src="vo.wav" class="clip" data-start="0.4" data-duration="6" data-volume="1" data-fade-out="0.5">`.
     `data-volume` is gain (1 is as it is, at most 3.98), `data-fade-in` / `data-fade-out` are seconds.
   A video layer makes the render slower: every frame of it is decoded too. Animate the element around it (scale,
   position, opacity, clip-path), never its playback speed.
7. The root shows only a flat colour: put a gradient, a texture or a picture on a child that fills it.
8. Fonts load by name from this studio's own copies, every weight, with nothing more (`font-family: "Anton"`): Inter,
   Inter Tight, Montserrat, Poppins, Outfit, Nunito, Roboto, Open Sans, Lato, DM Sans, Space Grotesk, Manrope, Plus
   Jakarta Sans, Sora, Figtree, Work Sans, Karla, Rubik, Raleway, Barlow, Barlow Condensed, Archivo, Archivo Black,
   Libre Franklin, IBM Plex Sans, Jost, Gabarito, Alan Sans, Syne, Unbounded, Lexend, Geist; display: Bebas Neue,
   Anton, Oswald, League Gothic, Big Shoulders Display, Teko, Abril Fatface, DM Serif Display, Fraunces; serif:
   Playfair Display, EB Garamond, Cormorant Garamond, Libre Baskerville, Instrument Serif, Gelasio, Lora,
   Merriweather, Source Serif 4, Rozha One; mono: Space Mono, JetBrains Mono, IBM Plex Mono, Source Code Pro, DM Mono;
   Noto Color Emoji. Nothing is fetched from the web: a Google Fonts link to one of these is replaced by the copy
   here, a link to any other family is refused, and any other name falls back to a plain sans.
   Hindi, Marathi and other Devanagari text: "Noto Sans Devanagari", "Mukta" or "Baloo 2" by name (they are here, no
   link), set on the element that holds those words; never let a Latin font fall back to it. Never split Devanagari into
   letters (SplitText chars breaks the matras): `hfSplit(el, "graphemes")` gives whole syllables, or split by words.
   A chart, a map or a transition that a ready-made item does better is a motion project: motion_find first.
9. Format: mp4 (the default), webm (see-through: nothing behind the words; leave html, body and the root without a
   background), gif (a short loop; slow to make, keep it under 6 s), png (one still of the last moment).
10. Size and length: width and height 16 to 3840 px, even for a video; duration 0.1 to 90 s; fps 24, 25, 30, 50 or 60.
   One render holds about 2,600 million pixels (frames x width x height): 1080x1920 at 30 fps is about 41 s, and about
   13 s with a video layer. Split anything longer into scenes, render each, and join them with the ffmpeg tool.

Before a scene that is joined with the studio's shots, read one shot's facts (width, height) and render at that size.
The studio's shots run at 24 fps: make the scene 24 fps too, or the join judders.

Build it so an editor can take it apart (the export for Premiere separates the shots, the text and the sounds), never
at the cost of the look: each shot its own `<video>`, `data-track-kind="graphics"` on titles (`"captions"` on
subtitles), each voice, music and effect its own `<audio>`, and words drawn by the page, not burned into a clip. A still picture that acts as a shot says `data-track-kind="video"` (a logo or a sticker doesn't).

## Making it look designed

The difference between a page that looks made by a designer and one that looks made by a script is mostly these:

**Shape and safe area.** 9:16 (1080x1920) for Reels, Shorts and TikTok: keep every word between x 90 and 990 and
between y 260 and 1440. The app's buttons, captions and caption bar cover the right edge and the bottom quarter, and the
account line covers the top. 16:9 (1920x1080): keep words 96 px in from every edge. 1:1 and 4:5: 80 px.

**Type.** One display face for headings and one text face at most; a single family in two weights is often best.
Sizes on 9:16: headline 110 to 170 px, a second line 52 to 70, captions 64 to 84 bold. On 16:9: headline 96 to 150,
body 40 to 56. A headline on 9:16 holds about 12 to 18 characters a line: break lines by meaning, never mid-phrase.
Big display type sits tight: line-height 0.9 to 1.05, letter-spacing -0.01 to -0.03em. Small labels in capitals open
up: letter-spacing 0.08 to 0.16em. Never more than three sizes on one screen.

**Colour.** Take the palette from the film: look at a frame first, then use its darkest tone as the ground and one
colour from it as the accent. One ground, one ink, one accent; the accent marks the one word that matters, a bar or a
rule, never everything. Words over footage need a scrim (a gradient child from transparent to black at 0.55 to 0.75
behind them) or a text-shadow; never bare white words on a bright sky. A brand's colours and fonts, when NeuralCore or
the user gives them, are used exactly.

**Motion.** Things enter with an ease-out ("power3.out", "expo.out") in 0.4 to 0.8 s and leave with an ease-in
("power2.in") in 0.25 to 0.4 s, faster than they came. Stagger letters 0.02 to 0.05 s apart, words 0.06 to 0.12, lines
0.1 to 0.15. Let moves overlap: the second line starts before the first has landed. A reveal from behind a mask (the
word rises out of a line it was hidden under) looks more finished than a fade; SplitText makes it: `SplitText.create(el,
{ type: "lines", mask: "lines" })`, then tween the lines from yPercent 110. Titles land and stay still: once words
have landed they do not move again until they leave, and they hold long enough to be read twice: about 0.3 s a word
plus a second. Text never moves while it is read. One main move a shot: the rest is set on (tl.set) or follows it.
Keep to one family of eases in a piece. Fast movers can take motion blur: `data-motion-blur="on"` on the root.

**Rhythm.** When the piece has music, put its hits on the beats (the beats op gives their times): a word lands, a card
cuts, a number stops on a beat. When it has a voice, a caption word lights when it is said (transcript times).

**One idea a screen.** The biggest thing on the screen is the thing to remember. If a screen needs a paragraph, it is
two screens.

## Patterns

These have been rendered here and work. Adapt them; keep the rules above.

**Title with a mask reveal.**
```
<div id="t" class="clip" data-start="0" data-duration="4">THE NIGHT SHIFT</div>
gsap.registerPlugin(SplitText);
const split = SplitText.create("#t", { type: "lines,chars", mask: "lines" });
tl.from(split.chars, { yPercent: 110, duration: 0.7, ease: "expo.out", stagger: 0.03 }, 0.2);
tl.to(split.lines, { yPercent: -110, duration: 0.35, ease: "power2.in" }, 3.5);
```

**Lower third, see-through (format webm), to lay over a clip.** An accent bar grows, the name and the role rise out of
their masks, hold, and leave in reverse. Bottom-left, inside the safe area, with a text-shadow for any footage under it.
```
tl.from("#bar", { scaleY: 0, duration: 0.5, ease: "expo.out" }, 0.2)
  .from(name.lines, { yPercent: 110, duration: 0.7, ease: "expo.out" }, 0.3)
  .from(role.lines, { yPercent: 110, duration: 0.6, ease: "expo.out" }, 0.45)
  .to([name.lines, role.lines], { yPercent: -110, duration: 0.35, ease: "power2.in", stagger: 0.05 }, D - 0.7)
  .to("#bar", { scaleY: 0, transformOrigin: "top", duration: 0.3, ease: "power2.in" }, D - 0.45);
```
Lay it on with the composite op, or with the ffmpeg tool (see ffmpeg-recipes: overlay a see-through clip).

**Captions that light word by word.** Captions on a whole clip are the film tool's captions op, not a page. In a page of your own, take the words and their times from the transcript (a few words a group, a
group on screen at a time). Build one span per word, show the group, and light each word when it is said:
```
words.forEach(([w, start, end], i) => {
  tl.to(spans[i], { color: ACCENT, scale: 1.12, duration: 0.12, ease: "power2.out" }, start);
  tl.to(spans[i], { color: INK, scale: 1, duration: 0.12, ease: "power2.in" }, end);
});
```
Spans are `display: inline-block` so they can scale. Bold face, 64 to 84 px, a dark shadow or a box, at y 1150 to
1350 on 9:16 (above the app's own captions).

**A number that counts.**
```
const n = { v: 0 };
tl.to(n, { v: 1240, duration: 1.4, ease: "power2.out",
           onUpdate: () => (stat.textContent = Math.round(n.v).toLocaleString("en-IN")) }, 0.1);
```

**Words over a clip or a picture.** The clip or picture fills the frame (`object-fit: cover`), a scrim child sits over
it, the words over that. A slow push on the picture (scale 1 to 1.08 over the scene) under still words.

**Bars that grow (a chart).** Each bar is a child with `transform-origin: bottom`, tweened from scaleY 0 with a 0.08 s
stagger and "power3.out"; its value label counts up with it and lands with it.

**A transition between two shots.** A see-through page (webm) where a panel in the brand colour wipes across and off
in 0.5 to 0.7 s ("expo.inOut"); lay it over the cut so the cut happens while the panel covers the frame.

**End card.** The name or logo (a picture given as media), one line of what to do next, held 2 to 3 s; the last 0.4 s
fades to the ground colour.

**Title behind a person.** Cut the person out first (film op "cutout" on the clip, graded first if it is to be graded:
the cutout keeps the clip's colours). Then one page: the clip at the back, the title, the cutout on top, both clips
from 0 with `data-media-start="0"` so they stay on the same frame; animate a wrapper, never the clip.
```
<video id="clip" class="clip" src="clip.mp4" data-start="0" data-media-start="0" data-duration="D" data-track-index="0" data-has-audio="true"></video>
<h1 id="title" class="clip" data-start="0" data-duration="D" data-track-index="1">ARTEMIS</h1>
<div class="front" style="position:absolute;inset:0"><video id="person" class="clip" src="person.webm" data-start="0"
  data-media-start="0" data-duration="D" data-track-index="2" muted></video></div>
```
Big, heavy words high in the frame, behind the head and shoulders: most of each word must stay readable (HyperFrames'
check refuses a word 80% behind the person). Media: the clip and the cutout's .webm.

**A grade or an effect in a page.** `data-color-grading='{"preset":"warm-daylight"}'` (JSON, single-quoted) on a
<video>, <img> or <canvas>; one grade for several: `<hf-color-group id="look" data-color-grading='...'></hf-color-group>`
and `data-color-group="look"` on each. The film tool's grade op lists the presets, controls and effects. A full-frame
graded clip with nothing over it at the first frame needs `data-layout-allow-occlusion` on the clip.

**Motion blur.** `data-motion-blur="on"` on the root blurs fast movers (2 px a frame or more) along their path; never
`data-motion-blur-tier="capture"` (it freezes graded clips and WebGL/WebGPU drawings, and is refused).

**A speed ramp in a page.** `data-automation='{"version":1,"lanes":[{"target":"rate","points":[{"t":0,"v":1},{"t":2,"v":0.3}]}]}'`
on the <video> (0.1 to 10, t in seconds of the clip on screen); the film tool's speed op works out the length for you.

**A series that matches.** Several scenes in one style are one page with only the words, numbers and media changed.
Keep the first page you made (state_write /plan/page, or a note), and write the next scenes from it, so they match.

## When it comes back

- Refused before the render: the reason names each problem (a root that does not match, a file not given, a link to the
  web, a font that isn't here). Fix all of them and send it again.
- HyperFrames' check found a problem: its words say what and how to fix it. Fix and send again.
- "notes" with the result: worth a look (a font that will fall back, contrast), not a failure.
- Judge the pictures that come back before you use it: every word spelled as you wrote it, nothing cut at an edge or
  under the safe area, nothing overlapping, the words readable over what is behind them and at 360 px wide, the timing
  right (see more moments with look, op "see", "times").

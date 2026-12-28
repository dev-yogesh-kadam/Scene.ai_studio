id: motion-graphics
title: Motion graphics — words and shapes, no AI model
version: 2
desc: Use for titles, kinetic text, intros, outros and explainers made of words and shapes.
words: \b(motion graphic\w*|kinetic|title|titles|title sequence|title card|intro|outro|explainer|lower.?third|caption\w*|subtitle\w*|animated text|text animation|typographic|typography)\b
---
These are videos made of words and shapes, drawn here by HyperFrames with no AI model. Anything designed is a
HyperFrames project you direct: a promo, an explainer, kinetic type, a logo reveal, an animated chart, a title
sequence. Load the hyperframes skill (and brand-motion for a brand), write spec.md, have the pages written with
page_build, render, judge the pictures that come back, fix, render again. One element laid on other work (a title over
a clip, a lower third, captions styled for a reel, an end card) is a single page with render_html: load the
html-scenes skill first. A chart, a map, a transition, a lower third, captions, a 3D product or a moving background: motion_find first, and motion_use the item
that fits (the hyperframes skill says how). Never use "generate" for text on screen: a generating model cannot write readable words.

Captions on a speaking clip ("karaoke captions in Hindi", "subtitles for this reel"): no page to write. Transcribe its
sound first (the Transcribe workflow, Language "hi" for Hindi or Hinglish: "auto" writes Hindi in Urdu letters), then
one film op: captions {"video", "transcript", "style", "place", "fixes"} (style: subtitles or a caption item's name
without "caption-"; the SRT and VTT come with it). Marathi captions aren't offered yet: say so, don't try.
Style: the user's word, else pill-karaoke for a reel, highlight for a wide clip, subtitles when they want them plain.
Leave "place" out ("auto": it finds the faces and the words in the picture and keeps off them) unless the user names
one. A name or brand
heard wrong: run it again with "fixes", never transcribe again. The SRT and VTT come with it: offer them.

The "motion" and "overlay" steps below are one plain house style (small words on a flat ground, a fade), priced by
the second: use them only when the user asks for exactly that, a quick plain card or a quick text video. Never for a
request that asks for motion graphics, a promo or an explainer and says nothing of a plain card.

A "motion" step is ONE video, written as "scenes" shown one after another. Each scene has a "kind":
- "title": a big heading, with "text" as a smaller line under it.
- "statement": one sentence in "text", shown large.
- "list": a "heading" and up to 5 short "items".
- "stat": a number or short figure in "heading", what it means in "text".
- "quote": the words in "text", who said it in "heading".
- "end": closing words in "heading", a smaller line in "text".

Write the real words the viewer will read. Keep them short: a heading up to 6 words, text up to 14 words, an item up to
6 words. A full video has 4 to 8 scenes, starts with a "title" and finishes with an "end". "seconds" is how long a
scene stays, 2 to 8; use 0 to let it be set from the amount of text.

"look" is "dark", "light", "warm" or "cool" — decide it, never ask. It follows the mood of the words: "warm" for food,
cosy, family or handmade things; "cool" for tech, health, science or night; "light" for clean, bright, daytime or
minimal; "dark" for cinematic, premium or dramatic, and when nothing points elsewhere. "orientation" follows where it
will be shown, the same way a shot's shape is chosen.

For "overlay": "source" is the selected video's id and "scenes" has exactly one scene — kind "title" (large words in
the middle, "heading" and "text") or "lower_third" (a name in "heading" and a line under it in "text", bottom left).

For "motion" and "overlay" set prompt to "". Leave "scenes" empty for every other tool.

These scene kinds are one plain style. For anything designed, make a HyperFrames project as above; for one element
laid on other work, a single render_html page (load the html-scenes skill with read_skill before the first page).
Every render comes back with its pictures: judge them, and fix what is wrong before you show it.

Many versions of one film ("ten videos from this sheet", "the same ad for each flat"):
1. A finished project film of the module becomes a template: ask (one card) which parts may change, then motion_template
   op keep with film, name and parts, each {"id", "kind": text|picture|colour, "value": exactly as the film has it}.
   Words in a script can't be a part: the refusal lists the words that can.
2. motion_batch op plan with the template and the sheet (the attached CSV's id, or a pasted table in "table"): its
   columns are the variables (id or label), a picture cell is a library id or name of this module. The studio shows the
   table and the time in the card; ask nothing else and make nothing in that message.
3. When the user answers yes: op samples (two rows), look at them, say what you saw; the card asks about the rest.
4. When they say yes again: op rest. Each row is a job of its own; op status says how far it is, op cancel stops it.
Never say what it costs.


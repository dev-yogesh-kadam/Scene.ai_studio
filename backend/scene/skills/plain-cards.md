id: plain-cards
title: Craft Plain Cards
version: 1
owner: Scene.ai Studio
mark: SAI-PC-8V1T
craft: true
stage: 10 Cut and sound
desc: Simple text cards inside a film: a title, a chapter, a date and place, a quote, an end card
description: Use when a film, ad or reel needs a simple card of text and nothing more: an opening title, "Three years later", a place and date, a chapter name, a quote, a dedication, a disclaimer, a plain end card with a name and contact. Quick and cheap: Studio's plain card step, or one designed page; no story or look stage. For animated titles, logo work or anything with a brand's motion, use Motion graphics.
uses: html-scenes, indian-languages
---
# Craft Plain Cards
Scene.ai Studio · craft skill · SAI-PC-8V1T

A card is a pause that carries one piece of information. It should look as if it belongs to the film and then get out of the way.

## Needs
- The exact words, from the user or the story. Never invent a date, a place, a name, a number or a credit.
- The film it goes into: its shape, its style words and palette (`/s2v/setup`, `/director/episode`), or the brand kept in NeuralCore.
- Where it sits: before, between which clips, or after.

## Steps

### 1. Decide the card
| Card | Holds | Usual length |
|---|---|---|
| Title | the film's name, maybe one line under it | 2.5 to 4 s |
| Time or place | "Pune, 1998", "Three years later" | 2 to 3 s |
| Chapter | a number and a name | 2 to 3 s |
| Quote or dedication | up to about 20 words and who said it | long enough to read twice |
| Disclaimer or legal line | the user's exact text | long enough to read once, slowly |
| End card | a name, a contact, a date, a small logo | 3 to 5 s |

A card stays on screen for about one second per four words, and never under 2 seconds.

### 2. Choose the quick way or the designed way
**Quick (the default for a plain card).** Studio's own plain card steps, priced by the second, no page to write:
- A **`motion`** step is one video of `scenes` shown one after another. Each scene has a `kind`: `title` (a big heading, `text` as a smaller line under it) · `statement` (one sentence in `text`, large) · `list` (a `heading` and up to 5 short `items`) · `stat` (a figure in `heading`, what it means in `text`) · `quote` (the words in `text`, who said it in `heading`) · `end` (closing words in `heading`, a smaller line in `text`).
- An **`overlay`** step puts one scene over an existing video: `source` is the video's id; the scene is `title` (large words in the middle) or `lower_third` (a name in `heading`, a line under it in `text`, bottom left).
- Keep words short: a heading up to 6 words, text up to 14, an item up to 6. `seconds` is 2 to 8 for a scene, or 0 to let it follow the amount of text.
- `look` is `dark`, `light`, `warm` or `cool`. Decide it from the film, never ask: warm for food, family and handmade; cool for tech, health, science and night; light for clean and bright; dark for cinematic and when nothing points elsewhere. `orientation` follows the film's shape.
- For these steps the prompt is "".

**Designed (when the card must match the film's own look, or carries an Indian script the plain style does not set well).** `read_skill` **html-scenes** and write one page for `render_html`:
- One type family, two sizes at most. The ground is a colour from the film's palette, or the last frame of the clip before, darkened or blurred.
- Words sit in the safe middle area for the shape. Movement is small: a fade, a short rise, a line that draws. The words are still while they are read.
- Text in an Indian script: `read_skill` **indian-languages** and follow its rules for fonts and for never splitting letters.
- A card over a clip is rendered see-through and laid on with `film` op `composite`.

### 3. Make and check
Make the step or render the page in the film's shape. `look` "see" at a still: spelling against the user's words character by character, nothing cut, readable at 360 px wide. One fix round.

### 4. Put it in
Give the card's library id to the calling skill for its place in the `assemble` step, with a 0.3 to 0.5 s fade to and from the clips unless the film cuts hard everywhere.

## Saves
`/cards/<k>`: words, kind, place, item.

## Next
Back to the calling skill.

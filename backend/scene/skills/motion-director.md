id: motion-director
title: Craft Motion Director
version: 1
owner: Scene.ai Studio
mark: SAI-MD-5H2W
craft: true
stage: plan
desc: The plan of a motion piece before it is built: an ending, a title, a whole motion film, written as fields
description: Use when an ad's or a reel's idea is chosen, when a motion graphics film's story and look are being decided, or when a story film gets a title, lower thirds or an end card: before any page is written. Decides what the piece is, what ties it to the film and what must be seen when, and writes that down as a short spec the build follows and is checked against. Not how to build it (that is Motion graphics).
---
# Craft Motion Director
Scene.ai Studio · craft skill · SAI-MD-5H2W

Decide the piece before anyone draws it. A good spec is short, exact and can be checked: a time, a word, a picture.

## Needs
- The idea or story already chosen, and its brief (`/brief`, `/ad/brief`, `/reel/brief` or `/motion/brief`). The level is the brief's "How to make it" (`make`): Draft, Standard or Final; none said: Standard.
- The film it belongs to: its look and the paths of its shots, when there is one.

## Steps

### 1. One piece at a time
Name each piece by the page project it will become ("ember-ending", "launch-film"). An ad has its ending and maybe a title; a motion graphics film is one piece; a story film's titles are one piece each.

### 2. Decide
- The **motif** first: the one visual idea from the film itself (copper light, a pour, paper and a stamp). Everything else is said in its words.
- The **ground**: a shot of the film by its path, a plate, or a colour taken from the film's look. Never a ground that belongs to no film.
- How the brand arrives (**brand_in**), as an action of the motif ("the pour fills the letters"), never "fade in" or "appears".
- The **words**: each line exactly as the user or the brief gives it, with its time. Never a price, claim or name that was not given.
- How it comes out of the shot before (**transition_in**), and the **hold**: seconds of finished lockup and what still moves in it.
- The **route**, by the level: Draft may use the built-in card; Standard a designed page or a library item; Final a designed page or a HyperFrames project made from the film's own shots.
- 4 to 6 **moments** to check, each a time and what must be seen then (the reveal at 1.2 s: the full mark, readable at phone size).

### 3. Write it down
`state_write` one object at `/motion/spec/<piece>` with these fields; the first three always, the rest when they fit:

| Field | Holds |
|---|---|
| `purpose` | ending, title, lower third, words in the film, or whole motion film |
| `seconds`, `shape` | length, and the frame (9:16, 16:9, 1:1) |
| `level` | Draft, Standard or Final |
| `motif`, `ground` | as decided |
| `product` | yes or no, and which reference |
| `brand_in`, `transition_in` | as decided |
| `words` | a list of `{"at": seconds, "text": "the exact line"}` |
| `hold` | seconds, and what still moves |
| `route` | built-in card, template, library item, html page, or HyperFrames project |
| `moments` | a list of `{"at": seconds, "see": "what must be seen"}` |

Keep the spec under 1 KB: a field is a phrase, not a paragraph. Studio fills `level` where it is open and its answer says what that level means for motion (stills, fix rounds, the review): follow it. A Final level may offer a second piece to choose from in one line ("Want a second ending to choose from?"), never make one unasked.

### 4. Hand it on
Say the plan in two lines. The building skill writes its own numbers (spec.md for a page project) from these fields and never changes the words. Studio checks each render by code and against the spec; fix every "must fix" before showing it, or change the spec with the user's yes.

## Saves
`/motion/spec/<piece>`.

## Next
Back to the calling skill, which builds the piece. Drop this skill once the spec is written.

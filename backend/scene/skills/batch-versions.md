id: batch-versions
title: Craft Many Versions
version: 1
owner: Scene.ai Studio
mark: SAI-BV-4K6R
craft: true
stage: any
desc: One approved video or design made into many versions from a sheet or a list
description: Use when the user has one approved video, ad, reel, post or motion graphics template and wants many versions of it: one per city, branch, dealer, product, price, language, name or festival, usually from a sheet (CSV) or a pasted list, or the same piece in several shapes and lengths. Changes only the listed things and keeps everything else identical. Not for making the first version.
uses: motion-graphics, captions, sound-voice, indian-languages, ffmpeg-recipes
---
# Craft Many Versions
Scene.ai Studio · craft skill · SAI-BV-4K6R

The first version is design. The other ninety-nine are care: every name spelt right, every price in the right place, nothing else changed.

## Needs
- The master: an approved motion project (`/motion/projects`), or a finished video with its parts in state.
- The list: an attached sheet, pasted rows, or the user's words ("for Pune, Nashik and Nagpur"). A sheet attached to the message is read with `read_text`; never retype its values from memory.
- What changes per version, and what must not.

## Steps

### 1. Read the list and name the fields
Keep the rows at `/versions/rows/<i>` exactly as given. Name each column's job: a text on screen, a spoken word, a picture (a product photo, a dealer's logo), a price, a language, a shape, a length. Show the user a small table of the first three rows with how each field will be used, and the count of versions, in one message.

### 2. Check the data before making anything
- Empty cells, doubled rows, a text far longer than the master's (it will not fit), a price without its currency, a picture link that does not open.
- Spelling of names and places is the user's; never correct it silently. Ask about what looks like a mistake, in one `question` listing the doubtful cells.
- Every number that is worked out (a discount, an EMI, a total) is computed and checked a second way.

### 3. Decide how each field changes the master
| The field is | Do |
|---|---|
| Words, a picture or a colour in a finished motion project | The template way, step 4. |
| Words on screen over a generated video | Make only the designed text layer again and `composite` it on the same video. Never generate the video again. |
| A spoken name, place or price | Make only that line again with the same voice (**sound-voice**) and lay it in. Words inside a script that is already voiced cannot be a template part; the line is voiced again. |
| A language | The words are written again in that language (**indian-languages**), not machine-swapped; captions and voice follow. Lengths differ, so the text is timed again. |
| A shape | Recomposed for that frame as Motion graphics does it, or `film` op `reframe` for a filmed clip; never a blind crop over faces or text. |
| A length | A shorter cut from the same clips: the hook, the product, the offer, the end card. |

Anything not in the list stays exactly as in the master.

### 4. The template way (a finished motion project)
1. Ask on one card which parts may change. Then `motion_template` op `keep` with the film, a name and the parts, each `{"id", "kind": text | picture | colour, "value": exactly as the film has it}`. If a part is refused, the refusal lists the words that can be parts.
2. `motion_batch` op `plan` with the template and the sheet (the attached CSV's id, or a pasted table in "table"). Its columns are the variables; a picture cell is a library id or the name of an item of this module. Studio shows the table and the time on its own card. Ask nothing else and make nothing more in that message. Do not state a cost; the card shows what the user needs.
3. On the user's yes: op `samples` (two rows). `look` "see" at them and say what you saw: nothing overflows or is cut, names and prices are exact, the layout still looks designed. The card asks about the rest.
4. On the next yes: op `rest`. Each row is a job of its own. Op `status` says how far it is; op `cancel` stops it.

### 5. The other ways (videos that are not a motion project)
Make three samples first: the shortest text, the longest text and one ordinary row. `look` "see" at them, show them, and wait for the yes. Then run the rest in plans of twelve steps at most. Keep each result at `/versions/out/<i>` with its row, named from its row ("Diwali offer - Nashik - 9x16").

### 6. Check and hand over
`look` "see" at a spread of results (first, last, longest text, every tenth). List any row that failed with its reason; do not hide it. Post one `csv` block: row, name, link. Offer in one line: another shape, another language, a correction to one row.

## Saves
`/versions/rows/<i>` · `/versions/fields` · `/versions/out/<i>`.

## Next
None.

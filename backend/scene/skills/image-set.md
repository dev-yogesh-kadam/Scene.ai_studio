id: image-set
title: Image set
version: 2
owner: Scene.ai Studio
mark: SAI-IS-9B2H
stage: header
desc: A set of pictures that belong together: a carousel, a storyboard, a product set, a poster series
description: Use when the user wants several pictures that must look like one set: a carousel for a post, a storyboard, product pictures in different scenes, a poster or thumbnail series, a set of characters, the same person in many situations. Keeps one look, the same people and the same product across all of them. For one single picture no skill is needed; for pictures of a whole script use Script to Video with "Images".
uses: look-book, blocking, review-retake, indian-languages, motion-graphics
---
# Image set
Scene.ai Studio · skill · SAI-IS-9B2H

A set works when a stranger can tell the pictures belong together: one look, one light logic, the same faces, the same product, and a reason for the order.

## Needs
The message and its attachments, and NeuralCore only for what the user names. A picture or an entry of the project that the user did not point to is never mentioned and never used. Save at `/set/brief`: what the set is for, where it will be used, how many pictures, the shape, the subject.

## Steps

### 1. Ask only what is missing
One `questions` card, at most three: how many pictures (3, 5, 8, 10) · the shape (1:1, 4:5, 9:16, 16:9) from where it is used · the style (`preset_search` "op" "art-styles", up to four choices, realistic first). Skip what the message says. If nothing says what the set shows, ask only that, in one plain line, and end the turn.

A turn has either that plain question or the card, never both, and nothing is asked in the reply's text beside a card. An answer of stop, cancel, never mind or skip, in any language, or a skipped card, ends the asking: say in one line that nothing was started, and wait. An answer you cannot place is still an answer: take it as the user's own words, or ask about that one question only. Never say the answers did not arrive.

### 2. The set plan
Write `/set/plan`:
- **Constant**: what stays in every picture: the style words, the palette (two muted colours and one accent), the light logic (same time of day, or a stated progression), the lens feel, the people and the product.
- **Changing**: what differs from picture to picture: the place, the action, the size of shot, the moment.
- **Order**: a carousel opens with its strongest picture and ends with the ask; a storyboard follows time; a product set goes pack, use, detail, context.
- One line per picture at `/set/items/<m>/plan`: the moment, who and what is in it, size and angle. Never write at `/set/items/<m>` itself: the picture is saved inside that folder.

Show the plan and its price (`check_shots`) and wait for the yes, unless told to go ahead.

### 3. Fixed looks first
- A person, product or logo that NeuralCore has or the user attached is the reference in every picture it is in. `look` "deep" at it once and keep its preserve list.
- A new returning person or place: call `read_skill` for **look-book** and make the sheet before any picture.
- Several people sharing one place across pictures: call `read_skill` for **blocking** and make one anchor of that place.

### 4. Generate
One `generate` step per picture on the picture model, twelve steps a plan at most, `save_to` `/set/items/<m>/image`. Each prompt: the moment, who is where, size, lens, angle, light, then the constant block word for word. References: the anchor first, then the sheets of everyone and everything in the picture.

No words inside generated pictures unless the model writes text well and the words are short; then put the exact words in quotes with where they sit. Otherwise headings, prices and captions are added as designed text (**motion-graphics**, a still frame), in the script the user writes (**indian-languages** for Indian scripts).

### 5. Review as a set
`look` "see" at all pictures together (up to 8 a call). Check: the same face and build; the same product shape and colours; one palette; the light's side and colour; no extra fingers, logos or writing. For the pictures that break the set, call `read_skill` for **review-retake** and retake inside its rules. A picture that still breaks the set after its retakes is never handed over silently: show it and ask in one `question`: Try a simpler version · Keep it · Leave it out.

### 6. Hand over
Show the set in order with one line. Offer in one `question`: another shape, more pictures, short clips made from them, text added.

## Saves
`/set/brief` · `/set/plan` · `/set/items/<m>` (plan, image).

## Next
None.

id: review-retake
title: Craft Review and Retake
version: 2
owner: Scene.ai Studio
mark: SAI-RR-5C9M
craft: true
stage: 9 Review
desc: Looks at what was made, names what is wrong, and retakes with one changed thing
description: Use when clips or pictures of a film, ad, reel or set have just been made and must be judged before the user sees them or before the next clip builds on them, or when the user says something looks wrong (a face changed, a hand is broken, the product is off, the action did not happen). Names each fault, decides keep or retake, and changes exactly one thing in the retake.
---
# Craft Review and Retake
Scene.ai Studio · craft skill · SAI-RR-5C9M

Looking is cheap, generating costs the user. Look properly once, name the fault exactly, change one thing, and stop when a model clearly cannot do the shot.

## Needs
- The result's library id and the step that made it: its prompt, references, `check` line and locks.
- The sheets of who and what should be in it.
- For a clip in a scene: the clip before and after it, if they exist.

## Steps

### 1. Look
`review` the item for Studio's own checks (who, what, clean, coherence, continuity, product). Then `look` "see" at it yourself: a clip at 6 to 8 moments including its first and last frame; several pictures of a set together. Words about a picture miss small faults, so judge from what you see.

### 2. Judge in this order
| Level | Fault | Decision |
|---|---|---|
| A | The wrong person, a changed face, a missing or extra person, a broken body (hands, limbs, eyes), the product or logo wrong, readable gibberish text, the planned action did not happen, a spoken line wrong or said by the wrong mouth | Retake |
| B | Positions swapped, screen direction flipped, a prop in the wrong hand or state, light from the wrong side, clothing changed, the start does not match the clip before | Retake when a later clip builds on it or the user will notice; else note it |
| C | Framing a little different from the plan, a softer move than asked, small background oddities | Keep. Do not spend the user's credits on taste |

A clip is also checked against its own `check` line and locks, one by one.

### 3. Find the cause before the retake
- **Too much asked**: several actions, a long clip, many people. Fix: split the clip at a cut, or simplify the action to one.
- **Reference trouble**: a missing sheet, too many references, a tag cited where the subject is not seen, a frame used as identity. Fix the wiring.
- **Words fighting the picture**: a long look description next to a sheet, two camera moves at once, a negative phrase the model turned into the thing itself. Shorten and say only what is there.
- **The model's limit**: fine hand work, exact text, many faces, fast contact sports. Change the shot: closer, shorter, hands out of frame, text added later as design.
- **Continuity**: the opening did not match. Give the right still or grid, or restate the earlier end state as present fact.

### 4. Retake rules
- One changed thing per retake, and say which. The same prompt sent again is a wasted try.
- At most two retakes of one shot inside Studio's own retake rules. A paid model's try is never repeated without the user knowing its price (`check_shots`).
- A face that does not match: retake with the person's NeuralCore entry, or look entry, as the reference and their fixed words in the prompt. After two misses, offer a new character sheet.
- A refusal for copyright goes to **copyright-guard** (`blocked`). Any other content refusal is not reworded around: tell the user what was refused.
- After two failed retakes, stop and give the user a `question` with real choices: a simpler version of the shot · another model that Studio lists · drop the shot · keep the best take.
- Replacing a kept clip under Chain breaks every later clip of that scene: tell the user before doing it.

### 5. Keep and record
Mark the kept take and write `/review/<path>`: kept item, faults seen, what was changed. A take that still has a level A fault is never marked kept and never goes to the cut on your own decision: write it as `open` with its fault, and the calling skill asks the user (a simpler version, keep this take, or drop the shot). A failed check that nobody answered is `open` too. The continuity skill's after-clip step runs only on kept clips. Tell the user only what matters: what was retaken and why, in one line each.

## Saves
`/review/<path>`: kept, faults, retakes, open.

## Next
Back to the calling skill for the next clip or the cut.

id: seedance-2-shots
title: Craft Prompter · Seedance 2.0
version: 6
owner: Scene.ai Studio
mark: SAI-PT-1E7L
craft: true
stage: 8 Generate
desc: A planned clip → a Seedance 2.0 prompt and step
description: Use when a clip must be generated on Seedance 2.0, 2.0 Fast or 2.0 Mini. Gives the layout and the stricter tagging rules this older Seedance needs. Follow it together with prompter-base. Not for Seedance 2.5 or 2.6.
uses: prompter-base
---
# Craft Prompter · Seedance 2.0
Scene.ai Studio · craft skill · SAI-PT-1E7L

## Needs
Everything prompter-base lists, and `workflow_info` of the Seedance 2.0 workflow in use.

## Steps

### 1. What Seedance 2.0 takes in Studio
- Words, and either a first and last frame or reference pictures (at most 9), never both. Its limits are tight, so the keep order of prompter-base step 2 matters here.
- No reference video and no reference sound here, unless `workflow_info` shows such a slot: no @Video, no @Audio, no Chain. Continuity by Board, Recall or by words.
- Clips run 4 to 15 seconds.

### 2. The prompt: the same labelled blocks as Seedance 2.5
GOAL · ASSETS · SCENE · OPENING · SHOTS · STYLE · END STATE · POSITIVE LOCKS, each label on its own line, a block left out only when empty.

### 3. What is different on 2.0
- **A name after every tag, everywhere.** Each tag is followed at once by its name or noun in brackets: "@Image1 (Lee) walks toward @Image3 (Sue)". A tag placed right before a verb, a number or a position word is misread as a count.
- Role lines in that form: "@Image1 (Lee) is Lee; use only facial features, hairstyle, and clothing." "@Image4 (the courtyard) is the location; use only spatial layout, architecture, and lighting; do not use the people in it."
- First and last frame sentences carry the name too: "Use @ImageN (first frame) as the first frame."
- Several people facing the camera: pin each by screen side and one visible trait ("the one on the left in the grey-blue uniform").
- **One camera move per shot**, never two at once: a push and a pan together make the picture shake.
- SHOTS are timed: `Shot 1 (0–3 s): …`, `Shot 2 (3–8 s): …`.
- POSITIVE LOCKS always ends with: "faces stay stable and undistorted, facial features clear, no clipping through objects".
- Continuity by words: OPENING states the earlier clip's end state as plain present fact.
- Identity words stay short and end "as in @ImageN (name)". Never "100% matches the reference".

### 4. The step
As prompter-base step 7.

## Saves
`/s2v/clips/<n>/video`.

## Next
As prompter-base.

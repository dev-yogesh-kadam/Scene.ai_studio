id: callback-frames
title: Craft Continuity Recall
version: 6
owner: Scene.ai Studio
mark: SAI-CR-5J8Q
craft: true
stage: 8 Generate
desc: Remembers what the film already showed, and gives each new clip only the stills it needs
description: Use when a film of many clips has people, props or places that come back after several clips and must look as they did when last seen (torn clothing, a lit room, a prop's state), on any video model, alone or beside Chain or Board, or the user asks for "smart referencing". Keeps one labelled still for every shot made and picks a few for each new clip.
uses: ffmpeg-recipes
---
# Craft Continuity Recall
Scene.ai Studio · craft skill · SAI-CR-5J8Q

A memory of what has been on screen. Each shot that is made leaves one labelled still. Before the next clip, choose the few stills that help it most. Do not pass only the last frame, and do not pass everything.

Who a person is always comes from their sheet in NeuralCore. The stills only show how things looked on screen.

## Needs
- The clip to make: `/s2v/clips/<n>` and its number n.
- The stills saved so far: `/continuity/recall/keyframes`.
- After a clip is kept: its video, `/s2v/clips/<n>/video`.

## Steps

### 1. After each kept clip, save its stills
Only from a clip the user kept.
1. Find its cuts: `film` op `shots` `{"video", "save_to"}`.
2. Write one short label for each shot: who, where, the view, the time, and any state that matters. No clip or shot numbers. Example: `Asha and Kabir, terrace, wide from the stair door, dusk, Asha's dupatta torn at the hem`.
3. Take one clear still for each shot, with its label in a strip under the picture, never on the picture: `film` op `keyframes` `{"video", "shots", "pick": "middle", "labels", "save_to": "/continuity/recall/keyframes/c<n>"}`. It keeps each still and a labelled copy.
4. Each entry holds: image, label, clip, shot. It is in state, so it survives a break or a compaction.

A change that shows on screen and will come back (torn clothing, a bandage) also gets its own look entry in NeuralCore the first time ("Asha - torn dupatta", `book_save`).

### 2. Before a clip, choose its stills
1. List what the clip needs: who appears, where, which props, in which state, from which side.
2. For each need, read the labels and take the best match: the right subject first, then state and view, then the most recent.
3. Take a still only when it adds something the sheets do not have: how a place was lit and framed, or clothing or a prop that changed on screen.
4. One still per need. Six at most for a clip.

### 3. Build the clip's reference grid
1. Order the chosen stills by when the clip uses them.
2. `film` op `board`: `{"stills": [{"image": <each labelled copy>}], "panels": 6, "numbered": true}`. It lays them left to right, top to bottom, numbers them and keeps the shape video models accept.
3. Save at `/continuity/clips/<n>`: `grid`, and `panel_lines`: one line for each panel that says what to take from it. Write "this grid", never an @Image tag; the prompter adds the tag. Example: "This grid holds numbered reference panels in shot order, left to right, top to bottom. Panel 1 is the terrace as seen before: take only its layout and light for shot 1. Panel 2 is Asha's torn dupatta: keep it in shots 2 and 3. Show none of the grid's numbers, labels or panel edges."

The grid goes into the model's numbered reference pictures after the anchor and the sheets, as its last @Image.

### 4. If someone looks different
When a review says a person does not match, retake with their NeuralCore entry (or look entry) as the reference and the label's words in the prompt. After two failed retakes, offer to make a new character sheet.

## Saves
`/continuity/recall/keyframes/<k>`: image, label, clip, shot. `/continuity/clips/<n>`: grid, panel_lines.

## Next
The prompter for this clip.

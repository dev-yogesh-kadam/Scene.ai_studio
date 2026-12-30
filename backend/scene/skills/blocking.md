id: blocking
title: Craft Anchor
version: 8
owner: Scene.ai Studio
mark: SAI-AN-4X9C
craft: true
stage: 7 Anchors
desc: One still per staging: the place, who stands where, the light. Every clip of that staging starts from it
description: Use when a shot plan and its sheets are ready and clips or stills are about to be generated, so that people keep their places, nobody disappears or swaps sides, and the light holds across clips. Makes one wide reference still for each staging of each place. Not needed for a single clip with one person.
---
# Craft Anchor
Scene.ai Studio · craft skill · SAI-AN-4X9C

An anchor is one 16:9 still of a staging at its first moment: the place, every person in it at their spot, and the light. The viewer never sees it. Each clip of that staging takes it as its first reference picture.

## Needs
Never ask for these.
- `plan`: `/director/scenes` (each shot's `in_frame` says who is where). Required.
- `clips`: `/s2v/clips` (which shots each clip holds). For stills there are no clips: each shot counts as its own clip, named `<scene>_<shot>`.
- The sheet paths of the people, places and props, with their saved looks, layouts and palettes.

## Steps

### 1. Find the stagings
A staging is everybody who is in the place at that moment (in frame or not), where each one is, and the light. Go through the shots in order. A new staging begins when:
- someone comes in, goes out, or takes a new spot (sits, crosses to the window);
- the place changes (inside and outside of one building are two places);
- the light changes (day to night, the power goes), or the place comes back with other people or other spots;
- a look changes (soaked, torn, changed clothes) and the change continues into a later clip.

Moving on the spot (gestures, turning, pacing, standing up from a chair) is not a new staging.

### 2. Decide which stagings get an anchor
Make one when the staging has 2 or more people or creatures, or when its shots spread over 2 or more clips.

Make none for:
- a chase or a journey (nobody keeps a spot and the place keeps changing);
- a montage or a single flash (a flashback played as a full scene follows the rule above);
- a cut-in or macro of an object or a hand;
- an empty place (its location sheet does the job);
- one person alone within one clip (their sheet and the location sheet do the job).

Inside one clip, only a staging where a new person enters gets its own anchor; other changes are carried by the shots. A place that returns with the same people, spots and light uses its old anchor. If something differs, the new anchor keeps the same camera.

### 3. Fix the camera
One camera for each place, chosen at its first anchor and kept: inside the set at the eye height of a standing person (seated height when all sit, bed height when all lie), a normal lens, placed to see everyone in the staging, looking in the direction most shots of that place look. Layout, light and palette come from the location sheet.

### 4. Write the prompt
The picture model bends limbs and drops people unless the prompt is strict. Write 80 to 150 words (up to 200 when 4 or more people have sheets). Say only what is there: no "no", "without" or "never". One choice for each thing: no "or", no "if". No numbers or measures except the Image numbers ("a few steps up", not "the third step"). Four parts, in this order:

1. **Keep**: one sentence that names every figure and creature in the staging: "Keep the face and the outfit of the figure in Image 1 and of the figure in Image 2 exactly as their pictures show them."
2. **Subjects**: one sentence for each person: "The figure in Image 1" sits, stands or lies; where in the place (near, middle or far; left, centre or right; against which piece of the set); which way they face; posture; a hand only when it holds something. For the next person add where they are against the first.
3. **Frame**: "Live-action film frame," where the camera stands, what it looks toward and at what height, which figure is in focus, what is in the foreground and what is behind. "Maintain the background details of Image <place>."
4. **Light**: time of day, the main source and its direction against the camera, the lit and the shadow side of faces, the place's palette, haze or dust or smoke. "Natural exposure, subtle film grain."

Rules for the words:
- A person is always "the figure in Image N", never a name. A creature is "the creature in Image N" with its size against a person. Extras without a sheet are described in words, in the background only.
- Each person looks at the other, or at the thing they are busy with. When two touch, say who is where against whom.
- A style that is not realistic: leave out "Live-action film frame" and the grain line.
- No location sheet: describe the layout in words from the plan and leave out the "Maintain the background" sentence.
- A changed look that has no sheet: one sentence about the change right after the Keep sentence.

### 5. Generate
All anchors in one plan (twelve steps at most): one `generate` step each on the run's picture model (the conversation's Image model; with none set, the first picture model in "Workflows"; never a model that is not listed there), at its highest listed resolution up to 2K, shape 16:9 always, also for a 9:16 or 1:1 film, because the anchor must cover the whole place. References through `uses` in the same order as the Image numbers of the prompt (at most 10): people in the look they wear in this staging, then creatures and props, the location sheet last. `save_to` `/anchors/<k>/image`. A later staging of the same place is a new generation from the same camera, never an edit of the earlier anchor.

### 6. Check each anchor
`look` "see" at each anchor once: everyone of the staging is there, each at their spot and facing as written, and the place matches its sheet.
- A miss gets one retake with one changed thing, and say which: a simpler posture, the people named in another order, fewer references, or the camera moved so that everyone is seen.
- When the model gives the same other camera twice and everyone is in place, accept that camera: it becomes the camera of that place, and `camera` is written as the picture shows it.
- After two misses of one anchor, stop. Never spend a third try. Write `/anchors/<k>/state` as `dropped` with the reason; its clips start from the sheets, with `positions` given in words. Tell the user in one line.

When they are made, post one `csv` block: `anchor,scene and staging,clips,link`, the link as `[[item:<id>]]`.

## Saves
`/anchors/<k>`: image, scene, place, camera, positions, clips, from_shot, state.
- Write the fields with one `state_write` at `/anchors/<k>/*`, never an object at `/anchors/<k>` itself: the picture is saved inside that folder.
- `positions` in words of the set ("two steps behind Cal, at the foot of the stairs").
- `clips`: every clip that uses this anchor. `from_shot`: the shot where the staging begins.
- A clip takes the anchor of each staging it covers, in order, as its first reference picture (ref_1, @Image1), before the sheets.

## Next
Back to the header skill. Not needed in context after the anchors are saved.

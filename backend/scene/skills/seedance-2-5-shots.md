id: seedance-2-5-shots
title: Craft Prompter · Seedance 2.5 and 2.6
version: 6
owner: Scene.ai Studio
mark: SAI-PS-9A4V
craft: true
stage: 8 Generate
desc: A planned clip → a Seedance 2.5 or 2.6 prompt and step
description: Use when a clip must be generated on Seedance 2.5, 2.5 Flash, 2.6 or 2.6 Flash. Gives Seedance's labelled prompt layout and its own rules. Follow it together with prompter-base. Not for Seedance 2.0 or other video models.
uses: prompter-base
---
# Craft Prompter · Seedance 2.5 and 2.6
Scene.ai Studio · craft skill · SAI-PS-9A4V

## Needs
Everything prompter-base lists, and `workflow_info` of the Seedance workflow in use.

## Steps

### 1. What Seedance takes in Studio
- Words, and either a first and last frame or reference pictures (many: up to 30), never both in one step.
- No reference video and no reference sound here, unless `workflow_info` shows such a slot. So: never cite @Video or @Audio, no Chain, no voice samples, no recorded lines in the clip. Spoken lines are written in the prompt; a scene that must keep a recorded voice is lip-synced afterwards.
- Continuity is by Board, Recall or by words.
- Clips run 4 to 30 seconds. Long prompts are fine: 120 to 300 words for one or two shots, up to about 900 for a long clip of many shots.
- To open or close on a picture while using references, make that picture one of the references and write "Use @ImageN as the first frame." (it guides; it is not an exact frame). With no reference pictures, a first or last frame is its own slot; then describe movement from it, not the picture again. First and last frame must have the same shape.

### 2. The prompt: labelled blocks
Each label on its own line, in this order. Leave a block out only when there is nothing for it.

- **GOAL**: one line: what happens, who, where.
- **ASSETS**: one role line per filled reference picture, in slot order: "Maya maps to @Image1; use only facial features, hairstyle, and clothing." A place: "use only spatial layout, architecture, and lighting; do not use the people in the image." The anchor and any grid are bound here as prompter-base says.
- **SCENE**: foreground, midground, background; the light source; time, weather, ambience; the music bed or none.
- **OPENING**: who is where, facing, gaze, props held at frame one. Or the first-frame sentence. Or the earlier clip's end state as present fact.
- **SHOTS**: `Shot 1 (0–3 s): framing + lens + angle → action + acting → dialogue / sound → camera move.` then Shot 2, and so on. Timed when the plan times them.
- **STYLE**: look, grade, texture, once for the clip.
- **END STATE**: final positions and who holds what.
- **POSITIVE LOCKS**: identity, clothing, counts, props, screen direction, "cuts only where stated", no subtitles, no music when there is none.

### 3. Rules for Seedance
- With many pictures, cite each only in its own shot ("Shot 5 (14–16 s): the pool in @Image5 …").
- Identity in words: age, build, the telling features, then "as in @ImageN". Never write "100% matches the reference": it trips the content filter. No real person's, famous character's or brand's name.
- Several views of one subject: say they define one entity together.
- A storyboard grid picture is bound as: it gives the shot order and rough compositions, read left to right and top to bottom; do not copy its sketch style, borders, numbers or text.
- Sound words inside SHOTS and SCENE: spoken lines in quotes with the speaker and language; a sound effect as a short phrase; music named once in SCENE.
- One camera move per shot.

### 4. The step
As prompter-base step 7.

## Saves
`/s2v/clips/<n>/video`.

## Next
As prompter-base.

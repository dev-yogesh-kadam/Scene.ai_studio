id: clip-relay
title: Craft Continuity Chain
version: 7
owner: Scene.ai Studio
mark: SAI-CC-2B6R
craft: true
stage: 8 Generate
desc: Each clip of a scene continues the clip before it
description: Use when several clips must play as one unbroken scene and the video model can take the previous clip as a reference video (one with a Reference video slot: none in Studio today; Wan 3 on OpenRouter takes words plus a first and last frame), or the user asks for clips that continue from each other. Each clip after the first starts exactly where the last one stopped, so movement, space and sound carry over.
---
# Craft Continuity Chain
Scene.ai Studio · craft skill · SAI-CC-2B6R

The model watches the earlier clip and begins the new one at its last moment.

## Needs
- The clip to make: `/s2v/clips/<n>` and its number n.
- The clip before it, as the user kept it: `/s2v/clips/<n-1>/video`.
- The video model from `/s2v/setup` (Chain exists only where the header skill's table offers it).

## Steps

### 1. The first clip of a scene
A normal generation. Write nothing here.

### 2. Every later clip of the scene
First study the end of the kept clip before: `look` "deep" at it, or `film` keyframes of its last seconds. What you see there is the truth, not what the plan said. Then save at `/continuity/clips/<n>`:
- `mode`: `extend`, `direction`: forward, `source_video`: the clip before.
- `opening`: everything that must be the same across the join, read from the last frame: each person's posture and facing, where the props are, the space, where the camera is and how it frames, the light, the sound, and any movement still going on.
- `locks`: each person and thing stays one single continuous instance (no doubles, no splitting), with the same face, clothes, props, layout, camera side and background sound.
- `end_state`: a clear last state, because the next clip starts from it.

### 3. How the step is built
The clip is a `generate` step with the kept clip before in the model's Reference video slot through `uses`, cited as @Video1. If that clip is longer than the slot takes, trim it first with the `ffmpeg` tool and keep its end, never its start, because the last frame is the join (how long: what `workflow_info` says). Studio refuses a step whose reference video is too long.

A model without a Reference video slot (Seedance, Wan 3 and MiniMax H3 in Studio today: Wan 3 on OpenRouter takes words plus a first and last frame, not a reference video), when the user insists on Chain: build the step with `"after"` the clip before. It then starts on that clip's last frame only. Movement and sound do not carry over and faces may drift. Say this once.

### 4. If a clip is changed
Each clip starts from the one before. When one is replaced, every later clip of that scene has lost its starting point and must be made again. Tell the user before changing it. Extend only from a clip the user kept.

## Saves
`/continuity/clips/<n>`: mode, direction, source_video, opening, locks, end_state.

## Next
The prompter for this clip. Read again from state for the next clip; nothing from this skill needs to stay in mind between clips except these steps.

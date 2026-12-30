id: prompter-general
title: Craft Prompter · Any other model
version: 1
owner: Scene.ai Studio
mark: SAI-PG-7Y5S
craft: true
stage: 8 Generate
desc: A planned clip → a prompt and step for a video model that has no prompter of its own
description: Use when a clip must be generated on a video model that has no Studio prompter of its own (a model added later, or a new ComfyUI workflow). Reads the workflow's own form and tips and builds the prompt from them. Follow it together with prompter-base. When the model has its own prompter, use that one instead.
uses: prompter-base
---
# Craft Prompter · Any other model
Scene.ai Studio · craft skill · SAI-PG-7Y5S

## Needs
Everything prompter-base lists, and `workflow_info` of the workflow in use: its settings, its reference slots, its prompt tips and its model's prompt guide. These are all this skill knows about the model, so read them before writing anything.

## Steps

### 1. Read the form
From `workflow_info`, note: the clip lengths it offers; the shapes and resolutions; whether it takes reference pictures (how many, and how they are cited), a first frame, a last frame, a reference video, a reference sound; whether sound is a setting, always made, or absent; the longest prompt it takes.

### 2. Choose the route
As prompter-base step 1: References when it takes reference pictures, Frames when it takes only a first frame, Words when it takes neither. On the Frames route, make the clip's opening still on the picture model first (anchor and sheets as references), save it at `/s2v/clips/<n>/start`, and start the video from it.

### 3. Tell the header skill what does not fit
Before the first clip, report in one line anything in the run that this model cannot do: a shape it does not make, clips longer than its longest length (they must be split at cuts), Chain without a reference video slot, recorded voices without a sound slot.

### 4. Write the prompt
- If the model's prompt guide gives a layout, use that layout exactly.
- Otherwise plain prose, 50 to 180 words, most important first: the subject and how it looks → what happens, one action in the order it unfolds → the place → framing, angle and one camera move → the light → the style and finish.
- Cite each reference the way the workflow's form says, in slot order, and say what to take from it and for whom.
- With a first or last frame, describe the movement from that picture and what changes, not the picture again.
- Spoken words in quotes with who says them. On a model that makes sound, end with one short sentence of what is heard.
- Say what is there, never what is not. Never write settings into the prompt.

### 5. The step
As prompter-base step 7.

## Saves
`/s2v/clips/<n>/video`, and `/s2v/clips/<n>/start` on the Frames route.

## Next
As prompter-base. If this model is used often, it should get a prompter of its own: tell the user once, in one line.

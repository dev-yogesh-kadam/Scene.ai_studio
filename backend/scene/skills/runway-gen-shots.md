id: runway-gen-shots
title: Craft Prompter · Runway Gen-4.5
version: 1
owner: Scene.ai Studio
mark: SAI-PRG-862C
craft: true
stage: 8 Generate
desc: A planned clip → a prompt and step for Runway Gen-4.5
description: Use when a clip must be generated on Runway Gen-4.5. Gives what these models take in Studio, the route to keep people and places the same, and how to word the prompt. Follow it together with prompter-base. Not for other video models.
uses: prompter-base
---
# Craft Prompter · Runway Gen-4.5
Scene.ai Studio · craft skill · SAI-PRG-862C

## Needs
Everything prompter-base lists, and `workflow_info` of the workflow in use. If it shows a slot or a limit that differs from this page, it wins.

## Steps

### 1. What these models take in Studio
| | |
|---|---|
| Models | Runway Gen-4.5 |
| Clip length | 2 to 10 seconds |
| Shapes | 16:9 or 9:16 |
| Resolutions | 720p |
| Frames | first only |
| Reference pictures | none |
| Sound | none |

- No sound at all. Speech scenes are lip-synced afterwards (video/@lip_sync); ambience and effects come from the sound skill.
- Strong at movement: give it one clear physical action and one camera move.
- A 1:1 film cannot be made on it.

### 2. Route: Frames
These models keep a person's face only from a start picture. For every clip:
1. Make the clip's opening still first: a `generate` step on the picture model with the clip's anchor and the sheets of its cast as references, showing the clip's `opening` in the film's shape. Save it at `/s2v/clips/<n>/start`.
2. Start the video from that still (`start_from`). There is no last frame: land the end state by words.
3. The prompt describes movement and camera only. Do not describe the picture again.
4. A later clip of the same scene starts from a new opening still that shows the earlier clip's end state, or, when the user wants the join exact, from the kept clip's last frame (`"after"` that clip).

### 3. The prompt: plain prose, most important first
50 to 180 words. No labels, no lists. In this order:
1. the subject and how it looks in a few words (the start picture already shows it);
2. what happens: one action, told in the order it unfolds over the clip's length;
3. the place;
4. framing, angle and the camera move, named once ("slow push in", "handheld follow");
5. the light;
6. the style and finish, from the style words.

Rules:
- Say what is there, never what is not.
- One shot and one action per clip unless the plan has cuts; then write "Cut to" before each later shot and keep every shot at least 2 seconds.
- No sound is made. Do not write spoken lines into the prompt; write the mouth and body acting the line, and lip-sync after.
- Words the picture must show go in quotes with where they sit.
- Never write length, shape, resolution or quality into the prompt.

### 4. The step
As prompter-base step 7. The clip's length is rounded up to a length the model offers.

## Saves
`/s2v/clips/<n>/video`.

## Next
As prompter-base.

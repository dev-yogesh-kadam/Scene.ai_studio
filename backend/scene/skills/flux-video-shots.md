id: flux-video-shots
title: Craft Prompter · FLUX Video
version: 1
owner: Scene.ai Studio
mark: SAI-PFV-CF47
craft: true
stage: 8 Generate
desc: A planned clip → a prompt and step for FLUX Video
description: Use when a clip must be generated on FLUX 3.1 Video, FLUX 3 Video. Gives what these models take in Studio, the route to keep people and places the same, and how to word the prompt. Follow it together with prompter-base. Not for other video models.
uses: prompter-base
---
# Craft Prompter · FLUX Video
Scene.ai Studio · craft skill · SAI-PFV-CF47

## Needs
Everything prompter-base lists, and `workflow_info` of the workflow in use. If it shows a slot or a limit that differs from this page, it wins.

## Steps

### 1. What these models take in Studio
| | |
|---|---|
| Models | FLUX 3.1 Video, FLUX 3 Video |
| Clip length | 5 to 20 seconds |
| Shapes | 16:9, 9:16, 1:1, 4:3, 3:4 |
| Resolutions | 720p, 1080p |
| Frames | 3.1: first only · 3: first and last |
| Reference pictures | none |
| Sound | 3.1: always made · 3: a setting |

- FLUX 3 Video is the one for controlled shots: give it an opening and a closing still and describe the move between them.
- FLUX 3.1 Video always makes sound; a silent clip says so in its last sentence.

### 2. Route: Frames
These models keep a person's face only from a start picture. For every clip:
1. Make the clip's opening still first: a `generate` step on the picture model with the clip's anchor and the sheets of its cast as references, showing the clip's `opening` in the film's shape. Save it at `/s2v/clips/<n>/start`.
2. Start the video from that still (`start_from`). Where the model takes a last frame and the end must land exactly, also make an end still the same way and give it as the last frame.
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
- Spoken words in quotes with who says them. Sound as one short last sentence ("rain on tin, a distant siren").
- Words the picture must show go in quotes with where they sit.
- Never write length, shape, resolution or quality into the prompt.

### 4. The step
As prompter-base step 7. The clip's length is rounded up to a length the model offers.

## Saves
`/s2v/clips/<n>/video`.

## Next
As prompter-base.

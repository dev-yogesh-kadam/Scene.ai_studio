id: prompter-base
title: Craft Prompter · Shared rules
version: 2
owner: Scene.ai Studio
mark: SAI-PB-3W8H
craft: true
stage: 8 Generate
desc: The rules every video prompter shares: inputs, references, sound, continuity, the step
description: Use when a planned clip is about to be sent to any video model inside a film run. Holds what all model prompters share: which inputs a clip brings, which references to keep when there are too many, how to bind each reference, sound and voice rules, continuity bindings and how the generate step is built. Loaded once per run together with the one prompter of the chosen model.
---
# Craft Prompter · Shared rules
Scene.ai Studio · craft skill · SAI-PB-3W8H

A prompter never changes what happens in a clip. It decides only how the clip is wired, worded and sent. The model's own prompter gives the layout of the prompt; this skill gives everything else.

## Needs
Call `workflow_info` once per run for the chosen video workflow. Its settings, reference slots, limits and prompt tips are the truth for this Studio and win over anything written in a prompter.

Per clip, read exactly these paths (never a whole folder):
- the clip: `/s2v/clips/<n>` (scene_n, goal, cast, location, opening, shots, end_state, locks, duration);
- continuity, when it ran: `/continuity/clips/<n>`;
- only the sheets the clip's `cast` names, in the look it names;
- the anchors whose `clips` hold n: `/anchors/<k>` (image, positions, from_shot);
- each speaker's voice sample, when the user gave one; the clip's recorded lines, with an audio input;
- `/s2v/setup` (style_prompt, aspect_ratio, resolution, video_model);
- `/copyright/never_say`, when the story was changed.

Called from **Ad film** or **Reel**, the shot's folder is the clip: `/ad/shots/<m>` or `/reel/shots/<m>` (picture, in_frame, motion, move, angle, size, length_s, check). The shape and the look come from `/ad/brief` or `/reel/brief`, there is no continuity record, and the video is saved at the shot's own `video` path.

With no written clip (a user asks for one shot directly), write only what the user said. Add no camera, light or acting they did not ask for.

## Steps

### 0. Read the one sheet for the model
Right after this skill, read exactly one model prompter with `read_skill`, never two:

| Video model | Sheet |
|---|---|
| MiniMax H3 (all of them), Mischief 2 | `minimax-h3-shots` |
| Seedance 2.5, 2.6 and their Flash | `seedance-2-5-shots` |
| Seedance 2.0, Fast, Mini | `seedance-2-shots` |
| Wan 3.0, Prime | `wan-3-shots` |
| Veo 3.1 | `veo-shots` |
| Gemini Omni | `gemini-omni-shots` |
| Grok Imagine Video | `grok-imagine-shots` |
| FLUX Video | `flux-video-shots` |
| HappyWan | `happywan-shots` |
| HappyHorse | `happyhorse-shots` |
| Runway Gen-4.5 | `runway-gen-shots` |
| Hailuo 2.3, Mischief 1 | `hailuo-shots` |
| Muse Video 2, HeyGen Video | `words-only-shots` |
| any other | `prompter-general` |

### 1. Choose the route from what the workflow takes
| The workflow takes | Route |
|---|---|
| reference pictures | **References**: sheets and anchor go in as pictures; identity comes from them. The default for a story. |
| only a first frame (and maybe a last) | **Frames**: first make the clip's opening still on the picture model, with the anchor and sheets as its references, then start the video from that still. Describe only movement and camera. |
| words only | **Words**: identity lives in one short fixed description per person, repeated word for word in every clip. Tell the user once that faces may drift on this model. |

A step gives frames or reference pictures, never both, unless `workflow_info` says the workflow takes both.

### 2. Too many references
When the clip has more than the slots allow, keep in this order and drop the rest: what the user or the inputs named · sheets of people who speak on screen · the place's sheet · the source video · recorded lines · sheets of silent people · props. Dropped subjects are carried by words. Say in the reply which were dropped.

Recorded lines are all or nothing for a scene. If they do not all fit (count or total length), wire none, let the model voice the lines, and report that scene as needing a lip-sync pass. Never wire some lines and leave others: the lines go to the wrong mouths.

### 3. Bind every reference
- Wire only what has a job. Never cite a tag that is not wired. Never cite a subject's tag in a shot where that subject is not seen: the model forces it into frame.
- One line per wired reference, one subject per line, saying what to take from it: a person "face, hair and clothing only"; a place "layout, architecture and light only, ignore any people in it"; a prop "shape, material and colour only"; a motion clip "movement, camera and pace only, not its people or place".
- Order of pictures: anchors first, in order, then the sheets the cast names, then any continuity grid last. Tags follow slot order (@Image1, @Image2 …).
- Identity in words stays short: age, build, the features that tell people apart, and what the action needs. Long descriptions fight the picture. Small text, logos and key colours are also said in words.
- One picture, one subject. A sheet of one person never defines two people. Several views of one person: say they show one person.
- Never use a frame taken from a made clip, or a review sheet, as someone's identity. Identity always comes from sheets.
- An **anchor** is bound as: it shows where everyone stands, the place and its light when Shot <from_shot> begins; take placement, layout and light only, not its camera or framing; later shots follow the shot list. It is never a first frame. Its `positions` go into the opening. In a scene split over clips, `from_shot` is renumbered to this clip's own shots.
- No name from `/copyright/never_say` appears in any prompt; use its replacement.

### 4. Sound and voices
- **A voice sample** (a speaking person with a sample, on a workflow with a reference sound slot): bind it to that person only: match its tone, accent, pace and pitch; never for anyone else. Silent people get none.
- **Recorded lines** (an audio input, on such a workflow): one slice per line (`film` op `slice` at the line's times, `"pad": 2` for a line under 2 s), in dialogue order, never joined, and no voice samples beside them. Bind each twice: on the speaker ("these clips belong only to <name>") and at the moment it lands ("<name> speaks @AudioN here, lips following it word for word; nobody else's lips move"). Add the lock: the recorded lines are used exactly as they are; nobody says a word that is not in them. The clip's length is at least the lines' lengths plus the action between them.
- A workflow with no sound slot: write spoken lines in the prompt in quotes with the speaker. A scene that must keep a recorded voice is lip-synced after the clip is made (`video/@lip_sync` with the clip and its stretch of the recording).
- Narrator lines are never put in a clip. They go under the cut.
- Sound is a setting of the step, on whenever there is speech, a sound or a wired sound. The prompt never says "with audio".

### 5. Continuity bindings (the continuity skill says which)
- **Chain**: the kept clip before is in the Reference video slot: it shows this same scene up to the moment this clip starts; this clip begins the instant after its last frame, same place and light, no pause, no fade. Sheets are still wired for identity. Add the lock "each subject stays one continuous instance: no doubles, no splitting".
- **Board grid**: a picture that shows the scene so far as numbered panels in time order; the highest number is the exact state this clip opens from; lower panels are history; show none of its numbers or edges.
- **Recall grid**: bind it with its `panel_lines`, word for word, with its tag in place of "this grid".
- **By words** (no grid, no video): the opening states the earlier clip's end state as a present fact (positions, postures, props, light). Never write "previous", "earlier" or a clip number: the model has not seen another clip.

### 6. What goes into the prompt
- Every line comes from the inputs. The prompter only places it.
- `style`: `/s2v/setup/style_prompt` word for word, then the era and world from `/director/episode`.
- `opening` and `end_state`: continuity's when it wrote them, else the clip's. `locks`: the clip's plus continuity's.
- Shots in order, each: picture, who is in frame, movement, size, lens, angle, camera move, tone, length; a spoken line inside its shot as NAME says "<line>".
- Acting is written as what can be seen ("her knuckles whiten on the glass"), never a feeling with no sign.
- Never write shape, length, resolution, frame rate or sound switches into a prompt. They are settings.

### 7. The step
One `generate` step per clip on the chosen workflow: the finished prompt; references through `uses` (ref_1, ref_2 … in tag order); `save_to` `/s2v/clips/<n>/video`; `shot_number` n; `check`: what must not go wrong in this clip; length from the clip's `duration`, rounded up to what the workflow offers; shape and resolution from `/s2v/setup`. Do not ask the user for length, shape or sound.

### 8. Report
In the reply, briefly: what was sent, which references were dropped, which settings were forced by the model, and anything the model cannot do (sent back with the reason). None of this goes into the prompt.

## Saves
`/s2v/clips/<n>/video` (the library id is then at `/s2v/clips/<n>/video/item`).

## Next
The continuity skill's after-clip step, then the next clip.

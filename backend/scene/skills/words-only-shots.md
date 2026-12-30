id: words-only-shots
title: Craft Prompter · Muse Video 2 and HeyGen Video
version: 1
owner: Scene.ai Studio
mark: SAI-PWO-4502
craft: true
stage: 8 Generate
desc: A planned clip → a prompt and step for Muse Video 2 and HeyGen Video
description: Use when a clip must be generated on Muse Video 2, HeyGen Video. Gives what these models take in Studio, the route to keep people and places the same, and how to word the prompt. Follow it together with prompter-base. Not for other video models.
uses: prompter-base
---
# Craft Prompter · Muse Video 2 and HeyGen Video
Scene.ai Studio · craft skill · SAI-PWO-4502

## Needs
Everything prompter-base lists, and `workflow_info` of the workflow in use. If it shows a slot or a limit that differs from this page, it wins.

## Steps

### 1. What these models take in Studio
| | |
|---|---|
| Models | Muse Video 2, HeyGen Video |
| Clip length | Muse Video 2: 4 to 30 seconds · HeyGen Video: 5 to 30 seconds |
| Shapes | 16:9, 9:16, 1:1, 4:3, 3:4 |
| Resolutions | Muse: 720p · HeyGen: 480p, 768p, 1080p |
| Frames | none |
| Reference pictures | none |
| Sound | always made |

- These take words only: no start still, no sheets. Route is Words.
- Good for a single clip, an ad idea or a storyboard try. For a story with returning people, tell the user once that faces will change between clips and name a model that takes references or a first frame.
- HeyGen Video makes speech, ambience and effects in one go: put each spoken line in quotes with its speaker.

### 2. Route: Words
Identity lives in words. Write one short fixed description for each person (age, build, hair, clothing, one telling feature) and repeat it word for word in every clip. Continuity is by words: the opening states the earlier clip's end state as present fact.

### 3. The prompt: plain prose, most important first
50 to 180 words. No labels, no lists. In this order:
1. the subject and how it looks (the fixed description, word for word);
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

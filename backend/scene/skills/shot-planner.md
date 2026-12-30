id: shot-planner
title: Craft Director
version: 6
owner: Scene.ai Studio
mark: SAI-DR-4H8K
craft: true
stage: 5 Plan
desc: Story → episode plan and scene list; hands each scene to its scene skill
description: Use when a finished story or script must become a shot plan before anything is generated. Reads the whole story once, writes the episode plan and the list of scenes, gives every scene one type (general, fantasy, romance, romantasy, horror), then has each scene planned by that type's scene skill. Works for any video or image model. Not for a single clip, an edit or motion graphics.
uses: director-shots, director-general, director-fantasy, director-romance, director-romantasy, director-horror
---
# Craft Director
Scene.ai Studio · craft skill · SAI-DR-4H8K

The story is fixed. This skill never changes a word of it. It decides only what the viewer sees. It writes two things itself, the episode and the scene list; every scene's beats and shots are written by a scene skill.

## Needs
Read from state with `state_read`. Never ask the user for any of these.
- `story`: the path of the story (`/script/story`, or `/copyright/script` when it was changed). Required.
- `characters`, `locations`, `props`: the sheet paths, each with its look, layout and palette.
- `style`: the style words. None given: realistic.
- `aspect_ratio`. None given: 16:9.
- `lines`: only with an audio input, the timed lines (`/s2v/input/lines`).

## Steps
Do each step in its own round and go straight through. Do not stop to ask the user.

### 1. Clear and write the episode
Clear an older plan first (`state_write` `/director` with `{}`), then write `/director/episode` from the whole story:

| Field | What it holds |
|---|---|
| `story` | One line: who wants what or whom, what blocks them, what is different at the end. |
| `arc` | The viewer's feeling scene by scene, as a chain (shame → heat → hurt → hope → hook). |
| `leads` | Who has the upper hand at the start. For each lead one small body tell that gives away what they hide (a jaw that sets, fingers that close, a glance that drops). |
| `world` | Who holds money, rank or power and where each lead stands. Any magic or power: its look and what triggers it. The cast, main places and props exactly as their sheets show them. Any look that changes for good, with the scene where it changes. |
| `style` | The style words. On realistic, write every picture as a real camera would record it: true skin, cloth, metal, stone, real light, real lens depth. |
| `era` | One era for the whole piece: the story's own, else today, in the city and country that the names and the language suggest. Clothes, vehicles, phones and props all belong to it. Light comes only from sources that exist there (sun, moon, window, lamp, candle, fire, city glow through glass, a screen). No neon or glow strips outside a club. |
| `opening` | The first picture, already moving. If the story starts from something that happened (a betrayal, a death, a curse, a public shaming), show it happening, not only what it left behind. |
| `throughline` | The first picture, the last picture, and one motif from the story (an object or a gesture) that changes between the two. |
| `hinges` | The scene numbers after which a choice can never be taken back. |
| `echoes` | Which later scene pays off which earlier scene, by number. |

Anything that returns (a look, the motif, a power, a car) gets one fixed description here. Every shot that shows it repeats that description word for word.

### 2. Write the scene list
Start a new scene where the story's beat changes, most often every 10 to 30 seconds of screen time. A list in the story (a tour of places, a row of losses) is one montage scene. Write each scene to `/director/scenes/<n>` with only these four fields:

- `type`: one type, decided by how the scene ends.
  - `romance`: two people pulled together or pushed apart, and nothing magical is seen in this scene, whatever the rest of the story has.
  - `romantasy`: the same, but this scene itself shows magic, a bond, a curse or a creature.
  - `horror`: a threat played for fear: a haunting, a possession, something hunting, a death or what it left.
  - `fantasy`: magic, powers, creatures, battles, a system or the rules of the world, with no love story at the centre of the scene.
  - `general`: everything else.
- `location`: the place, by its sheet name.
- `seconds`: its screen time. Count every word that is read or spoken in it at about 2.5 words a second, and add about 2 seconds for each action that plays with no words over it. With `lines`, use the lines' own start and end times instead.
- `text`: its part of the story, word for word. Every sentence of the story sits in exactly one scene.

### 3. Load the shot rules and the scene skills
`read_skill` **director-shots** once. Then `read_skill` one scene skill for each type that is in the list: `director-general`, `director-fantasy`, `director-romance`, `director-romantasy`, `director-horror`. Do not load a type the list does not have.

### 4. Plan the scenes
One round per scene, in order. Plan the scene with its own type's skill and with director-shots; a scene skill of another type never applies to it. Add the result to `/director/scenes/<n>` and keep its `type`, `location`, `seconds` and `text` as they are. When a scene skill has an "Episode addition", write it once, in a round of its own, before the first scene of that type.

### 5. Close
`state_check` that every scene has `beats` and `shots`. Then tell the header skill the plan is ready. Do not post the plan in the chat: the header skill decides what the user sees.

## Saves
```
/director/episode          story · arc · leads · world · style · era
                           opening · throughline · hinges · echoes
                           <type>: what that scene skill adds
/director/scenes/<n>       type, location, seconds, text                       (this skill)
                           subtype, weight, feeling, grammar, exception, tone, pace, build   (scene skill)
/director/scenes/<n>/beats/<b>    text, mode, instruction
/director/scenes/<n>/shots/<m>    beat, picture, in_frame, motion, move, angle, size, length_s, exception, echo_of
```

## Next
Back to the skill that called this one. After the plan is saved, this skill, director-shots and the scene skills are no longer needed in context: later stages read `/director` from state.

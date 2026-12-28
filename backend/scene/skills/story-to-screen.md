id: story-to-screen
title: Script to Video
version: 5
desc: Script, idea or brief → video, images or a detailed script
description: Use when the user wants a script, idea or brief turned into a video, a set of images or a detailed script ("script to video"). Runs the craft skills in order (narrative → look-book → shot-planner → blocking → continuity → prompter) and owns every choice between them: the questions, the models, and what each skill is given. Not for a single image or one-off clip.
words: \b(script[- ]to[- ]video|(turn|make|convert) (this|my|the) (script|story|audio|brief|idea|screenplay) (in)?to (a )?(video|film|movie|images|pictures|storyboard))\b
---
# Script to Video

```
1 Input → 2 Setup → 3 Story → 4 Assets → 5 Plan → 6 Clips → 7 Anchors → 8 Generate
```
**Studio:** 0 Is this a film? comes first and 9 The cut last: both are the studio's own.
This skill only runs the workflow. Load each craft skill with `load_skill` when its step comes and tell it the exact state paths to read. Never point a skill at a whole folder: name the one clip, and only the sheets that clip needs.

## 0 — Is this a film? (Studio)
This skill is also given to a message that asks for a video when the user picked no skill, so check first, before any question of this skill:
- Not a request now (what the user usually makes, a question about videos, an opinion): answer it in "reply", plan nothing, and ask none of this skill's questions.
- One clip: one subject doing one thing, at most 15 s, no script and no audio given ("a 5 second video of a cat"): make it as one step on a video workflow, in the shape and length the message says (else 16:9 and 5 s), and skip every step below. Say in one line that a longer film from a script or an audio is one message away.
- Anything else (a script, an audio, a story, several scenes or people, longer than one clip): go on with step 1.

## 1 — Input
First, before anything else, AskUserQuestion: "What are you starting from?" with the options Idea, Brief, Script, Broken script. Skip it when the message already carries the material; its kind is then read from it. Then take what they paste or upload, as given. Images the user attached go to look-book as `characters`, `locations`, `props`. Voice samples they attach are saved per speaker.

**Studio:** an attached sound is a fifth kind, Audio (an episode, a voiceover, a song with words), the studio's own. It is never an option of the question (a question here takes four): a message with a sound attached already carries its material. Transcribe it (Transcribe audio: `audio/@transcribe`, speaker labels on; the script as SCRIPT when there is one), then transcript into /s2v/input/lines. The speakers take the script's names (transcript with "value"), anyone else a short working name, the narrator "narrator". The lines are the script, of kind Script, so step 3 keeps it word for word; the audio's length is the runtime (/s2v/input/runtime), and the audio is kept for the cut (/s2v/input/audio). A voice sample is kept as a NeuralCore entry of type voice ("Maya's voice").

Save `/s2v/input`: kind, script, voices/<name>. **Studio:** an audio input also keeps lines, runtime and audio there.

## 2 — Setup
The mode the user picked in the chat decides the models, and the models decide the prompter and the continuity methods. The agent sees the mode as a note on the turn: "Available video models for this conversation: …" and "Available image models for this conversation: …". No note: the picker is on automatic; use `seedance_2_5` and `seedream-5-0-pro`.

| Video model | Prompter | Continuity |
|---|---|---|
| `seedance_2_5`, `seedance_2_5_flash`, `seedance_2_6`, `seedance_2_6_flash` | seedance-2-5-shots | Board, Recall |
| `seedance_2_0`, `seedance_2_0_fast`, `seedance_2_0_mini` | seedance-2-shots | Board, Recall |
| `wan_3_0`, `wan_3_0_prime` | wan-3-shots | Board, Chain, Recall |
| `minimax_h3`, `minimax_h3_max` | minimax-h3-shots | Board, Recall |

A video model with no prompter: tell the user which models this skill supports and stop. Chain is left out where video-to-video is weak (Seedance 2.0) or missing (MiniMax). **Studio:** Seedance (2.0, 2.5 and 2.6) takes no reference video and no reference sound here, so it has no Chain and no voice slots.

**Studio:** every model is a workflow of its own, `<kind>/@<model id>` (`video/@seedance_2_5`, `image/@seedream-5-0-pro`), made by a provider; the workflows the chat chose are the turn's note of available models, and a model in the table is its row's whatever the chat calls it. The other video models the studio lists (Kling 4, Gemini Omni, Grok Imagine, Happy Horse, FLUX 3 Max) have no prompter: the stop above names the table's models. A model the studio does not list (switched off in the console) is not offered.

One AskUserQuestion round:
1. **Convert the script into:** Video, Images, Detailed script.
2. **Aspect ratio:** 16:9 (Default), 9:16, 1:1.
3. **Resolution:** the video model's resolutions in `video_create_edit`, 720p (Default). **Studio:** the video model's own resolutions (its "resolution" setting), the lowest the Default (the quickest and cheapest): Seedance 2.5's are 480p (Default), 720p and 1080p; Wan 3's the same; MiniMax H3 Max's 480p, 768p and 1080p. 4K is an upscale after the cut (Upscale video on the canvas), said in one line when asked. Asked unless the conversation's direction already has a "Resolution:" line.
4. **Continuity method (video only):** the model's methods; Chain (Default) where it is offered, else Board (Default). **Studio:** the table's methods; Chain puts the clip before in the model's Reference video slot (@Video1).

A question left with one option is not asked; that option is used. Answers that don't apply are ignored: continuity for Images and Detailed script; resolution for Images (the mode sets it) and Detailed script; aspect ratio for Detailed script.

**Style** (Video and Images only): once every answer is in, show the style picker: `preset_search` with `query:` every sub-category the <presets> block lists for `art-styles`, space-separated and nothing else (e.g. "anime illustration painterly realistic"; a style sharing no word with the query is dropped from the card), `categories: ["art-styles"]`, `limit: 20`, `present_to_user: true`. The user's pick is the style for the whole run and never changes. Save its slug and its `body.prompt` word for word, never paraphrased. A skip or no results: realistic. **Studio:** the art styles are preset_search's category art-styles ("op" "art-styles" with an empty "query" lists them all). Until the picker card exists, ask with "question", up to four of them, realistic first; keep the pick's id as style_preset and its "words" as style_prompt, word for word.

Save `/s2v/setup`: output, aspect_ratio, resolution, continuity, style_preset, style_prompt, video_model, image_model, prompter.

## 3 — Story
A full script (`kind` Script) for Video or Images skips this step: save `/s2v/input/script` word for word at `/script/story`. Otherwise, AskUserQuestion: "How long should the story run?" with the options 1 min, 3 min (Default), 5 min, 8 min; skip it when the user already named a length. Save the answer as `/s2v/input/runtime`, then load **narrative** with `script`: `/s2v/input/script` and `runtime`: `/s2v/input/runtime`. It posts the story in chat and saves it at `/script/story`. Detailed script ends here.

**Studio: copyright.** Video and Images, before step 4: load **copyright-guard** with `script`: `/script/story`. Nothing flagged: go on to step 4 without a question. Something flagged: it posts its table and asks its one question.
- **Yes:** `/copyright/script` is the story for every later step, wherever this skill says `/script/story`; `/script/story` stays as written. With an audio input, the spoken lines stay as recorded: say that the recording still has the original names; only looks and prompt words change.
- **No:** the script stays as written.

Either way the studio's own content check still runs on every plan.

## 4 — Assets
Load **look-book** with:
- `script`: `/script/story` (`/copyright/script` when copyright-guard changed it);
- `style`: `/s2v/setup/style_preset` and `/s2v/setup/style_prompt`;
- `characters`, `locations`, `props`: the user's images.

It asks the references question and saves the sheets at `/characters`, `/locations`, `/props`.

**Studio:** when `/copyright` says `changed`, load copyright-guard again with the sheets for its sheet check (§4) before step 5.

## 5 — Plan
Load **shot-planner** with:
- `story`: `/script/story` (`/copyright/script` when copyright-guard changed it);
- `characters`, `locations`, `props`: the sheet paths look-book saved;
- `style`: `/s2v/setup/style_prompt`;
- `aspect_ratio`: `/s2v/setup/aspect_ratio`;
- `lines`: `/s2v/input/lines`, when there is an audio input.

It saves the plan at `/director`, each scene with its `seconds`. Every scene's beats and shots are saved before step 6 starts.

## 6 — Clips
Video only. One clip per scene, one generation each, packed from `/director/scenes/<n>/shots`. A scene longer than the video model's longest clip in `video_create_edit` splits at shot cuts into the fewest near-equal clips. A flashback beat starts its own clip. A scene under 4 s joins the next scene's clip (the last scene joins the one before). Clips are numbered across the whole piece. **Studio:** a clip's lengths are the video model's own, its "duration_seconds" (Seedance 2.5 and Wan 3: up to 30 s; Seedance 2.0 and MiniMax H3: up to 15 s). With an audio input, a clip holds whole lines: it starts and ends on its lines' times (/s2v/input/lines), its shots fitted to them (the timing tool works the frames out), and a clip break falls between two lines.

Each clip is written with the prompter's field names, read off the plan and the sheets:

| Clip field | From |
|---|---|
| `scene_n` | its scene |
| `goal` | one line: what this clip shows, who, where; its beats' instructions |
| `cast` | everyone and everything in its shots' `in_frame`, by the names of their sheets, in the look worn here ("Maya - torn sleeve · Kitchen - night · Lantern"); anyone with no sheet as the plan describes them |
| `location` | the place: its layout from the location sheet, the scene's tone, time and weather |
| `opening` | frame one: who is where, facing, gaze, props held (a later clip of a scene: the frame the clip before ends on) |
| `shots` | its shots in order, each: picture — in frame — motion — size · lens · angle · move — tone — length; dialogue as NAME says "<line>" inside its shot |
| `end_state` | the frame its last shot ends on: positions, who holds what |
| `locks` | who and what is on screen and in what state (looks, wounds, props held), screen direction, and "N cuts exactly, only where stated" |
| `duration` | its shots' lengths added up, rounded up to the next whole second |

Save each at `/s2v/clips/<n>`.

## 7 — Anchors
Video and Images. Load **blocking** with `plan`: `/director/scenes`, `clips`: `/s2v/clips` (Images: no clips, so each shot is its own clip, `<scene>_<shot>`), and the sheet paths look-book saved. It saves `/anchors/<k>`, each with the clips it serves.

## 8 — Generate
**Images:** one `image_create_edit` per planned shot, all in one response, with `/s2v/setup/image_model`: the shot's picture frozen at the peak of its action, who is in frame and where, its size, lens, angle and tone, then `/s2v/setup/style_prompt` word for word, as the prompt; references: every `/anchors/<k>` whose `clips` holds `<scene>_<shot>` first, then the sheets of everyone and everything in frame, in the looks worn; the aspect ratio from `/s2v/setup`. With an anchor, the prompt opens "Keep the place, its light and where each figure stands from Image 1; the camera is this shot's." Save each at `/s2v/frames/<scene>_<shot>/image`. **Studio:** the image model is Seedream 5.0 Pro (`image/@seedream-5-0-pro`, up to 10 reference pictures) unless the chat chose another. Each frame is a "generate" step with "save_to" "/s2v/frames/<scene>_<shot>/image" (its library id is then at .../image/item), its references in the model's numbered reference pictures in that order, and Image 1 is named as the model's "references" say (image 1, image 2 …).

**Video:** clip by clip in order, from clip 1. For each clip n:

1. **Continuity**, by the method:

   | Method | A scene's first clip | A later clip of the same scene |
   |---|---|---|
   | Chain | normal generation | clip-relay |
   | Board | normal generation | still-grid |
   | Recall | callback-frames | callback-frames |

   Load it with: clip `/s2v/clips/<n>`, the clip number n, previous video `/s2v/clips/<n-1>/video`, and Board's grid `/continuity/board/<scene>`. It saves its fields at `/continuity/clips/<n>`, and runs its own after-clip step before the next clip.

2. **Prompter**, given exactly these paths: clip `/s2v/clips/<n>`; continuity `/continuity/clips/<n>` when it ran; only the sheets the clip's `cast` names, in the look it names ("Maya - torn sleeve" → `/characters/maya/looks/torn_sleeve`, "Kitchen - night" → `/locations/kitchen/sheets/night`); `/s2v/input/voices/<name>` for each speaker in the clip, when the user gave one; setup `/s2v/setup`. The clip's fields go in as named, plus:

   | Prompter field | From |
   |---|---|
   | `anchor` | every `/anchors/<k>` whose `clips` holds n, in order: its image, positions and `from_shot` (the scene's shot its staging begins on). When a scene is split into several clips, `from_shot` is turned into this clip's own shot number: a staging that began in an earlier clip starts at Shot 1 |
   | `opening`, `end_state` | continuity's when it wrote them, else the clip's |
   | `locks` | the clip's, plus continuity's |
   | `style` | `/s2v/setup/style_prompt` word for word, then the era and world from `/director/episode` |
   | `characters`, `props` | the sheets above; each speaker's voice as their `voice_sample` |
   | `shot_number` | n |
   | `aspect_ratio`, `resolution` | `/s2v/setup` |
   | `audio` | on |
   | `copyright_map` | `/copyright/never_say`, when copyright-guard changed the script |
   | `mode`, `direction`, `source_video`, `grid` | continuity (Board: its grid and highest panel; Recall: its grid and `panel_lines`) |

   Save the video at `/s2v/clips/<n>/video`.

   **Studio:** each clip is one "generate" step on the chosen video model (`video/@seedance_2_5` unless the chat chose another) with "save_to" "/s2v/clips/<n>/video" (its library id is then at /s2v/clips/<n>/video/item, so the previous video is "$state:/s2v/clips/<n-1>/video/item"), "shot_number" n and "check" naming what must not go wrong in it. The prompter puts every picture in the model's numbered reference pictures through "uses" (ref_1, ref_2 … in order: the anchor first, then the sheets the clip's `cast` names), each cited as its "references" say (@Image1 …); each speaker's voice sample in a reference audio slot (@Audio1 …); under Chain the previous video in its Reference video slot (@Video1). Seedance has neither slot here: no voice sample, no `dialogue_clips` and no @Video1; its spoken lines are written in the prompt, and a scene that must keep a recorded voice is lip-synced after the clip is made (below). With an audio input, on a model with reference audio slots, the clip's lines are its `dialogue_clips`: each line's own stretch of the recording (film slice at the line's times, "pad" 2 for a line under 2 s), in dialogue order, wired as the prompter's §4 says, so the lips follow the recording in the clip itself; a recording with music or noise under the voice is sliced from its separated voice (Separate voice, `audio/@separate_voice`). Where the prompter leaves a scene's clips unwired (over the model's sounds), the clip is lip-synced after it is made: a "generate" step on Lip sync (`video/@lip_sync`) with the clip and its stretch of the recording in its Voice track, and that step's video is the clip's. Narrator lines are never put in a clip: they go under the cut.

Under Chain and Board, a scene's first clip waits on nothing and can go out alongside the others.

**Studio:** a clip or picture the provider refuses for copyright: load copyright-guard with `blocked` (its prompt, references and error) and follow its §5, one fix as that shot's retake, inside the studio's own retake rules, never an extra try.

## 9 — The cut (Studio)
Video only, once every clip is kept: one "assemble" step with the kept clips in order (music only when the user wants it). With an audio input, the film tool's op film with the clips and /s2v/input/audio instead, so the recording plays under the pictures; subtitles if asked.

**The narrator's voice.** A story with narration (narrative's narrated episode; no audio input) has its narrator voiced for the cut: pick one voice with the voices tool (the story's language, e.g. "hi-IN"; a "narrator" or warm voice) and keep it for the whole piece (/s2v/setup/narrator_voice). Each narration passage that plays over a clip is one "generate" step on Voiceover (`audio/@speech`) with its words word for word as the prompt and that voice in its "Voice id", saved at "/s2v/narration/<n>" (n: the clip it plays over). Once the "assemble" step has made the film, one ffmpeg call lays each passage in at its clip's start ("adelay") with the film's own sound ducked under it (ffmpeg-recipes: "A voice over music, the music ducked under it"), kept as the film; a clip shorter than its narration is held on its last shot, never the narration cut. It is voiced unless the user said not to; the reply says so in one line, with the voice's name, and a "no narrator" from the user leaves the cut without one.

## State
```
story-to-screen       /s2v/input                 kind, script, runtime, voices/<name>
                      /s2v/setup                 output, aspect_ratio, resolution, continuity, style_preset, style_prompt, video_model, image_model, prompter
                      /s2v/clips/<n>             scene_n, goal, cast, location, opening, shots, end_state, locks, duration, video
                      /s2v/frames/<scene>_<shot>/image
narrative   /script/story
copyright-guard   /copyright (status, never_say, script)   /copyright/entities/<slug>   /copyright/blocks/<n>
look-book  /characters/<name>      /locations/<name>      /props/<name>
shot-planner        /director/episode       /director/scenes/<n>   /director/scenes/<n>/beats/<b>   /director/scenes/<n>/shots/<m>
blocking          /anchors/<k>
continuity            /continuity/clips/<n>   /continuity/board/<scene>   /continuity/recall/keyframes/<k>
```
**Studio:** an audio input adds /s2v/input/lines, runtime and audio; a voiced narrator adds /s2v/setup/narrator_voice and /s2v/narration/<n>. A result's library id is at <path>/item: /s2v/clips/<n>/video/item, /s2v/frames/<scene>_<shot>/image/item, /anchors/<k>/image/item.

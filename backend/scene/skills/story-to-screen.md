id: story-to-screen
title: Script to Video
version: 8
owner: Scene.ai Studio
mark: SAI-SV-2R9J
stage: header
desc: Script, idea, brief or audio → a film, a set of images or a detailed script
description: Use when the user wants a script, an idea, a brief or a voice recording turned into a film of several shots, a set of story images or a detailed script. Runs the craft skills one stage at a time (Script Writer, Copyright Guard, Asset Designer, Director, Anchor, continuity, the model's Prompter, Review, Sound) and owns every question to the user, every model choice and what each craft skill is given. Not for one single clip or picture, an edit of an existing video, or motion graphics.
uses: narrative, copyright-guard, look-book, shot-planner, blocking, clip-relay, still-grid, callback-frames, prompter-base, every model prompter, review-retake, sound-voice, captions, indian-languages, motion-director, motion-graphics
---
# Script to Video
Scene.ai Studio · skill · SAI-SV-2R9J

```
0 Check → 1 Input → 2 Setup → 3 Story → 4 Assets → 5 Plan → 6 Clips → 7 Anchors → 8 Generate → 9 Review → 10 Cut and sound
```

This skill only runs the work. Each stage has one craft skill.

**How craft skills are used here**
- Load a craft skill with `read_skill` when its stage begins, not earlier. Give it exact state paths. Never point it at a whole folder: name the single clip and just the sheets it uses.
- A craft skill never asks the user anything except the one question its own text names. All other questions are in this skill.
- When a stage is finished and saved, its craft skill is done. Later stages read its results from state, not from the skill's text.
- After a compaction, or when you are unsure where the run stands, `state_read` `/s2v/status` and continue from that stage. Load again only the craft skill of the stage you are in.
- Write `/s2v/status` (stage, clip) at the start of every stage and after every kept clip.
- No `generate`, `assemble` or `sound` step of a stage is written before that stage's craft skill has been read in this conversation. Never do a stage from what you expect its craft skill to say.
- A record with fields is a folder. Write it with one `state_write` at `<path>/*` and an object of its fields (`/s2v/clips/3/*`). Never write an object at the record's own path, because its results are saved inside it (`/s2v/clips/3/video`).

## 0. Check: is this a film?
This skill also comes with a message that asks for a video when no skill was picked. So first:
- Not a request to make something now (a habit, a question, an opinion): answer it, plan nothing, ask nothing from this skill.
- One clip: one subject doing one thing, 15 seconds or less, no script and no audio: make it as one step on a video workflow in the shape and length asked (else 16:9, 5 s) and skip everything below. Say in one line that a longer film from a script or an audio is one message away.
- Design, type, logos, numbers, a greeting, an explainer of words and shapes: that is **motion-graphics**; hand on to it.
- Anything else (a script, an audio, a story, several scenes or people, longer than one clip): go on.

## 1. Input
`question`: "What are you starting from?" Idea · Brief · Script · Broken script. Do not ask when the material is already in the message; read the kind from it. Take what they paste or upload as given. Pictures they attach go to the Asset Designer as characters, locations, props. A voice sample is kept as a NeuralCore entry of type voice ("Maya's voice").

**Audio** is a fifth kind, never an option of the question: a message with a sound attached (an episode, a voiceover, a song with words) already carries its material. Transcribe it (`audio/@transcribe`, speaker labels on), then `transcript` into `/s2v/input/lines`. Speakers take the script's names, others a short working name, the narrator "narrator". The lines are the script, kind Script, kept word for word. The audio's length is the runtime, and the audio is kept for the cut.

Save `/s2v/input`: kind, script, voices/<name>; with audio also lines, runtime, audio.

## 2. Setup
**Models.** Use the video and picture workflows the turn's note of available models lists. A model that Studio does not list for this user is never offered. Call `workflow_info` for the video workflow once. Then:

| Video model | Prompter | Route (prompter-base) | Continuity offered |
|---|---|---|---|
| MiniMax H3 (H3, Max, 2K, all-in-one, fast, flex), Mischief 2 | minimax-h3-shots | References, where the workflow has reference slots; else Frames | Board, Recall |
| Seedance 2.5, 2.6 and their Flash | seedance-2-5-shots | References | Board, Recall |
| Seedance 2.0, Fast, Mini | seedance-2-shots | References | Board, Recall |
| Wan 3.0, Prime | wan-3-shots | as `workflow_info` shows | Board, Recall; Chain only with a Reference video slot |
| Veo 3.1 (all) | veo-shots | Frames | Board, Recall |
| Gemini Omni | gemini-omni-shots | Frames | Board, Recall |
| Grok Imagine Video | grok-imagine-shots | Frames | Board, Recall |
| FLUX Video | flux-video-shots | Frames | Board, Recall |
| HappyWan | happywan-shots | Frames | Board, Recall |
| HappyHorse | happyhorse-shots | Frames | Board, Recall |
| Runway Gen-4.5 | runway-gen-shots | Frames | Board, Recall |
| Hailuo 2.3, Mischief 1 | hailuo-shots | Frames | Board, Recall |
| Muse Video 2, HeyGen Video | words-only-shots | Words | by words only |
| any other | prompter-general | as `workflow_info` shows | as the route allows |

On the Frames route the continuity stills and grids are references of each clip's opening still (made on the picture model), not of the video step. If the chosen model cannot make the asked shape or a story with returning people (Words route), say so in one line and name a listed model that can, before any question.

**One `questions` card:**
1. **Make the script into:** Video · Images · Detailed script.
2. **Shape:** 16:9 (default) · 9:16 · 1:1, only the shapes the model makes.
3. **Resolution:** the model's own resolutions, the lowest as default (quickest and cheapest). 4K is an upscale after the cut; say so in one line if asked. Not asked when the conversation's direction already has a "Resolution:" line.
4. **Continuity (video only):** the methods the table offers; Chain as default where offered, else Board.

A question with one option left is not asked. Answers that do not apply are ignored.

**Style** (Video and Images): after the answers, show the art styles: `preset_search` with "op" "art-styles" and an empty "query"; ask with a `question` of up to four, realistic first. The pick is the style for the whole run. Keep its id as style_preset and its "words" as style_prompt, word for word. Skipped: realistic.

Save `/s2v/setup`: output, aspect_ratio, resolution, continuity, style_preset, style_prompt, video_model, image_model, prompter, route.

## 3. Story
- A full script (kind Script) for Video or Images: save it word for word at `/script/story` and skip the writer.
- Otherwise one `questions` card: "How long should it run?" 1 min · 3 min (default) · 5 min · 8 min (skip if a length was named), and "Narration and music?" Narrator voice and music · Narrator voice only · Music only · Neither, only the clips' own sound (skip what the message already answers, and skip with an audio input). Save `/s2v/input/runtime` and `/s2v/setup/sound`. Then load **narrative** with `script`, `kind`, `runtime`, `form`. It posts the story and saves `/script/story`. "Detailed script" ends here.
- A story in Hindi, Marathi or another Indian language: the writer loads **indian-languages** itself.

**Copyright** (Video and Images, before stage 4): load **copyright-guard** with `script`. Nothing flagged: go on without a question. Flagged: it posts its table and asks its one question. On Yes, `/copyright/script` is the story for every later stage; `/script/story` stays as written. Studio's own content check runs on every plan either way.

## 4. Assets
Load **look-book** with `script` (the story path in use), `style` (`/s2v/setup/style_preset`, `style_prompt`) and the user's pictures. It asks its references question and saves the sheets at `/characters`, `/locations`, `/props`. When `/copyright` says `changed`, load copyright-guard again with the sheets for its sheet check.

## 5. Plan
Load **shot-planner** with `story`, the sheet paths, `style` (`/s2v/setup/style_prompt`), `aspect_ratio`, and `lines` (`/s2v/input/lines`) with an audio input. It loads its own scene skills and saves `/director/episode` and `/director/scenes/<n>` with every scene's beats and shots. Studio reviews the finished plan once.

## 6. Clips
Video only. Each scene becomes one clip and each clip is one generation, built from the shots at `/director/scenes/<n>/shots`.
- A scene longer than the model's longest clip splits at shot cuts into the fewest near-equal clips. A flashback beat starts its own clip. A scene under 4 s joins the next scene's clip (the last joins the one before). Clips are numbered through the whole piece.
- With an audio input a clip holds whole lines: it starts and ends on its lines' times, its shots fitted to them (`timing` works out the frames), and a clip break falls between two lines.

Write each clip at `/s2v/clips/<n>/*`:

| Field | From |
|---|---|
| `scene_n` | its scene |
| `goal` | one line: what the clip shows, who, where; its beats' instructions |
| `cast` | everyone and everything in its shots' `in_frame`, by sheet names, in the look worn here ("Maya - torn sleeve · Kitchen - night · Lantern"); anyone without a sheet as the plan describes them |
| `location` | the place: layout from its sheet, the scene's tone, time and weather |
| `opening` | frame one: where each person is, which way they face and look, what they hold (for a later clip of a scene: the frame the clip before ends on) |
| `shots` | its shots in order: what is seen, who is in frame, the motion, then size, lens, angle and camera move, the tone, the length; a spoken line as NAME says "<line>" inside its shot |
| `end_state` | the frame the last shot ends on: positions, who holds what |
| `locks` | who and what is on screen and in which state, screen direction, and "N cuts exactly, only where stated" |
| `duration` | the shots' lengths added, rounded up to a whole second |

## 7. Anchors
Video and Images. Load **blocking** with `plan` `/director/scenes`, `clips` `/s2v/clips` (Images: each shot is its own clip, `<scene>_<shot>`) and the sheet paths. It saves `/anchors/<k>`.

## 8. Generate
**Images:** one `generate` step per planned shot on the picture model, in plans of twelve steps at most: the shot's picture frozen at the peak of its action, who is in frame and where, size, lens, angle and tone, then the style words. References: each anchor whose `clips` holds `<scene>_<shot>` first, then the sheets of everyone and everything in frame, in the looks worn. With an anchor the prompt opens: "Keep the place, its light and where each figure stands from image 1; the camera is this shot's." `save_to` `/s2v/frames/<scene>_<shot>/image`.

**Video:** load **prompter-base** and the model's prompter once. Then clip by clip from clip 1:

1. **Continuity**, by the chosen method:

   | Method | First clip of a scene | Later clip of the same scene |
   |---|---|---|
   | Chain | normal | clip-relay |
   | Board | normal | still-grid |
   | Recall | callback-frames | callback-frames |

   Give it: the clip path, n, the kept clip before (`/s2v/clips/<n-1>/video`), and Board's grid (`/continuity/board/<scene>`). It saves `/continuity/clips/<n>` and runs its own after-clip step before the next clip.
2. **Prompter**: give it exactly the paths prompter-base lists. It builds one `generate` step and saves the video at `/s2v/clips/<n>/video`.
3. **Audio input**: on a workflow with reference sound slots the clip's lines are wired as the prompter says. Where they are not wired, the kept clip is lip-synced: a `generate` step on `video/@lip_sync` with the clip and its stretch of the recording, and that result is the clip. Narrator lines are never in a clip.

Under Chain and Board, the first clips of different scenes wait on nothing and may go out together.

A clip or picture refused for copyright: load copyright-guard with `blocked` and follow its last step, as that shot's one retake.

## 9. Review
Load **review-retake** when the first clip comes back, and follow it for every clip: look at each clip against its `locks` and `check`, keep or retake inside Studio's retake rules, and never spend a paid try without telling the user. A clip that a later clip builds on (Chain, Board) is reviewed before that later clip is sent. The status stays at stage 8 while clips are still being made; after a compaction, read review-retake again when the next clip comes back.

**The gate before the cut.** A clip whose check failed, or that the review marks for a retake, is never cut in as it is. Retake it. When its retakes are used up, ask in one `question`: Try a simpler version of the shot · Keep this take · Drop the clip. Stage 10 starts only when every clip is kept, accepted by the user or dropped.

## 10. Cut and sound
Video only, when every clip has passed the gate of stage 9.
- One `assemble` step with the kept clips in order. With an audio input: `film` op `film` with the clips and `/s2v/input/audio`, so the recording plays under the pictures.
- Load **sound-voice** before any `sound` step, for what `/s2v/setup/sound` asks: the narrator's voice over the cut, music under it, level and mix. Music and voice are made by its rules, never straight from the setup. A story with narration is voiced unless the user said no.
- Subtitles when asked: **captions**. Title card, lower thirds or end card when asked: **motion-director** first (its spec, from the film's own look and shots), then **motion-graphics** (film titles).
- Show the film with one line on what it is, and offer the changes most worth making in one `question`.

## Saves
```
/s2v/status                 stage, clip
/s2v/input                  kind, script, runtime, voices/<name>, lines, audio
/s2v/setup                  output, aspect_ratio, resolution, continuity, style_preset, style_prompt,
                            video_model, image_model, prompter, route, sound, narrator_voice
/s2v/clips/<n>              scene_n, goal, cast, location, opening, shots, end_state, locks, duration, start, video
/s2v/frames/<scene>_<shot>/image        /s2v/narration/<n>
/script/story               /copyright …            /characters …  /locations …  /props …
/director/episode           /director/scenes/<n>    /anchors/<k>
/continuity/clips/<n>       /continuity/board/<scene>     /continuity/recall/keyframes/<k>
```
A result's library id is at `<path>/item`.

## Next
None. For an edit of the finished film: `edit-video`.

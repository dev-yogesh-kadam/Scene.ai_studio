id: copyright-guard
title: Craft Copyright Guard
version: 1
desc: Finds what in a script points at protected work and, on your yes, changes its names and looks
description: Use when a script, story or scene may point at protected work (a famous film or show scene, a franchise character, a real person, an iconic place or design, a song) so its images or videos could be refused, or a generation was already refused for copyright. Asks the user once; on yes, changes the flagged names, looks and prompt words, with the story and every line otherwise as written. Building block: works inside any workflow. Never triggers on its own: load only when the user or another skill explicitly calls for it.
craft: true
words: (?!)
---
# Copyright Guard

Image and video models refuse prompts and references that point at protected work. This skill finds what in a script points there and, when the user says yes, changes its names and looks, never what happens.

```
1 Find and verify → 2 Ask → 3 Changes → 4 Sheets → 5 After a block
```

**Inputs** (never ask for one, except the §2 question):
- `script`: a script, story or scene, or its state path. Required.
- `characters`, `locations`, `props`: sheet paths, once the sheets exist.
- `changes`: yes or no, when the caller already knows. Missing: ask (§2).
- `blocked`: a refused generation: its prompt, references and error.

With `script` alone, run §1–3; with sheets, §4; with `blocked`, §5. Every pass reads `/copyright` first and builds on it.

**Studio: what this skill never does.**
- It never switches off or gets round the studio's own checks. The content check and the word list run on every plan and every job whatever the user answers here, and the admin's settings have the last word.
- A brand, logo, product or person the user supplied themselves (their attached picture, their NeuralCore entry, their own brand or company) is theirs: Clear, never flagged.
- It changes a design so it is truly a different one. It is never used to disguise a famous character, person or work so that a check or a provider's filter misses it. When the user wants the famous character itself, say in one sentence that the studio can't make it, and go on with the rest.

## 1. Find and verify
List every candidate in the script:
- a named character, person, place, title, brand, song or quoted lyric;
- a design one work owns: a costume, a mark or emblem, a robot, creature or vehicle, a signature prop;
- an unnamed place or thing whose description fits one famous instance (a castle school of magic on a lake);
- a scene that replays a famous film or show scene: its place, people and lines together.

Give each a verdict from what you know; `web` search only the ones you are unsure of. **Studio:** there is no web search: judge from what you know, and web_fetch a page only when the user gave its link. **Flagged:** protected and recognizable: a franchise character, a real person, a title, a branded design, an iconic place or scene. **Clear:** generic archetypes and place types, public-domain figures, common names. Still unsure: flagged. For a flagged screen character, note who played them and that actor's known look.

## 2. Ask
Nothing flagged: save status `clear` and stop.

Otherwise post one block fenced exactly ```csv with header `Original,Type,Verdict,Change`, one row per candidate, the change §3 would make. Then, unless `changes` is given, AskUserQuestion, its only tool call in that response: "Parts of this script come from <work> and can get renders refused. Change their names and looks to avoid copyright?" with the options "Yes" (names, looks and prompt words change; the story and every line otherwise stay word for word) and "No" (everything stays as written; some renders may be refused).

Yes: status `changed`, run §3. No: status `kept`; nothing changes.

## 3. Changes
**Names:** each flagged name gets a replacement of the same flavour and era, clearly distinct, never a sound-alike. Apply it everywhere (story, dialogue, titles) and change nothing else in any line. Save the changed script at `/copyright/script`. **Studio:** the original stays at `/script/story`, untouched. With an audio input, the spoken lines don't change: say in one line that the recording still has the original names, and change only the looks and the prompt words.

**Look**, one fixed description per flagged subject, in positive terms only:
- **Screen character:** keep what the script states, the archetype, role, age, build, wardrobe type, palette family and an animal's breed. Change the face away from the actor who played them, on 2–3 traits they are known for (hair colour or cut, face shape, facial hair), and each signature costume piece, mark or emblem by the smallest step that breaks it.
- **Real person:** keep profession, era, build and the script's wardrobe; a face that is not theirs.
- **Designed character** (robot, creature, mascot): keep its job and size; change its silhouette, colours and signature parts.
- **Place:** keep the type the story needs; change its architecture, materials, palette and signature view.
- **Prop or brand:** a generic design, no logo.

**Never say:** the words no image or video prompt may contain, each with what a prompt says instead (`original → substitute`): every renamed original, the work's title and franchise, its studio, its actors' names, song, score and composer names, and "in the style of" any of them. Music is described by mood, tempo and instruments.

## 4. Sheets
Status `changed` only. `view_image` every sheet of a flagged subject: does it show its §3 look, with none of the original's signature traits? Save `sheet_ok` per subject, and for each miss, list what still points at the original and the change that fixes it.

## 5. After a block
Status `kept`: ask the §2 question once more; on Yes, run §3 before the fixes below. Then read the refused prompt and its references against `/copyright` and fix the first cause that fits, one per retry:
1. A never-say word in the prompt: its substitute instead.
2. A reference of a flagged subject, or of one missed in §1: its look moves one more step from the original, and its sheet is remade.
3. The clip holds a whole famous scene: split it at a cut, so no one clip holds all of it.

Save each at `/copyright/blocks/<n>`.

**Studio:** a refusal comes back as the render's failure (on a paid model: the content filter refused it, and nothing more is tried). This step is the change of approach of the retake the studio's own rules already make, never a try beside it, so the number of paid tries does not grow: one fix per retake, and when the same shot is refused twice, stop rewording and offer another way in "question".

## State
```
/copyright                   status (clear | changed | kept), never_say, script
/copyright/entities/<slug>   original, type, verdict, evidence, played_by, look, replacement, sheet_ok
/copyright/blocks/<n>        generation, cause, fix
```

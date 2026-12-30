id: copyright-guard
title: Craft Copyright Guard
version: 2
owner: Scene.ai Studio
mark: SAI-CG-8M2T
craft: true
stage: 3 Story
desc: Finds what in a story points at someone else's protected work and, on the user's yes, makes it original
description: Use when a story or scene may point at protected work (a known film or show scene, a franchise character, a real person, a famous place or design, a song), so pictures or clips could be refused, or when a generation was already refused for copyright. Asks the user once; on yes, gives the flagged things new names and truly different looks while the events and lines stay as written.
---
# Craft Copyright Guard
Scene.ai Studio · craft skill · SAI-CG-8M2T

Picture and video models refuse prompts and references that point at protected work. This skill finds those points in a story and, when the user agrees, replaces them with original names and designs. It never changes what happens.

## What this skill never does
- It never turns off or goes around Studio's own checks. The content check and the word list run on every plan and job whatever the user answers here, and the admin's settings decide last.
- A brand, logo, product or person that the user supplied (their own picture, their NeuralCore entry, their own company) is theirs: it is Clear and is never flagged.
- A changed design must be a really different design. This skill is not a way to dress up a famous character, person or work so that a filter misses it. If the user wants the famous character itself, say in one sentence that Studio cannot make it and continue with the rest.

## Needs
Never ask for these (only the one question in step 2). Read `/copyright` first on every pass and build on it.
- `script`: the story path. Required.
- `characters`, `locations`, `props`: the sheet paths, once sheets exist (then run step 4).
- `changes`: yes or no, when the caller already knows.
- `blocked`: a refused generation: its prompt, references and error (then run step 5).

## Steps

### 1. Find and judge
List every candidate in the story:
- anything named: a character, a person, a place, a title, a brand, a song, a line of lyrics;
- a design that belongs to one work: a costume, an emblem, a robot, creature or vehicle, a signature prop;
- an unnamed place or thing whose description matches one famous example;
- a scene that replays a famous scene: its place, people and lines together.

Judge each from what you know. There is no web search here; use `web_fetch` only on a link the user gave.
- **Flagged**: protected and recognisable: a franchise character, a real person, a title, a branded design, a famous place or scene.
- **Clear**: common types of people and places, figures in the public domain, ordinary names, anything the user owns.
- Not sure: Flagged. For a flagged screen character, note who played the part and that actor's known look.

### 2. Ask
Nothing flagged: save status `clear` and stop, without a question.

Otherwise post one `csv` block, header `Original,Type,Verdict,Change`, one row per candidate, with the change step 3 would make. Then, unless `changes` was given, one `question`: "Parts of this script come from <work> and could get pictures or clips refused. Shall I change their names and looks so the piece is original?" Options: "Yes" (names, looks and prompt words change; events and every other word stay) and "No" (all stays as written; some generations may be refused).

Yes: status `changed`, go to step 3. No: status `kept`, change nothing.

### 3. Make it original
**Names.** Each flagged name gets a new one of the same flavour and period that is clearly different and does not sound like the old one. Replace it everywhere (telling, dialogue, titles) and touch nothing else in any line. Save the changed story at `/copyright/script`; `/script/story` stays as written. With an audio input the recording cannot change: tell the user in one line that the voices still say the original names, and change only looks and prompt words.

**Looks.** One fixed description for each flagged subject, written only as what it is (never "not like X"):
- **Screen character**: keep what the story itself states: the type, role, age, build, kind of clothing, family of colours, an animal's breed. Give a face unlike the actor's in 2 or 3 things they are known for (hair, face shape, facial hair), and redesign each signature costume piece, mark or emblem until it is no longer that one.
- **Real person**: keep the profession, period, build and the story's clothing. A face that is not theirs.
- **Designed character** (robot, creature, mascot): keep its job and size. New outline, colours and signature parts.
- **Place**: keep the kind of place the story needs. New architecture, materials, palette and main view.
- **Prop or brand**: a plain design with no logo.

**Never-say list.** Words no picture or video prompt may contain, each with what to write instead (`original → replacement`): every renamed original, the work's title and franchise, its studio, its actors, any song, score or composer, and "in the style of" any of them. Music is described by mood, speed and instruments.

### 4. Check the sheets
Only when status is `changed`. `look` "deep" at each sheet of a flagged subject. Does it show the step 3 look with none of the original's signature traits? Save `sheet_ok` for each; for a miss, write what still points at the original and the change that fixes it.

### 5. After a refusal
A refusal arrives as the generation's failure. This step is the one change of approach inside Studio's normal retake, never an extra try, so paid tries do not increase.
- Status `kept`: ask the step 2 question once more; on Yes run step 3 first.
- Then compare the refused prompt and its references with `/copyright` and fix the first cause that fits, one per retake:
  1. A never-say word is in the prompt: use its replacement.
  2. A reference shows a flagged subject, or one step 1 missed: move its look one more step from the original and remake its sheet.
  3. The clip holds a whole famous scene: split it at a cut so no single clip holds it all.
- The same shot refused twice: stop rewording and offer another way in a `question`.

## Saves
```
/copyright                   status (clear | changed | kept), never_say, script
/copyright/entities/<slug>   original · type · verdict · evidence · played_by
                             look · replacement · sheet_ok
/copyright/blocks/<n>        generation, cause, fix
```

## Next
Back to the header skill. Prompters read only `/copyright/never_say`; this skill is not needed in context between its passes.

id: reel
title: Reel and social video
version: 5
owner: Scene.ai Studio
mark: SAI-RL-4D8Y
replaces: social-video
stage: header
desc: A Reel, a Short or a creator-style video with a strong first second
description: Use when the user wants a Reel, a Short, a Status video or any quick social or creator-style video: a person talking to camera, a tip, a recipe, a trend, a behind-the-scenes, a before and after, a small story under a minute. Vertical unless told otherwise, hook first, readable with the sound off. For a brand's ad use Ad film; for type and graphics only use Motion graphics.
uses: look-book, prompter-base, every model prompter, review-retake, sound-voice, captions, motion-director, motion-graphics, indian-languages
---
# Reel and social video
Scene.ai Studio · skill · SAI-RL-4D8Y

People decide in the first second and many watch with the sound off. So: movement or a face at once, one idea, quick changes of picture, words on screen, a reason to watch to the end.

**Craft skills do the specialist work**
- At every step marked **Load**, call `read_skill` with that id before anything else in the step, and follow it. Never do the step from what you expect the craft skill to say.
- No `generate` step for a shot is written before **prompter-base** and the model's prompter are read in this conversation. No shot enters the cut before **review-retake** is read and followed.
- A shot is a folder of fields. Write it with one `state_write` at `/reel/shots/<m>/*` and an object of its fields. Never write an object at `/reel/shots/<m>` itself or at `/reel/shots/*`: the shot's video is saved inside its folder.
- Write `/reel/stage` when steps 3 to 6 begin, one value each, in order: `4 Assets`, `8 Generate`, `9 Review`, `10 Cut and sound` (the numbers in these values are the film's stage numbers, not this skill's step numbers). After a compaction, read `/reel/stage` and `/reel/shots` and go on from there.

## Needs
The message and its attachments. A creator, a presenter, a product or a brand that the user names is looked up in NeuralCore by that name and used without comment. A picture or an entry of the project that the user did not point to is never mentioned and never used. Save at `/reel/brief` only what the user gave.

## Steps

### 1. Ask once, in one place
If nothing says what the reel is about, ask only that, in one plain line, and end the turn. No card, no search and nothing saved in that turn.

A turn has either that plain question or the card, never both, and nothing is asked in the reply's text beside a card. An answer of stop, cancel, never mind or skip, in any language, or a skipped card, ends the asking: say in one line that nothing was started, and wait. An answer you cannot place is still an answer: take it as the user's own words, or ask about that one question only. Never say the answers did not arrive.

Once the subject is known, one `questions` card, at most four, leaving out what is already known:
1. **What kind?** Someone talking to camera · Voice over pictures · Pictures and text only · A small story.
2. **How long?** 10 to 15 s · 20 to 30 s (default) · 45 to 60 s.
3. **Voice?** Write and voice it for me · I will give a recording · No voice.
4. **Music?** Yes, make music · I will give a track · No music.
The card is this reel's whole brief: add no other question to it. From the answers also write `/brief` as one object (audience, platform, shape, tone, must_have).

Shape is 9:16 unless the user names another. Language as the user writes; for Hindi, Marathi or Hinglish load **indian-languages**.

### 2. The hook and the outline
Write three hooks and show them in one `question`, your pick first (straight through on "just make it"). A hook is a first line and a first picture together:

| Hook | Example of the move |
|---|---|
| The result first | the finished dish, the after, the full room; then "here is how" |
| A question | something the viewer wants answered |
| A mistake | "Stop doing this with your …" |
| A number | "3 things I wish I knew before …" |
| Mid-action | start inside the movement, no greeting |
| A contrast | what people expect, cut to what is true |

Then the outline, each shot at `/reel/shots/<m>/*` (picture, in_frame, motion, size, angle, length_s, words, check):
- 3 to 7 shots of 2 to 6 s; the first is 2 to 4 s. Change size or angle at every cut (close, medium, wide).
- One point per shot. The payoff, or the reason to wait, is placed in the last third.
- The end: one clear ask (follow, save, share, visit) or a loop back to the first picture. A reel with a brand: **Load motion-director** for its ending; `/reel/motion` points to the spec as Ad film's `/ad/motion` does (spec, space, plate).
- The on-screen line for each shot, 2 to 6 words, placed in the middle band, clear of the apps' buttons.

### 3. People
- A creator or presenter in NeuralCore is used as the reference in every shot they are in. A new returning person gets a sheet: **Load look-book**.
- Talking to camera: medium close-up, eye level, natural light, the feel of a phone camera held steady, the exact words in quotes tied to who says them. Lines are short: one breath each.
- A real person's face or voice only when the user supplied it and it is theirs to use.

### 4. Generate
Show the outline with its price (`check_shots`) and wait for the yes, unless told to go ahead. **Load prompter-base**, then the one prompter it names for the chosen model, and save that prompter's id at `/reel/prompter`. For the prompter, each shot's folder `/reel/shots/<m>` is the clip, and `/reel/brief` holds the shape and the look. One `generate` step per shot, `save_to` `/reel/shots/<m>/video`, `shot_number` m, the shot's `check` line. No words inside generated pictures.

### 5. Review
**Load review-retake** when the first shot comes back, and follow it for every shot.

**The gate before the cut.** A shot whose check failed, or that the review marks for a retake, is never cut in as it is. Retake it inside review-retake's rules. When its retakes are used up, ask in one `question`: Try a simpler version of the shot · Keep this take · Drop the shot. Step 6 starts only when every shot is kept, accepted by the user or dropped.

### 6. Cut, words, sound
- `assemble` the shots that passed the gate, ending on the designed ending's video (`uses` slot `end`) when there is one; the final cut is always `assemble`, never the `ffmpeg` tool. Cut on movement; with music, `film` op `beats` and `beat_cut` so cuts fall on beats.
- Voice and music as answered: **Load sound-voice** before any `sound` step.
- On-screen lines and burned-in subtitles: **Load captions**. Titles, stickers-style text or an ending with a brand: **Load motion-graphics**, and build the ending as its spec says (`/motion/spec/<piece>`: the product, the brand revealed by the motif, a held lockup still moving); render stills at the spec's `moments` with `render_html`, look, fix, then the video.

### 7. Hand over
Watch the cut, its ending too; with a brand, say in one line whether the ending shows the product, reads at phone size and matches the look. Show the reel with one line; at Draft an ending on the built-in card is said to be a draft ("A plain end card for now. Say if you want it designed."). Offer in one `question`: another hook, a shorter cut, another language, a 16:9 or 1:1 copy.

## Never
Copy a named creator's face, voice or exact format as if it were them. Put a trending song's name in a music prompt; describe mood, tempo and instruments. Promise views or results. End a brand's reel on `assemble`'s own title or end card, unless the user asks in words for a plain or simple card, or the brief says Draft.

## Saves
`/reel/brief` · `/reel/motion` · `/motion/spec/<piece>` · `/reel/stage` · `/reel/prompter` · `/reel/shots/<m>` (picture, in_frame, motion, size, angle, length_s, words, check, video) · `/reel/film`.

## Next
None.

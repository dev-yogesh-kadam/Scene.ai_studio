id: minimax-h3-shots
title: Craft Prompter · MiniMax H3
version: 6
owner: Scene.ai Studio
mark: SAI-PH-6K2D
craft: true
stage: 8 Generate
desc: A planned clip → a MiniMax H3 prompt and step
description: Use when a clip must be generated on MiniMax H3 (H3, H3 Max, H3 2K, the H3 all-in-one, fast and flex workflows, Mischief 2). Gives H3's prompt layout and its own rules. Follow it together with prompter-base. Not for other video models, and not for editing or extending an existing clip, which H3 cannot do.
uses: prompter-base
---
# Craft Prompter · MiniMax H3
Scene.ai Studio · craft skill · SAI-PH-6K2D

## Needs
Everything prompter-base lists, and `workflow_info` of the H3 workflow in use: its reference slots are named by label there ("main character", "same person, other angle", "background", a motion video, a voice track), and its prompt limit is short.

## Steps

### 1. What H3 can and cannot do
- It cannot edit or continue a clip. Asked for that, say so and stop; never fake it with a fresh generation. Chain is not available; use Board, Recall or continuity by words.
- **Frames mode** (a first and/or last frame): no sheets or sound beside it; describe movement and camera only. It locks the join but identity can drift between clips, so use it only when the inputs ask for a fixed first or last frame.
- **Reference mode** (the default for a story): sheets carry identity. The shape must be set as a setting, because the prompt cannot set it.
- H3 holds identity by matching words. Write a returning person's hair, clothing and props with the same words in every shot and every clip of the piece.
- Fewer, cleaner references work better than many loose ones.

### 2. The prompt: labelled blocks
Each label on its own line, in this order. Leave a block out only when there is nothing for it. Keep it short: about 150 to 280 words.

- **GOAL**: one line: what happens, who, where.
- **ASSETS**: one line per filled reference, one subject and one job each, named the way the workflow's labels say. Two pictures of the same person are one line: "both pictures show the main character, one person".
- **SCENE**: foreground, middle and background; the light source and its direction; time, weather, ambience; the music bed or "no music".
- **OPENING**: frame one: who is where, facing which way, looking at what, holding what. A clip that follows another states that clip's end state as present fact.
- **SHOTS**: timed beats that cover the whole length: `[0-2s] medium close-up, 35mm, eye level → she sets the cup down and looks up → she says: "You came back." → slow push in`.
- **STYLE**: the look, once: live action or the animation style, the grade, the texture.
- **END STATE**: where everyone ends, who holds what, where the camera ends.
- **LOCKS**: what must stay (identity words, clothing, counts, screen direction) and short "No …" lines next to what they protect: "No hard cuts. No on-screen text. No extra people." H3 has no negative prompt; this block is it.

### 3. Rules for SHOTS on H3
- One clear action or one change of feeling per beat, and one main moving subject. A clip of a single action has one or two beats: the action in plain physical words (what moves where) and how it ends. Cutting one action into many timed pieces makes H3 lose it.
- The camera in plain film words ("slow push in", "locked-off tripod shot", "handheld, following him"). It keeps the whole action in frame to the end: hands, feet, the thing passed over. A push that would crop them stays wider.
- A clip is one continuous shot unless cuts are planned. The first beat sets framing and lens; later beats change them only by moving the camera. A new framing in a beat is a hard cut.
- A clip packed from the shot plan has the plan's cuts: each planned shot after the first begins with "Cut to", with its own keyframe when the workflow takes one per shot.
- No looking into the lens and no posed endings unless asked.

### 4. Sound on H3
- Sound is on unless the workflow has none (H3 Max). A silent clip needs "No dialogue. No music." in LOCKS.
- Spoken words in quotes, tied to the speaker: `the old man says: "Sign here."`
- With a voice track and lips following it, say who speaks when ("the main character speaks '<line>' at 3.2-5.0 s; nobody else's lips move") and add "Use the voice track exactly as recorded." to LOCKS. No voice sample beside a voice track.
- Recorded lines rarely fit H3's sound slots. If a scene's lines do not all fit, wire none and report the scene for lip-sync.

### 5. The step
As prompter-base step 7. Whole seconds. Shape always set in reference mode, left out in frames mode.

## Saves
`/s2v/clips/<n>/video`.

## Next
As prompter-base.

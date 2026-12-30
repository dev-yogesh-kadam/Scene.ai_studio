id: wan-3-shots
title: Craft Prompter · Wan 3
version: 6
owner: Scene.ai Studio
mark: SAI-PW-5U3G
craft: true
stage: 8 Generate
desc: A planned clip → a Wan 3 prompt and step
description: Use when a clip must be generated on Wan 3.0 or Wan 3.0 Prime. Gives Wan's five-section prompt layout, its modes and its own rules. Follow it together with prompter-base. Not for other video models.
uses: prompter-base
---
# Craft Prompter · Wan 3
Scene.ai Studio · craft skill · SAI-PW-5U3G

## Needs
Everything prompter-base lists, and `workflow_info` of the Wan workflow in use. It says which of the modes below this Studio's workflow really has (some providers give Wan only a first and last frame).

## Steps

### 1. Modes
| Mode | Goes in | Note |
|---|---|---|
| Words | the prompt only | |
| Frames | a first frame, and maybe a last | Nothing else beside them. Describe movement and camera only: the picture already fixes subject, place and style. Leave the shape setting out. |
| Reference | pictures, and sounds when there is a slot | The default for a story: sheets carry identity. |
| Edit | the source clip, and pictures | The source's sound is not kept; the Sound setting decides the new one. |
| Extend | the source clip, and pictures | Say the direction: forward from its last frame, backward into its first frame, or in both directions. |

Frames mode gives up identity references for a locked first picture. Use it only when the inputs ask for a fixed first or last frame, or when the workflow has nothing else.

Limits: clips of 2 to 30 seconds. A reference video is at most 15 seconds: a clip to continue keeps its last 15 s (trim with `ffmpeg`, never cutting the end), and source plus new is at most 30 s. Sound is never wired without a picture or a source clip.

### 2. The prompt: five sections
Labels in square brackets, each on its own line. [Core Task] and [Plot Summary] are always there; the others only when they have content.

- **[Core Task]**: the goal in one sentence. Then one role line for each filled reference: "Maya corresponds to @Image1, adopting facial features, hairstyle, and clothing." "The location references @Image4, adopting spatial layout, architecture, and lighting; the people in the image are ignored." A voice: "the timbre of Maya references @Audio1". Borrowing only part of a picture is said: "Use only the color palette and lighting of @Image2, not its characters." The anchor and any grid are bound here. Last, the look: "The whole film adopts <style>."
- **[Plot Summary]**: numbered. 1. Opening: who is where, facing, gaze, props held (or the earlier end state as present fact). Then one item per shot: `Shot 1 [0-3s]: framing + lens + angle → action + acting → camera move`, with spoken lines in quotes bound to the speaker. Last item: End: final positions and who holds what. Shots run 2 to 5 seconds each and together fill the whole length.
- **[Audio Style]**: the language and accent of speech, ambience, each sound effect in its own sentence, the music, or "No background music." With no speech: the people stay naturally silent, and which sounds remain.
- **[Camera & Core Constraints]**: how the camera behaves through the whole clip, that cuts happen only where the shots say, and the locks: identity, clothing, counts, props, screen direction.
- **[Negative Prompts]**: what must not appear, separated by commas, plus "subtitles" when there is no on-screen text.

### 3. Rules for Wan
- **Repeat the citation each time a reference is used**, in every item: "Maya (@Image1) lifts the lantern (@Image3)".
- A voice sample is also named at the line: `using @Audio1's timbre, Maya says: "<line>"`.
- Recorded lines: declare each in [Core Task] ("@Audio2 is Maya's line, used in full"), bind it at its item, and add the as-recorded lock to [Camera & Core Constraints].
- **Edit**: [Core Task] is "Edit @Video1: <add / delete / replace / change X to Y>; keep the rest of the frame unchanged." To keep only the movement: "Replace <subject> in @Video1 with <name> (@Image1), keeping the action, path, and scene unchanged." [Plot Summary] covers only what changes.
- **Extend** (Chain): [Core Task] is "Continue @Video1 forward after its last frame"; the first item is the join; add "each subject stays one continuous instance, no duplicates".
- **Frames**: [Core Task] names the first (and last) frame; [Plot Summary] is movement and camera only.

### 4. The step
As prompter-base step 7. Wan 3.0 Prime only when the user or the inputs name it.

## Saves
`/s2v/clips/<n>/video`.

## Next
As prompter-base.

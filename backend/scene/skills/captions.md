id: captions
title: Craft Captions
version: 1
owner: Scene.ai Studio
mark: SAI-CP-6G3X
craft: true
stage: 10 Cut and sound
desc: Subtitles and on-screen lines on a finished video, timed to the voice
description: Use when a finished video needs subtitles or captions burned in, word-by-word highlighted captions for a reel, on-screen lines for a video watched without sound, a subtitle file, or a second-language subtitle. Works on any video in the project. Not for designed titles, lower thirds or end cards, which are motion graphics.
uses: indian-languages, ffmpeg-recipes
---
# Craft Captions
Scene.ai Studio · craft skill · SAI-CP-6G3X

Captions are read in a glance, on a phone, often with the sound off. They must match the words exactly, sit where the apps do not cover them, and never hide a face.

## Needs
- The video's library id, its shape and where it will be posted.
- The words: a script with times already in state (`/s2v/input/lines`, `/audio/voice`), or the video's own speech.
- The language and script (`/language`); for Indian languages `read_skill` **indian-languages** first.

## Steps

### 1. Get exact words and times
- Words already timed in state: use them.
- Otherwise transcribe the video's sound (the Transcribe workflow, `audio/@transcribe`, speaker labels on when more than one person speaks). For Hindi or Hinglish set its Language to "hi": on "auto" it writes Hindi in Urdu letters.
- A name or brand heard wrong is corrected with the caption op's `"fixes"`, never by transcribing again. Names, brand words, numbers and prices are spelt as the user spells them. Never change what was said; captions are not a rewrite.
- A language the caption tool does not offer yet (Marathi today, unless `workflow_info` or the tool says otherwise): say so plainly and offer Hindi-script or English captions, or a subtitle file the user can correct. Do not try and deliver broken text.

### 2. Choose the kind
| Kind | For | How |
|---|---|---|
| Styled captions | reels, shorts, ads, any speaking clip | One `film` op: `captions` `{"video", "transcript", "style", "place"?, "fixes"?}`. Style: the user's word; else `pill-karaoke` for a reel, `highlight` for a wide clip, `subtitles` when they want them plain, or the name of a caption item from `motion_find`. Leave `place` out: the tool finds faces and words in the picture and keeps off them. The .srt and .vtt come with it. |
| Subtitles from known lines | a film with timed lines in state | `film` op `subtitles` `{"video", "lines", "style"?, "words_from"?}`: up to 2 lines, each on screen at least 1 s, broken at natural pauses; `"karaoke": "word"` with `words_from` highlights the spoken word. |
| A subtitle file only | uploads to YouTube and others | The .srt or .vtt beside the video, nothing burned in. |

The user's wish wins. Never use a `generate` step for words on screen: a generating model cannot write readable text.

### 3. Style and place
- A clean heavy sans face that carries the script; white or the brand's light colour with a dark outline or a soft box, so it reads on any picture. One highlight colour, from the brand when there is one.
- Size: readable at 360 px wide. Vertical video: large, in the middle-lower band, above the apps' caption and button area and clear of the right-hand buttons. Wide video: bottom centre with a margin. Name a `place` only when the user asks for one.
- Never over a face, a product label or designed text.
- Speaker changes: a new caption, and the speaker's name only when the picture does not show who talks.
- Sounds that matter to the story may be captioned in brackets ([door slams]) when the user asks for accessibility captions.

### 4. Second language
Only when asked. Translate line by line, keep names and brand words, keep each line short enough to read in its time, and place it as a second smaller line or as a separate file. Say plainly that a translation should be read once by a speaker of that language before a paid campaign.

### 5. Check
`look` "see" at 5 or 6 moments: nothing cut off at the edges, nothing covering a face, no broken letters, each line gone only after it can be read, the highlight on the word that is being said. Fix and render once more at most.

## Saves
`/captions/lines` · `/captions/style` · `/captions/video` (and `/captions/file` for an .srt or .vtt).

## Next
Back to the calling skill.

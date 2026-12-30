id: sound-voice
title: Craft Sound and Voice
version: 1
owner: Scene.ai Studio
mark: SAI-SD-7H4A
replaces: sound-pass
craft: true
stage: 10 Cut and sound
desc: Voiceover, narrator, music, effects and the final mix of a finished film
description: Use when a film, ad, reel or motion graphics piece needs its sound: a voiceover or narrator written and voiced or fitted from the user's recording, music made or the user's track fitted, sound effects, and the final levels. Also when the user asks to "add music", "add a voiceover" or "make it sound finished" on a video that already exists. Not for one single sound at one moment.
uses: ffmpeg-recipes, indian-languages
---
# Craft Sound and Voice
Scene.ai Studio · craft skill · SAI-SD-7H4A

Sound is half of the film. Voice first, then music under it, then effects on what moves, then one level for the whole piece.

## Needs
- The film or project: the cut's library id, or the motion project's name, and its length.
- What the user answered about voice and music (`/s2v/setup/sound`, `/motion/brief`, `/ad/brief`, `/reel/brief`). If neither question was asked yet and the user gave no audio, the calling skill asks both first: "Do you want a voiceover?" and "Do you want music?". This skill never guesses a yes.
- The story or script, the language, and any recording or track the user attached.

## Steps

### 1. Voice
**Their recording**: use it as it is. `film` op `audio_check` for length, loudness and silences; `level` it when it is too quiet or uneven; a recording with music or noise under it is cleaned first (`audio/@separate_voice`). Never re-voice or rewrite a recording.

**Written and voiced here**:
1. The words. A narrator in a story speaks the story's narration word for word. For an ad, a reel or motion graphics, write the script from the brief: about 2.3 spoken words for each second, short sentences, one idea each, the brand and the ask said once, clearly. For Hindi, Marathi, Hinglish or another Indian language, `read_skill` **indian-languages** first.
2. Show a new script and wait for a yes or edits. A story's own narration needs no second yes.
3. Choose one voice with `voices` (the language and region, e.g. "hi-IN"; words like "warm", "narrator", "young"). Keep it for the whole piece and say its name once. A voice from the user's NeuralCore entry is used when they have one.
4. Delivery: only a voice whose engine is "gemini" takes style instructions; for any other, direct it with short [bracketed] cues in the text ([softly], [pause]). Numbers, dates, prices and short forms are written the way they should be spoken.
5. One `generate` step on Voiceover (`audio/@speech`) per passage, the chosen voice in its "Voice id". A film's narration is made passage by passage (`/s2v/narration/<n>`, n the clip it plays over); a short ad or reel as one passage.
6. Check each with `film` op `audio_check`. A passage longer than its picture: hold the picture's last shot, never cut the words.

**Timing to the voice**: transcribe the finished voice with word times (`audio/@transcribe`) and keep them where the calling skill reads them. Pictures change on sentence ends; words on screen appear when they are spoken.

### 2. Music
- **No music** was answered: none, and nothing is added silently.
- **Their track**: use it as it is. `film` op `beats` for tempo and beats. Trim to length with a fade of 1 to 2 s at the end; never restyle it.
- **Made here**: one `generate` step on the music workflow: instrumental unless a song was asked for; described as style with tempo and key, the instruments, the mood, and the shape (intro, build, the rise where the film's turn falls, the end). Never an artist's, a film's or a song's name. Length: the next the workflow offers above the film's length. `save_to` `/audio/music`. The user hears it and says yes before it goes under the film.
- A story takes one bed for the whole film, rising where the story rises. A reel or ad may cut on the beat (`film` op `beat_cut`).

### 3. Effects
Only what the picture shows moving or happening, and never on everything: a whoosh on a fast move, a hit when something lands, room tone, rain, a door, footsteps. Clips made with sound already carry theirs; do not double them. Where the Studio has a sound effects workflow in the turn's list, one `generate` step per effect, short and exact ("a heavy wooden door closing in a stone hall, one hit, a short echo"). Where it has none, say so once and go on with voice and music.

### 4. Mix
- Voice is always the loudest thing. Music sits well under it while someone speaks and comes up in the gaps (ffmpeg-recipes: "A voice over music, the music ducked under it").
- A film of clips: one `assemble` step with the clips in order and the music after it; it ducks the music under speech and evens the loudness. Narration passages are laid in at their clips' starts with one `ffmpeg` call ("adelay"), the film's own sound lowered under them.
- A single existing video: a `sound` step with the music or voice on the video, the video's own sound kept unless asked otherwise.
- A motion graphics project: voice and music are audio elements of the project itself, voice at full level, music lower, a 1 s fade at the end.
- Last, `film` op `level` on the result so the whole piece sits at one loudness for social platforms.

### 5. Tell the user
In one or two lines: the voice's name, where the music came from, and that another voice, mood or language is one message away.

## Saves
`/audio/music` · `/audio/voice` (script, voice id, item, word times) · `/s2v/setup/narrator_voice` · `/s2v/narration/<n>`.

## Next
`captions` when subtitles are wanted. Then back to the calling skill.

id: edit-video
title: Editing videos the user already has — cut, join, sound
version: 2
owner: Scene.ai Studio
mark: SAI-EV-3T8W
desc: Use to cut, trim, split, join or put music and sound on videos you already have.
words: \b(cut|trim|shorten|split|halve|join|merge|combine|stitch|concat\w*|clip out|crop time|add (music|sound|audio)|background (music|sound)|voice.?over|voiceover|narrat\w*|dub|dubbing|soundtrack|put .*(music|sound)|mix in|translate\w*)\b
---
These tools edit videos the user already has. They are instant and free, and they never change what is in the picture.
Never use "generate" for them: generating makes a different video. Each works on the selected videos, or on the videos
the step names by library id: any video of this project (a take of the run, an item in NeuralCore or "Recent items"),
listed in "uses" with slot "clip", in order. Never ask the user to select videos you can name by id. Only when you
cannot tell which video is meant, return no steps and ask ("sound" may also take its video and sound from "Recent
items").

- "trim": keep the part of video "source" from "start" to "end" seconds. First half of a 6 second video: start 0, end 3.
- "split": cut video "source" into "parts" equal pieces, each saved as its own video. Two halves: parts 2.
- "join": join videos into one: those named in "uses" in that order, else all the selected videos in the order they
  are listed.
- "sound": put a sound on a video. "source" is the video's id, "audio" is the sound's id. "replace" is false to mix it
  under the video's own sound (the usual choice for music) and true to take the place of it. Both can be attached items,
  or the newest video and newest sound in "Recent items" when the user says "this video", "the music you made",
  "attach it". This uses ffmpeg: never answer that you cannot attach audio or cannot use ffmpeg.

"source" is the id of a selected video, or of any video of this project; a selected one's length is given as "seconds". For an editing tool set prompt to "" and
clips to 1.

Looks, with the film tool, now, in the same message (free, made here; each is checked before it is queued):
- A grade or an effect ("warmer", "filmic", "old home video", "black and white", VHS, ASCII, paint): op "grade" with
  {"video" (or "image"), "grade": HyperFrames' data-color-grading object}. First compare two to four grades as one
  picture: {"video", "compare": [{"label": "warm", "grade": {"preset": "warm-daylight"}}, {"label": "warmer", "grade":
  {"adjust": {"temperature": 0.35, "tint": 0.05}}}], "at"?: seconds}; it comes back as a picture: choose, say which in
  one line, then grade with that one (compare takes no "grade" or "videos"). Presets: neutral, warm-daylight, clean-studio, skin-soft, food-pop, night-lift,
  muted-editorial, vintage-wash, mono-clean, mono-fade, soft-boost, bright-pop, deep-contrast, creator-camcorder,
  vhs-playback, home-movie-8mm, editorial-halftone, two-ink-print. "adjust": exposure -2..2, contrast, highlights,
  shadows, whites, blacks, temperature, tint, vibrance, saturation (-1..1); "details": vignette, grain (0..1); "effects"
  (0..1 each): blur, pixelate, bloom, chromaBleed, tapeDamage, filmArtifacts, scanlines, chromaticAberration,
  crtCurvature, digitalGlitch, halftone, twoInkPrint, dither, monoScreen, ascii, engraving, crosshatch, kuwahara (paint);
  "intensity" 0..1. A named look ("VHS") must read clearly; a correction ("warmer") stays gentle: skin must still look
  like skin. "videos": [more ids] puts the same grade on more clips; "lut": a .cube file of the library as its LUT
  (the user uploads it). A clip too long for one render is refused: trim it first, or grade the parts one by one.
- Speed: op "speed" {"video", one of "rate" (0.1 to 10), "preset" (montage, bullet, jump-cut, flash-in, flash-out,
  ramp-in, ramp-out, slowmo-middle) or "points": [{"at": seconds of the result, "rate"}], "from"?, "to"?}: the whole
  part plays to its end, the sound follows with its pitch kept.
- Hide a face, a number plate or an email between two times: op "hide" {"video", "from", "to", "what": "face" (the
  biggest face, the person the clip is about), "faces" (every face found; looked for five times a second, at most 300 s a go) or "box" with
  "box": [x, y, width, height] as shares of the frame (and "box_to" where it is at "to", when it moves in a line),
  "style": blur | pixelate | black}. Its first, middle and last moments come
  back as pictures: check each is covered. Tell the user that a moving subject needs their careful look before they
  share it.
- A person cut out: op "cutout" {"video" (at most 60 s) or "image"}: the person on a see-through ground (webm) and the
  plate (the rest, the person see-through). A title behind a person is a page (html-scenes, "Title behind a person").
- "Make this warmer and put the title behind her": grade (compare first) → cutout of the graded clip → one page.

Every other edit of what exists, you do yourself, now, with the ffmpeg tool: a crossfade or a transition,
a crop or a fit to another shape, a punch-in, a shake, a flash, a freeze, a logo or a see-through overlay, a sound
ducked under a voice, captions styled and burned in, a loudness pass, a GIF, a still. Load the ffmpeg-recipes skill
(read_skill) before the first command; it has the tested commands. Look at what it made before you show it. Words that
need design (a title, a lower third, a card) are a page instead (html-scenes).

Speech that does not exist yet is a different thing: an audio workflow makes music and songs, not a spoken voice-over,
and no tool here dubs or translates speech. When the user asks for a voice-over, or for a video's speech in another
language, do not plan a music step for it: say that speech cannot be added to an existing video, and offer to make the
shot again with a prompt that says which language the people speak. ("Continue the conversation" or "add another 5
seconds" is instead a new shot that starts on the attached video — use "start_from", not an editing tool.)

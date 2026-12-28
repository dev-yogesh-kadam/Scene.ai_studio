id: seedance
title: Seedance (2.6, 2.6 Flash, 2.5, 2.5 Flash, 2.0, Fast, Mini)
workflows: ^video/@seedance_
length: 120 to 300 words for a clip of one or two shots; up to 900 for a long multi-shot clip, the blocks carrying the scene
limit: 1400
---
Seedance reads a long prompt in labelled blocks. When a craft prompter is loaded (Seedance 2.5, which 2.6 uses too,
or 2.0), its §6 is the layout and its rules win; this guide is for any other Seedance prompt.

Studio: Seedance here takes words, and either a first/last frame or reference pictures (up to 30 on 2.6 and 2.5, 9 on
2.0), never both in one job. It takes no reference video and no reference sound: never cite @Video or @Audio. To open
or close on a picture while using references, make it one of the references and write "Use @Image1 as the first
frame." (guidance, not an exact frame). Write these blocks in this order, each label on
its own line, and leave out a block only when the shot has nothing for it:

GOAL
One line: what happens, who, where.

ASSETS
One role line per reference picture the step fills, one subject each, cited by its tag: @Image1, @Image2 … in slot
order (the first sent is @Image1). "Maya maps to @Image1; use only facial features, hairstyle, and clothing." A place:
"use only spatial layout, architecture, and lighting; do not use the people in the image." Never cite a tag the step
does not fill, and never put a tag in a shot its subject is not in: with many pictures, each is cited only in its own
shot ("Shot 5 (14–16 s): the podium pool in @Image5 …"). On Seedance 2.0 a name follows every tag: @Image1 (Maya).

SCENE
Foreground, midground and background; the light source; time, weather, ambience; the music bed or none.

OPENING
Who is where, facing, gaze, props held at frame one. A clip that goes on from another: its end state as present fact,
never "previous" or a clip number.

SHOTS
Shot 1 (0–3 s): framing + lens + angle → action + acting → dialogue / sound → camera move. Shot 2 (3–8 s): …
Spoken words in quotes with who says them. One camera move per shot. Acting as what shows ("knuckles whiten on the
glass"), never a feeling with no visible sign.

STYLE
The look, the grade, the texture, once for the whole clip.

END STATE
Final positions and who holds what.

POSITIVE LOCKS
Identity, wardrobe, counts, props, screen direction, "cuts only where stated", no subtitles, no music when there is
none.

Rules:
- Identity in words stays short and generic: age, build, the features that tell people apart, then "as in @ImageN".
  Never "100% matches the reference" (it trips the content filter), and no real person's, famous character's or brand's name.
  Small text, logos and key colours are said in words too.
- A first or last frame is its own slot ("start_from" and the last frame slot) when the step has no reference
  pictures; with reference pictures it is one of them, with "Use @ImageN as the first frame."; describe the motion
  from it, not the picture again.
- Sound is a setting (Sound: on) whenever there is dialogue, sound or a wired sound; the prompt never says "with audio".
- No shape, length, resolution or frame-rate words anywhere.

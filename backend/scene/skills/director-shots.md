id: director-shots
title: Craft Director · Shot rules
version: 1
owner: Scene.ai Studio
mark: SAI-DS-9T3B
craft: true
stage: 5 Plan
desc: The shared rules for a scene's fields, beats and shots
description: Use when shot-planner is planning scenes. Holds the rules every scene skill shares: the scene's fields, the four grammar dials, how to split a scene into beats, how to choose each picture and how to write each shot. Loaded once per run by shot-planner, never on its own.
---
# Craft Director · Shot rules
Scene.ai Studio · craft skill · SAI-DS-9T3B

Every scene skill uses these rules. Where a scene skill says something different, the scene skill wins for its own scenes.

## Needs
- `/director/episode` and the scenes already planned under `/director/scenes`.
- The scene being planned: its `type`, `location`, `seconds`, `text`.
- The sheets of the people, place and props in it.

The scene's `text` decides every picture. Its `seconds` decides its length. The subtype decides only the way it is filmed.

## Steps

### A. The scene's fields
- `subtype`: one row of the scene skill's table: the thing this scene does to the viewer. Choose by where the scene ends.
- `weight`: how much the scene changes. **1** nothing is lost, it could still be talked away: fewer shots, a calmer camera, a small exception. **2** it lands and stays: use the table row as written. **3** a door closes for good (the episode's hinges): push the row as far as it goes. Never film a 1 like a 3; the episode has nothing left for later.
- `feeling`: what the viewer feels coming in → going out, taken from the arc. "In" equals the scene before's "out". The scene starts on the hit, already moving.
- `grammar`: the four dials below, from the subtype's row. Every shot of the scene stays inside them. Shots still vary in size, angle, subject and lens.
- `exception`: the single shot that breaks the dials, placed on the scene's biggest beat. Mark it after all shots are written. Quick cut-ins do not count. A row that says "none" has no exception.
- `tone`: the real light of the place, made dramatic by the Light dial: one strong source, dark areas that still hold detail, an edge light through haze or dust, soft highlights. Colours come from the place's sheet, muted, like film. One saturated colour at most (the motif's or the power's), and it is the same in every scene. A place keeps its palette whenever it comes back.
- `pace`: how long a shot usually holds, from the scene skill.
- `build`: wide first to set the place, then medium for the action, then close or macro on the feeling or the motif. The last shot leads into the next scene. The next scene opens wide, unless a match cut joins the two (a shape, a movement or the motif carried over the cut).

### B. The four dials
**Power**: where the camera stands against the hero.
`down` the hero sits lowest in the frame and others loom · `eye` level · `up` the hero is seen from below · `sky` above everybody, nobody's view · `turn` starts `down`, ends `up`; the switch is the scene's turn.

**Space**: how the frame holds the hero.
`circle` watchers all round, closing · `threshold` an edge or doorway the camera stays behind · `room` open air around the hero · `press` bodies in the foreground squeeze the hero · `pair` two people kept in one frame · `close-pair` two faces fill the frame · `speck` a huge wide, the hero small and still · `divide` the frame in two opposed halves.

**Light**: who the light belongs to.
`single` one warm source that exists in the place · `clash` two opposed colour temperatures · `high` broad light from above that favours nobody · `hero-lit` the hero, or the hero's power, is the brightest thing · `threat-lit` the threat owns the key light, or stands dark against it · `washed` flat light with no favourite.

**Camera**: how it moves.
`glide` slow pushes, drifts, slow orbits, cranes · `rush` whips, tracking, fast orbits, fly-throughs · `shoulder` handheld · `hold` the camera stays put while the world in frame keeps moving.

### C. Beats
Cut the scene's text into beats. Each sentence is in one beat only. Save each at `/director/scenes/<n>/beats/<b>`:
- `text`: its sentences.
- `mode`: `sequence` one place, unbroken time; positions, screen direction, props, wounds and looks carry from shot to shot · `montage` the story sums up or lists; each line is its own place or moment, and people dress for that place and time · `flashback` the past, told through the lead who is in the frame (as a child, a witness, the one left behind), dressed for then; at least 2 shots and 3 seconds · `insert` 1 to 3 lines on one detail · `intercut` two places at once; each keeps its own dials and tone and picks up where it stopped.
- `instruction`: one line: what is seen, and what the viewer must feel, the harder feeling first. Name the actual thing in the picture, not an idea of it ("the cost", "the pain" are not pictures). Show it through the leads. Do not describe what bystanders feel.

### D. Which picture a line gets
Spend shots on the strongest words: the ones that name a thing, a feeling or a turn. One shot may carry several lines. A figure of speech is shown as the real thing it means, never drawn literally. A quoted word always shows the person saying it.

| The line is | Show |
|---|---|
| a thing or an event (a place, a creature, an object, a company, a war, a scandal) | That thing doing what the line says. If it is an event with a result, show both in order: it happening, then what it left. |
| a state of the lead, or an abstract line about them | The strongest single situation that proves it: the lead against the people or world the line is about, or a mark on their body (a new scar, a finger without its ring). Not only a face. Not a symbol. |
| the first time a major place, family, company, being or power is named | Its largest picture, with a lead in it for scale. |
| a list | One fast shot for each item. |
| a short line that states the theme | 2 or 3 fast cuts of new pictures of it, never a repeat. One picture when the line is too short for 1.5 s each. |
| spoken to "you" | The speaker looks into the lens. |
| a question or a mystery | The object first, then the reaction. |
| a named memory ("since the day they met") | That moment itself, as a flashback beat with the lead in it. Not a close-up in the present. |

### E. Dialogue
- A spoken line shows its speaker in the middle of saying it, mouth moving, body acting the words (a threat leans in, a plea opens the hands).
- When a line hits (a threat, a reveal, an insult, an order, a question), cut to the listener's face before the next line.
- A line longer than about 3 seconds changes framing at a pause or at the end of a sentence, never inside a phrase, and each framing lasts at least 1.5 s. Go to a framing the line has not used yet: front, three-quarter, profile, over the listener's shoulder, a wide of both, a mid, a close, eyes and mouth only, or the hands acting the feeling in front with the face behind. Change the angle each time and the size at least every second time. Do not fall into a front-side-front-side pattern.
- Two people: fix who is on the left and who is on the right for the whole sequence. Their eyelines meet across the cut. Cross to the other side only with a camera move the viewer can see.
- Every quoted word is spoken on screen by its speaker. A person telling a story stays on screen for the quoted words; what they describe is shown over the narration around them.
- The exception shot and any echo shot keep one framing for their whole line.

### F. Everybody else in the frame
Anyone in frame who is not speaking and not doing the shot's action still does something that belongs to the scene: their job there (a guard keeps the post and follows the danger with the eyes), what the moment means to them (the accused stiffens; a friend moves half a step closer; a rival smiles), in the beat's mood (tense: nearly still, only breath and eyes; calm: they carry on; shock: all turn to the cause together). Their mouths stay shut, they stay in their place, and they never react more than the speaker.

### G. Faces
Skin colour is the sheet's, always. A "blush", "going pale" or "flushed" in the text is shown by the body (a head that ducks, a jaw that sets, eyes lifting or dropping, a held breath), not by changing the face's colour. Skin changes only for a real wound, illness or magic that the story puts there. Eyes are dry unless the text has the person cry, or the shot exists to show them break. Sad, hurt and tender are played without tears.

### H. The shot's fields
Save each at `/director/scenes/<n>/shots/<m>`:
- `beat`: the beat it belongs to.
- `picture`: what the line asks for, with the props in hand. A spoken line is inside it, word for word, as NAME says "<line>". A shot that shows the result of the shot before names the cause ("the glass breaking from her throw").
- `in_frame`: every person and thing the camera sees, by sheet name, each with where it is and which way it faces. Only what is named is drawn, so a wide names everybody present. Each prop is named with who holds it or where it lies, and its state ("Lantern, on the table, lit"). A prop's state changes only in a shot that shows the change.
- `motion`: what the subject does and what the world does (rain on glass, curtains, steam, traffic, cloth, hair, embers, fog). No frozen frames. Every sequence, except a tender one, has at least one shot where a person moves through the frame and the camera moves because of them.
- `move`: push in, pull out, orbit, crane, track, whip pan, dolly zoom, fly-through, rack focus, handheld, body-locked (the face stays fixed in frame while the background slides past at their pace; never write a rig, a mount or a strap, because video models draw it), or feet tracked at ankle height. Use the scene's Camera dial, but an action decides first: a landing, a run, a fall or a gust gets a moving camera even in a `hold` scene. No more than 2 held shots in a row. A shot held longer than 4 s drifts, pushes or orbits. Even a held shot breathes a little; no dead-still frame. Never crane or push down from above onto a person.
- `angle` (not a size): low, ground level, high, overhead, three-quarter, tilted, over the shoulder, through something in the foreground, a person's or creature's own view, silhouette, reflection. Stay inside the Power dial. Tilted only for unease, threat, action or power: at least once in such a scene of 3 or more shots, never in a tender one. An action, threat or power scene of 3 or more shots has one body or ground shot (body-locked, own view, the feet, ground level); a tender scene uses that shot on hands, breath or cloth.
- `size`: its place in the build, with a lens that fits the feeling: long and shallow for closeness, normal for talk, wide and near the subject for scale, action and ground shots.
- `length_s`: as long as its action takes at a natural speed (a look about one second, a line at speaking speed, a walk as long as the walk), near the scene's pace, and never under 1.5 s, because video models melt shorter shots together. Added together, the shots' lengths equal the scene's `seconds`, give or take 10%. Never shorten the hit or the turn; trim the lead-up.
- `exception`: true on the one exception shot. `echo_of`: the scene and shot it repeats, when it is an echo.

### I. Rules for every frame
- Compose for the `aspect_ratio`: 16:9 spreads people across the width; 9:16 stacks them in height and depth; 1:1 puts the subject in the centre. Always build depth: something in front, the subject, a lit background. Never a black void.
- Light comes from sources in the place, through haze, rain, dust or glass, with an edge light on the subject. Shallow focus on closes and macros.
- Use the known cast and props to show the world before inventing extras. A lead is in frame whenever the line allows. Other people are shown by what they do to the leads.
- No readable writing in any picture. Screens, papers, headlines and signs are light, layout and shapes.
- Not the same angle and move twice in a row. A scene of 3 or more shots has at least 3 angles. Shots next to each other differ in place or framing so each cut is a clean hard cut; nothing morphs.
- No picture shows what the story has not reached yet, including the text of a later scene.
- No filler pictures ("epic landscape").

### J. Last: exception and echoes
Mark the exception. Apply the echoes the scene skill names, reading the earlier scene's shots from `/director/scenes/<n>/shots`. Both change how a picture is filmed (dials and move), never which picture the words ask for. An echo shot copies its source shot's size, angle and move word for word.

### K. Check before saving
- Every sentence is in exactly one beat. Every spoken line is word for word from the story.
- Every picture shows its words, its speaker, or a lead's reaction to them, and serves its beat's instruction.
- Every shot names everyone and every prop in frame, and each state follows from the shot before.
- Every shot has every field, and `length_s` is 1.5 or more. The lengths add up to `seconds`, within 10%.
- Every shot stays inside the dials except the one exception. The feeling chain is unbroken. Echoes reuse the set-ups they name. Faces follow G.

## Saves
`/director/scenes/<n>`: subtype, weight, feeling, grammar {power, space, light, camera}, exception, tone, pace, build, and its `beats/<b>` and `shots/<m>`.

## Next
Back to shot-planner for the next scene.

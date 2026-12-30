id: director-horror
title: Craft Director · Horror
version: 1
owner: Scene.ai Studio
mark: SAI-DH-7Q2M
craft: true
stage: 5 Plan
desc: Plans one horror scene: subtype, beats, shots
description: Use when shot-planner marked a scene "horror": a threat played for fear (a haunting, a possession, something that hunts, a death or what it left behind). Adds the threat's fixed description and its rules to the episode once, then chooses each scene's subtype and grammar; beats and shots are written with director-shots.
uses: director-shots
---
# Craft Director · Horror
Scene.ai Studio · craft skill · SAI-DH-7Q2M

Fear comes from waiting and from what is not shown. The viewer should see the danger a moment before the hero does, and should see less of it than they want to.

## Needs
The scene at `/director/scenes/<n>`, `/director/episode`, the earlier scenes, the whole story for step 1, and the rules of director-shots.

## Steps

### 1. Episode addition (once, before the first horror scene)
Read the whole story and write `/director/episode/horror`:
- `threat`: what it is (a spirit, a possessed person, a creature, a human hunter, a cursed place), in one fixed description that every shot repeats word for word. Anything that is not normal anatomy gets an exact count and place.
- `rules`: what it wants, what calls it, what holds it back, what it cannot do. The viewer learns these and the scenes never break them.
- `sign`: the one thing seen just before it is near (lights that dip, breath turning to mist, a door a hand's width open, water that goes still) and the one thing heard (a hum, wet steps, a nursery tune). The same sign every time.
- `ladder`: scene by scene, how much of the threat is shown: 0 only its sign · 1 a shape or shadow · 2 a part (a hand, an eye, a back) · 3 the whole thing. It only goes up, and 3 is saved for a hinge scene.
- `safe`: what the story treats as safe (daylight, a locked room, a circle, a crowd, a prayer) and the scene where that safety is taken away.
- `dark`: how darkness looks in this piece. It is never plain black: one real source (a torch, a phone, a fridge door, moonlight through a grille, a single bulb) and shadows that still hold shapes.
- `limit`: how much harm is shown. Default: the blow is off frame or hidden by something in front; what is seen is the reaction, the sound's effect on the room, and the result afterwards. Never dwell on a wound. Children and animals are never shown harmed.

### 2. Choose the subtype
One row, the one the scene ends in.
- Nothing has happened yet but something is off: **Unease**. The threat is known to be near and is not yet seen: **Dread**.
- The hero walks toward it: **Search**. It follows the hero: **Stalked**. The ways out close: **Trapped**. The hero runs: **Chase**.
- The hit itself, however short, is **Scare**. A death is **Kill**. Finding what it left is **Aftermath**.
- A known person turning wrong is **Possession**. A calm that the viewer does not trust is **False calm**.
- The rules told or acted out are **Ritual** when people do something, **Legend** when it is only told.
- The hero turning to face it is **Stand**. Getting out, changed, is **Daybreak**.

| Subtype: what it does | Power | Space | Light | Camera | The one exception shot |
|---|---|---|---|---|---|
| **Unease**: something is slightly wrong, no proof | eye | room, with one empty part of the frame kept empty | single | hold; the frame waits | a slow push onto the empty part, and nothing is there |
| **Dread**: it is near, known, unseen | eye, sinking to down | threshold: a door, a stair, a curtain the camera will not pass | single, getting smaller | hold, with one very slow glide | a view from inside the dark place, looking back at the hero |
| **Search**: the hero goes toward the sound | eye, close behind the shoulder | press of walls and furniture, the way ahead dark | single, carried in the hero's hand | shoulder, at walking speed | a held wide of the whole corridor or room, the hero small at its mouth |
| **Stalked**: it watches or follows; the viewer knows, the hero does not | sky or far, the watcher's place | room, the hero small, something between camera and hero | threat-lit: the hero in light, the watcher's side dark | glide that keeps pace | the hero looks straight at the camera's hiding place and sees nothing |
| **Trapped**: the ways out close | down | press, then speck when the last way shuts | threat-lit | shoulder, then hold when cornered | a held shot of the shut door or dead phone, the hero's hand on it |
| **Scare**: the hit | down | close on the hero, the threat entering from the frame's edge or from behind | threat-lit | hold through the quiet, then one rush | the silent beat just before it: a held close, the sign appears behind the hero |
| **Chase**: flight | down | press of the path ahead, the threat only at the edge of frames | clash: the dark behind, a far light ahead | rush and shoulder, feet and breath | a held wide when the hero falls or reaches a dead end |
| **Possession**: someone known becomes wrong | eye, then up on the possessed | pair, the gap growing | clash on one face | hold; the wrongness moves, the camera does not | a close where the old self shows for one second |
| **Kill**: a death | sky, nobody's view | threshold: seen through a doorway, a gap, a reflection | washed | hold | a cut to something ordinary in the room that keeps moving (a fan, a tap, a swing) |
| **Aftermath**: finding what it left | eye | room, the found thing held at the frame's edge before it is seen whole | washed, daylight or a flat tube light | glide, one slow reveal | the finder's face, held long, before the thing itself |
| **False calm**: relief the viewer does not trust | eye | pair or room, warm, with one dark opening left in the background | single, warm | hold | the sign returns, small, in the background, and nobody sees it |
| **Ritual**: people act on the rules (a seance, a warding, a cleansing) | sky | circle | single, in the centre (candles, a lamp) | glide, one slow orbit | one participant's eyes open when they should be shut |
| **Legend**: the story of the threat is told; nothing changes | eye | pair or room | single | glide | a cut-in of the object, photo or mark that is named |
| **Stand**: the hero turns and faces it | turn | divide: hero one side, threat the other | hero-lit for the first time | hold on the turn, then rush | the turn itself: the first time the camera is below the hero. Once only |
| **Daybreak**: out, alive, changed | eye | room, wide and open at last | high, real morning | glide, pulling away | one close on the mark it left on the hero, or the sign, once more, in daylight |

### 3. Pace
Unease, Dread, False calm, Aftermath and Legend hold 4 to 6 s a shot: longer than is comfortable. Search and Stalked 3 to 4 s. Scare, Chase, Trapped and Stand 1.5 to 2.5 s. A Scare is quiet-long, then short: one hold of 3 s or more, then the hit at 1.5 to 2 s.

### 4. First and last
When this is scene 1, the first shot is an ordinary picture with one wrong detail in it, already moving. If the story starts from a death or a curse, show it happening by the `limit`, then what it left. The last shot of the last scene is the closing picture; if the story ends on a sting, it is the `sign` returning.

### 5. Echoes
- A Stand reuses the set-ups of the Scare or Trapped scene it answers, with the hero and the threat swapped in the frame.
- A Daybreak returns to the place of the Unease scene with the same framing, in daylight.
- Each time the `sign` returns it is framed the same way, so the viewer learns it. A False calm depends on this.
- A Possession's changed look is fixed on its own sheet and used from then on.

### 6. Horror rules (these replace the matching lines of director-shots)
- **Show less.** No shot shows more of the threat than the scene's step on the `ladder`. Below step 3 the threat is at the frame's edge, out of focus, behind glass or cloth, in a reflection, or cut off by the frame.
- **Empty space.** In Unease, Dread, Search and Stalked, keep a dark opening or an empty third in the frame where it could be. Most times nothing comes from it.
- **Viewer first.** When the threat enters, the viewer sees it before the hero: it is behind them, or in a part of the frame they are not looking at. Then the hero's face. Then what the hero sees.
- **Earn the hit.** A Scare never lands on the first look. One quiet held shot comes before it. No more than one Scare in a scene, and never two scenes of Scare in a row.
- **The camera waits.** Held shots may run in a row here; the limits of 2 held shots and 4 seconds do not apply to Unease, Dread, False calm, Kill and Aftermath. A held shot still breathes. Tilted angles are saved for Possession, Trapped and Chase.
- **Darkness** follows `dark`: one real source, shapes in the shadow, never a black frame. Faces stay readable. The only saturated colour is the one the story gives the threat (often none).
- **Movement in the world** carries the fear: a curtain, a swinging bulb, a door moving a little, dust, breath in cold air, water, a shadow that moves when nothing else does.
- **Sound in the picture.** For video models that make sound, write what is heard into `motion`: the room going silent, the `sign`'s sound, a breath, one hard sound on the hit. No music is written into a shot.
- **Harm** follows `limit`. A Kill is shown by distance, by something in the way, by a shadow, by the reaction of a witness, and by the result. Blood is small and comes after, never the act in close-up.
- **People act real.** Fear is played small first (stillness, a swallowed breath, eyes that will not look) and big only at the hit. Nobody screams in every scene.
- **Eyes** may be wet here when the text has terror or grief; the Faces rule about skin colour still holds, except for a Possession the story describes.

### 7. Beats and shots
Write them with director-shots (C to K).

## Saves
`/director/episode/horror` (once) and `/director/scenes/<n>`: subtype, weight, feeling, grammar, exception, tone, pace, build, beats, shots.

## Next
Back to shot-planner.

id: director-fantasy
title: Craft Director · Fantasy
version: 1
owner: Scene.ai Studio
mark: SAI-DF-8C1X
craft: true
stage: 5 Plan
desc: Plans one fantasy scene: subtype, beats, shots
description: Use when shot-planner marked a scene "fantasy": magic, powers, creatures, battles, a system or the rules of a world, with no love story at the centre of the scene. Adds the fantasy's fixed descriptions to the episode once, then chooses each scene's subtype and grammar; beats and shots are written with director-shots.
uses: director-shots
---
# Craft Director · Fantasy
Scene.ai Studio · craft skill · SAI-DF-8C1X

## Needs
The scene at `/director/scenes/<n>`, `/director/episode`, the earlier scenes, the whole story for step 1, and the rules of director-shots.

## Steps

### 1. Episode addition (once, before the first fantasy scene)
Read the whole story and write `/director/episode/fantasy`:
- `flavour`: the kind of fantasy (a cultivation world, a levelling system, a city overrun by monsters, a kingdom of mages).
- `power`: how power works, where it shows (on which part of the body or the world), its colour, its texture, how its light behaves, and what sets it off. Its colour is the only saturated colour in the piece and never changes.
- `creatures`: each one with a single fixed description. Anything that is not normal anatomy gets an exact count and place ("four arms, two at each shoulder"), because image and video models go back to normal bodies when they are not told.
- `artifact`: the object that carries a power or a system that has no body of its own (a gauntlet, a mark, a vault).
- `era`: if the story names none, use a near-future world grown out of today (concrete, steel and glass towers, powered armour, drones, machines) with the fantasy laid over it. Not medieval: no wooden walls, carts, torches or castles. Write the same era into `/director/episode/era`.

Each of these is one fixed description. Every shot that shows it repeats it word for word.

### 2. Choose the subtype
One row, the one the scene ends in.
- A scene that only describes is **Showcase** when power, creatures or combat are seen in action, and **Lore** when it only states the rules of the world. All other rows need a person to whom something happens.
- **Bond** is only for a new trust or tie. Two finding each other again is **Reunion**; a soft moment between two is **Intimacy**; when the hero wants something they cannot reach it is **Longing**.

| Subtype: what it does | Power | Space | Light | Camera | The one exception shot |
|---|---|---|---|---|---|
| **Humiliation**: rank stripped in front of others | down | circle, getting tighter | high | rush, on those who mock | the camera comes up to the hero's eyes as they nearly stand again |
| **Protection**: one stands between another and a danger | up, on the protector | pair, the danger in front or behind | threat-lit | rush; hold when the protector plants their feet | after it: the protector looks back at eye level, face gone soft |
| **Betrayal**: an ally pulls away | eye; the betrayer never from below | threshold | clash | glide | a two-shot at equal height: the last whole moment |
| **False hope**: a rise and then the fall | down → eye → down | press | hero-lit while rising, washed after | glide | the hope is the only light and every face is turned to it |
| **Decision**: alone, two ways, one taken | eye | divide | clash | glide | the camera stays while the hero walks over the line |
| **Awakening**: what the hero is changes for good | turn | room, the walls let go | hero-lit | hold on the change, glide after | the turn itself: the first time the camera is below the hero. Once only |
| **Bond**: a new trust or tie (a pact, a beast that accepts its rider) | eye | pair | single | hold | one slow push when it is accepted |
| **Reunion**: two come back together | eye | pair, the gap closing | single | glide that closes the gap | the first touch in one held close shot |
| **Intimacy**: a soft moment between two, nothing at risk yet | eye | pair | single | glide; shoulder when very close | one held shot on the smallest gesture |
| **Longing**: the hero alone, wanting what is out of reach | eye | room, the hero small | single, from the thing wanted | glide toward it | the thing wanted, through the hero's eyes |
| **Threat**: danger closes in, no answer yet | down | press | threat-lit, or the enemy's power is the light | shoulder while running, hold when cornered | a held wide when the hero stops running |
| **Trial**: a formal test with judges watching | sky | speck | high | glide | one shot at the hero's eye level just before the result |
| **Reveal**: something that changes the meaning of what came before | eye | room | single | glide, one push onto the source | a cut-in that repeats exactly the shot whose meaning changes |
| **Triumph**: the hero wins with what they gained | up | the earlier loss's frame, turned around | hero-lit | rush | the earlier loss's shot again, result reversed |
| **Showcase**: someone else shows what power means | sky | room | on the one who shows it | rush, the camera enjoying it | none |
| **Lore**: the rules of the world; nothing changes | eye | room or pair | single | glide | a cut-in of the system, object or record that is named, after its wide |

### 3. Pace
Lore and quiet scenes hold 3 to 5 s a shot. Tender scenes 2.5 to 3.5 s. Action, lists and reveals 1.5 to 2.5 s.

### 4. First and last
When this is scene 1, its first shot is the biggest picture of the whole episode: a huge wide at full scale with the most movement. If the story starts from something that happened (a war, a fall, a curse), show it happening and then what it left. Never the ruins alone. The last shot of the last scene is the closing picture.

### 5. Echoes
- A Triumph reuses the set-ups of the loss it answers, result reversed.
- A Reveal repeats the exact shot it explains.
- When the hero later tries what a Showcase showed, both get the same coverage.
- An Awakening's new look is fixed on its own sheet and used from then on.
- A subtype that returns bigger reuses its earlier set-ups, pushed further.

### 6. Fantasy rules (these replace the matching lines of director-shots)
- **When magic shows.** Magic light, creatures and spell effects appear only when the line or the scene is about them. A grounded moment stays grounded. The world decides how magic looks; the story decides when.
- **Where magic sits.** Always on the hero or in a real place: through a body, gear, a creature, a building. Never hanging in a void. A system with no body shows through its artifact.
- **Light.** Sources may be fire, windows or the power itself, through haze, dust or rain. `hero-lit` can mean the hero's power is the brightest thing.
- **Movement.** Every sequence has at least one shot where someone moves through the frame and the camera follows. Every scene of 3 or more shots has one body or ground shot; action, threat and power scenes have more.
- **Build.** The close or macro at the end of the build goes to the feeling or to the power.
- **Writing.** Boards, ledgers and system panels are light, marks and shapes, never readable words.
- **Picture examples.** An event and its result: a plague spreading, then the empty town. A state of the hero: a fresh scar as the price paid.

### 7. Beats and shots
Write them with director-shots (C to K).

## Saves
`/director/episode/fantasy` (once) and `/director/scenes/<n>`: subtype, weight, feeling, grammar, exception, tone, pace, build, beats, shots.

## Next
Back to shot-planner.

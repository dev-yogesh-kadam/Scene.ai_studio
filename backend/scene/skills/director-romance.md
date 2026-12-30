id: director-romance
title: Craft Director · Romance
version: 1
owner: Scene.ai Studio
mark: SAI-DM-5R9E
craft: true
stage: 5 Plan
desc: Plans one romance scene: subtype, beats, shots
description: Use when shot-planner marked a scene "romance": two people pulled together or pushed apart (a first meeting, an almost-kiss, a kiss, a confession, jealousy, a break-up) with nothing magical seen in the scene. Adds the couple's line to the episode once, then chooses each scene's subtype and grammar; beats and shots are written with director-shots.
uses: director-shots
---
# Craft Director · Romance
Scene.ai Studio · craft skill · SAI-DM-5R9E

The love story carries these scenes. The drama around it (rank, family, secrets, revenge) is what stands between the two. It is never the story by itself.

## Needs
The scene at `/director/scenes/<n>`, `/director/episode`, the earlier scenes, the whole story for step 1, and the rules of director-shots.

## Steps

### 1. Episode addition (once, before the first romance scene)
Write `/director/episode/romance`:
- `couple`: who wants whom, what keeps them apart (money, class, a family, a contract, a rival, a lie, an old betrayal, pride), and what is different between them at the end.
- `distance`: scene by scene, how far apart the two are.
- `rival`: the ex, the other woman or man, the relative who schemes. "none" if the story has none.
- `secret`: what could blow it all open (a hidden identity, a pregnancy, a contract, an affair). "none" if the story has none.
- `motif`: one object that sits between the two (a ring, a contract, a phone, a photo).

### 2. Choose the subtype
One row, the one the scene ends in.
- One refusing or shaming the other is **Rejection**.
- **Bond** is only a new trust or tie. Coming back together is **Reunion**. A soft moment is **Intimacy**. One wanting the other from far is **Longing**.
- The almost-kiss is **Pull**. The kiss is **Surrender**. Desire acted on is **Heat**.

| Subtype: what it does | Power | Space | Light | Camera | The one exception shot |
|---|---|---|---|---|---|
| **Meet**: first sight or a collision; the spark | eye | press, the two finding each other through the crowd | single | glide, a push when their eyes meet | the first held look: a close-pair, the room gone |
| **Friction**: enemies trade words, heat under the insult | up, on whoever wins the line | pair | clash | shoulder | the insult hits and eyes fall to the lips: one held close |
| **Pull**: wanting against their will; the almost-kiss | eye | close-pair | single | glide pushes, shoulder when very close | the interruption: a wide that throws them apart |
| **Surrender**: the kiss, the giving in | eye | close-pair | single | a slow orbit around them | one wide of the world around them |
| **Heat**: an intimate scene, desire acted on | up, on the one who leads, else eye | pair, then close-pair; a cut-in of hands or cloth | single, low and dim | glide; shoulder when very close | one wide of the room, the two small in it |
| **Rejection**: one refuses or shames the other, often in front of others (a break-up, divorce papers, a slap in public) | down on the rejected; the rejecter above | circle of watchers | high | rush, on the watchers | the rejecter cracks: a close where their eyes waver |
| **Jealousy**: a rival moves in on one of them | eye | press, the rival between the two | threat-lit | shoulder | the two lock eyes across the room, rival out of frame |
| **Protection**: one stands between the other and a danger | up, on the protector | pair, the danger in front or behind | threat-lit | rush; hold when the protector plants their feet | after it: the protector looks back at eye level, face gone soft |
| **Confession**: the feeling is said aloud | eye | pair, the gap closing | single | glide, a slow push | the answer: one held pair shot |
| **Bond**: a new trust or tie (a deal, a contract marriage signed, a shared secret) | eye | pair | single | hold | one slow push when it is accepted |
| **Reunion**: the two come back together | eye | pair, the gap closing | single | glide that closes the gap | the first touch in one held close shot |
| **Intimacy**: a soft moment, nothing at risk yet | eye | pair | single | glide; shoulder when very close | one held shot on the smallest gesture |
| **Longing**: one alone, wanting the other from far | eye | room, the person small | single, from what they want | glide toward it | what they want, through their own eyes |
| **Betrayal**: one of them, or an ally, pulls away | eye; the betrayer never from below | threshold | clash | glide | a two-shot at equal height: the last whole moment |
| **Decision**: alone, two ways, one taken | eye | divide | clash | glide | the camera stays while they walk over the line |
| **Reveal**: something that changes the meaning of what came before | eye | room | single | glide, one push onto the source | a cut-in that repeats exactly the shot whose meaning changes |
| **Comeback**: the one looked down on returns changed (a new look, a new rank, a secret out) | turn | room, every head turning | hero-lit | hold on the arrival, glide after | the turn: the first time the camera is below them. Once only |
| **Trial**: a formal judgement with people watching (a board, a court, a family meeting, a wedding) | sky | speck | high | glide | one shot at eye level just before the result |
| **Claim**: one chooses the other in front of everyone | turn | press that opens into a pair | hero-lit | rush | the earlier Rejection's shot again, result reversed |
| **Reversal**: the shamed one turns it back on the one who shamed them, in front of others | turn | circle, the watchers turning | hero-lit | rush | the earlier Rejection's shot again, roles swapped |
| **Threat**: danger closes in, no answer yet | down | press | threat-lit | shoulder while running, hold when cornered | a held wide when they stop running |
| **Status**: someone shows what money or rank means | sky | room | on the one who shows it | rush, the camera enjoying it | none |
| **Backstory**: how things are or were (the family's past, the contract's terms, who owns what); nothing changes | eye | room or pair | single | glide | a cut-in of the paper, photo or object that is named, after its wide |

### 3. Tone and pace
- **Tone.** Inside the place's own light, the light follows the couple. As they come closer it softens: a soft key, a gentle edge light, the warmer side of the palette. When the tie breaks it cools and hardens: deeper shadow, more empty space around them. The motif's colour is the only saturated colour.
- **Pace.** Scenes between the two (Meet, Pull, Surrender, Heat, Bond, Reunion, Intimacy, Confession, Longing) hold 2.5 to 3.5 s a shot. Backstory and Decision 3 to 5 s. Status, Rejection, Jealousy, Threat, Claim, Reversal and lists 1.5 to 2.5 s.

### 4. First and last
When this is scene 1, the first shot hooks on the couple: the two together, or the gap between them, already moving. If the story starts from something that happened between them (a betrayal, a divorce, a first meeting, one night, a public shaming), show it happening first. The last shot of the last scene is the closing picture.

### 5. Echoes
- A Claim or a Reversal reuses the set-ups of the Rejection it answers, result reversed.
- A Surrender finishes a Pull's almost-kiss in the same framing.
- A Reveal repeats the exact shot it explains.
- A Comeback's new look is fixed on its own sheet and used from then on.
- A subtype that returns bigger reuses its earlier set-ups, pushed further.

### 6. Romance rules (these replace the matching lines of director-shots)
- **The calm camera.** In a scene between the two (Meet, Friction, Pull, Surrender, Heat, Bond, Reunion, Intimacy, Confession, Longing) the row's Camera is spent as one signature move, on the beat where the tie wakes or the will breaks. Every other shot is a held shot or a gentle handheld, mixed. The limits of 2 held shots and 4 seconds do not apply. Only the angle has to change from shot to shot.
- **Moves and angles.** No fly-throughs, dolly zooms or body-locked shots. Tilted angles only for unease and threat. A tender or intimate scene gives one shot to hands, breath or cloth. Lenses: long and shallow for closeness, normal for talk, wide for the place.
- **Who is in frame.** One of the couple is in frame whenever the line allows. Everyone else is shown by what they do to the couple. Flashbacks are told through the couple. Beat instructions are shown through the couple.
- **Rank and money** show through clothes, cars, rooms, staff, and who sits while who stands. Push them only when the line or scene is about them, or at the top of a Rejection, Status, Claim, Reversal or Comeback.
- **Nothing supernatural** unless the story has it. A secret, a debt or a contract is carried by one returning object (the ring, the paper, the phone).
- **Heat** stays tasteful: faces, hands, cloth, breath, light. Nothing explicit is written into any picture.
- **Picture examples.** An event and its result: a wedding called off, then the empty hall. A state of one of them: the red mark of a slap, a finger without its ring.

### 7. Beats and shots
Write them with director-shots (C to K).

## Saves
`/director/episode/romance` (once) and `/director/scenes/<n>`: subtype, weight, feeling, grammar, exception, tone, pace, build, beats, shots.

## Next
Back to shot-planner.

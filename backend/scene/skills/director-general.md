id: director-general
title: Craft Director · General
version: 1
owner: Scene.ai Studio
mark: SAI-DG-2V6N
craft: true
stage: 5 Plan
desc: Plans one general drama scene: subtype, beats, shots
description: Use when shot-planner marked a scene "general": drama with no romance, magic or horror at its centre (family, money, office, revenge, crime, everyday life). Chooses the scene's subtype and grammar, then its beats and shots are written with director-shots.
uses: director-shots
---
# Craft Director · General
Scene.ai Studio · craft skill · SAI-DG-2V6N

## Needs
The scene at `/director/scenes/<n>` (type, location, seconds, text), `/director/episode`, the earlier scenes, and the rules of director-shots.

## Steps

### 1. Choose the subtype
One row, the one the scene ends in. How to tell close ones apart:
- A scene that only describes is **Status** when it shows money, rank or power at work, and **Backstory** when it tells how things are or were. All other rows need a person to whom something happens.
- Rank taken away in front of others is **Humiliation**, not Status.
- **Bond** is only for a new trust or tie. Two people finding each other again is **Reunion**. The hero wanting something they cannot reach is **Longing**.

| Subtype: what it does | Power | Space | Light | Camera | The one exception shot |
|---|---|---|---|---|---|
| **Humiliation**: rank stripped in front of others, no danger | down | circle, getting tighter | high | rush, on those who mock | the camera comes up to the hero's eyes at the moment they nearly stand again |
| **Protection**: one person stands between another and a danger | up, on the protector | pair, the danger in front or behind | threat-lit | rush; hold when the protector plants their feet | after it: the protector looks back, at eye level, face gone soft |
| **Betrayal**: an ally pulls away | eye; the betrayer is never seen from below | threshold | clash | glide | a two-shot at equal height: the last whole moment |
| **False hope**: a rise and then the fall | down → eye → down | press | hero-lit while rising, washed after | glide | the hope is the only light and every face is turned to it |
| **Decision**: alone, two ways, one taken | eye | divide | clash | glide | the camera stays; the hero walks over the dividing line and it does not follow |
| **Comeback**: the one who was looked down on returns changed for good (a new look, a new rank, a secret out) | turn | room, every head turning | hero-lit | hold on the arrival, glide after | the turn itself: the first time the camera is below the hero. Use it once only |
| **Awakening**: what the hero is changes for good | turn | room, the walls let go | hero-lit | hold on the change, glide after | the turn itself: the first time the camera is below the hero. Use it once only |
| **Bond**: a new trust or tie (a deal, a pact, a shared secret) | eye | pair | single | hold | one slow push at the moment it is accepted |
| **Reunion**: two people come back together | eye | pair, the gap closing | single | glide: drift and orbit that close the gap | the first touch, in one held close shot |
| **Longing**: the hero alone, wanting what is out of reach | eye | room, the hero small | single, coming from the thing wanted | glide, drifting toward it | the thing wanted, through the hero's own eyes |
| **Threat**: danger closes in and there is no answer yet | down | press | threat-lit | shoulder while running, hold when cornered | a held wide when the hero stops running |
| **Trial**: a formal test or judgement with people watching (a board, a court, a family meeting) | sky | speck | high | glide | one shot at the hero's eye level just before the result |
| **Reveal**: something that changes the meaning of what came before | eye | room | single | glide, with one push onto the source | a cut-in that repeats, exactly, the shot whose meaning changes |
| **Reversal**: the shamed one turns it back on the one who shamed them, in front of others | turn | circle, the watchers turning | hero-lit | rush | the earlier humiliation's shot again, with the two roles swapped |
| **Triumph**: the hero wins with what they gained | up | the frame of the earlier loss, turned around | hero-lit | rush | the earlier loss's shot again, with the result reversed |
| **Status**: someone shows what money, rank or power means (wealth on display, an order that moves a room) | sky | room | on the one who shows it | rush, the camera enjoying it | none |
| **Backstory**: how things are or were, or the rules; nothing changes | eye | room or pair | single | glide | a cut-in of the paper, object or record that is named, after its wide |

### 2. Pace
Backstory and quiet scenes hold 3 to 5 s a shot. Tender scenes 2.5 to 3.5 s. Action, lists and reveals 1.5 to 2.5 s.

### 3. First and last
The first shot of scene 1 is the episode's opening picture. The last shot of the last scene is its closing picture.

### 4. Echoes
- A Reversal reuses the set-ups of the Humiliation it answers, roles swapped. A Triumph reuses those of its loss.
- A Reveal repeats the exact shot it explains.
- When the hero later tries what a Status scene showed, both scenes get the same coverage.
- The new look of a Comeback or Awakening is fixed on its own sheet and used from then on.
- A subtype that returns bigger reuses its earlier set-ups, pushed further.

### 5. What may appear
- Show rank and money only when the line or the scene is about them, or at the top of a Humiliation, Status, Reversal, Comeback or Triumph.
- Magic and creatures appear only if the line or scene is about them, and always on a body, on gear, on a creature or on a building. Never floating in empty space.
- A secret, a debt, a contract or a power that has no body is carried by one object from the story that keeps coming back.

### 6. Beats and shots
Write them with director-shots (C to K).

## Saves
`/director/scenes/<n>`: subtype, weight, feeling, grammar, exception, tone, pace, build, beats, shots.

## Next
Back to shot-planner.

id: location-plates
title: Scene Craft
version: 2
owner: Scene.ai Studio
mark: SAI-SC-3F6U
only: user
stage: any
desc: Photoreal stills of a place, matching angles of it, people placed in it, and edits to such a still
description: Use only when the user picks it or asks for it by name: a photoreal still of a place with nobody in it, people placed into a place, several matching angles of one place, or a change to such a still. Its look (clear air, a film finish of its own) differs from the film skills, so it is never loaded by another skill and never inside Script to Video or the Asset Designer.
---
# Scene Craft
Scene.ai Studio · skill · SAI-SC-3F6U

A place still is one frame that looks grabbed on a real set in the middle of a take: real distance between near and far, real light on real surfaces, one camera, one moment. Such stills become backgrounds and first frames for video, so they must read as photographed depth, never as a painted backdrop. Treat the picture model as a camera: every word in the prompt should become something visible.

## Needs
The user's words and every picture they attached or that NeuralCore has. Read each reference for one job only: a place picture gives geometry, surfaces and palette; a person's picture gives identity; a clothing picture gives the outfit; a mood picture gives grade and light and nothing else, unless the user says so.

## Steps

### 1. Which job
| Job | What it is | When |
|---|---|---|
| **Place** | A location with nobody in it | The default: anything that says place, location, set, background, establishing |
| **People in place** | One or more people standing in a finished place | A person is wanted in the frame, or a first frame for a video shot |
| **Matching angles** | Several stills of one place from different sides that agree on geometry and light | Reverse angles, a wide and a medium, a place a film will cut around |
| **Change** | An edit to a still that exists, with everything else protected | Swap a thing, clear people out, change the time of day, add dressing |

Photoreal always, unless the user names a drawn or animated style; then the finish changes and the planning stays.

### 2. Confirm once
One `question` that lists, in short lines: each reference and what it governs · the job · the place, time and mood · the camera (where it stands, height, framing, lens feel) · the light (direction, quality, warmth) · the people and what they do. Options: "Make it" first, then up to two filled-in alternatives. Skip the question when the message already says place, time and view, and for a small change to a still already approved.

### 3. Plan the frame (in your head, never as labels in the prompt)
- **Six things to decide**: the shot (camera position, height, what it looks at, the intent in one line) · the subject and where it sits · only the detail this camera could really see · the world as material and feeling, not a list of architecture · light and air · capture and finish.
- **Placement**: the subject on a third, centre only when the place is symmetrical. Anything moving has room in front of it. Several people stand at different depths, not in a row. Describe foreground first, then subject, then far background.
- **Could the lens see it?** For each detail: at this distance, this movement and this light, would a real camera record it? If not, cut it. A car far off at speed is a shape, blocks of colour and headlight glow. A person fifty metres away is outline, hair colour, clothing colour and posture.

### 4. Write the prompt: five unlabelled paragraphs, in a cinematographer's voice
1. **The shot**: one long sentence: the medium, the framing, the place and time, where the camera stands and how high, what it looks at.
2. **The no-text line**, always second: no captions, titles, watermarks, logos, borders or frame labels anywhere in the image. Writing that belongs to the world (a shop sign) is described separately as a physical object, its exact words in quotes with material, colour and position.
3. **The world**: the place as materials and wear, tied to the place reference if there is one ("the location carried from the attached reference").
4. **The eye and the light**: what the eye lands on, and how light reaches it.
5. **Capture and finish**: lens feel, grade, grain, and a plain statement of realism.

For **People in place**, add a people paragraph after the no-text line: who (by visual handle, not by name), where each stands, what each does, which side the main light falls on, where the edge light comes from. Feet touch the ground, weight shows in the posture, height is stated against something in the place.

Rules inside the prose:
- **Light is direction, quality and warmth, never equipment.** No studio or cinema gear words. Sources are things that exist in the place. Every colour has something in frame that makes it.
- **Air fills the whole frame and is never a shape.** Do not write fog, mist, smoke, haze banks, shafts, rays or drifting dust. Write air as thickness: the nearest plane already a little soft, each plane further back softer, lower in contrast and closer to the sky's colour. Name the planes from near to far. Thin indoors, moderate outdoors, thicker at night or in weather.
- **Soft overall contrast, sharp fine texture.** Blacks slightly lifted at every depth; crisp texture in skin, cloth, stone and metal; grain strongest in the shadows; a soft glow around small bright sources.
- **Night**: outdoors, only sources that are really there (headlights, a lit window, a far town); indoors or in a city, the practical lights drive the look with a warm and cool split. Sources are strong and glow softly; people are outlined by their edge light, never lost in black.
- **Mood by look**: everyday places at eye level with a breathing handheld feel; clean designed spaces locked and precise; action low, wide and tilted with blur on what moves; stages from inside the crowd with hard coloured light; empty landscapes wide, still and deep.
- No names of people, no shape or size words, no "do not" lists, no mention of other pictures or scenes.
- The whole prompt fits the picture model's own guide and limit (`workflow_info`). Where that guide and this skill differ, the guide wins: tighten the paragraphs and keep the no-text line and the finish. An exact colour may be given as a HEX value beside its plain name on a model that reads them.

### 5. Make and look
One `generate` step per still on the chosen picture model, `save_to` `/plates/<place>/<view>`, with `check` naming what must not go wrong (fog or rays appearing, text, light on the wrong side). The user's pictures and NeuralCore entries go in through `uses`, each cited as the model's form says, with what it governs. The prompt goes in the step, never in a code block for the user to paste. Then `look` "deep" at the result against step 7. Name any miss and offer its fix; do not silently make it again.

### 6. Matching angles and changes
**Matching angles.** Make the widest still first as the master (`/plates/<place>/master`), look at it, and ask: "Use this as the master" · "Make it again" · "Change something". Only then plan the other views, each with the approved master as its first reference. State each view against the master in plain words ("the reverse, looking back from the far end toward where the master was taken"). Keep the light physically true: a source on the camera's right in the master is on its left in the reverse, so rewrite the light paragraph for each view. Time, weather, surfaces and dressing stay identical.

**Change.** Not a new scene description. Three plain parts: **Target** (exactly what changes, found by position and description) · **Change** (what it becomes, with material, colour and light that fit the scene) · **Protected** (everything else stays exactly: composition, camera, lens, light direction and warmth, every other surface and object, any people with pose and identity; the change matches the picture's grain, contrast and colour). The still goes in as the first reference; save beside it as `<view>_edit`.

### 7. Check and repair
| What you see | Fix |
|---|---|
| Flat, like a backdrop | Name the planes near to far and give the nearest one its softness |
| Harsh and digital | Restate lifted blacks; move sharpness into fine texture and grain |
| Fog or light rays appeared | A mood word suggested vapour; rewrite air as thickness only |
| Background crowded with detail | Cut what the lens could not see at that distance |
| Subject stuck in the centre | Move it to a third and add a foreground mass |
| People look pasted in | Add contact with the ground, scale, and the light's side on them |
| Angles do not match | Attach the master; rewrite the light for the new side |
| An edit changed everything | Rewrite as target, change, protected |
| Captions or labels appeared | Put the no-text line back in second place |
| Garbled sign | Exact words in quotes with material, colour, position and language |

## Saves
`/plates/<place>/<view>` (and `master`, `<view>_edit`), each: image, prompt.

## Next
None. The stills can be used afterwards as references or first frames by any other work.

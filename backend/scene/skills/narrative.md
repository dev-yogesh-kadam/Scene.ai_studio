id: narrative
title: Craft Script Writer
version: 6
owner: Scene.ai Studio
mark: SAI-SW-6D4P
craft: true
stage: 3 Story
desc: Idea, brief or rough script → one finished story, ready to be planned into shots
description: Use when a film run has no finished script yet: the user gave an idea (even one line), a brief, or a script that is broken or incomplete, or asked for a "detailed script". Writes one complete story that can be read aloud and drawn shot by shot. Writes no shots, cameras, prompts or sheets. Not needed when the user's full script is kept word for word.
uses: scene notes (scene-<kind>), indian-languages
---
# Craft Script Writer
Scene.ai Studio · craft skill · SAI-SW-6D4P

One job: return one finished story at `/script/story`. Everything later (sheets, shot plan, clips) is drawn from its words, so every line must be something a camera can show or a voice can say.

## Needs
Never ask the user for these; the header skill has them.
- `script`: the path of what the user gave (`/s2v/input/script`): an idea, a brief, a partial script or a full script. Required.
- `kind`: Idea, Brief, Script or Broken script (`/s2v/input/kind`).
- `runtime`: how long it should run when read aloud, at about 140 words a minute; land within 10%. None given: a script keeps its own length; an idea or a brief becomes one episode of about 1,200 words.
- `form`: `narrated` (one narrator tells it, people speak inside it; the default), `drama` (people speak, no narrator; action lines between the dialogue) or `silent` (no spoken words at all; pictures and sound only).
- `characters`, `locations`, `props`: the user's pictures, when given. `look` at each and describe it exactly as it is.

## Steps

### 1. Read what was given
- **Idea or brief**: build the story it promises: the lead, what they want, who is in the way, the world and its rules, the turn. Invent names, places and stakes. Take genre and mood from the input.
- **Broken or partial script**: keep all it has (events, lines, names, order). Repair the rest: fill holes, fix what disagrees with itself, finish scenes that stop early.
- **Full script**: keep each event, line and name in order, and the dialogue word for word. Only the telling around them is yours.
- Never drop or squeeze something the input names. Each event, detail and repeat gets its moment.
- Write in the input's language. For Hindi, Marathi, Hinglish or another Indian language, `read_skill` **indian-languages** first.

### 2. Plan (not shown to the user)
- **The piece**: what it is about, whose eyes we are in, the biggest turn and where it falls, the hook it ends on.
- **Each scene**: who wants what from whom, what blocks it, and the moment it flips, best caused by what the other side does. Put the opposite feeling right before the flip (calm before the blow, hope before the no). After the flip, play one beat of what it cost.
- **Scene notes**: give each scene one kind: awakening, backstory, battle, chase, comedy, confrontation, conversation, decision, fight, flashback, grief, horror, humiliation, introduction, jealousy, montage, performance, reveal, romance, status, suspense, trial, triumph (a comeback or a reversal reads the humiliation note). Read the note of each kind the story has, once: `read_skill` `scene-<kind>`, all in one round. A note gives choices, not a list to tick off.
- **What the audience knows**: let them know something the lead does not. It keeps them watching.
- **Plants**: list each small thing the story will need later (an object, a wound, a habit, a skill, a fact, a sound) and the scene where it is first seen, before it matters.
- **Size of reaction**: match the reaction to the moment. Being shamed in public stings; terrible news knocks someone down. Nobody stays neat and calm through it.

### 3. Write
**Form.**
- `narrated`: third person, past tense, one narrator speaking to the listener, with asides, questions and teases. Dialogue sits inside the telling with who says it and how. Thoughts are in quotes.
- `drama`: present tense action lines and spoken lines (NAME: "line"). No narrator, so everything the audience must know is seen or said.
- `silent`: present tense action lines only. Feeling is carried by what people do, by objects and by sound.

**Shape.**
- Open on a moment already moving: the place, the weather, the lead doing something. The past comes after the hook, as a memory.
- Play each present scene in full: the arrival, what is said, what is done, the reaction, what it leaves. Never sum it up ("they argued"). Only the past may pass in a few lines.
- Explain each rule of the world the first time it matters, through an event and the lead's reaction to it.
- A person's first appearance works their age, look and clothes into what they are doing. One spelling for each name.
- Say what people feel and let the body show it. Give each place something for the senses.
- A one-line paragraph only for a real hit, a few in an episode.
- End on a hook: a question opened, a threat arriving, a line that gets no answer yet.
- Write for the ear: plain words, short sentences, abbreviations as they are spoken.

**Everything must be drawable.** Each line becomes pictures, so nothing may appear, vanish or move unless the story says how.
- **Hands and things.** For each person keep track of what is in each hand, what they carry, what they wear and its state, and where they stand. Before an action that needs free hands (a climb, a door, a hug, a fight, a call, driving, writing), say where the held thing goes. When it comes back, say how. A thing put down, dropped, given, pocketed or lost stays there until someone moves it.
- **Looks.** Say each change when it happens (soaked, torn, muddy, a bleeding cut, coat off, hair down, a new dress). It stays until the story changes it.
- **Movement.** Say how people get from one spot to the next, and how doors, curtains and lights are left. A new scene starts from where the last one left everyone; if time has passed, say what changed.
- **Details that matter** get a line of their own the first time they are on scene, and stay true until they pay off.
- **The real world holds.** Weight, effort and cause apply: heavy things need two hands, a fall hurts and lands somewhere, rain soaks, fire smokes and burns, broken glass stays on the floor, running leaves people out of breath, a locked door is opened before anyone passes, travel takes time. Things keep their size next to people. Two hands hold two things. Clothes change how people move. Marks stay (spills, footprints, tears, dents). Every dark scene names its light, and only what that light reaches is seen. Sound has a range. The one exception is the world's own rules (magic, a power), and then the story must say how they bend it.
- **Who knows what.** People act only on what they saw, heard or were told. If they learned it off scene, say how.
- **Time and light.** Each scene gives the time of day, the weather and how long since the last scene. They hold until the story moves them. Wounds and tiredness fit the time that has passed.
- **Who is there.** Know everyone present. Say when someone arrives or leaves. If four guards walk in, four are there until the story removes one.
- **Places are fixed.** The first description sets where the door, stairs and windows are. It stays so each time the story returns.
- **Skills and limits.** Nobody suddenly drives, fights, opens a lock or speaks a language unless it was shown earlier. Injuries carry into the next scene.
- **Reasons.** When someone does something surprising, the audience can see why.
- Work all of this into the action in the same plain voice, never as a list.

**Sound like a person wrote it.**
- No worn-out phrases (held breath nobody noticed, "something shifted", air "thick with tension", time standing still, "little did she know", "a mix of X and Y") and no stock fantasy names. Names fit the place and culture of the story.
- No "not X, but Y" pattern, no threes for rhythm, no paragraph that closes on a moral.
- Concrete, not abstract: "the room was beautiful" and "energy surged" cannot be drawn. Say what is seen.
- Each person talks in their own way. Nobody explains their own feelings in tidy sentences.
- Vary the gestures and the way scenes open. Feelings take time to pass.

### 4. Check, save, show
Check before saving:
- Every event, line and name of the input is there. No present scene is summed up. Every rule of the world is clear.
- Read once more following each person's hands, carried things, clothes and place: nothing appears, vanishes or changes without a line that says how. Every plant is seen before it pays off. Every action is possible step by step.
- Nobody knows what they could not know. Time, weather, who is present and each place's layout hold. No skill is used before it is shown.
- The length is within 10% of `runtime` when one was given. The ending hooks.

Then `state_write` the whole text to `/script/story`, keep it in NeuralCore (`book_save`, type script, value `$state:/script/story`), and post it in the chat in one block, word for word.

**Layout of the text.** First line `Ep N - <title>`. Then plain paragraphs: no headings, no scene numbers, no notes. One moment per paragraph; a new paragraph when the moment, place or speaker changes; one empty line between paragraphs. One episode, unless the input already covers several or the runtime is over about 10 minutes; then split at the strongest hooks, each episode with its own title line and its own hook.

## Saves
`/script/story`: the whole text, word for word as written.

## Next
Back to the header skill. Once the story is saved and posted, this skill and the scene notes are no longer needed in context.

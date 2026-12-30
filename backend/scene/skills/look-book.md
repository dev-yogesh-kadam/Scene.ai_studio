id: look-book
title: Craft Asset Designer
version: 7
owner: Scene.ai Studio
mark: SAI-AD-1G7Z
craft: true
stage: 4 Assets
desc: Story → one fixed look and one reference sheet for every person, place and prop that returns
description: Use when a story is final and its people, creatures, places and props need fixed looks before shots are planned, or when the user asks for character sheets, location sheets or a cast for a story. Gives every returning subject one written look and one reference sheet kept in NeuralCore. Uses the user's own images and existing NeuralCore entries first. Not for a single picture.
---
# Craft Asset Designer
Scene.ai Studio · craft skill · SAI-AD-1G7Z

Every subject that comes back gets one look and one sheet. The look is written once; every later prompt that shows the subject repeats it word for word. The sheet is its picture.

## Needs
Never ask the user for these (only the one question in step 3).
- `script`: the story path (`/script/story`, or `/copyright/script`). Required.
- `style`: the preset and its words (`/s2v/setup/style_preset`, `/s2v/setup/style_prompt`). None: realistic.
- `characters`, `locations`, `props`: pictures the user gave, and the entries NeuralCore already has (`/cast`). Both count as existing looks: use each as it is, its description word for word, and make no new sheet for it.

## Steps

### 1. List the subjects
- Every character, creature, group, place and prop that appears more than once, with its scenes. A subject seen once gets no sheet; its shot describes it. Someone who appears only in a photograph gets a sheet too.
- A prop gets its own sheet, even if seen once, when the plot turns on it, someone handles or shows it, or a line names it. Any other prop always carried by one person goes on that person's sheet.
- **World**: one era, place and culture for the whole story, from the story. Every face, costume, weapon, prop and place fits it.
- **Relations**: each person's relatives in the story, marked blood or in-law (step-relatives are in-law). Never merge two people because of a shared surname or a word like "Aunty" or "Dadi"; work out who is meant from who is speaking.

### 2. Write each look
- **People and creatures**: follow "Designing a person" below. Write origin (from the story's language and names), exact age, skin tone, build, face, hair, clothes, carried things.
- **Props**: material, colours, size against a hand, each detail that makes it this one (a stone, an engraving, a chip), how many.
- **Not normal anatomy** (extra arms, wings, eyes, a tail): exact count and place. Models return to normal bodies unless told. A creature's size is given against a person.
- **A power or effect**: one look: colour, texture, how its light behaves.
- **Existing looks win.** Where the user gave a picture or NeuralCore has the subject, `book_save` it under its name and type if it is new, read it with `look` "deep", and write the look from what it shows. Never redesign an existing face, outfit or product.

### 3. Show the list and ask once
Post one `csv` block: header `Name,Description`; characters, then places, then props; Description is the look in a few words and the scenes it is for; add "(given)" for a user image. Then ask one `question`: "Do you have reference images for any of these, or should I make them all?" with the options "I have references" and "Make them all". Generate nothing before the answer. Skip the question if every subject already has a picture. If they have references, ask them to upload with the names, map each to its subject, read its look, and make only the rest.

### 4. Make the sheets
Each sheet is one `generate` step on the run's picture model (the conversation's Image model; with none set, the first picture model in "Workflows"; never a model that is not listed there), landscape 16:9, with `"keep": {"as": <type>, "name": <display name>}` so it is stored in NeuralCore. Send them in waves: a sheet goes out when every sheet it needs as a reference exists; one wave is one plan of at most twelve steps. End every sheet prompt with the style words, word for word.

**Order.** Each family from the oldest generation down, older sibling before younger. Unrelated people: most-seen first. Places, props and each family's first person go in wave one.

**Family likeness.** A person with a blood relative already made gets that relative's sheet as a reference, at most 2 (parents before siblings): "Image k is <name>, their <relation>: a clear family likeness, a different person." In-laws get none. Keep the relations with `book_save` settings.

**Look-alikes the plot confuses** (twins, an impostor): make the second sheet by editing the first: same face, skin, build and layout; change only what the story says is different.

| Sheet | Layout |
|---|---|
| Character | Three panels in a row: full body from the front, framed from the chin down · full body from the back, same framing · head and shoulders from the front, eyes to camera. The face appears once on the sheet, in the close-up. |
| Creature | Full body in side profile with a flat grey human outline beside it on the same ground for scale · full body three-quarter front · head close-up. |
| Group (guards, courtiers) | 2 or 3 members, full body, side by side, sharing the look. |
| Prop | The object alone, front and side. |

Prompt for a character, creature, group or prop sheet, in this order:
1. "<Kind> reference sheet, 16:9, one plain mid-grey studio background:" and the layout.
2. The fixed look, word for word. "The same face, outfit and proportions in each view. Hair tidy."
3. Light: a big soft key from front-left at head height, a weaker soft fill from the right, a light from above to lift the subject off the background; soft shadows, no burnt highlights.
4. Realistic styles only: real skin with pores, single hair strands, real cloth weave and wear, real surface on hide, scale, metal, stone; natural contrast.
5. Leave out: waxy or plastic skin, a computer-made shine, any text, labels, arrows, panel lines, extra views, extra people.

**Place sheets.** The place with no named person in it, lit as the story first shows it. Another time of day gets its own sheet ("Kitchen - night").
- **Palette first**: from the mood of the story in that place and time, one shadow colour and one highlight colour, muted ("cold steel-blue shadows, warm sodium highlights"). Never neon, never two strong colours; a power's colour stays the only strong one. Keep it with `book_save` settings `{"palette": …}`; every later prompt in that place repeats it.
- Prompt, in order: an establishing frame, 16:9 (realistic: "as if from live-action film footage"); the place with its layout said out loud (ways in and out, what stands where, the paths people walk kept clear); camera at a person's eye height, 24 mm wide, far enough back that the whole layout reads, deep focus, one thing partly in the foreground, depth and haze behind; the light (one main source that exists there, its direction, the rest in shadow, haze or dust or rain catching it), graded to the palette; background extras only if the story has them, else empty; realistic only: natural exposure, soft highlight roll-off, shadows with detail, fine grain, worn surfaces; no text or labels.

### 5. Second round: changed looks and pairs
Once the base sheets exist, in one plan, each with its base sheet as reference:
- **A look that changes for good** and is seen again (an awakening, new armour, a scar): its own sheet, "the same person exactly; only <what changed> is different", stored as "<Name> - <look>" with the scene it starts in (`from_scene`).
- **Another time or setting** (a flashback, training clothes): its own sheet the same way. Today's outfit never appears in another time.
- **A rider and mount** seen together more than once: one sheet of the pair, both sheets as references.

### 6. Look and save
`look` "deep" at every sheet and save what it really shows: a person's or prop's look as its NeuralCore entry's value, a place's layout (what stands where, ways in and out, its light) and palette. Staging later uses only what a place's sheet has. Do not remake a sheet unless the user asks. List for the user any sheet that misses its written look or layout, any face that reads as a generic computer face (waxy, perfectly even, average), and any two unrelated people who could be confused.

### 7. Final list
Post one `csv` block when all sheets are done, the user's own images included: header `Name,Description,Link`; one row per sheet; Name is the display name plus look or time when it is not the base ("Wren - green cloak", "Great Hall - night"), no commas; Description is the scenes it serves; Link is `asset_id:<NeuralCore id>` alone in the cell (the chat shows the picture and fills the link on copy or download). Never type a web address. The skill is finished only when this list is posted.

## Designing a person
1. **Read them.** Role, one or two strongest traits, work, class, region, exact age, any secret or hidden power. Every choice below comes from these.
2. **Trust and power.** Decide both before any feature. Trust lives in the resting mouth and brows (slightly lifted corners and open brows read warm; a tight mouth and low brows read cold). Power lives in bone, maturity and build. Keep the resting face near neutral. A hidden villain has a warm face; the truth is in the eyes or one detail.
3. **Shape.** One main shape through face, body, hair, cut of clothes and props: round (warm), square (steady, strong), sharp (dangerous, clever). As a black outline at phone size, each main person is recognisable and unlike the others.
4. **Clothes and colour.** Clothes fit the work, class, region and era, and are as worn as that life makes them. 3 or 4 colours and one signature colour that every outfit repeats, each also tied to a shape or item because colour shifts with light. One signature item. Traits a face cannot show (neat, careless, vain, poor) go into grooming, fit and props.
5. **Contrast.** Lead and opponent differ in expression, posture, shape and palette. A rival for status is glossier than the lead, not darker. Villains look able, never silly.
6. **Leads.** A lead we side with looks like a real person from the story's world, a little above average, never retouched. A power figure may be idealised. Each lead has one mark a viewer could name in three words.
7. **A face of their own.** No empty praise words (beautiful, stunning, perfect, flawless, chiselled, piercing). At least 5 chosen features from the list; one unevenness (one brow higher, a crooked smile); two marks of a life lived (smile lines, old acne, a mole with its side, a healed scar, grey at the temples, rough hands). Be exact: "41, runs a tea stall near Dadar station, sun-dark forearms, grey at one temple, a faded checked gamcha on his shoulder", not "middle-aged Indian man". Choose the skin tone on purpose and vary it across the cast. Read the looks already written first: no two unrelated people share face shape, skin tone, hair and build.
8. **Never** use skin colour, origin, disability, body size or plainness to mark a villain or a joke.

For a style that is not realistic, keep all eight; show the life marks as one or two simple drawn marks.

**Feature list** (choose from it): Face: oval, round, square, long, heart, diamond, wide-jawed, narrow · Eyes: almond, round, hooded, deep-set, downturned, upturned, single-lidded, wide-set, close-set · Brows: thick straight, thin arched, bushy, sparse, low heavy, high rounded · Nose: low flat bridge, high narrow bridge, hooked, button, broad tip, long straight, bent from a break · Mouth: thin upper lip, full lower lip, wide, small, downturned corners, strong bow, front-tooth gap · Jaw and chin: square, soft round, pointed, receding, cleft, double · Ears and hairline: sticking-out ears, small flat ears, high forehead, low hairline, widow's peak, receding · Build: tall lanky, short stocky, heavy, wiry, broad-shouldered, soft-bellied, petite, muscular.

## Saves
Keys are the display name in lower case with underscores ("Maya - torn sleeve" → `/characters/maya/looks/torn_sleeve`). A sheet path holds the sheet's library id and its NeuralCore entry.
```
/characters/<name>/sheet, look            /characters/<name>/looks/<look>/sheet, from_scene
/characters/<name>/relations/<name>       "<relation>, blood|in-law"
/locations/<name>/sheet, layout, palette  /locations/<name>/sheets/<time_of_day>
/props/<name>/sheet, look
```

## Next
Back to the header skill. After the final list is posted, this skill is no longer needed in context: later stages read the sheets from state and NeuralCore.

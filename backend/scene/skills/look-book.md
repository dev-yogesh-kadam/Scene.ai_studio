id: look-book
title: Craft Asset Designer
version: 3
desc: Reference sheets for every recurring character, location and prop in a script
description: Use when a script, story or bible needs reference sheets for its recurring characters, creatures, groups, locations and props, so every later image and video shows them the same way. Writes one fixed look per subject, generates each missing sheet, views it and saves what it shows, then posts one CSV of every asset with its scenes and link. Building block: works inside any workflow and for any style. Never triggers on its own: load only when the user or another skill explicitly calls for it.
craft: true
words: \b(asset list|asset sheets?|reference sheets? for (the|this|my) (script|story|film|cast)|sheets for (the|this|my) (script|story|film|cast)|design (the|my) (cast|assets) for)\b
---
# Asset Designer

Every subject that recurs gets one fixed look and one sheet. The look is written once and repeated word for word by every prompt that shows it; the sheet shows it.

**Inputs** (never ask for one, except the references question after the asset list):
- `script`: a script, a story or a bible. Required.
- `style`: the content style (2D, 3D, realistic, anime…), or a style preset's name and prompt. Missing: realistic.
- `characters`, `locations`, `props`: images the user already has (a CSV mapping names to images included). Missing: a sheet is made.
- **Studio:** NeuralCore's entries for these subjects (/cast) count as images the user has: each is used as it is, its "visual" word for word, and gets no new sheet.

## 1. Subjects and looks
- **Subjects:** every character, creature, group, location and prop that recurs, with every scene it appears in (its number and a few words). A subject seen once gets no sheet; its shot prompt describes it alone. A person seen only in a photo still gets a sheet. A story prop gets its own sheet even when seen once or carried by one character: one the plot turns on, someone handles or shows, or a line names. Any other prop always carried by one character rides on their sheet.
- **World:** one era, place and culture for the whole script, from the script; else a stated choice. Every face, costume, weapon, prop and place belongs to it.
- **Look:** one fixed description per subject. People: ethnicity (from the script's language and names), age, skin tone, build, face, hair, wardrobe, carried items, designed by **Character design** below (creatures too). Props: material, colours, size against a hand, every detail that sets it apart (a stone, an engraving, a chip), how many. Anything that breaks normal anatomy (four arms, four wings, three eyes, a second tail) gets its exact count and placement ("four arms, two from each shoulder"); image and video models fall back to normal anatomy otherwise. A creature's size is stated against a person ("its shoulder twice a man's height"). A power or effect gets one fixed look too: its colour, texture, how its light behaves.
  **Studio:** when the user gave a reference image of a person, a creature or a product, or NeuralCore already has them, that look wins: Character design never changes an existing face, outfit or product. It designs only who has no picture yet.
- **Relations:** each person's relatives in the script, each marked blood or in-law (step-relatives count as in-law). Never merge two people on a shared surname or a relational word ("Grandma", "her aunt"); resolve those from who is speaking.
- **Given images:** map the user's images onto the subjects and read their looks from the images, word for word as they show them. Only subjects still without an image get a sheet. **Studio:** book_save each given image under its name and type, and read its look with look "deep".

**Asset list.** Mandatory, as soon as the planning is done and before anything is generated: post one block fenced exactly ```csv with every asset the script needs: each sheet §2 and §3 will make, plus each of the user's images.
- Header `Name,Description`, characters, then locations, then props.
- **Name:** the same name the final CSV (§5) will use.
- **Description:** its fixed look in a few words, then the scenes it is for ("Sc 2 stables at dawn; Sc 4 loft at night"); a user image adds "(given)". Quote any Description that contains a comma.

**References.** Right after the list, ask with AskUserQuestion, its only tool call in that response: "Do you have reference images for any of these assets, or should I generate them all from scratch?" with the options "I have references" and "Generate from scratch". Generate nothing until they answer. Skip the question when every asset already has a user image.
- **I have references:** ask them to upload the images with the asset names. Map each one onto its asset and read its look from it (Given images, above), then generate only the rest.
- **Generate from scratch:** go on to §2.

## 2. Sheets
`image_create_edit` with the image model the chat's mode allows (the turn's note "Available image models for this conversation: …"; no note: `seedream-5-0-pro`), `aspect_ratio: 16:9`; the mode sets the resolution. Sheets go out in waves: a sheet goes out once every sheet it references exists, and every ready sheet of a wave goes out in one response. Every sheet prompt ends with the style: the `style` prompt word for word, or the style's name when it has no prompt.

**Studio:** each sheet is a "generate" step on the chosen picture model (Seedream 5.0 Pro, `image/@seedream-5-0-pro`, unless the chat chose another; landscape, 16:9) with "keep": {"as": its type, "name": its display name}, so it is kept in NeuralCore under that name: a look as "<base> - <look>" ("Maya - torn sleeve"), a time of day as "<Place> - <time>" ("Kitchen - night"). A wave is one plan of at most twelve steps; the next wave is planned once its references are made. Image k is named as the model's "references" say (image k), in the order they are given in its numbered reference pictures (at most 10 on Seedream 5.0 Pro, as its form says; a sheet that needs more waits for a sheet that already holds them). Relatives, a changed look's from_scene and a location's palette are kept with book_save "settings".

**Family:**
- **Build order:** each family from the oldest generation down (grandparents, then parents, then children; an older sibling before a younger one). Among people who aren't related, the most-seen go first. Locations, props and each family's first person go in the first wave.
- **References:** every character with a blood relative built before them gets that relative's sheet as a reference, up to 2 (parents before siblings). This is required. In-laws get none. The prompt adds, per reference: "Image k is <name>, their <relation>: clear family resemblance, a distinct person."
- **Look-alikes** the plot mixes up (twins, an impostor): the second sheet is an edit of the first: "Image 1 is <name>. Make their twin: the same face, eyes, nose, mouth, skin tone, build and the same three-panel layout. Change only <the differences the script states>."
- **Photo-only person:** built after their closest blood relative, with "Image 1 is <name>, their <relation>: a strong family resemblance, a distinct person, age <N>."

| Sheet | Layout |
|---|---|
| Character | three panels side by side: full body front framed from the chin down, head out of frame · full body back, same framing · head-and-shoulders close-up, front, eyes to camera. The close-up is the only face on the sheet. |
| Creature (one, or one member of a creature kind) | full body side profile, a plain flat grey human silhouette standing beside it on the same ground line for scale · full body three-quarter front · head close-up. |
| Group (soldiers, nobles) | 2–3 members full body, side by side, so every member shares its look. |
| Prop | the object alone, front and side. |

Character, creature, group and prop prompt:
```
<Kind> reference sheet, 16:9, one seamless mid-grey studio backdrop: <layout from the table>.
<its fixed look, word for word from §1>. Same face, same outfit, same proportions in every view. Hair neatly styled, no frizzy flyaway strands.
Lighting: a large soft key from front-left at head height, a soft fill from the right one stop under, a gentle top light separating the subject from the backdrop; soft shallow shadows, no blown highlights.
Visible pores and fine skin texture, no airbrushing; individual hair strands; real fabric weave, seams and wear; hide, scale, metal and stone with real surface detail; natural single-exposure contrast, not HDR.
No plastic waxy skin, no CGI sheen, no text, labels, arrows or panel borders, no extra views, no people beyond the views named.
```
On a style that isn't realistic, drop the texture lines.

**Location:** the place empty of named characters, lit as the script first shows it. A place shown at another time of day gets one sheet per time of day.

**Palette:** each location sheet first gets one palette from the script's mood in that place and its time of day: a shadow colour and a highlight colour, muted and filmic ("cold steel-blue shadows, warm sodium highlights, muted and filmic"). Never neon, never two saturated hues; a power's colour, if the story has one, stays the only saturated hue. It is saved with the sheet and repeated word for word by every later prompt in that place.
```
An establishing frame from live-action film footage, 16:9: <the place, its layout stated: ways in and out, what stands where, the paths characters travel left clear>. Camera at a person's eye height (outdoors, on a natural rise the place offers), 24mm wide lens, set back far enough that the whole layout reads, deep focus; one foreground element partly in frame, midground and background separated by depth and haze.
Light: <its time of day: one key source in the world and its direction, the rest falling into shadow>, <haze, dust, rain or smoke catching it>. Graded to <the palette>.
<extras the script puts there, background only — else: empty>.
Cinema camera optics: natural exposure, highlights rolling off softly, deep shadows that keep detail, slight lens falloff at the edges, fine film grain; real surface wear on stone, metal, glass and ground.
No text, no labels.
```
On a style that isn't realistic, drop "from live-action film footage" and the optics line.

## 3. Changed looks and pairs
A second round, once the base sheets exist, with them as references, all in one response:
- **Changed look:** a look that changes for good and recurs after the change (an awakening, a transformation, new armour) gets its own sheet: same layout and prompt, the base sheet as reference ("the same person exactly; only <what changed> changes"). Save the scene it starts in.
- **Other time:** a look worn only in another time or setting (a flashback, training gear in a montage) gets its sheet the same way; the present outfit never appears in another time or place.
- **Pair:** a rider and mount seen together more than once get one sheet of the pair: the rider in the saddle, both sheets as references.

## 4. View and save
`view_image` every sheet and save what it shows: a character's look; a prop's look; a location's layout (what stands where, its ways in and out, its light, its palette). Staging uses only what a location has. **Studio:** view_image is look "deep". Keep a character's or a prop's look as its entry's "value" (book_save), a prop's look also at /props/<name>/look, a location's layout at /locations/<name>/layout and its palette with book_save settings {"palette": "..."}. Nothing is regenerated unless the user asks; list any sheet that misses its look or layout, and any face that reads as a generic AI face (waxy smooth skin, perfect symmetry, model-average features) or could pass for an unrelated cast member.

## 5. CSV
Mandatory: once every sheet is done, post one block fenced exactly ```csv (never another language tag) with every asset, the user's own images included. The skill isn't done until it is posted.
- Header `Name,Description,CDN link`, one row per sheet: characters, then locations, then props.
- **Name:** the display name, plus the look or time of day when it isn't the base sheet ("Wren - green cloak", "Great Hall - night"). No commas in Name.
- **Description:** the scenes it is for, a few words each ("Sc 2 stables at dawn, brushing a horse; Sc 4 loft at night"). A changed look lists only the scenes from its change on. Quote any Description that contains a comma.
- **CDN link:** the asset's `asset_id:<id>` handle alone in the cell; Download .csv and Copy for spreadsheet replace it with the asset's URL. A user image mapped from a CSV keeps the link it came with. Never type a URL. **Studio:** <id> is the NeuralCore entry's id (book_save gave it). The chat shows each handle as the entry's picture, and Copy and Download put its link in its place.

## Character design
Every person's and creature's look in §1 is built here, in this order.

1. **Read them from the script.** Role (lead, love interest, antagonist, mentor, sidekick…), their one or two strongest traits, job, class, region, exact age, and any secret or hidden power. Every choice below comes from these.
2. **Trust and power.** Decide how trustworthy and how powerful they look before any feature. Trust sits in the resting mouth and brows: corners slightly up and open brows read warm; a tight mouth and low brows read cold. Power sits in bone structure, maturity and build: a strong jaw and brow, a mature face and a broad frame read dominant; soft, round, young features read gentle. The resting face stays near neutral; the lean is slight. A hidden villain gets a warm face, the truth only in the eyes or one detail.
3. **Shape.** One main shape carried through face, build, hair, garment cut and props: round (warm, gentle), square (steady, stubborn, strong), sharp and angular (dangerous, clever, cruel). As a black silhouette at phone size, each main character is recognisable and unlike the rest.
4. **Wardrobe and colour.** Clothes answer job, class, region and era, worn as much as that life wears them. 3–4 colours plus one signature colour every outfit repeats, each also carried by a shape or item, since colour alone shifts with light. One signature item (a coat, a watch, glasses, jewellery, a mask). Traits a face can't show (tidy, careless, vain, poor) go into grooming, fit and props.
5. **Contrast.** Lead and antagonist differ clearly in expression, posture, shape and palette. A romance hero may wear dark; his softness shows in his eyes. A status antagonist (rival, mistress, rich relative) is glossier and flashier than the lead, not darker. Villains look capable, never foolish.
6. **Leads.** The lead we root for looks like someone from the story's own world, a little better than average, never retouched-perfect. A power figure (CEO, alpha, king) may be idealised. Each lead gets one mark a viewer could name in three words, from the script or their past: a scar, a birthmark, a white streak, golden eyes in a fantasy.
7. **Unique face.**
   - Never write beautiful, stunning, perfect, flawless, chiseled, piercing, ethereal, sculpted, model-like or high cheekbones. Leads are attractive with at least one feature off the average.
   - At least 5 features from the list below, picked for this character, never the first that comes to mind.
   - One asymmetry: one brow higher, a crooked smile, a slightly bent nose, one eye a touch smaller.
   - Two life marks from their past: acne scars, smile or frown lines, under-eye shadows, sun damage, freckles, a mole with its side ("mole on the left cheek"), a healed scar, greying temples, a chipped tooth, rough hands.
   - Specific, never a label: "34, Marathi nurse from Pune, night shifts, hair oiled into a low bun", not "young Indian woman". Skin tone is chosen, not defaulted, and varies across the cast.
   - Before writing a look, read the looks already written: no two unrelated characters share face shape, skin tone, hair and build.
8. **Never** use skin colour, ethnicity, disability, body size or ugliness to mark a villain or a joke.

On a style that isn't realistic, keep 1–8; the life marks become one or two drawn marks.

**Features** (pick, don't invent):
- Face: oval, round, square, long, heart, diamond, wide-jawed, narrow
- Eyes: almond, round, hooded, deep-set, downturned, upturned, monolid, wide-set, close-set, heavy-lidded
- Brows: thick straight, thin arched, bushy, sparse, low and heavy, high and rounded
- Nose: low flat bridge, high narrow bridge, hooked, button, broad rounded tip, long straight, crooked from a break
- Mouth: thin upper lip, full lower lip, wide, small, downturned corners, sharp cupid's bow, gap in the front teeth
- Jaw and chin: square, soft and round, pointed, receding, cleft, double chin
- Ears and hairline: protruding ears, small flat ears, high forehead, low hairline, widow's peak, receding
- Build: tall and lanky, short and stocky, heavyset, wiry, broad-shouldered, soft-bellied, petite, muscular

## State
Every key (`<name>`, `<look>`, `<time_of_day>`) is its display name in lowercase with underscores: "Maya - torn sleeve" → `/characters/maya/looks/torn_sleeve`.
```
/characters/<name>/sheet, look (also creatures, groups)   /characters/<name>/looks/<look>   sheet, from_scene
/characters/<name>/relations/<name>   "<relation>, blood|in-law"
/locations/<name>/sheet, layout, palette (/locations/<name>/sheets/<time_of_day> + its palette when it has several)
/props/<name>/sheet, look
```
**Studio:** a sheet path keeps the sheet's library id ({"item": id}) and its NeuralCore entry ({"asset": id}); /cast/<name> shows the entry as every skill reads it.

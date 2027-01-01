id: ad-film
title: Ad film
version: 5
owner: Scene.ai Studio
mark: SAI-AF-6T1N
replaces: product-ad
stage: header
desc: An ad, a promo or a product film, from a brief or just a product photo
description: Use when the user wants an advertisement, a promo, a product film, an offer or launch video with filmed-looking shots: a product in use, a person, a place. Works from a brief, a product photo, a link or one line. Builds the ad's idea and structure, keeps the real product and logo exact, and puts all words on screen as designed text. For an ad made only of type, logo and graphics use Motion graphics; for a story longer than about a minute use Script to Video.
uses: look-book, blocking, prompter-base, every model prompter, review-retake, sound-voice, captions, motion-director, motion-graphics, indian-languages
---
# Ad film
Scene.ai Studio · skill · SAI-AF-6T1N

An ad is one promise, shown fast, with the real product. Six to forty-five seconds. Everything the brand owns (product, pack, logo, colours, claims, prices) comes from the user and is never invented unless the user leaves the product to you (see "A free hand").

**Craft skills do the specialist work**
- At every step marked **Load**, call `read_skill` with that id before anything else in the step, and follow it. Never do the step from what you expect the craft skill to say.
- No `generate` step for a shot is written before **prompter-base** and the model's prompter are read in this conversation. No shot enters the cut before **review-retake** is read and followed.
- A shot is a folder of fields. Write it with one `state_write` at `/ad/shots/<m>/*` and an object of its fields. Never write an object at `/ad/shots/<m>` itself or at `/ad/shots/*`: the shot's video is saved inside its folder.
- Write `/ad/stage` when steps 5 to 8 begin, one value each, in order: `4 Assets`, `8 Generate`, `9 Review`, `10 Cut and sound` (the numbers in these values are the film's stage numbers, not this skill's step numbers). After a compaction, read `/ad/stage` and `/ad/shots` and go on from there.

## Needs
Read the message, its attachments and the link if one was given (`web_fetch`, `site_capture`). Once the product or brand is known, look it up in NeuralCore by its name (`brand` op `show`, `find_assets`) and use what belongs to it without comment. A picture or an entry of the project that the user did not point to is not the product: never mention it and never build the ad on it. Save at `/ad/brief` only what the user gave.

## Steps

### 1. Ask once, in one place
**A free hand.** When the user leaves the product to you ("a random ad", "any ad", "surprise me", "just testing", "an example", "you choose"), do not ask what the ad is for. Make up a product and a brand that are clearly fictional, never a real one and never a real person, and say in one line that they are made up. Give the name, the promise and the idea in the reply, beside the card for what is still open (questions 1 to 4, leaving out what is known). Even a made-up brand gets no prices, awards, health claims or promised results.

If nothing says what the ad is for (no product, brand, service or place named, attached or linked), ask only that, in one plain line, and end the turn: "What is the ad for? A name is enough, and a photo or a link helps." No card, no search and nothing saved in that turn.

A turn has either that plain question or the card, never both, and nothing is asked in the reply's text beside a card. An answer of stop, cancel, never mind or skip, in any language, or a skipped card, ends the asking: say in one line that nothing was started, and wait. An answer you cannot place is still an answer: take it as the user's own words, or ask about that one question only. Never say the answers did not arrive.

Once the product is known, one `questions` card, at most four, leaving out what is already known:
1. **Where will it run?** Reels, Shorts, Status (9:16) · YouTube, website, TV (16:9) · Feed (1:1).
2. **What should people do after watching?** Buy or order · Visit or call · Remember the brand · Come to an event or sale.
3. **Voiceover?** Yes, write and voice it · I will give a recording · No voiceover.
4. **Music?** Yes, make music · I will give a track · No music.
The card is this ad's whole brief: add no other question to it. Who the ad is for and its tone are your choice from the product; say them in one line with the ideas of step 3, where the user can change them.

The length follows the place: 6 to 15 s for a story or a bumper, 15 to 30 s for a reel, up to 45 s for YouTube. The user's own number wins.

### 2. The brief in six lines
Write `/ad/brief`: the product and its one real difference · who it is for · the single promise · the proof the user gave (a number, a review, a certificate; none given: none shown) · the offer and its date, exactly as given · the tone. From the same answers also write `/brief` as one object (audience, platform, shape, tone, must_have), and `/concept` in one sentence once the idea of step 3 is chosen. Language as the user writes; for Hindi, Marathi or Hinglish load **indian-languages**.

### 3. Three ideas, one choice
Offer three different ideas in one `question`, your pick first, each in two lines: the opening picture and the turn, then one line of its motion idea: the motif that ties the film together (a light, a material, a gesture), how the brand appears, and what the last 3 seconds show. Choose a structure that fits the promise:

| Structure | Runs as |
|---|---|
| Problem to relief | the annoyance, the product arrives, the relief, the pack |
| Demonstration | the product doing its job in one unbroken, clear action |
| A day with it | three small moments of one person's day made better |
| Before and after | the same frame twice |
| The maker | hands, craft, ingredients, the place it is made |
| The occasion | a festival, a season, a family moment that the product belongs in |
| Testimonial | one real-looking person, to camera, in their own words (only with words the user supplied) |

If the user said "just make it", pick and say the choice in one line. Then **Load motion-director**: the chosen motion idea is written once, as the ending's spec at `/motion/spec/<piece>` (and a title's, if the ad has one). `/ad/motion` only points to it and keeps what the shots need: `spec` (that path), `space` (the shots that leave room for words), `plate` (whether a clean product shot is made for the ending). An ad with no words but the ending is fine.

### 4. The shot list
Write each shot at `/ad/shots/<m>/*` (picture, in_frame, motion, move, angle, size, length_s, check), 4 to 8 shots:
- **Shot 1 is the hook**: 2 seconds or less before something moves, surprises or comes very close. The brand or product is seen within the first 3 seconds.
- The product clearly, then in use, then what it gives the person, then the ending. A shot named in `space` keeps its upper or lower third clear. When `plate` says so, one shot is the ending plate: the product alone on the film's ground, 3 to 4 s, a slow light move, no hands.
- Product shots are 3 to 6 s, clean light, one slow camera move (a push, a turn around it, a reveal).
- Lengths add up to the ad's length.
- **No words inside generated pictures.** Names, prices, offers, slogans, legal lines and the ending are designed text added after (step 8).
- Vertical ads keep faces and product in the middle band, clear of the apps' buttons at the top, bottom and right.

### 5. The product, the logo, the people
- A product, pack, logo or presenter that NeuralCore has, or that the user attached, is used as a reference in every shot it is in. The prompt says "the product" and what happens to it; it does not describe the pack again.
- Not in NeuralCore and not attached: for a real product, ask once for a photo, because an invented pack is not their product. If they have none, describe it in words and say the pack may differ.
- People and places that return: **Load look-book** for their sheets. Two or more people sharing a place over several shots: **Load blocking**.
- Show the user the shot list with its price (`check_shots`) and wait for the yes.

### 6. Generate
**Load prompter-base**, then the one prompter it names for the chosen model, and save that prompter's id at `/ad/prompter`. For the prompter, each shot's folder `/ad/shots/<m>` is the clip, and `/ad/brief` holds the shape and the look. One `generate` step per shot (`save_to` `/ad/shots/<m>/video`, `shot_number` m, the shot's `check` line), the product and people as references on the References route, or an opening still first on the Frames route (`save_to` `/ad/shots/<m>/start`). Hands holding the product, pouring and eating are hard for models: keep such shots short, close and simple, and name them in the step's `check`.

### 7. Review
**Load review-retake** when the first shot comes back, and follow it for every shot. On top of its checks: the pack's shape, colours and label area match the user's photo; nothing unreadable or wrong is printed on it; no extra logo appeared.

**The gate before the cut.** A shot whose check failed, or that the review marks for a retake, is never cut in as it is. Retake it inside review-retake's rules. When its retakes are used up, ask in one `question`: Try a simpler version of the shot · Keep this take · Drop the shot. Step 8 starts only when every shot is kept, accepted by the user or dropped.

### 8. Words, voice, music, cut
- **The ending is designed.** **Load motion-graphics**, then build the ending as its spec says (`/motion/spec/<piece>`, with `/ad/brief`): on the ending plate or the last product shot, the brand revealed in a way that belongs to the motif, the line after it, a held lockup with some movement still alive (logo, offer, call to act, legal line as needed). Render stills at the spec's `moments` with `render_html`, look at them, fix, then render the video.
- Before writing the ending's page from nothing, `motion_find` with `family` lockup or product reveal and `fits` the product's subject; `look` at the best two and `motion_use` the one that fits the motif.
- On-screen words over the shots: see-through titles by the same skill, in the places `space` keeps clear. Prices and offers are copied character for character from the user.
- `assemble` the shots that passed the gate, in order, ending on the ending's video (`uses` slot `end`). The final cut is always `assemble`, never the `ffmpeg` tool.
- Voiceover and music as answered: **Load sound-voice** before any `sound` step. Music and voice are made by its rules, never straight from the answers. A 15 s ad carries about 30 to 35 spoken words.
- Subtitles when the ad will run muted: **Load captions**.

### 9. Hand over
Watch the cut, its ending too, and say in one line whether the ending shows the product, reads at phone size and matches the film's look. Show the ad with one line; at Draft an ending on the built-in card is said to be a draft ("A plain end card for now. Say if you want it designed."). Offer in one `question`: another shape, a shorter cut (6 or 10 s), another hook, another language.

## Never
Invent a price, an offer, a claim, a review, an award or a health benefit. Show a rival's brand. Promise results the user did not state. Use a famous person's face or voice. End on `assemble`'s own title or end card, unless the user asks in words for a plain or simple card, or the brief says Draft.

## Saves
`/ad/brief` · `/ad/motion` · `/motion/spec/<piece>` · `/ad/stage` · `/ad/prompter` · `/ad/shots/<m>` (picture, in_frame, motion, move, angle, size, length_s, check, start, video) · `/ad/film`.

## Next
None.

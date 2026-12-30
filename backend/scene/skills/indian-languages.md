id: indian-languages
title: Craft Indian Languages
version: 1
owner: Scene.ai Studio
mark: SAI-IL-2N7E
craft: true
stage: any
desc: Hindi, Marathi, Hinglish and other Indian languages in scripts, voices, text on screen and captions
description: Use when any words of the work are in Hindi, Marathi, Hinglish, Gujarati, Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi, Urdu or another Indian language, or the user writes to the agent in one of them: a script or voiceover to write, a voice to choose, text to put on screen, captions, a translation, or people and places that must look Indian in the right way. Loaded by the writing, sound, caption and motion graphics skills before they write.
---
# Craft Indian Languages
Scene.ai Studio · craft skill · SAI-IL-2N7E

Most of Studio's users think and sell in Indian languages. Words in them must sound like a person from that place wrote them, and must be drawn in a font that carries the script.

## Needs
The user's own message (its language and script), the brief or script, and where the words will be used: spoken, on screen, or both.

## Steps

### 1. Decide language and script, once
- Answer the user in the language and script they write in. Hindi in Latin letters gets Hindi in Latin letters.
- For the work itself, use what they asked for. Nothing said: the language of their script or brief. Still unclear and it matters: one `question`: Hindi · Marathi · Hinglish · English (plus their region's language when the brief names a place).
- **Hinglish** is its own choice: Hindi and English mixed the way people in cities speak. On screen it is written in Latin letters unless the user wants Devanagari. Do not "correct" it into pure Hindi or pure English.
- Keep at `/language`: spoken, on_screen, script, region.

### 2. Writing
- Write directly in the language. Do not write in English and translate; it shows.
- Everyday spoken words, not textbook or official words. "Sale shuru", not a formal phrase nobody says. Match the region: Mumbai Hindi is not Lucknow Hindi; Pune Marathi is not rural Vidarbha Marathi. When unsure, plain standard speech.
- Respect levels matter: आप / तुम / तू, आपण / तुम्ही / तू. Choose by who speaks to whom and keep it steady. A brand speaking to customers uses the polite form unless its own voice is casual.
- Names of brands, products, people and places stay exactly as the user spells them, in whichever script they used. Never translate a brand name.
- English words that people really use stay English (mobile, offer, discount, booking), in the script of the line.
- Idioms and jokes are replaced by ones from that language, not translated word by word.
- Family words are specific (mama, chacha, kaka, mavshi, atya). Use the right one for the relation and the community.
- Numbers and money: ₹ before the figure, Indian grouping (1,00,000), "lakh" and "crore" where people say them. Dates as day then month.

### 3. Speaking
- Choose the voice with `voices` in the right language and region ("hi-IN", "mr-IN", "ta-IN" …). A Hindi script on an English voice sounds wrong; never do it.
- Write for the mouth: numbers, short forms and English words spelt the way they should be said in that language when the voice misreads them. Listen to the first passage (`film` op `audio_check` gives length; the user's ear is the judge) before making the rest.
- Speech in Indian languages often runs a little longer than English for the same meaning. Budget about 2 to 2.3 words a second and check the real length before fitting pictures to it.
- A video model that voices lines itself may not speak the language well. If its first clip mispronounces, move the lines to a Voiceover step and lip-sync, and tell the user why.

### 4. Text on screen
- Use only fonts that carry the script. Devanagari (Hindi, Marathi): Noto Sans Devanagari, Mukta, Hind, Poppins, Baloo 2, Tiro Devanagari for a classic feel. Other scripts: the Noto family for that script. If the user's brand font does not carry the script, pair it with one that does and say so.
- **Never animate or break Indic text by single letters.** A matra, a half letter or a conjunct (क्ष, त्र, श्र, र्क) split from its base turns into broken shapes. Animate by word or by line, and when a finer step is needed, by whole syllable cluster.
- Give more line height than for English (about 1.4 to 1.6) so the marks above and below are not cut, and never squeeze letter spacing.
- Do not let a picture model write Indic text inside a generated image or clip; it will be wrong. All such words are added as designed text.
- Check every rendered still of Indic text by eye (`look` "see"): no boxes, no detached marks, no cut-off top line, correct conjuncts. A fault here is P0.
- Digits: Latin digits (1, 2, 3) unless the user's brand uses the script's own digits.

### 5. Captions and two languages
- Captions follow the spoken words in the spoken language's script. A second line in English is added only when asked.
- Transcribing Hindi or Hinglish: set the Transcribe workflow's Language to "hi". On "auto" it writes Hindi in Urdu letters.
- A language the caption tool does not offer yet (Marathi today) is said plainly, with what can be done instead. Never deliver broken text.
- A translation for captions keeps names and brand words unchanged and is checked for length: at most two lines, readable in the time the line is spoken.

### 6. People and places
- People, homes, streets, clothes, food and festivals are from the right region, community and class for the story, and from today unless the story says otherwise. Not every Indian scene is a village, a palace or a wedding.
- Skin tones, faces and builds vary as they do in life. Clothes are specific (a nauvari is not a generic sari; a Kolhapuri is not any sandal).
- Signs and papers in pictures are shapes and light, not readable writing; real words are added as design.
- Festivals, faiths and communities are shown with respect and without ranking one above another. No caste, religion or region is used as a joke or a villain's mark.

## Saves
`/language`: spoken, on_screen, script, region.

## Next
Back to the skill that loaded it.

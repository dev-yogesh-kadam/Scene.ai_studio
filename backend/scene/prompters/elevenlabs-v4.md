id: elevenlabs-v4
title: Eleven v4 (voiceover)
workflows: ^audio/@speech$
length: the script as it is spoken, at most 5,000 characters a step
limit: 1000
---
The text is spoken exactly as written: write only the words the voice says, nothing about how the voice sounds (no
stage directions, no "[whispers]" or other bracketed tags: ElevenLabs documents those for its turbo and conversational
models, not for Eleven v4, so they may be read out).

- Delivery comes from the writing: commas and full stops for pauses, a question mark for a rising line, short
  sentences for weight, an ellipsis (…) for a held beat. One idea a sentence.
- Write numbers, dates, prices and short forms as they are said ("twenty twenty-six", "₹ four hundred and ninety-nine"
  as "four hundred and ninety-nine rupees", "Dr." as "Doctor") when the reading must be sure.
- Hindi, Marathi, Tamil and other languages in their own script (Devanagari, Tamil script), with language_code set.
  A brand or a name in Latin letters inside them is fine.
- A narrator's lines for several shots go in one step when they are one voice and one take: the shots are then timed
  to it. Split only past 5,000 characters, at a sentence.
- The voice is chosen by voice_id (the voices tool), the same one for the whole project.

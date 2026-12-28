// The Guide's motion graphics to ask for (Task 21 Part 8), and how "Try this" hands one on: by its key in the address
// (/home?try=bar-chart-race: Home's prompt box, which hands the film to the Scene Director; /canvas?try= still opens the
// agent's box), never by its words: `try` (and an old `ask`) only ever give one of these texts. Home's one free-text way
// in is `prompt=` (the landing's words, typed before signing up), which only fills the box; nothing is ever sent.

/** A thing to ask the agent for: its picture (rendered here by scripts/make_guide_examples.py or the library's test, in
 *  public/img/guide/motion/<img>.jpg, served as a file and never bundled) or an icon, and its words. */
export type Example = { key: string; title: string; ask: string; img?: string; icon?: string };

export const MOTION_EXAMPLES: Example[] = [
  {
    key: 'bar-chart-race',
    title: 'A bar chart race',
    img: 'bar-chart-race',
    ask: 'Make a bar chart race of monthly orders: Pune 120, 180, 260, 410; Mumbai 300, 340, 380, 395; Nashik 40, 90, 150, 240',
  },
  {
    key: 'captions-hindi',
    title: 'Karaoke captions in Hindi',
    img: 'captions-hindi',
    ask: 'इस वीडियो पर हिंदी में कराओके कैप्शन लगाओ, और SRT फ़ाइल भी दो',
  },
  {
    key: 'lower-third-hindi',
    title: 'A lower third in Hindi',
    img: 'lower-third-hindi',
    ask: 'एक लोअर थर्ड बनाओ: आशा राव, संस्थापक',
  },
  {
    key: 'music-under-voice',
    title: 'Music under your voice',
    img: 'music-under-voice',
    ask: 'Put this music under my voiceover, lower it while I speak, and cut the long pauses',
  },
  {
    key: 'looks',
    title: 'A look for your clip',
    img: 'looks',
    ask: 'इस क्लिप को थोड़ा गर्म और फ़िल्म जैसा बनाओ: पहले चार लुक साथ में दिखाओ',
  },
  {
    key: 'title-behind',
    title: 'A title behind a person',
    img: 'title-behind',
    ask: 'Put the title "MONSOON" behind me in this clip',
  },
  {
    key: 'brand',
    title: 'Your brand on every film',
    img: 'brand',
    ask: 'Make a 6 second end card with our brand colours, logo and fonts',
  },
  {
    key: 'batch',
    title: 'One template, many videos',
    img: 'batch',
    ask: 'Keep this film as a template where the shop name and price can change, then make one video for each row of my sheet',
  },
  {
    key: 'website',
    title: 'A promo from your website',
    img: 'website',
    ask: 'मेरी वेबसाइट से 15 सेकंड का प्रोमो वीडियो बनाओ, उसी के रंग और शब्दों में',
  },
  {
    key: 'turntable',
    title: 'Your product in 3D',
    img: 'turntable',
    ask: 'Spin my product’s 3D model (.glb) on a turntable for 6 seconds',
  },
  {
    key: 'shader-transition',
    title: 'A shader transition',
    img: 'shader-transition',
    ask: 'Join these two pictures with a burn shader transition',
  },
  {
    key: 'moving-background',
    title: 'A moving background',
    img: 'moving-background',
    ask: 'A 10 second moving gradient background in orange and violet',
  },
];

/** The address that opens Home with an example in its prompt box (it works outside any project). */
export const tryPath = (example: Example) => '/home?try=' + encodeURIComponent(example.key);

/** What Home's or the canvas's address asks for: the words of a Guide example named by its key (or none), and the address's
 *  query without it. A key that isn't one of the examples gives no words; free text is never taken. */
export function guideAsk(search: string): { text: string | null; rest: string } {
  const query = new URLSearchParams(search);
  const key = query.get('try');
  query.delete('try');
  query.delete('ask'); // an older or made-up link: dropped, never used
  const found = key ? MOTION_EXAMPLES.find((e) => e.key === key) : undefined;
  return { text: found ? found.ask : null, rest: query.size ? '?' + query.toString() : '' };
}

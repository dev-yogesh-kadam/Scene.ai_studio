// What the check of a picture or clip found, as people read it (Task 50): never a number, only "Looks right",
// "Small issue" or "Clear problem" (backend/scene/review.py WORDS and word()). A verdict is kept with its item
// (generations.review, a JSON string); older ones have five checks and no `compared` or `answer`, and still show.

export type ReviewCheck = { check?: string; level: string; note?: string };
/** What a result was compared with: a NeuralCore entry (`asset`) or a library item (`item`). */
export type Compared = { asset?: number; item?: number; name: string; type: string };
export type ReviewAnswer = { word: 'keep' | 'retake' | 'reference' | string; at?: number; by?: number | string };
export type Review = {
  passed: boolean;
  problem?: string;
  fix?: { prompt?: string };
  checks?: ReviewCheck[];
  by?: string;
  basis?: string;
  compared?: Compared[];
  previous?: number | null;
  answer?: ReviewAnswer;
};

export const REVIEW_WORDS = { fine: 'Looks right', minor: 'Small issue', major: 'Clear problem' } as const;
export type ReviewWord = (typeof REVIEW_WORDS)[keyof typeof REVIEW_WORDS];

const levels = (review: Review) =>
  new Set((review.checks || []).filter((c) => c && typeof c === 'object').map((c) => c.level));

/** The verdict in one word: "Clear problem" (a major check, or failed), "Small issue" (a minor one), "Looks right";
 *  '' for none. */
export function reviewWord(review: Review | null | undefined): ReviewWord | '' {
  if (!review || typeof review !== 'object') return '';
  const found = levels(review);
  if (found.has('major') || review.passed === false) return REVIEW_WORDS.major;
  return found.has('minor') ? REVIEW_WORDS.minor : REVIEW_WORDS.fine;
}

/** A verdict as the library gives it (a JSON string) or as kept already (an object); null when there is none. */
export function parseReview(raw: unknown): Review | null {
  let found = raw;
  if (typeof raw === 'string') {
    try {
      found = JSON.parse(raw);
    } catch {
      return null;
    }
  }
  return found && typeof found === 'object' && typeof (found as Review).passed === 'boolean' ? (found as Review) : null;
}

/** The kinds of result whose clear problems get a note: pictures only, the user's choice (30 Dec); clips are held for
 *  Tasks 51/52 (the background check does not look at them either). */
export const NOTE_KINDS = ['image'];

/** Whether the note under the shot shows: only a clear problem nobody has answered yet. */
export const noteShown = (review: Review | null | undefined) =>
  reviewWord(review) === REVIEW_WORDS.major && !review?.answer;

/** Which kind of reference fits a failing check: the product check is about a product or prop, who about a character,
 *  continuity about the outfit (or the shot before). */
const FITS: Record<string, string> = { product: 'prop', who: 'character', continuity: 'outfit' };

export type Reference = { asset?: number; item?: number; name: string; url: string };

/** The reference to show beside the frame of a clear problem: the compared entry that fits the failing check, else
 *  the shot before for continuity, else the first compared. null when it was compared with nothing. */
export function referenceOf(review: Review | null | undefined): Reference | null {
  if (!review) return null;
  const failing = (review.checks || []).find((c) => c.level === 'major') || (review.checks || [])[0];
  const compared = (review.compared || []).filter((c) => c && (c.asset || c.item));
  const wanted = failing?.check ? FITS[failing.check] : undefined;
  const fit = wanted ? compared.find((c) => c.type === wanted) : undefined;
  const picked =
    fit ||
    (failing?.check === 'continuity' && review.previous
      ? { item: review.previous, name: 'The shot before', type: 'item' }
      : compared[0]);
  if (!picked) return null;
  return picked.asset
    ? { asset: picked.asset, name: picked.name, url: `/api/kit/${picked.asset}/file` }
    : { item: picked.item, name: picked.name, url: `/api/library/${picked.item}/poster` };
}

/** The notes of the checks that found something, for the item's opened view: a small issue's and a clear problem's. */
export const reviewNotes = (review: Review | null | undefined) =>
  (review?.checks || [])
    .filter((c) => (c.level === 'minor' || c.level === 'major') && c.note)
    .map((c) => c.note as string);

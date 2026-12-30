// The check of a picture or clip, where the item is opened (Task 50): one quiet line, the word ("Looks right", "Small
// issue", "Clear problem"; never a number) and what the checks that found something said. Nothing when it was not
// checked. In the chat only a clear problem shows (agent/Review.tsx ShotNote); a small issue shows only here.

import { parseReview, reviewNotes, reviewWord } from './reviewWords';

export function ReviewLine({ raw }: { raw: unknown }) {
  const review = parseReview(raw);
  const word = reviewWord(review);
  if (!word) return null;
  const notes = reviewNotes(review);
  return (
    <p className="small muted" data-testid="viewer-check">
      <b>{`Check: ${word}`}</b>
      {notes.length > 0 && ` · ${notes.join(' · ')}`}
    </p>
  );
}

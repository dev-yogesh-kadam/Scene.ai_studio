// Task 8 (1 credit = ₹1): a conversation saved before the change. Its numbers (totals, turn costs, takes) are stored
// units and the display function shows them as credits; Studio's own sentences with a number inside are converted when
// shown, once, never in the saved text, and a turn saved since (credit_words: 2) is never converted.
import { describe, expect, it } from 'vitest';
import { shownCredits } from '../../../common/format';
import { CREDIT_WORDS, hasOldTurns, lineWords, replyWords } from './oldCredits';
import { spentBy } from './shots';
import type { Run } from './types';

const old = (over: Partial<Run>): Run =>
  ({ instruction: 'Make it', reply: '', steps: [], total: 0, state: 'answered', at: 1, ui: {}, ...over }) as Run;

describe('a conversation saved before Task 8', () => {
  it('shows 1,398 for a total of 13980 stored units', () => {
    const run = old({ llm: { credits: 13980 } });
    expect(shownCredits(spentBy([run]).total)).toBe('1,398');
    expect(shownCredits(3029)).toBe('302.9');
  });

  it("converts Studio's own plan sentence once, when shown, and never the saved text", () => {
    const reply =
      'Here are 6 stills, one for each shot, for 240 credits. Approve to draw them, then choose the ones to animate.';
    const run = old({ reply, state: 'proposed' });
    expect(replyWords(run)).toBe(
      'Here are 6 stills, one for each shot, for 24 credits. Approve to draw them, then choose the ones to animate.',
    );
    expect(run.reply).toBe(reply); // the saved text is never changed
    // saved and loaded again (the page saves the runs as JSON): still converted once, from the same saved text
    const again = JSON.parse(JSON.stringify(run)) as Run;
    expect(replyWords(again)).toBe(replyWords(run));
    expect(replyWords({ ...again, reply: replyWords(again), credit_words: CREDIT_WORDS })).toBe(replyWords(run));
    const animate = old({ reply: 'Each still starts its clip: 3 shots for 1250 credits. Approve to make them.' });
    expect(replyWords(animate)).toBe('Each still starts its clip: 3 shots for 125 credits. Approve to make them.');
  });

  it('a turn saved since then says credits already: nothing is converted twice', () => {
    const run = old({
      reply: 'Here are 6 stills, one for each shot, for 24 credits. Approve to draw them, then choose.',
      credit_words: CREDIT_WORDS,
    });
    expect(replyWords(run)).toBe(run.reply);
    expect(lineWords(run, 'Retook “Fox” on its own · 6 cr')).toBe('Retook “Fox” on its own · 6 cr');
  });

  it("converts the studio's old refusals and work lines, and leaves what a person or the model wrote", () => {
    const refused = old({
      error: true,
      reply: 'North Films has 1,250 credits left. This needs 2000. Ask its owner.',
    });
    expect(replyWords(refused)).toBe('North Films has 125 credits left. This needs 200. Ask its owner.');
    const day = old({ error: true, reply: 'You have 50 credits left today in North Films. This needs 600.' });
    expect(replyWords(day)).toBe('You have 5 credits left today in North Films. This needs 60.');
    expect(lineWords(old({}), 'Making “Fox” again (take 2) · 60 cr')).toBe('Making “Fox” again (take 2) · 6 cr');
    expect(lineWords(old({}), 'A big job (8 shots, 1600 credits) with no brief yet, so the model was asked')).toBe(
      'A big job (8 shots, 160 credits) with no brief yet, so the model was asked',
    );
    // the model's own words: not Studio's sentence, never guessed at
    const said = old({ reply: 'That would be about 240 credits, I think. Approve when ready.' });
    expect(replyWords(said)).toBe(said.reply);
  });
});

describe('which conversations tell the model their old amounts were larger', () => {
  it('only one with a turn saved before 1 credit became ₹1 (no mark), whenever go-live was', () => {
    expect(hasOldTurns([old({}), old({ credit_words: CREDIT_WORDS })])).toBe(true);
    expect(hasOldTurns([old({ credit_words: CREDIT_WORDS }), old({ credit_words: CREDIT_WORDS })])).toBe(false);
    expect(hasOldTurns([])).toBe(false);
  });
});

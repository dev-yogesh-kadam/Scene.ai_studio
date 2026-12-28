// The turn being answered: the message, the agent's work as it happens, and what it is doing now.

import { useEffect, useRef, useState } from 'react';
import { cx } from '../../../common/cx';
import { Spinner } from '../../../common/components/States';
import { reducedMotion } from '../../../common/hooks/useAppearance';
import { motion } from '../../../common/motion/tokens';
import type { AgentChat } from './chat';
import { WorkRows } from './Fold';
import { Markdown } from './Markdown';
import { Said, usePick } from './Message';
import { span } from './shots';
import type { Pending } from './types';
import { busyStep, capped } from './workRows';
import f from './Fold.module.css';
import s from './Message.module.css';

// Feel-good words shown under the dots while the agent is just thinking, shuffled every few seconds. While a step runs,
// its own words are shown there instead.
const WHIMSY = [
  'Imagining…',
  'Daydreaming…',
  'Dreaming up shots…',
  'Sketching ideas…',
  'Chasing the muse…',
  'Brewing something good…',
  'Framing the scene…',
  'Finding the light…',
  'Scribbling storyboards…',
  'Picturing it…',
  'Warming up the lens…',
  'Mixing a little magic…',
  'Letting it marinate…',
  'Rolling the reels…',
  'Casting the shot…',
  'Painting with pixels…',
  'Humming a tune…',
  'Tuning the vibe…',
  'Thinking happy thoughts…',
  'Connecting the dots…',
  'Setting the stage…',
  'Reading the script twice…',
  'Counting the frames…',
  'Asking the cast nicely…',
  'Polishing the clapperboard…',
  'Checking the continuity…',
  'Feeding the gaffer…',
  'Rehearsing the lines…',
  'Bribing the lighting crew…',
  'Untangling the cables…',
  'Finding the best angle…',
  'Waiting for golden hour…',
  'Cueing the boom mic…',
  'Measuring the dolly track…',
  'Steadying the shot…',
  'Calling places…',
  'Pouring the director a coffee…',
  'Sharpening the focus…',
  'Lining up the next take…',
  'Reading the room…',
  'Syncing the slate…',
];

/** The turn being answered: the message, the agent's work as it happens, and what it is doing now. Only a row that is
 *  new fades in; a step that changes keeps its row (by its id), and the clocks and the word change their text, so
 *  nothing blinks. A screen reader hears each new step once, never a clock or the feel-good words. */
export function LiveTurn({ chat, pending }: { chat: AgentChat; pending: Pending }) {
  const onPick = usePick(chat);
  const [now, setNow] = useState(() => Date.now());
  const [whimsy, setWhimsy] = useState(() => Math.floor(Math.random() * WHIMSY.length));
  useEffect(() => {
    const clock = setInterval(() => setNow(Date.now()), 1000);
    const words = setInterval(() => setWhimsy((n) => n + 1), 2600);
    return () => {
      clearInterval(clock);
      clearInterval(words);
    };
  }, []);
  const rows = capped(
    pending.events.filter((e) => e.type === 'thought' || (e.type === 'activity' && e.icon !== 'info')),
  );
  const [first] = useState(rows.length); // what was there when the turn was drawn does not fade in
  // The step running now says what it does; else a real phase the server named; else, while it thinks, feel-good words.
  const busy = busyStep(rows);
  const word = (
    busy?.text ||
    (pending.status && !/^(thinking|working)/i.test(pending.status) ? pending.status : WHIMSY[whimsy % WHIMSY.length])
  ).replace(/…$/, '');
  // Each new step is said once to a screen reader (by its id): not again as it runs or ends, and not the ones that were
  // there when the turn was drawn.
  const heardIds = useRef<Set<string> | null>(null);
  const [heard, setHeard] = useState({ text: '', n: 0 });
  useEffect(() => {
    const steps = rows.filter((r) => r.type === 'activity' && r.id && r.tool !== 'thinking');
    if (!heardIds.current) {
      heardIds.current = new Set(steps.map((r) => r.id as string));
      return;
    }
    const known = heardIds.current;
    const added = steps.filter((r) => !known.has(r.id as string));
    for (const r of added) known.add(r.id as string);
    // a new step is said even when its words are the last one's: the region's text changes all the same
    if (added.length) setHeard((was) => ({ text: added[added.length - 1].text || '', n: was.n + 1 }));
  }, [rows]);
  const say = useRef<HTMLSpanElement>(null);
  const seen = useRef(word);
  useEffect(() => {
    if (seen.current === word) return;
    seen.current = word;
    // the new word rises in; the shimmer on it keeps running
    if (!reducedMotion()) say.current?.animate([{ opacity: 0, transform: 'translateY(4px)' }, {}], motion('smooth'));
  }, [word]);
  return (
    <div className={cx(s.turn, s.live)} data-live>
      <Said chat={chat} run={pending} onPick={onPick} />
      {/* Once the reply is being written, the work above it is one quiet row, as in the finished turn: a step added
          then never pushes the words being read, and the finished reply comes in where they were. */}
      <div className={cx(f.fold, f.work, pending.draft ? f.writing : f.open, !rows.length && 'hidden')}>
        <div className={f['fold-head']}>
          <Spinner className={f['live-spinner']} />
          <span className={f['fold-title']}>Working</span>
          <span className={f['fold-sub']} aria-hidden="true">
            {span((now - pending.started) / 1000)}
          </span>
        </div>
        {!pending.draft && (
          <div className={f['fold-body']}>
            <WorkRows chat={chat} entries={rows} states={{}} newFrom={first} clock={{ now, started: pending.started }} />
          </div>
        )}
      </div>
      <p className={f.heard} role="status" aria-live="polite">
        {heard.text}
        {heard.n % 2 ? '\u200b' : ''}
      </p>
      {pending.draft && (
        // the reply as it is written (no live region: a screen reader is not read every few words of it)
        <div className={s['turn-reply']} data-testid="draft">
          <div className={s.md}>
            <Markdown text={pending.draft} onPick={onPick} />
          </div>
        </div>
      )}
      <div className={s['agent-thinking']} aria-hidden="true">
        <span className={s['thinking-dots']} aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        <span ref={say} className={s['thinking-say']}>
          <span className={s['thinking-word']}>{word}</span>
        </span>
      </div>
    </div>
  );
}

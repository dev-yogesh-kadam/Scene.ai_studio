// Made on Scene.ai: a wall of real takes in their own shapes, each with the sentence that could make it. Only one plays:
// the one under the pointer, or on a touch screen the first one in view. A take's loop is put on the page only once
// it comes near the screen. A take, or the card over the wall, carries its sentence to the sign-up form. The takes are
// the place landing-wall of the console's Site media (the bundled ones until an admin uploads some); a picture there
// stands still and moves in slowly when pointed at.

import { useEffect, useRef, useState } from 'react';
import { stillNow } from '../../../common/landing/words';
import { usePlace } from '../../../common/siteMedia';
import { WALL_DEFAULTS } from './content';
import { TakeVideo } from './TakeVideo';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/landing/Landing.module.css';
import css1 from './Parts.module.css';
const css = classesOf(css0, css1);

/** A take's length as a player shows it: 0:04, 1:20. */
const length = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.round(seconds % 60)).padStart(2, '0')}`;

const ASK = 'Write yours: a scene, an ad, a music video…';

export function Wall({ start }: { start: (text: string) => void }) {
  const tiles = useRef<(HTMLElement | null)[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const [still] = useState(stillNow);
  const [touch] = useState(() => !window.matchMedia?.('(hover: hover) and (pointer: fine)').matches);
  const wall = usePlace('landing-wall', WALL_DEFAULTS);
  const [near, setNear] = useState<boolean[]>([]); // by position: near the screen, its loop may be put on the page
  const [inView, setInView] = useState<boolean[]>([]);
  const [pointed, setPointed] = useState<number | null>(null);

  // watched again when the wall's takes change (the bundled ones, then an admin's)
  useEffect(() => {
    tiles.current.length = wall.length;
    const mark = (set: typeof setNear, once: boolean) => (entries: IntersectionObserverEntry[]) =>
      set((was) => {
        const next = [...was];
        for (const e of entries) {
          const i = tiles.current.indexOf(e.target as HTMLElement);
          if (i >= 0 && (!once || e.isIntersecting)) next[i] = e.isIntersecting;
        }
        return next;
      });
    const nearBy = new IntersectionObserver(mark(setNear, true), { rootMargin: '400px 0px' });
    const seen = new IntersectionObserver(mark(setInView, false), { threshold: 0.6 });
    for (const tile of tiles.current)
      if (tile) {
        nearBy.observe(tile);
        seen.observe(tile);
      }
    return () => {
      nearBy.disconnect();
      seen.disconnect();
    };
  }, [wall]);

  const firstInView = inView.indexOf(true);
  const playing = still ? -1 : touch ? firstInView : (pointed ?? -1);

  return (
    <section className={css('la-wall-sec')} aria-labelledby="la-wall-title">
      <div className={css('la-wall-card')}>
        <p className={css('la-mono la-wall-label')}>Made on Scene.ai</p>
        <h2 id="la-wall-title">
          Every frame here started as a <b>sentence.</b>
        </h2>
        <form
          className={css('la-wall-ask')}
          onSubmit={(e) => {
            e.preventDefault();
            start(input.current?.value || '');
          }}
        >
          <input ref={input} type="text" maxLength={2000} aria-label="Write your own scene" placeholder={ASK} />
          <button type="submit" className={css('la-btn solid')}>
            Make yours
          </button>
        </form>
        <p className={css('la-wall-note')}>Nothing to install. You see the price before anything runs.</p>
      </div>
      <div className={css('la-wall')}>
        {wall.map((item, i) => (
          <button
            key={item.key}
            ref={(node) => {
              tiles.current[i] = node;
            }}
            type="button"
            className={css('la-tile' + (playing === i ? ' on' : ''))}
            style={{ aspectRatio: `${item.width} / ${item.height}` }}
            onPointerEnter={(e) => e.pointerType === 'mouse' && setPointed(i)}
            onPointerLeave={() => setPointed((p) => (p === i ? null : p))}
            onFocus={() => setPointed(i)}
            onBlur={() => setPointed((p) => (p === i ? null : p))}
            onClick={() => start(item.sentence || '')}
          >
            <TakeVideo item={item} load={!!near[i]} play={playing === i} />
            {/* the take's name: its sentence, and what a click does */}
            <span className={css('la-tile-cap')}>
              {item.sentence ? <q>{item.sentence}</q> : item.title && <q>{item.title}</q>}
              <span className={css('la-mono')}>
                {[
                  'Made on Scene.ai',
                  item.kind === 'video' && item.duration ? length(item.duration) : '',
                  'Make one like this',
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </span>
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}

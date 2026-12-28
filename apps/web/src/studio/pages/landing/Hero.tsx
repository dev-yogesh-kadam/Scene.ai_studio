// The first screen of the landing page: Director's Cut. A real take made on this studio plays full-screen behind the
// words, darkened from the left and the bottom so they read; one take card shows the studio keeping it, and the dots
// change the scene (it also moves on by itself once its take has played). The prompt row offers the scene's own
// sentence, and "Make this" carries it, or the visitor's own words, to the sign-up form. The scenes are the place
// landing-hero of the console's Site media, the bundled takes (HERO_DEFAULTS) until an admin uploads some; an uploaded
// picture stands still and moves in slowly. Where the page stands still (the calm Motion setting, or the computer
// asking for less motion) only the posters show and nothing moves on by itself; the dots still change the scene. On a
// phone or with Save-Data on, the loops are the 960 px ones (srcSmall) and the next scene's take is fetched only once
// the current one has played through with the visitor still here.

import { useEffect, useRef, useState } from 'react';
import { useMonitorLife } from '../../../common/landing/LandingRoot';
import { frameTimecode, stillNow } from '../../../common/landing/words';
import { usePlace } from '../../../common/siteMedia';
import { BrandMark, Wordmark } from '../../../common/components/BrandMark/BrandMark';
import { HERO_DEFAULTS, type HeroItem } from './content';
import { TakeVideo } from './TakeVideo';
import type { Door } from './Sections';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/landing/Landing.module.css';
import css1 from '../../../common/landing/Landing2.module.css';
import css2 from '../../../common/landing/Landing8.module.css';
import css3 from './Parts.module.css';
import css4 from './Hero.module.css';
const css = classesOf(css0, css1, css2, css3, css4);

const STAY = 6000; // ms a scene stays at least: it moves on when its take next comes to its end after that
const STILL_STAY = 8000; // ms a picture stays, or a take that has not started to play (its poster stands for it)
const add = (list: number[], ...more: number[]) =>
  more.every((i) => list.includes(i)) ? list : [...new Set([...list, ...more])];

/** A phone, or Save-Data on: the small loops, and nothing fetched ahead. Decided once, when the hero comes. */
const lightNow = () =>
  window.innerWidth <= 820 || !!(navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData;

/** A scene's name, for the dots: its title up to " · " (what follows is the take card's). */
const nameOf = (title: string | undefined, n: number) => (title || '').split(' · ')[0] || `Scene ${n + 1}`;

export function Hero({ join, signupOpen, start }: { join: Door; signupOpen: boolean; start: (text: string) => void }) {
  const hero = useRef<HTMLElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const bar = useRef<HTMLElement>(null);
  const tc = useRef<HTMLSpanElement>(null);
  const videos = useRef<(HTMLVideoElement | null)[]>([]);
  const clock = useRef({ spent: 0, last: 0, ahead: false }); // of the scene shown: ms shown, where its take was, next fetched
  const born = useRef(0); // when the hero first moved, for the timecode
  const scenes = usePlace('landing-hero', HERO_DEFAULTS);
  const [still] = useState(stillNow);
  const [light] = useState(lightNow);
  const [index, setIndex] = useState(0);
  const [shown, setShown] = useState([0]); // scenes whose posters are on the page: seen, or next
  const [fetched, setFetched] = useState<number[]>([]); // scenes whose takes are on the page
  const [hidden, setHidden] = useState(false); // the tab is in the background
  const [writing, setWriting] = useState(false); // the visitor is in the prompt row: the scene stays
  const off = useMonitorLife(hero);
  const count = scenes.length;
  const at = index % count;
  const scene = scenes[at];
  const after = (i: number) => (i + 1) % count;
  const firstPoster = scenes[0].poster || scenes[0].src;
  const firstStill = scenes[0].kind === 'image';

  // The poster and the words first; the first take once the page has been painted and its poster has come (or after a
  // moment, should the poster be slow), so the take never holds the poster up. A still page fetches no take.
  useEffect(() => {
    if (still) return;
    let live = true;
    let late = 0;
    const go = () => {
      if (!live) return;
      // a picture has nothing to wait for: the next scene may come at once
      const ahead = firstStill && !light; // a picture has nothing to play through: the next may come at once
      setFetched((was) => (ahead ? add(was, 0, 1 % count) : add(was, 0)));
      if (ahead) setShown((was) => add(was, 1 % count));
    };
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        const img = new Image();
        img.src = firstPoster; // the same request as the poster on the page
        void img
          .decode()
          .catch(() => {})
          .then(go);
        late = window.setTimeout(go, 2500);
      });
    });
    return () => {
      live = false;
      cancelAnimationFrame(frame);
      clearTimeout(late);
    };
  }, [still, light, firstPoster, firstStill, count]);

  useEffect(() => {
    const shownNow = () => setHidden(document.hidden);
    document.addEventListener('visibilitychange', shownNow);
    return () => document.removeEventListener('visibilitychange', shownNow);
  }, []);

  /** To scene i: its poster at once, its take from the start (a still page shows the poster only). */
  const go = (i: number) => {
    clock.current = { spent: 0, last: 0, ahead: false };
    const video = videos.current[i];
    if (video) video.currentTime = 0;
    setIndex(i);
    const ahead = scenes[i].kind === 'image' && !light ? [after(i)] : []; // a picture: the next one may come now
    setShown((was) => add(was, i, ...ahead));
    if (!still) setFetched((was) => add(was, i, ...ahead));
  };

  /** The next scene's poster and take, fetched ahead for their turn. */
  const fetchAhead = (i: number) => {
    setShown((was) => add(was, i));
    setFetched((was) => add(was, i));
  };

  // The clock of the scene shown: the take card's line runs with the take, the timecode runs, and once the scene has
  // stayed STAY its take's next end moves the hero on (STILL_STAY for a picture, or a take that has not started). It
  // rests while the hero is out of sight, the tab is hidden or the visitor is writing, and never runs on a still page.
  useEffect(() => {
    if (still || off || hidden || writing) return;
    const c = clock.current;
    const started = performance.now() - c.spent;
    if (!born.current) born.current = performance.now();
    const picture = scenes[at].kind === 'image';
    let frame = 0;
    const tick = (now: number) => {
      const spent = now - started;
      c.spent = spent;
      const video = picture ? null : videos.current[at];
      const playing = !!video && !video.paused && video.readyState >= 2 && video.duration > 0;
      if (playing) {
        const t = video.currentTime;
        const ended = t + 0.5 < c.last; // the loop came round
        c.last = t;
        bar.current?.style.setProperty('--p', (t / video.duration).toFixed(4));
        if (ended && spent >= STAY && count > 1) return go(after(at));
        if (ended && light && count > 1 && !c.ahead) {
          c.ahead = true; // played through, the visitor still here
          fetchAhead(after(at));
        }
      } else {
        if (picture) bar.current?.style.setProperty('--p', Math.min(1, spent / STILL_STAY).toFixed(4));
        if (picture && light && spent >= STILL_STAY / 2 && count > 1 && !c.ahead) {
          c.ahead = true;
          fetchAhead(after(at));
        }
        if (spent >= STILL_STAY && count > 1) return go(after(at));
      }
      if (tc.current)
        tc.current.textContent = frameTimecode(Math.floor((now - born.current) / (1000 / 24)) + 24 * 3600);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- go() only sets state and the clock, read fresh each frame
  }, [still, light, off, hidden, writing, at, count, scenes]);

  return (
    <section ref={hero} className={css('la-dc' + (still ? ' still' : ''))}>
      <div className={css('la-dc-film')} aria-hidden="true">
        {scenes.map((s, i) =>
          shown.includes(i) ? (
            <div key={s.key} className={css('la-dc-scene' + (i === at ? ' on' : ''))} data-scene={i}>
              <TakeVideo
                item={s}
                load={fetched.includes(i)}
                play={i === at && !still && !off && !hidden}
                buffer={i !== at}
                eager={i === 0}
                videoRef={(node) => {
                  videos.current[i] = node;
                }}
                source={light ? (s as HeroItem).srcSmall : undefined}
                onPlaying={() => {
                  // this take plays: the next scene's poster and take may come now, ready for their turn (on a phone
                  // only once this one has played through: the clock does it)
                  if (i !== at || still || light) return;
                  fetchAhead(after(i));
                }}
              />
            </div>
          ) : null,
        )}
      </div>
      <div className={css('la-dc-shade')} />
      <div className={css('la-dc-hud')} aria-hidden="true">
        {['tl', 'tr', 'bl', 'br'].map((c) => (
          <i key={c} className={css('la-corner la-' + c)} />
        ))}
      </div>

      <header className={css('la-dc-top')}>
        <a className={css('la-brand')} href="/">
          <BrandMark />
          <Wordmark />
        </a>
        <div className={css('la-dc-readout la-mono')} aria-hidden="true">
          <span ref={tc} className={css('la-rec')} data-testid="timecode">
            01:00:00:00
          </span>
          {scene.note && <span data-testid="readout">{scene.note}</span>}
        </div>
        <nav className={css('la-doors')} aria-label="Account">
          {signupOpen && (
            <a className={css('la-btn quiet')} href="/signin">
              Sign in
            </a>
          )}
          {join('solid')}
        </nav>
      </header>

      <div className={css('la-dc-copy')}>
        <p className={css('la-dc-eyebrow la-mono')}>Every frame below was made on Scene.ai</p>
        <h1>
          Direct your
          <br />
          <b>scene.</b>
        </h1>
        <p className={css('la-dc-sub')}>
          Write the shot. The studio makes the takes, keeps the same faces from shot to shot, and cuts them together.
        </p>
        <form
          className={css('la-dc-ask')}
          onSubmit={(e) => {
            e.preventDefault();
            start(input.current?.value.trim() || scene.sentence || '');
          }}
        >
          <input
            ref={input}
            type="text"
            maxLength={2000}
            aria-label="Describe your first shot"
            placeholder={scene.sentence || 'Describe your first shot'}
            onFocus={() => setWriting(true)}
            onBlur={(e) => setWriting(!!e.currentTarget.value.trim())}
          />
          <button type="submit" className={css('la-btn solid')}>
            Make this
          </button>
        </form>
      </div>

      <div className={css('la-dc-take')} data-testid="take-card">
        <div className={css('la-dc-row')}>
          <b className={css('la-mono')}>{scene.label || `Scene ${at + 1}`}</b>
          <span className={css('la-dc-kept')}>Kept</span>
        </div>
        <div className={css('la-dc-bar')} aria-hidden="true">
          <i ref={bar} />
        </div>
        <div className={css('la-dc-row')}>
          <span>{scene.title || nameOf(scene.title, at)}</span>
          <span>{scene.kind === 'video' && scene.duration ? `${scene.duration.toFixed(1)} s` : 'Still'}</span>
        </div>
      </div>

      <div className={css('la-dc-scenes')}>
        {count > 1 && (
          <div role="group" aria-label="Scenes">
            {scenes.map((s, i) => (
              <button
                key={s.key}
                type="button"
                className={css(i === at ? 'on' : undefined)}
                aria-label={`Scene ${i + 1}: ${nameOf(s.title, i)}`}
                aria-pressed={i === at}
                onClick={() => go(i)}
              />
            ))}
          </div>
        )}
        <span
          className={css('la-mono')}
          data-testid="scene-name"
        >{`Scene ${at + 1} · ${nameOf(scene.title, at)}`}</span>
      </div>
    </section>
  );
}

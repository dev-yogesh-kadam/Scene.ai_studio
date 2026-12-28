// The sign-in pages are a camera monitor held on one real still from the landing's takes, darkened for the words to
// read: its frame lines, the camera's readouts and a running timecode, the headline at the lower left and, on the
// slate, the form. The admin console's sign-in is drawn with it too; the studio's has the landing's parts below. The
// still is the place signin of the console's Site media: the bundled one until an admin uploads another.

import { useEffect, useRef, type ReactNode } from 'react';
import { Link } from 'react-router';
import { Cue, LandingRoot, useMonitorLife } from './LandingRoot';
import { calmNow, frameTimecode } from './words';
import { usePlace, type SiteItem } from '../siteMedia';
import { BrandMark, Wordmark } from '../components/BrandMark/BrandMark';
import setStill from './takes/set-still.webp';
import { classesOf } from '../cx';
import css0 from '../components/Shared3.module.css';
import css1 from './Landing.module.css';
import css2 from './Landing2.module.css';
import css3 from './Landing3.module.css';
import css4 from './Landing4.module.css';
import css5 from './Landing8.module.css';
const css = classesOf(css0, css1, css2, css3, css4, css5);

/** The bundled still: the parlour of the period birthday, a frame of one of the landing's takes. */
const STILL: SiteItem[] = [
  { key: 'set-still', kind: 'image', src: setStill, poster: setStill, width: 1600, height: 914 },
];

/** The camera's readouts over the still: lens and stop, sensitivity and shutter, colour temperature. */
const READOUT = ['35mm · T2.0', 'ISO 800 · 1/48', '3200K'];

export function SignInSet({
  home,
  heading,
  sub,
  points,
  tag,
  children,
  below,
}: {
  home?: string; // where the brand leads (the landing); none on the console
  heading: ReactNode;
  sub: string;
  points: string[];
  tag: string;
  children: ReactNode; // the slate's card: the form
  below?: ReactNode;
}) {
  const [still] = usePlace('signin', STILL);
  const brand = (
    <>
      <BrandMark />
      <Wordmark />
    </>
  );
  return (
    <LandingRoot className={css('auth-set')} moving={!!below}>
      <SetMonitor withSections={!!below}>
        <img
          className={css('la-frame')}
          src={still.poster || still.src}
          width={still.width}
          height={still.height}
          alt=""
          data-testid="scene"
        />
        <div className={css('la-grade')} />
        <div className={css('la-grain')} />
        <div className={css('la-hud')} aria-hidden="true">
          {['tl', 'tr', 'bl', 'br'].map((c) => (
            <i key={c} className={css('la-corner la-' + c)} />
          ))}
          <div className={css('la-thirds')} />
          <div className={css('la-cross')} />
        </div>
        <header className={css('la-top')}>
          {home ? (
            <Link className={css('la-brand')} to={home} title="About Scene.ai">
              {brand}
            </Link>
          ) : (
            <span className={css('la-brand')}>{brand}</span>
          )}
          <div className={css('la-readout la-mono')} aria-hidden="true">
            <Timecode />
            {READOUT.map((t) => (
              <span key={t}>{t}</span>
            ))}
          </div>
          <span className={css('auth-spacer')} />
        </header>
        <div className={css('la-lower')}>
          <div>
            <h2 className={css('la-head')}>{heading}</h2>
            <p className={css('la-sub')}>{sub}</p>
            <ul className={css('auth-points la-mono')}>
              {points.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
          <div className={css('la-slate auth-slate')}>
            <header className={css('la-mono')}>
              <span>{tag}</span>
              <span>Scene.ai</span>
            </header>
            <div className={css('auth-card')} role="region" aria-label="Sign-in form">
              {children}
            </div>
          </div>
        </div>
        <div className={css('la-meters')} aria-hidden="true">
          <i />
          <i />
          <i />
        </div>
      </SetMonitor>
      {below}
    </LandingRoot>
  );
}

/** The monitor of a sign-in page; with the landing's sections below it, it behaves as the landing's does. */
function SetMonitor({ withSections, children }: { withSections: boolean; children: ReactNode }) {
  const monitor = useRef<HTMLElement>(null);
  const off = useMonitorLife(monitor, withSections);
  return (
    <section ref={monitor} className={css('la-monitor' + (off ? ' off' : ''))}>
      {children}
      {withSections && <Cue />}
    </section>
  );
}

/** The timecode runs at 24 frames a second, from one hour in, and stops once the page is left; with calm motion (the
 *  Motion setting) it stands at one hour. */
function Timecode() {
  const node = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (calmNow()) return;
    const started = performance.now();
    let frame = 0;
    const tick = () => {
      if (node.current)
        node.current.textContent = frameTimecode(Math.floor((performance.now() - started) / (1000 / 24)) + 24 * 3600);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, []);
  return (
    <span ref={node} className={css('la-rec')} data-testid="timecode">
      01:00:00:00
    </span>
  );
}

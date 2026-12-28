// The landing under its hero, in four parts: how a film is made, NeuralCore, the wall of takes made here, and the price
// and questions before the sign-off. The sign-in pages show them under their form too; join, signIn and start make the
// buttons and take a prompt, so there they lead back up to the form. Every picture is a real take made on this studio:
// the bundled ones (content.ts), or what an admin put in the console's Site media for that place.

import type { ReactNode } from 'react';
import { Rv, useLandingBar, useNextSection } from '../../../common/landing/LandingRoot';
import { usePlace } from '../../../common/siteMedia';
import { BrandMark, Wordmark } from '../../../common/components/BrandMark/BrandMark';
import { CORE, FAQ, PLAN_DEFAULTS, PLAN_PROMPT, SAME_FACE_DEFAULTS, STEPS, TAKES_DEFAULTS } from './content';
import { Wall } from './Wall';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/landing/Landing.module.css';
import css1 from '../../../common/landing/Landing2.module.css';
import css2 from '../../../common/landing/Landing3.module.css';
import css3 from '../../../common/landing/Landing4.module.css';
import css4 from './Parts.module.css';
const css = classesOf(css0, css1, css2, css3, css4);

export type Door = (cls?: string) => ReactNode;

// A row of a part's label: its name on the left, a note on the right.
const Label = ({ left, right }: { left: string; right: string }) => (
  <div className={css('la-label la-mono')}>
    <span>{left}</span>
    <span>{right}</span>
  </div>
);

function Bar({ join, signIn, signupOpen }: { join: Door; signIn: Door; signupOpen: boolean }) {
  const on = useLandingBar();
  return (
    <div className={css('la-bar-top' + (on ? ' on' : ''))}>
      <a className={css('la-brand')} href="/">
        <BrandMark />
        <Wordmark />
      </a>
      <nav className={css('la-doors')} aria-label="Account">
        {signupOpen && signIn('quiet small')}
        {join('solid small')}
      </nav>
    </div>
  );
}

// The sound of the cut, drawn: the same bars every time.
const WAVE = Array.from(
  { length: 72 },
  (_, i) => `${(22 + Math.abs(Math.sin(i * 0.37) * 48 + Math.sin(i * 1.7) * 16)).toFixed(0)}%`,
);
const two = (n: number) => String(Math.round(n)).padStart(2, '0');

/** The plan, the take report and the cut of the winter film (places landing-plan and landing-takes). */
function Boards() {
  const plan = usePlace('landing-plan', PLAN_DEFAULTS);
  const takes = usePlace('landing-takes', TAKES_DEFAULTS);
  const length = (i: number) => plan[i].duration || 4; // a picture with no length: an even share of the cut
  const total = plan.reduce((n, _, i) => n + length(i), 0);
  const marks = [0, ...plan.map((_, i) => plan.slice(0, i + 1).reduce((n, __, j) => n + length(j), 0))];
  const shots = `${plan.length} shot${plan.length === 1 ? '' : 's'}`;
  return (
    <div className={css('la-boards')}>
      <Rv as="figure" className={css('la-board')}>
        <figcaption className={css('la-board-bar la-mono')}>
          <span>The plan</span>
          <span>{`${shots} · ${Math.round(total)} s`}</span>
        </figcaption>
        <p className={css('la-board-you')}>{PLAN_PROMPT}</p>
        <ol className={css('la-plan')}>
          {plan.map((shot, i) => (
            <li key={shot.key}>
              <img src={shot.poster || shot.src} alt="" loading="lazy" decoding="async" width={160} height={90} />
              <span>
                <b>{`Shot ${i + 1}`}</b>
                {shot.title}
              </span>
              {shot.label && <em className={css('la-mono')}>{shot.label}</em>}
            </li>
          ))}
        </ol>
        <div className={css('la-board-foot')}>
          <span className={css('la-mono')}>Nothing runs until you approve</span>
          <span className={css('la-btn solid small')} aria-hidden="true">
            Approve
          </span>
        </div>
      </Rv>
      <Rv as="figure" d={1} className={css('la-board')}>
        <figcaption className={css('la-board-bar la-mono')}>
          <span>The take report</span>
          <span>{`${takes.length} take${takes.length === 1 ? '' : 's'} of one shot`}</span>
        </figcaption>
        <ul className={css('la-report')}>
          {takes.map((t) => (
            <li key={t.key} className={css(/^kept/i.test(t.note || '') ? 'kept' : undefined)}>
              <img src={t.poster || t.src} alt="" loading="lazy" decoding="async" width={480} height={266} />
              <span className={css('la-mono')}>
                <b>{t.title}</b>
                {t.note}
              </span>
            </li>
          ))}
        </ul>
      </Rv>
      <Rv as="figure" d={2} className={css('la-board')}>
        <figcaption className={css('la-board-bar la-mono')}>
          <span>The cut</span>
          <span>{`00:00:${two(total)} · ${shots}, music`}</span>
        </figcaption>
        <div className={css('la-cut-track')}>
          <div className={css('la-cut-ruler la-mono')} aria-hidden="true">
            {marks.map((s, i) => (
              <span key={i}>{`00:${two(s)}`}</span>
            ))}
          </div>
          <div className={css('la-cut-lanes')}>
            <div className={css('la-cut-clips')}>
              {plan.map((shot, i) => (
                <span key={shot.key} className={css('la-cut-clip')} style={{ flexGrow: length(i) }}>
                  <img src={shot.poster || shot.src} alt="" loading="lazy" decoding="async" width={160} height={90} />
                  <span className={css('la-mono')}>{two(i + 1)}</span>
                </span>
              ))}
            </div>
            <div className={css('la-cut-wave')} aria-hidden="true">
              {WAVE.map((height, i) => (
                <i key={i} style={{ height }} />
              ))}
            </div>
            <i className={css('la-cut-head')} aria-hidden="true" />
          </div>
          <p className={css('la-cut-done')}>
            One finished video: the shots in order, music ducked under the words, titles on top.
          </p>
        </div>
      </Rv>
    </div>
  );
}

/** The same face in three shots (place landing-same-face). */
function Faces() {
  const faces = usePlace('landing-same-face', SAME_FACE_DEFAULTS);
  return (
    <div className={css('la-faces')}>
      {faces.map((face, i) => (
        <Rv as="figure" key={face.key} d={i}>
          <img
            src={face.poster || face.src}
            alt={face.title ? `The same man: ${face.title.toLowerCase()}` : 'The same man, in another shot'}
            loading="lazy"
            decoding="async"
            width={face.width}
            height={face.height}
          />
          {face.title && <figcaption className={css('la-mono')}>{face.title}</figcaption>}
        </Rv>
      ))}
    </div>
  );
}

export function Sections({
  join,
  signIn,
  signupOpen,
  start,
}: {
  join: Door;
  signIn: Door;
  signupOpen: boolean;
  start: (text: string) => void;
}) {
  const next = useNextSection();
  return (
    <>
      <Bar join={join} signIn={signIn} signupOpen={signupOpen} />

      <section ref={next} className={css('la-wrap la-how')}>
        <Label left="How it works" right="A winter film, as it was made here" />
        <Rv as="h2">
          Write it. Approve the plan. <b>Every take is checked. Get the cut.</b>
        </Rv>
        <ol className={css('la-steps')}>
          {STEPS.map(([title, text], i) => (
            <Rv as="li" key={title} d={i}>
              <b className={css('la-mono')}>{`0${i + 1}`}</b>
              <h3>{title}</h3>
              <p>{text}</p>
            </Rv>
          ))}
        </ol>
        <Boards />
      </section>

      <section className={css('la-wrap la-core')}>
        <Label left="NeuralCore" right="The studio remembers" />
        <div className={css('la-core-split')}>
          <Rv>
            <h2>
              Shot 1 and shot 40. <b>The same face.</b>
            </h2>
            <p>
              Say “keep him as Arjun” once. His face, his jacket, the steel case and the alley are kept in the project,
              and every later shot of him uses them.
            </p>
            <p>Come back next week and the set is as you left it: the cast, the places, the voices and the notes.</p>
          </Rv>
          <Rv d={1} className={css('la-core-card')}>
            <div className={css('la-board-bar la-mono')}>
              <span>NeuralCore</span>
              <span>Night run · Module 1</span>
            </div>
            <dl>
              {CORE.map(([group, items]) => (
                <div key={group}>
                  <dt className={css('la-mono')}>{group}</dt>
                  {items.map(([name, note]) => (
                    <dd key={name}>
                      <b>{name}</b>
                      <span>{note}</span>
                    </dd>
                  ))}
                </div>
              ))}
            </dl>
          </Rv>
        </div>
        <Faces />
      </section>

      <Wall start={start} />

      <section className={css('la-wrap la-price')}>
        <Label left="Credits and questions" right="Before you start" />
        <div className={css('la-price-split')}>
          <Rv>
            <h2>
              You pay for the take, <b>not the render time.</b>
            </h2>
            <p>
              Credits are paid by your organization: a set price for a picture, a price per second for video and music.
              You see the price before you press Generate, and a job that fails gives its credits back.
            </p>
            <ul className={css('la-chips')}>
              {['Paid by your organization', 'Price shown before Generate', 'Failed jobs give credits back'].map(
                (t) => (
                  <li key={t}>{t}</li>
                ),
              )}
            </ul>
          </Rv>
          <div className={css('la-faq')}>
            {FAQ.map(([q, a]) => (
              <Rv as="details" key={q}>
                <summary>{q}</summary>
                <p>{a}</p>
              </Rv>
            ))}
          </div>
        </div>
      </section>

      <section className={css('la-cut')}>
        <Rv as="h2">CUT.</Rv>
        <p>{signupOpen ? 'Your first scene is a sentence away.' : 'Welcome back. The set is as you left it.'}</p>
        <div className={css('la-doors center')}>
          {join('solid big')}
          {signupOpen && signIn('big')}
        </div>
      </section>
      <footer className={css('la-end la-mono')}>
        <span>Scene.ai</span>
        <span>A studio for video, pictures and music</span>
      </footer>
    </>
  );
}

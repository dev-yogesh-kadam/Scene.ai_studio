// The Screening Room (Task 25): the everyday Home. A film plays across the top, framed like the landing page's set
// (letterbox, corner marks, the camera readout), with Play and "Make one like this": what an admin uploaded for Home's
// hero (console → Site media), else the films the user chose in the UI review (homeMedia.ts). The prompt sits just
// below it (never on it) and hands a whole film to the Scene Director in a new project (startFilm.ts); then the person's
// own projects, each with where it stands and a progress line; then the work an admin picked, when there is any.

import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';
import { Link, useNavigate } from 'react-router';
import type { ProjectRow } from '@scene/shared/types/api';
import { openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { popover, s as pop } from '../../../common/components/Popover';
import { Still } from '../../../common/components/Still';
import { cx } from '../../../common/cx';
import { useCalm } from '../../../common/hooks/useAppearance';
import { usePlace, type SiteItem } from '../../../common/siteMedia';
import { EmptyCover } from '../../features/projects/ProjectCover';
import { projectDialog } from '../../features/projects/projectDialog';
import { isViewer, mayCreate, viewOnly, type Org } from '../../orgs';
import { lastPlace, placePath } from '../../place';
import { Player } from '../video/Player';
import { usePlansAndJobs } from './Continue';
import { projectStates } from './continueCards';
import { HERO_DEFAULTS, type HeroItem } from './homeMedia';
import { KINDS, PROMPT_MAX, type Kind } from './kinds';
import { MadeRow, usePicked } from './Made';
import { ModeButton } from './ModeButton';
import { useStartFilm } from './startFilm';
import s from './Screening.module.css';

/** How long the hero shows one item before the next (a clip that ends sooner moves on when it ends). */
export const ADVANCE_MS = 10_000;
/** The hero holds at most this many (the Site media place's limit). */
const HERO_MOST = 4;
const READOUT = ['35MM · T2.8 · 5600K', '50MM · T2 · 3200K', '24MM · T4 · 6500K', '85MM · T1.8 · 4300K'];
const ACCEPT = 'image/*,video/*,audio/*,.heic,.heif,.avif,.docx,.pdf,.txt,.md,.srt';

/** `org` null: the older projects are shown (the switcher's "Older projects"), where nothing new is made. */
export function ScreeningRoom({ org, rows, waiting }: { org: Org | null; rows: ProjectRow[]; waiting: string }) {
  const picked = usePicked();
  const [prompt, setPrompt] = useState(waiting);
  const box = useRef<HTMLTextAreaElement>(null);
  const room = useRef<HTMLDivElement>(null);
  // the hero runs to the page's top and side edges: the page's own padding (the shell's), measured, is undone
  useLayoutEffect(() => {
    const node = room.current;
    const page = node?.closest('main');
    if (!node || !page) return;
    const measure = () => {
      const pad = getComputedStyle(page);
      node.style.setProperty('--bleed-top', pad.paddingTop);
      node.style.setProperty('--bleed-side', pad.paddingLeft);
    };
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, []);
  return (
    <div ref={room} className={s.room}>
      <Hero
        onLikeThis={(words) => {
          setPrompt(words.slice(0, PROMPT_MAX));
          box.current?.focus();
        }}
      />
      {org && !mayCreate(org.role) ? (
        <p className={'notice ' + s.older} role="note" data-testid="view-only">
          {viewOnly(org.name)}
        </p>
      ) : org ? (
        <Bar org={org} prompt={prompt} setPrompt={setPrompt} box={box} />
      ) : (
        <p className={'notice ' + s.older} role="note">
          You are looking at older projects. Pick an organization in your account menu to make something.
        </p>
      )}
      <Projects rows={rows} org={org} />
      <MadeRow items={picked} />
    </div>
  );
}

// ---------------------------------------------------------------- the hero

/** Reduced motion as this computer asks for it, read here with any Motion setting (as before the setting came back);
 *  the calm setting (Less, or Auto on such a computer) is read live, by useCalm(). */
const systemStill = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

/** The lighter clips (a bundled film's srcSmall) on a narrow screen, or when the browser asks to save data. */
const SMALL = '(max-width: 820px)';
const saving = () =>
  !!(navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData ||
  (typeof matchMedia === 'function' && matchMedia(SMALL).matches);
function useSmallClips() {
  const [small, setSmall] = useState(saving);
  useEffect(() => {
    if (typeof matchMedia !== 'function') return;
    const query = matchMedia(SMALL);
    const changed = () => setSmall(saving());
    query.addEventListener('change', changed);
    return () => query.removeEventListener('change', changed);
  }, []);
  return small;
}

const timecode = (t: number) =>
  ['01', Math.floor(t / 60), Math.floor(t % 60), Math.floor((t % 1) * 24)]
    .map((n) => String(n).padStart(2, '0'))
    .join(':');

/** Play: the clip (or the picture) on its own, in a window over the page. */
function openScreening(item: SiteItem) {
  const name = item.title || 'Made on Scene.ai';
  return openDialog<null>(
    (close) => (
      <div className={s.screening}>
        <div className={s.screeningHead}>
          <b>{name}</b>
          <button type="button" className="icon-btn" aria-label="Close" onClick={() => close()}>
            ×
          </button>
        </div>
        {item.kind === 'video' ? (
          <Player src={item.src} poster={item.poster} name={name} />
        ) : (
          <img className={s.screeningPicture} src={item.src} alt={name} />
        )}
      </div>
    ),
    { className: s.screeningDialog, label: name },
  );
}

function Hero({ onLikeThis }: { onLikeThis: (prompt: string) => void }) {
  // what an admin uploaded for Home's hero (Site media), else the bundled films; any count up to the place's limit
  const items: HeroItem[] = usePlace('home-hero', HERO_DEFAULTS).slice(0, HERO_MOST);
  const small = useSmallClips();
  const [askedStill] = useState(systemStill);
  const calm = useCalm() || askedStill; // reduced motion: a still poster, nothing moves on by itself
  const [at, setAt] = useState(0);
  const [shown, setShown] = useState(''); // the item whose clip is playing over its poster
  const [time, setTime] = useState(0);
  const [inView, setInView] = useState(true);
  const frame = useRef<HTMLElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const index = items.length ? at % items.length : 0;
  const current = items[index] as HeroItem | undefined;
  const moving = !calm && items.length > 1 && inView;

  // the next one after ADVANCE_MS (or when its clip ends); not while scrolled away, never under calm motion
  useEffect(() => {
    if (!moving) return;
    const timer = setTimeout(() => setAt((i) => i + 1), ADVANCE_MS);
    return () => clearTimeout(timer);
  }, [moving, index]);
  useEffect(() => {
    const node = frame.current;
    if (!node) return;
    const seen = new IntersectionObserver(([entry]) => setInView(entry.isIntersecting), { threshold: 0.2 });
    seen.observe(node);
    return () => seen.disconnect();
  }, []);
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    if (inView) v.play().catch(() => {});
    else v.pause();
  }, [inView, current?.key]);

  const prompt = (current?.sentence || '').trim();
  return (
    <section ref={frame} className={s.hero} aria-labelledby="hero-title" data-testid="hero">
      <div className={s.film} aria-hidden="true">
        {items.map((item, i) => (
          <img
            key={item.key}
            className={cx(s.poster, i === index && s.on, item.kind === 'image' && !calm && s.drift)}
            src={item.poster}
            alt=""
            decoding="async"
            draggable={false}
            fetchPriority={i === index ? 'high' : 'low'}
          />
        ))}
        {current?.kind === 'video' && !calm && (
          <video
            key={current.key}
            ref={video}
            className={cx(s.video, shown === current.key && s.on)}
            src={(small && current.srcSmall) || current.src}
            poster={current.poster}
            muted
            autoPlay
            playsInline
            loop={items.length < 2}
            preload="auto"
            onPlaying={() => setShown(current.key)}
            onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
            onEnded={() => setAt((i) => i + 1)}
          />
        )}
      </div>
      <span className={s.letter} aria-hidden="true" />
      <span className={cx(s.letter, s.bottom)} aria-hidden="true" />
      <div className={s.shade} aria-hidden="true" />
      <div className={s.marks} aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
      </div>
      <p className={s.readout} aria-hidden="true">
        <span className={s.rec} />
        {`${timecode(calm || current?.kind !== 'video' ? 0 : time)} · ${READOUT[index % READOUT.length]}`}
      </p>
      <div className={s.text}>
        <span className={s.eyebrow}>{`Made on Scene.ai${current?.note ? ' · ' + current.note : ''}`}</span>
        <h1 id="hero-title">{current?.title || 'Made on Scene.ai'}</h1>
        {current?.label && <span className={s.meta}>{current.label}</span>}
        {current && (
          <div className={s.buttons}>
            <button type="button" className={s.play} onClick={() => void openScreening(current)}>
              <Icon name="play" />
              Play
            </button>
            {prompt && (
              <button type="button" className={s.like} onClick={() => onLikeThis(prompt)}>
                Make one like this
              </button>
            )}
          </div>
        )}
      </div>
      {items.length > 1 && (
        <div className={s.dots} role="group" aria-label="Films">
          {items.map((item, i) => (
            <button
              key={item.key}
              type="button"
              className={cx(s.dot, i === index && s.on)}
              aria-label={'Show ' + (item.title || 'film ' + (i + 1))}
              aria-current={i === index ? 'true' : undefined}
              onClick={() => setAt(i)}
            />
          ))}
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- the prompt bar

function Bar({
  org,
  prompt,
  setPrompt,
  box,
}: {
  org: Org;
  prompt: string;
  setPrompt: (words: string) => void;
  box: RefObject<HTMLTextAreaElement | null>;
}) {
  const [kind, setKind] = useState<Kind | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const film = useStartFilm(org.ref);
  return (
    <>
      <form
        className={s.bar}
        aria-label="Make a film"
        onSubmit={(e) => {
          e.preventDefault();
          void film.start(prompt, kind, files);
        }}
      >
        <textarea
          ref={box}
          className={s.prompt}
          aria-label="Prompt"
          data-keep-typed=""
          rows={1}
          maxLength={PROMPT_MAX}
          placeholder="Describe a shot, or a whole film for the agent…"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <div className={s.tools}>
          <KindButton kind={kind} setKind={setKind} />
          <input
            ref={picker}
            type="file"
            multiple
            hidden
            accept={ACCEPT}
            onChange={(e) => {
              const picked = [...(e.target.files ?? [])];
              setFiles((list) => [...list, ...picked].slice(0, 10));
              e.target.value = '';
            }}
          />
          <button
            type="button"
            className="icon-btn"
            title="Attach a script or reference"
            aria-label="Attach a script or reference"
            onClick={() => picker.current?.click()}
          >
            <Icon name="attachment" />
          </button>
          <ModeButton />
          <button className={'btn primary ' + s.make} type="submit" disabled={film.busy || !prompt.trim()}>
            {film.busy ? 'Starting…' : 'Make it'}
          </button>
        </div>
        {files.length > 0 && (
          <ul className={s.files} aria-label="Attached">
            {files.map((file, i) => (
              <li key={file.name + i}>
                <Icon name="attachment" />
                <span>{file.name}</span>
                <button
                  type="button"
                  aria-label={'Remove ' + file.name}
                  onClick={() => setFiles((list) => list.filter((_, j) => j !== i))}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>
      {film.error && (
        <p className={'error notice ' + s.error} role="alert">
          {film.error}
        </p>
      )}
    </>
  );
}

/** The kind of film (a studio skill each, kinds.ts): only what is picked here, never guessed from the words. */
function KindButton({ kind, setKind }: { kind: Kind | null; setKind: (k: Kind | null) => void }) {
  const button = useRef<HTMLButtonElement>(null);
  return (
    <button
      ref={button}
      type="button"
      className={cx(s.pill, kind && s.picked)}
      aria-haspopup="menu"
      aria-label={kind ? `Kind: ${kind.label}` : 'Kind of film'}
      onClick={() =>
        button.current &&
        popover(button.current, (close) => (
          <div className={s.menu}>
            {[null, ...KINDS].map((k) => (
              <button
                key={k?.id ?? 'any'}
                type="button"
                role="menuitemradio"
                aria-checked={(kind?.id ?? null) === (k?.id ?? null)}
                className={pop['pop-item'] + ' ' + s.menuRow}
                onClick={() => {
                  setKind(k);
                  close();
                }}
              >
                <span>
                  <b>{k ? k.label : 'Any'}</b>
                  <span>{k ? `The ${k.skill} skill` : 'The Director decides'}</span>
                </span>
                {(kind?.id ?? null) === (k?.id ?? null) && <Icon name="check" />}
              </button>
            ))}
          </div>
        ))
      }
    >
      {kind ? kind.label : 'Kind'}
      <Icon name="down" />
    </button>
  );
}

// ---------------------------------------------------------------- your projects

/** Task 33: in an organization where someone else made the first thing, this person may have no project to see yet:
 *  one quiet line and New project (a Viewer, who can't make one, is told how one comes). The older projects: nothing. */
export function NoProjects({ org }: { org: Org }) {
  const navigate = useNavigate();
  const viewer = isViewer(org);
  return (
    <section className={s.projects} aria-labelledby="projects-head" data-testid="home-no-projects">
      <div className={s.head}>
        <h2 id="projects-head">Your projects</h2>
      </div>
      <p className={s.none}>
        {viewer
          ? "No projects yet. You'll see a project here when someone adds you to it."
          : 'No projects yet. A project keeps the shots and the canvas of one piece of work together.'}
      </p>
      {!viewer && (
        <button
          className="btn small"
          onClick={() =>
            void projectDialog().then((made) => {
              if (made) void navigate(placePath('/project', made));
            })
          }
        >
          New project
        </button>
      )}
    </section>
  );
}

function Projects({ rows, org }: { rows: ProjectRow[]; org: Org | null }) {
  const { plans, jobs } = usePlansAndJobs();
  const states = projectStates(rows, plans, jobs, lastPlace());
  if (!states.length) return org ? <NoProjects org={org} /> : null;
  return (
    <section className={s.projects} aria-labelledby="projects-head">
      <div className={s.head}>
        <h2 id="projects-head">Your projects</h2>
        <span className={s.sub}>Pick up where you stopped</span>
        <Link className={s.more} to="/projects">
          All projects
        </Link>
      </div>
      <div className={s.strip}>
        {states.map(({ project, state }) => (
          <Link key={project.id} to={state.to} className={s.project} data-kind={state.kind}>
            <span className={s.cover}>
              {project.cover_id ? (
                <Still url={`/api/library/${project.cover_id}/file`} kind={project.cover_kind || 'image'} name="" />
              ) : (
                <EmptyCover name={project.name} />
              )}
            </span>
            <b>{project.name}</b>
            <span className={s.state}>{state.state}</span>
            {state.progress != null && (
              <span className={s.line} aria-hidden="true">
                <i style={{ width: `${Math.round(Math.max(0.03, Math.min(1, state.progress)) * 100)}%` }} />
              </span>
            )}
          </Link>
        ))}
      </div>
    </section>
  );
}

// The viewer: one made item large, in a screening room (the studio goes dark and the picture's own colours glow around
// it), with its prompt and details beside it and its buttons. Opened from a card, a frame or a take; it grows out of
// the picture that was pressed and goes back into it (fly.ts).

import { useEffect, useRef, useState } from 'react';
import { openPremiere } from './PremiereExport';
import { exportable, openExport } from './ExportFilm';
import { api } from '../api';
import { DialogHead, tell } from '../components/Dialog';
import { showOverlay } from '../components/OverlayHost';
import { Icon } from '../components/Icon/Icon';
import { popover, s as pop } from '../components/Popover';
import { Still } from '../components/Still';
import { flyFrom, pressedPicture, type Source } from './fly';
import { openVideoShare } from '../../studio/features/share/openVideoShare';
import { detailsOf, promptOf, promptSections, type Item } from './item';
import { useWholeItem } from './wholeItem';
import { StatePanel } from './StatePanel';
import { ReviewLine } from './ReviewLine';
import { KINDS } from './approval';
import { classesOf } from '../cx';
import css0 from '../components/Shared.module.css';
import css1 from '../components/Shared2.module.css';
import css2 from '../components/Shared3.module.css';
import css3 from '../components/Shared4.module.css';
import css4 from '../landing/Landing2.module.css';
import css5 from './Viewer.module.css';
import css6 from './Viewer2.module.css';
import css7 from '../../console/sections/overview/Overview.module.css';
import css8 from '../../studio/pages/guide/GuidePage.module.css';
const css = classesOf(css0, css1, css2, css3, css4, css5, css6, css7, css8);

export type ViewerAction = { label: string; danger?: boolean; run: (close: () => void) => void };

// The viewer has one main action (Task 26, F7): "Use this take" leads, else the item's next step. Download and Share are
// icons; these go into More, with the export for Premiere.
const IN_MORE = new Set(['Re-run', 'Reuse seed']);

/** The takes of the stack the item is on: oldest first, the id of the one in use, and how to put another in use. */
export type Takes = { items: Item[]; chosen: number; choose: (item: Item) => void };

export type ViewerOptions = Options;
type Options = {
  start?: number; // a video starts from this second (the chat card it was opened from had got there)
  onClosed?: () => void; // after it closed, however (the focus goes back to what opened it)
  base?: string;
  owner?: boolean;
  actions?: ViewerAction[];
  takes?: Takes | null;
  onChanged?: () => void; // the item was changed here (rated): the page shows it anew
};

/** Opens the viewer on `item`. base: where the files are served from. owner: say who made it (the admin console).
 *  actions: extra buttons, for the item opened. */
let viewing = false; // one viewer at a time: a quick second double click must not open another over the first

export function openViewer(item: Item, options: Options = {}) {
  // One left marked open with no viewer on the page (it went with the page, e.g. the browser's Back while it was
  // open) must not stop every double click after it.
  if (viewing && !document.querySelector('dialog[aria-label="Viewer"][open]')) viewing = false;
  if (viewing) return;
  viewing = true;
  const source = pressedPicture();
  const take = showOverlay(
    <Viewer
      item={item}
      source={source}
      onGone={() => {
        viewing = false;
        take();
        options.onClosed?.();
      }}
      {...options}
    />,
  );
}

function Viewer({
  item,
  source,
  onGone,
  base = '/api/library',
  owner = false,
  actions = [],
  takes = null,
  onChanged,
  start = 0,
}: Options & { item: Item; source: Source | null; onGone: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const mediaBox = useRef<HTMLDivElement>(null);
  const download = useRef<HTMLAnchorElement>(null);
  const trip = useRef<ReturnType<typeof flyFrom>>(null);
  const flyer = useRef<HTMLImageElement & HTMLCanvasElement>(null);
  const leaving = useRef(false);
  const [shown, setShown] = useState(item);
  const [chosen, setChosen] = useState(takes?.chosen ?? 0);
  const shownRef = useRef(shown);
  useEffect(() => {
    shownRef.current = shown;
  }, [shown]);
  useEffect(
    () => () => {
      viewing = false; // gone however it went, another may open
    },
    [],
  );

  // Esc, the close button and a click outside send the picture back to where it came from before the viewer closes
  // (when another take is shown, it just closes: the picture it came from is not that one).
  const leave = () => {
    if (leaving.current) return;
    leaving.current = true;
    const node = dialog.current;
    if (!node) return;
    if (shownRef.current !== item || !trip.current || !trip.current.back(() => node.close())) node.close();
  };

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (!node.open) {
      // Once: this runs again when onGone changes, and a second flight on the same flyer left it half way.
      node.showModal();
      // The viewer itself takes the focus, not its close button: the Enter that opened it must not close it again.
      node.tabIndex = -1;
      node.focus();
      if (source && mediaBox.current && flyer.current)
        trip.current = flyFrom(node, mediaBox.current, source, flyer.current);
    }
    node.addEventListener('close', onGone);
    return () => node.removeEventListener('close', onGone);
  }, [onGone, source]);

  // Made by and Made from, for the studio's own items (the console's viewer has its own Made by)
  const studio = base === '/api/library' && !owner;
  const [fetched, setFetched] = useState<{ id: number; about: About } | null>(null);
  const about = fetched?.id === shown.id ? fetched.about : null; // another take shows its own once it comes
  useEffect(() => {
    if (!studio) return;
    let live = true;
    const id = shown.id;
    api<About>(`/api/library/${id}/about`).then(
      (found) => live && setFetched({ id, about: found }),
      () => {}, // nothing more to show
    );
    return () => {
      live = false;
    };
  }, [studio, shown.id]);
  const openSource = (source: MadeFrom) => {
    if (source.table === 'asset') return void window.open(`/api/kit/${source.id}/file`, '_blank', 'noopener');
    api<Item>(`/api/library/${source.id}`).then(setShown, () => {});
  };

  const url = `${base}/${shown.id}/file`;
  const glow =
    shown.kind === 'audio' || shown.kind === 'model' ? '' : shown.kind === 'video' ? `${base}/${shown.id}/poster` : url;
  // a frame of the canvas is listed light (no prompt): the picture shows at once, the prompt and details when the
  // whole item comes (wholeItem.ts); every take, and Back, ask for their own
  const whole = useWholeItem(shown, base === '/api/library');
  const full = whole.item;
  const promptText = promptOf(full);
  // Task 63: the person's prompt and the final prompt the model received (an agent's work: the final prompt alone)
  const prompts = promptSections(full.settings, promptText);
  // A source opened from "Made from" is only looked at: the item's own buttons (Re-run, Use this take, the thumbs)
  // never act on it, and Back returns to the item.
  const ownTake = shown.id === item.id || !!takes?.items.some((t) => t.id === shown.id);
  const use = takes && ownTake && shown.id !== chosen;
  // the item's own actions: Re-run and Reuse seed go into More; the first of the others leads when there is no take
  // to choose, a dangerous one never does
  const own = shown === item ? actions : [];
  const buttons = [...own.filter((a) => !IN_MORE.has(a.label) && !a.danger), ...own.filter((a) => a.danger)];
  const closeViewer = () => dialog.current?.close();
  const more: { icon: 'download' | 'retry' | 'target'; label: string; run: () => void }[] = [
    ...(base === '/api/library' && !owner && shown.kind === 'video'
      ? [
          {
            icon: 'download' as const,
            label: 'Export for Adobe Premiere',
            run: () => openPremiere(shown.id, shown.name),
          },
        ]
      : []),
    ...(base === '/api/library' && !owner && exportable(full)
      ? [
          {
            icon: 'download' as const,
            label: 'Export (4K, MOV, GIF, frames…)',
            run: () => openExport(shown.id, shown.name),
          },
        ]
      : []),
    ...own
      .filter((a) => IN_MORE.has(a.label))
      .map((a) => ({
        icon: a.label === 'Re-run' ? ('retry' as const) : ('target' as const),
        label: a.label,
        run: () => a.run(closeViewer),
      })),
  ];

  return (
    <dialog
      ref={dialog}
      className={css('viewer')}
      aria-label="Viewer"
      onCancel={(e) => {
        e.preventDefault();
        leave();
      }}
      onClick={(e) => {
        // A click in the dark around the picture closes it, as a click outside a smaller dialog would.
        const target = e.target as HTMLElement;
        if (target === dialog.current || target === mediaBox.current) leave();
      }}
      onKeyDown={(e) => {
        const target = e.target as HTMLElement;
        if (e.repeat || e.metaKey || e.ctrlKey || e.altKey || target.closest('input, textarea, select')) return;
        if (e.key.toLowerCase() === 'd') {
          e.preventDefault();
          download.current?.click();
          return;
        }
        // ← and → go through the takes
        if (takes && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !target.closest('video, audio')) {
          const at = takes.items.findIndex((t) => t.id === shown.id);
          const next = takes.items[at + (e.key === 'ArrowRight' ? 1 : -1)];
          if (next) {
            e.preventDefault();
            setShown(next);
          }
        }
      }}
    >
      <div
        className={css('viewer-glow')}
        aria-hidden="true"
        style={{ ['--spill-image' as string]: glow ? `url("${glow}")` : 'none' }}
      />
      <div className={css('viewer-grid')}>
        <div ref={mediaBox} className={css('viewer-media' + (takes ? ' with-takes' : ''))}>
          <Media key={shown.id} item={shown} url={url} start={shown === item ? start : 0} />
          {takes && (
            <div className={css('viewer-takes')} role="listbox" aria-label="Takes">
              {takes.items.map((t, i) => (
                <button
                  key={t.id}
                  type="button"
                  role="option"
                  aria-selected={t.id === shown.id}
                  className={css(
                    'viewer-take' + (t.id === shown.id ? ' shown' : '') + (t.id === chosen ? ' chosen' : ''),
                  )}
                  title={t.id === chosen ? `Take ${i + 1}: in use` : `Take ${i + 1}`}
                  onClick={() => t.id !== shown.id && setShown(t)}
                >
                  <span className={css('viewer-take-pic')}>
                    <Still url={`${base}/${t.id}/file`} kind={t.kind} name={t.name} />
                  </span>
                  <span className={css('viewer-take-label')}>
                    {`Take ${i + 1}`}
                    {t.id === chosen && <b> · In use</b>}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
        <aside className={css('viewer-panel')}>
          <div className={css('viewer-title')}>
            <DialogHead title={shown.name} onClose={leave} />
          </div>
          <div className={css('viewer-scroll')}>
            {whole.pending && (
              <div className={css('viewer-section')} aria-busy="true" data-testid="viewer-prompt-loading">
                <h3>Prompt</h3>
                <p className={css('prose')}>…</p>
              </div>
            )}
            {whole.failed && (
              <div className={css('viewer-section')} role="status" data-testid="viewer-details-failed">
                <h3>Prompt</h3>
                <p className={css('prose')}>Could not load details. Close and open it again to try once more.</p>
              </div>
            )}
            {prompts.map((p) => (
              <div
                key={p.label}
                className={css('viewer-section')}
                data-testid={'viewer-' + p.label.replace(' ', '-').toLowerCase()}
              >
                <div className={css('label-row')}>
                  <h3>{p.label}</h3>
                  {p.text && <CopyButton text={p.text} />}
                </div>
                <p className={css('prose' + (p.note ? ' muted' : ''))}>{p.note || p.text}</p>
              </div>
            ))}
            {studio && ownTake && !!shown.project_id && KINDS.includes(shown.kind) && (
              <div className={css('viewer-section')}>
                <StatePanel item={shown} onChanged={onChanged} />
              </div>
            )}
            <div className={css('viewer-section')}>
              <h3>Details</h3>
              <dl className={css('facts')}>
                {detailsOf(full, { owner, madeBy: about?.made_by }).map(([k, v]) => (
                  <Fact key={k} label={k} value={v} />
                ))}
              </dl>
              {studio && <ReviewLine raw={full.review} />}
            </div>
            {about && about.made_from.length > 0 && (
              <div className={css('viewer-section')}>
                <h3>Made from</h3>
                <div className={css('viewer-sources')}>
                  {about.made_from.map((source) => (
                    <SourcePicture key={source.table + source.id} source={source} onOpen={() => openSource(source)} />
                  ))}
                </div>
              </div>
            )}
          </div>
          <div className={css('viewer-actions')}>
            {use && (
              <button
                className="btn primary"
                title="Put this take on top and go on with it"
                onClick={() => {
                  setChosen(shown.id);
                  takes.choose(shown);
                }}
              >
                Use this take
              </button>
            )}
            {buttons.map((a, i) => (
              <button
                key={a.label}
                className={'btn' + (a.danger ? ' danger' : !use && i === 0 ? ' primary' : '')}
                onClick={() => a.run(() => dialog.current?.close())}
              >
                {a.label}
              </button>
            ))}
            {!ownTake && (
              <button className="btn" type="button" onClick={() => setShown(item)}>
                {`Back to ${item.name}`}
              </button>
            )}
            <span className={css('viewer-tools')}>
              {base === '/api/library' && !owner && shown.workflow && ownTake && (
                <Thumbs key={shown.id} item={shown} onChanged={onChanged} />
              )}
              <a
                ref={download}
                className="icon-btn"
                href={url + '?download=true'}
                download={shown.filename}
                title="Download (D)"
                aria-label="Download"
              >
                <Icon name="download" />
              </a>
              {studio && shown.kind === 'video' && (
                <button
                  className="icon-btn"
                  type="button"
                  title="Share"
                  aria-label="Share"
                  onClick={() => openVideoShare(shown)}
                >
                  <Icon name="share" />
                </button>
              )}
              {more.length > 0 && (
                <button
                  className="icon-btn"
                  type="button"
                  title="More"
                  aria-label="More"
                  aria-haspopup="menu"
                  onClick={(e) =>
                    popover(e.currentTarget, (close) =>
                      more.map((row, i) => (
                        <button
                          key={row.label}
                          type="button"
                          role="menuitem"
                          autoFocus={i === 0}
                          className={pop['pop-item']}
                          onClick={() => {
                            close();
                            row.run();
                          }}
                        >
                          <Icon name={row.icon} />
                          <span className="grow">{row.label}</span>
                        </button>
                      )),
                    )
                  }
                >
                  <Icon name="more" />
                </button>
              )}
            </span>
          </div>
        </aside>
      </div>
      {source &&
        (item.kind === 'image' || item.kind === 'video') &&
        (source.pic instanceof HTMLImageElement ? (
          <img
            ref={flyer}
            className={css('viewer-flyer')}
            src={source.pic.currentSrc || source.pic.src}
            alt=""
            hidden
          />
        ) : (
          <canvas ref={flyer} className={css('viewer-flyer')} width={source.w} height={source.h} hidden />
        ))}
    </dialog>
  );
}

type MadeFrom = { table: 'item' | 'asset'; id: number; name: string; kind: string };
type About = { made_by: string; made_from: MadeFrom[]; uploaded: boolean };

/** A small picture of what the item was made from; one whose picture can't be had is left out, never shown broken. */
function SourcePicture({ source, onOpen }: { source: MadeFrom; onOpen: () => void }) {
  const [gone, setGone] = useState(false);
  if (gone) return null;
  const root = source.table === 'asset' ? '/api/kit/' : '/api/library/';
  const picture = source.kind === 'video' ? `${root}${source.id}/poster` : `${root}${source.id}/file`;
  return (
    <button
      type="button"
      className={css('viewer-source')}
      title={source.name}
      aria-label={`Open ${source.name}`}
      onClick={onOpen}
    >
      <img src={picture} alt="" loading="lazy" onError={() => setGone(true)} />
      <span>{source.name}</span>
    </button>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </>
  );
}

function Media({ item, url, start = 0 }: { item: Item; url: string; start?: number }) {
  if (item.kind === 'video') return <VideoMedia url={url} name={item.name} start={start} />;
  if (item.kind === 'audio') return <audio src={url} controls autoPlay />;
  if (item.kind === 'text') return <TextFile url={url} />;
  if (item.kind === 'model')
    return (
      <div className={css('viewer-missing')}>
        <p>A 3D model (.glb). Ask the agent for a product turntable or another 3D shot with it.</p>
        <p>
          <a href={url} download>
            Download the file
          </a>
        </p>
      </div>
    );
  return <img src={url} alt={item.name} />;
}

/** A video plays at once, with its controls. One the browser cannot play says so, with the file to open or keep,
 *  instead of a black box; one whose start was refused (autoplay) starts muted. */
function VideoMedia({ url, name, start = 0 }: { url: string; name: string; start?: number }) {
  const [failed, setFailed] = useState('');
  if (failed)
    return (
      <div className={css('viewer-missing')} role="alert">
        <p>{failed}</p>
        <p>
          <a href={url} target="_blank" rel="noopener">
            Open the file
          </a>
          {' · '}
          <a href={url + '?download=true'} download>
            Download
          </a>
        </p>
      </div>
    );
  return (
    <video
      src={url}
      controls
      autoPlay
      loop
      playsInline
      preload="auto"
      aria-label={name}
      onLoadedMetadata={(e) => {
        const video = e.currentTarget;
        if (start > 0 && start < (video.duration || Infinity)) video.currentTime = start; // where the card had got to
      }}
      onCanPlay={(e) => {
        const video = e.currentTarget;
        if (video.paused)
          video.play().catch(() => {
            video.muted = true; // the browser allows a muted start
            void video.play().catch(() => {});
          });
      }}
      onError={(e) => {
        const code = e.currentTarget.error?.code;
        void fetch(url, { headers: { Range: 'bytes=0-0' } })
          .then((r) =>
            setFailed(
              r.ok
                ? code === 4
                  ? 'This browser cannot play this video.'
                  : 'The video stopped loading.'
                : r.status === 404
                  ? 'The video file is missing from storage.'
                  : `The studio could not send the video (${r.status}).`,
            ),
          )
          .catch(() => setFailed('The studio could not be reached.'));
      }}
    />
  );
}

/** A text is shown as it is: its first 200,000 characters. */
function TextFile({ url }: { url: string }) {
  const [text, setText] = useState('Loading…');
  useEffect(() => {
    fetch(url)
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.statusText))))
      .then((words) => setText(words.length > 200000 ? words.slice(0, 200000) + '\n…' : words))
      .catch(() => setText('This text could not be loaded.'));
  }, [url]);
  return <pre className={css('viewer-text')}>{text}</pre>;
}

function CopyButton({ text }: { text: string }) {
  const [label, setLabel] = useState('Copy');
  return (
    <button
      className="btn small quiet"
      onClick={() => {
        navigator.clipboard.writeText(text).then(
          () => setLabel('Copied'),
          () => setLabel('Copy failed'),
        );
        setTimeout(() => setLabel('Copy'), 1500);
      }}
    >
      {label}
    </button>
  );
}

/** The user's thumbs on their own result: the agent reuses what they liked and never what they turned down. */
function Thumbs({ item, onChanged }: { item: Item; onChanged?: () => void }) {
  const [rating, setRating] = useState(item.rating || 0);
  const rate = async (value: number) => {
    const before = rating;
    const next = before === value ? 0 : value;
    setRating(next);
    try {
      await api('/api/library/' + item.id, { method: 'PUT', json: { rating: next } });
      onChanged?.();
    } catch (e) {
      setRating(before);
      await tell((e as Error).message);
    }
  };
  const choices: [number, 'thumbup' | 'thumbdown', string][] = [
    [1, 'thumbup', 'Good: the agent will reuse it'],
    [-1, 'thumbdown', 'Not good: the agent will not use it'],
  ];
  return (
    <span className={css('rate viewer-rate')}>
      {choices.map(([value, glyph, tip]) => (
        <button
          key={value}
          type="button"
          className={css('icon-btn' + (rating === value ? ' on' + (value < 0 ? ' bad' : '') : ''))}
          title={tip}
          aria-label={tip}
          aria-pressed={rating === value}
          onClick={() => void rate(value)}
        >
          <Icon name={glyph} />
        </button>
      ))}
    </span>
  );
}

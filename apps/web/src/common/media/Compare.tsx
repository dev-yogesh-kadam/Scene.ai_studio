// Compare (Task 57): two pictures or two videos side by side. Zoom (the wheel, + and -) and pan (drag) move both
// together; two videos play, pause and seek together on one timeline as long as the longer one, the shorter holding
// its last frame, with sound from one side at a time. Below, only the facts that differ: model, prompt, seed,
// resolution, credits. Either can be approved from here. On a narrow screen one is above the other.
//
// Keys: Space plays or pauses, ← and → go back and on a second (Shift: five), + and - zoom, 0 fits them again,
// S takes the sound from the other side, Esc closes.

import {
  useEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type WheelEvent as ReactWheelEvent,
} from 'react';
import { DialogHead, tell } from '../components/Dialog';
import { showOverlay } from '../components/OverlayHost';
import { shownCredits } from '../format';
import { choices, LABEL, setStates, stateOf } from './approval';
import { modelOf, promptOf, seedOf, type Item } from './item';
import s from './Compare.module.css';

export type Side = 0 | 1;
type View = { k: number; x: number; y: number };
const FIT: View = { k: 1, x: 0, y: 0 };
const MOST = 8;

/** The facts of the two that differ, [label, left, right]. */
export function differences(a: Item, b: Item): [string, string, string][] {
  const size = (i: Item) => (i.context?.width && i.context?.height ? `${i.context.width} × ${i.context.height}` : '');
  const facts: [string, (i: Item) => string][] = [
    ['Model', (i) => modelOf(i) || ''],
    ['Prompt', (i) => promptOf(i) || ''],
    ['Seed', (i) => (seedOf(i) != null ? String(seedOf(i)) : '')],
    ['Resolution', size],
    ['Credits', (i) => (i.cost != null ? shownCredits(i.cost) : '')],
  ];
  return facts
    .map(([label, of]): [string, string, string] => [label, of(a), of(b)])
    .filter(([, l, r]) => l !== r)
    .map(([label, l, r]) => [label, l || '—', r || '—']);
}

/** Where each video is at timeline second `t`: the shorter one holds at its end. */
export function timesAt(t: number, durations: [number, number]): [number, number] {
  const at = (d: number) => (Number.isFinite(d) && d > 0 ? Math.min(Math.max(0, t), d) : 0);
  return [at(durations[0]), at(durations[1])];
}

/** A sound of its own: the item's context says (audio: false is a silent video; a picture has none). */
export const hasSound = (item: Item) => item.kind === 'video' && item.context?.audio !== false;

/** The view zoomed by `factor` about the point (px, py) of a pane (its centre is 0, 0). */
export function zoomAt(view: View, factor: number, px = 0, py = 0): View {
  const k = Math.min(MOST, Math.max(1, view.k * factor));
  if (k === 1) return FIT;
  const r = k / view.k;
  return { k, x: px - (px - view.x) * r, y: py - (py - view.y) * r };
}

export function openCompare(pair: [Item, Item], options: { role?: string; onChanged?: () => void } = {}) {
  const take = showOverlay(<Compare pair={pair} {...options} onGone={() => take()} />);
}

export function Compare({
  pair,
  role,
  onChanged,
  onGone,
}: {
  pair: [Item, Item];
  role?: string;
  onChanged?: () => void;
  onGone: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const videos = useRef<(HTMLVideoElement | null)[]>([null, null]);
  const [view, setView] = useState<View>(FIT);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [lengths, setLengths] = useState<[number, number]>([
    Number(pair[0].context?.duration) || 0,
    Number(pair[1].context?.duration) || 0,
  ]);
  const sounds: [boolean, boolean] = [hasSound(pair[0]), hasSound(pair[1])];
  const [heard, setHeard] = useState<Side | null>(sounds[0] ? 0 : sounds[1] ? 1 : null);
  const [states, setStatesShown] = useState(pair.map(stateOf));
  const drag = useRef<{ x: number; y: number; view: View } | null>(null);
  const video = pair[0].kind === 'video';
  const total = Math.max(lengths[0], lengths[1]);
  const facts = differences(pair[0], pair[1]);

  useEffect(() => {
    const node = dialog.current;
    if (node && !node.open) {
      if (typeof node.showModal === 'function') node.showModal();
      else node.setAttribute('open', '');
      node.tabIndex = -1;
      node.focus();
    }
    const gone = () => onGone();
    node?.addEventListener('close', gone);
    return () => node?.removeEventListener('close', gone);
  }, [onGone]);

  // the sound comes from one side only
  useEffect(() => {
    videos.current.forEach((v, i) => {
      if (v) v.muted = heard !== i;
    });
  }, [heard]);

  /** Whether side i still has something to play at second t (a length not known yet: yes). */
  const ahead = (i: number, t: number) => !lengths[i] || t < lengths[i] - 0.05;
  const held = useRef(false); // the follower paused while the leader waits for its data
  const seek = (t: number) => {
    const to = Math.min(Math.max(0, t), total || 0);
    const at = timesAt(to, lengths);
    videos.current.forEach((v, i) => {
      if (!v) return;
      v.currentTime = at[i];
      // playing: a side that had ended and is now before its end plays again; one past its end holds its last frame
      if (playing) {
        if (ahead(i, at[i])) {
          if (v.paused) void v.play()?.catch(() => {});
        } else v.pause();
      }
    });
    setTime(to);
  };
  const play = (on: boolean) => {
    if (!video) return;
    if (on && total && time >= total - 0.05) seek(0); // from the start again
    videos.current.forEach((v, i) => {
      if (!v) return;
      if (on && (v.currentTime < (lengths[i] || Infinity) - 0.05 || !lengths[i])) void v.play()?.catch(() => {});
      else v.pause();
    });
    setPlaying(on);
  };
  // the longer one leads; the shorter follows while it can and then holds its last frame
  const lead: Side = lengths[1] > lengths[0] ? 1 : 0;
  const onTime = (i: Side) => {
    const v = videos.current[i];
    if (!v || i !== lead) return;
    setTime(v.currentTime);
    const other = videos.current[(1 - i) as Side];
    if (other) {
      const want = timesAt(v.currentTime, lengths)[1 - i];
      if (Math.abs(other.currentTime - want) > 0.15) other.currentTime = want;
    }
  };
  const onEnded = (i: Side) => {
    if (i === lead) setPlaying(false);
  };
  // the leader waits for its data: the follower waits too, and goes on with it
  const onWaiting = (i: Side) => {
    const other = videos.current[(1 - i) as Side];
    if (i !== lead || !playing || !other || other.paused) return;
    held.current = true;
    other.pause();
  };
  const onPlaying = (i: Side) => {
    const other = videos.current[(1 - i) as Side];
    if (i !== lead || !held.current || !other) return;
    held.current = false;
    if (playing && ahead(1 - i, other.currentTime)) void other.play()?.catch(() => {});
  };

  const zoom = (factor: number, px = 0, py = 0) => setView((v) => zoomAt(v, factor, px, py));
  const onWheel = (e: ReactWheelEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX - box.left - box.width / 2, e.clientY - box.top - box.height / 2);
  };
  const onDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || view.k === 1) return;
    drag.current = { x: e.clientX, y: e.clientY, view };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (d) setView({ ...d.view, x: d.view.x + e.clientX - d.x, y: d.view.y + e.clientY - d.y });
  };
  const onUp = () => {
    drag.current = null;
  };

  const approve = async (i: Side) => {
    // Done shows on its side; only a refusal is said (a box saying "Approved." over Compare blocked it until OK).
    const say = (text: string, error?: boolean) => void (error && tell(text));
    const done = await setStates([pair[i]], 'approved', { say });
    if (done) {
      setStatesShown((was) => was.map((st, j) => (j === i ? 'approved' : st === 'approved' ? 'draft' : st)));
      onChanged?.();
    }
  };
  const mayApprove = (i: Side) => choices(role, [pair[i]]).includes('approved');

  return (
    <dialog
      ref={dialog}
      className={s.compare}
      aria-label="Compare"
      onKeyDown={(e) => {
        const target = e.target as HTMLElement;
        if (e.metaKey || e.ctrlKey || e.altKey || target.closest('input, textarea, select')) return;
        const step = e.shiftKey ? 5 : 1;
        if (e.key === ' ' && video && !target.closest('button')) {
          e.preventDefault();
          play(!playing);
        } else if (e.key === 'ArrowLeft' && video) {
          e.preventDefault();
          seek(time - step);
        } else if (e.key === 'ArrowRight' && video) {
          e.preventDefault();
          seek(time + step);
        } else if (e.key === '+' || e.key === '=') {
          e.preventDefault();
          zoom(1.25);
        } else if (e.key === '-' || e.key === '_') {
          e.preventDefault();
          zoom(1 / 1.25);
        } else if (e.key === '0') {
          e.preventDefault();
          setView(FIT);
        } else if (e.key.toLowerCase() === 's' && sounds[0] && sounds[1]) {
          e.preventDefault();
          setHeard((h) => (h === 0 ? 1 : 0));
        }
      }}
    >
      <DialogHead title={`Compare ${pair[0].name} and ${pair[1].name}`} onClose={() => dialog.current?.close()} />
      <div className={s.panes} data-zoomed={view.k > 1 || undefined}>
        {pair.map((item, i) => (
          <figure key={item.id} className={s.pane}>
            <div
              className={s.stage}
              data-testid={`compare-stage-${i}`}
              onWheel={onWheel}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={onUp}
              onPointerCancel={onUp}
              onDoubleClick={() => setView(FIT)}
            >
              <div
                className={s.media}
                style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}
                data-view={`${view.k.toFixed(2)},${Math.round(view.x)},${Math.round(view.y)}`}
              >
                {video ? (
                  <video
                    ref={(node) => {
                      videos.current[i] = node;
                    }}
                    src={`/api/library/${item.id}/file`}
                    playsInline
                    preload="auto"
                    muted={heard !== i}
                    aria-label={item.name}
                    onLoadedMetadata={(e) => {
                      const d = e.currentTarget.duration;
                      if (Number.isFinite(d) && d > 0)
                        setLengths((was) => (i === 0 ? [d, was[1]] : [was[0], d]) as [number, number]);
                    }}
                    onTimeUpdate={() => onTime(i as Side)}
                    onEnded={() => onEnded(i as Side)}
                    onWaiting={() => onWaiting(i as Side)}
                    onPlaying={() => onPlaying(i as Side)}
                  />
                ) : (
                  <img src={`/api/library/${item.id}/file`} alt={item.name} draggable={false} />
                )}
              </div>
            </div>
            <figcaption className={s.caption}>
              <b>{item.name}</b>
              {states[i] !== 'draft' && <span className={s.state}>{LABEL[states[i]]}</span>}
              {video &&
                (sounds[i] ? (
                  <button
                    type="button"
                    className={'btn small' + (heard === i ? ' primary' : ' quiet')}
                    aria-pressed={heard === i}
                    title="Hear this side (S)"
                    onClick={() => setHeard(i as Side)}
                  >
                    {heard === i ? 'Sound on' : 'Hear this'}
                  </button>
                ) : (
                  <span className={s.quiet}>No sound</span>
                ))}
              {mayApprove(i as Side) && states[i] !== 'approved' && (
                <button type="button" className="btn small" onClick={() => void approve(i as Side)}>
                  Approve
                </button>
              )}
            </figcaption>
          </figure>
        ))}
      </div>
      {video && (
        <div className={s.transport}>
          <button
            type="button"
            className="btn small"
            aria-label={playing ? 'Pause both' : 'Play both'}
            title="Play or pause both (Space)"
            onClick={() => play(!playing)}
          >
            {playing ? 'Pause' : 'Play'}
          </button>
          <input
            type="range"
            aria-label="Where both are"
            min={0}
            max={total || 0}
            step={0.04}
            value={Math.min(time, total || 0)}
            onChange={(e) => seek(Number(e.currentTarget.value))}
          />
          <span className={s.quiet}>
            {`${time.toFixed(1)} s of ${total ? total.toFixed(1) : '?'} s`}
            {lengths[0] && lengths[1] && Math.abs(lengths[0] - lengths[1]) > 0.05
              ? ` · ${lengths[0].toFixed(1)} s and ${lengths[1].toFixed(1)} s`
              : ''}
          </span>
        </div>
      )}
      <div className={s.facts}>
        {facts.length ? (
          <table>
            <caption>What differs</caption>
            <tbody>
              {facts.map(([label, l, r]) => (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  <td>{l}</td>
                  <td>{r}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className={s.quiet}>Same model, prompt, seed, resolution and credits.</p>
        )}
        <p className={s.keys}>
          {video
            ? 'Space play · ← → seek · + − zoom · 0 fit · S sound · Esc close'
            : '+ − zoom · drag to pan · 0 fit · Esc close'}
        </p>
      </div>
    </dialog>
  );
}

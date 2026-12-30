// A frame on the canvas: a finished item at its spot, with its line of facts under it (the slate, with Share on a
// finished video), "+" to add it to the agent's message, its shot's badge and, on the take on top of a stack, the
// switch between takes. A NeuralCore entry that is a file of its own is a frame on its board too (FileFrame). A frame
// moved freely is drawn above the rows and boards and says which shot it is from. A clip or a sound plays when the
// pointer rests on its frame, and its play button pins it (MediaPlay, hover.ts).

import { memo, useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import { Still, posterVersion } from '../../../common/components/Still';
import { cx } from '../../../common/cx';
import { reducedMotion } from '../../../common/hooks/useAppearance';
import mt from '../../../common/components/MediaTile.module.css';
import { Spring } from '../../../common/motion/spring';
import type { Item } from '../../../common/media/item';
import { LABEL, stateOf } from '../../../common/media/approval';
import { STACK_SHOWN, shotNumber, take, type Key, type KitEntry, type Spot, type Stack } from './geometry';
import {
  REST,
  findSound,
  hover,
  knownSound,
  leave,
  mayHover,
  pin,
  pinnedHeard,
  playing,
  forget,
  sound,
  soundAllowed,
  stopHovered,
  subscribe,
  unload,
  unpin,
  type Player,
} from './hover';
import s from './Frame.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
import css1 from '../../features/agent/Composer.module.css';
import css2 from '../../features/agent/Markdown.module.css';
import css3 from '../../features/agent/Results.module.css';
const css = classesOf(css0, css1, css2, css3);

const LIFTED = 1_000_000; // a frame being dragged: above every other, free ones too

type Props = {
  item: Item;
  spot: Spot;
  at: { x: number; y: number }; // where it is drawn: its spot, or where it is being dragged
  boardName?: string;
  selected: boolean;
  lifted: boolean;
  spotlight: number; // changes each time the conversation points at it: the ring shows again
  glide: number; // changes after a drop: a frame that changed place slides there from where it was
  dropped: boolean; // one of the frames dropped: it lands with a little give
  onGrab: (e: ReactPointerEvent, id: Key) => void;
  onOpen: (item: Item) => void;
  onAttach: (item: Item) => void;
  onShare: (item: Item) => void;
  onPickTake: (stack: Stack, key: Key) => void;
  dim?: boolean; // the canvas's filter leaves it out (Task 57): drawn faint, never moved
};

/** After a drop, a frame that changed place slides from where it was to its new spot, so the eye can follow it. */
export function useGlide(at: { x: number; y: number }, glide: number, dropped: boolean) {
  const node = useRef<HTMLDivElement>(null);
  const was = useRef({ at, glide });
  useLayoutEffect(() => {
    const before = was.current;
    was.current = { at, glide };
    const dx = before.at.x - at.x;
    const dy = before.at.y - at.y;
    const el = node.current;
    if (!el || before.glide === glide || (!dx && !dy)) return;
    const spring = new Spring(
      1,
      (t) => {
        el.style.translate = t ? `${dx * t}px ${dy * t}px` : '';
      },
      0.002,
    ).to(0, { response: 0.35, damping: dropped ? 0.8 : 1 });
    return () => spring.stop();
  }, [at, glide, dropped]);
  return node;
}

export const Frame = memo(function Frame({
  item,
  spot,
  at,
  boardName,
  selected,
  lifted,
  spotlight,
  glide,
  dropped,
  onGrab,
  onOpen,
  onAttach,
  onShare,
  onPickTake,
  dim = false,
}: Props) {
  const node = useGlide(at, glide, dropped);
  const state = stateOf(item);
  const c = item.context ?? {};
  const n = shotNumber(item.settings);
  const depth = spot.depth ?? 0;
  const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
  return (
    <div
      ref={node}
      data-picture
      data-frame={item.id}
      className={cx(
        s.frame,
        selected && s.selected,
        lifted && s.lifted,
        depth > 0 && s['stack-behind'],
        depth > STACK_SHOWN && s['stack-buried'],
        spot.board && s['on-board'],
        dim && s.dimmed,
      )}
      data-state={state === 'draft' ? undefined : state}
      style={{
        left: at.x,
        top: at.y,
        zIndex: lifted
          ? LIFTED
          : spot.free
            ? spot.z
            : spot.stack && !spot.spread
              ? STACK_SHOWN + 1 - Math.min(depth, STACK_SHOWN)
              : undefined,
      }}
      title={depth ? `${item.name}: an earlier take. Click to put it on top.` : item.name}
      onPointerDown={(e) => onGrab(e, item.id)}
      onDoubleClick={() => onOpen(item)}
    >
      <div className={cx(s.shot, s.gate)} style={{ height: spot.h }}>
        <Still
          url={`/api/library/${item.id}/file`}
          kind={item.kind}
          name={item.name}
          width={item.context?.width}
          height={item.context?.height}
          version={posterVersion(item)}
        />
        {(item.kind === 'audio' || item.kind === 'video') && !depth ? (
          <MediaPlay
            url={`/api/library/${item.id}/${item.kind === 'video' && item.has_preview ? 'preview' : 'file'}`}
            name={item.name}
            video={item.kind === 'video'}
            hasSound={typeof c.audio === 'boolean' ? c.audio : undefined}
            onFirstPlay={item.kind === 'video' && !item.has_preview ? () => askPreview(item.id) : undefined}
          />
        ) : null}
      </div>
      <button
        type="button"
        className={cx(mt.over, mt.flat, s['frame-attach'])}
        data-attach
        title="Add to chat"
        aria-label={`Add ${item.name} to the chat`}
        onPointerDown={stop}
        onDoubleClick={stop}
        onClick={(e) => {
          e.stopPropagation();
          onAttach(item);
        }}
      >
        <Icon name="plus" />
      </button>
      {n ? (
        <span className={s['shot-badge']} title={`Shot ${n} of the story`}>
          {`Shot ${n}`}
        </span>
      ) : null}
      {state !== 'draft' ? (
        <span
          className={cx(s['state-mark'], s['state-' + state], !!n && s['state-below'])}
          title={
            LABEL[state] +
            (state === 'changes' && item.approval_note ? `: ${item.approval_note}` : '') +
            (state === 'approved' ? '. Locked: it can’t be deleted or moved until a Manager unlocks it.' : '') +
            (spot.approvedTakes
              ? ` Another take of this shot is approved too (its stack changed since): the latest approved counts. A Manager sets the other one back.`
              : '')
          }
        >
          {state === 'approved' && <Icon name="lock" />}
          {LABEL[state]}
          {spot.newer ? <i>{` · ${spot.newer} newer`}</i> : null}
          {spot.approvedTakes ? <i>{` · ${spot.approvedTakes} approved`}</i> : null}
        </span>
      ) : null}
      {!depth && !spot.spread && spot.stack && spot.stack.members.length > 1 ? (
        <TakeSwitch stack={spot.stack} id={item.id} onPick={onPickTake} />
      ) : null}
      {/* a new ring each time the conversation points at it, so it shows again when it is already there */}
      {spotlight ? <span key={spotlight} className={s.spotlight} aria-hidden="true" /> : null}
      <div className={s.slate} data-slate>
        {/* a take on Outputs carries no clip name: its shot is the row's name and its badge */}
        {/* moved freely, it no longer stands beside its shot's name: it says it */}
        <b>
          {spot.free && spot.name ? spot.name : spot.output ? '' : spot.board ? boardName || item.name : take(spot)}
        </b>
        <span>{c.width ? `${item.kind} · ${c.width}×${c.height}` : spot.output ? item.kind : item.name}</span>
        {/* a finished video's Share; a selected one has it in the bar under it instead, never both */}
        {item.kind === 'video' && !depth && !selected ? (
          <button
            type="button"
            className={s['slate-share']}
            title="Share"
            aria-label={`Share ${item.name}`}
            onPointerDown={stop}
            onDoubleClick={stop}
            onClick={(e) => {
              e.stopPropagation();
              onShare(item);
            }}
          >
            <Icon name="share" />
          </button>
        ) : null}
      </div>
    </div>
  );
});

/** Task 48: an older video played here for the first time has its small preview made (in the background, at most
 *  once a visit for each); until then, and while it is made, the original plays. Only hover and pin use the preview:
 *  the viewer, downloads, exports and the rest always have the original. */
const askedPreview = new Set<number>();
function askPreview(id: number) {
  if (askedPreview.has(id)) return;
  askedPreview.add(id);
  void api(`/api/library/${id}/preview`, { method: 'POST' }).catch(() => {}); // the original plays either way
}

/** Less motion: the calm Motion setting (Less, or Auto on such a computer), or the computer asking for it, read with
 *  any setting (as before the setting came back). */
const systemCalm = () =>
  reducedMotion() || (typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches);

/** Play / pause, a progress bar and (on a video with sound) the sound button on a sound's or a clip's frame, so it can
 *  be heard or watched without opening it. The pointer resting on the frame plays it (hover.ts): a clip silent and
 *  repeating (or with sound, when the person turned it on for this visit), a sound with sound; it stops when the
 *  pointer leaves (a sound fades out and goes on from there next time). The play button pins it: it goes on when the
 *  pointer leaves, with sound. Nothing loads before it plays; a clip shows its poster until it really plays. */
function MediaPlay({
  url,
  name,
  video,
  hasSound,
  onFirstPlay,
}: {
  url: string; // what plays: a clip's small preview when it has one (Task 48), else the file itself
  name: string;
  video: boolean;
  hasSound?: boolean; // the item's context says whether its clip has sound; unknown: found when it plays
  onFirstPlay?: () => void; // a clip with no preview yet: asks for one when it first plays
}) {
  const box = useRef<HTMLSpanElement>(null);
  const media = useRef<HTMLMediaElement | null>(null);
  const mode = useRef<'hover' | 'pin' | null>(null);
  const pending = useRef<'hover' | 'pin' | null>(null); // a start waiting for the clip's element to be there
  const [shown, setShown] = useState(false); // a clip's <video> is in the frame (after it first plays)
  const [live, setLive] = useState(false); // the clip is playing on screen (its poster hidden)
  const [on, setOn] = useState(false);
  const [muted, setMuted] = useState(true); // the clip, as it plays: silent or heard
  const [done, setDone] = useState(0); // how far it has played, 0 to 1
  const [blocked, setBlocked] = useState(false); // the browser refused the sound: "Click once to allow sound"
  const [found, setFound] = useState<boolean | undefined>(() => hasSound ?? knownSound(url));
  const withSound = hasSound ?? found;
  // Redrawn only when something it shows changes: a frame with a sound button for the sound choice, a frame that
  // asked for a click when the click comes.
  const [, redraw] = useState(0);
  useEffect(
    () => (video && withSound ? subscribe('sound', () => redraw((n) => n + 1)) : undefined),
    [video, withSound],
  );
  useEffect(() => (blocked ? subscribe('allowed', () => redraw((n) => n + 1)) : undefined), [blocked]);

  // While it plays, the bar follows it every frame (timeupdate alone moves it in jumps).
  useEffect(() => {
    const a = media.current;
    if (!on || !a) return;
    let raf = 0;
    const tick = () => {
      if (a.duration) setDone(a.currentTime / a.duration);
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [on]);

  const fade = useRef(0);
  const listen = useRef(0); // the moment after a clip starts, when its sound track is looked for
  const audible = () => {
    const a = media.current;
    return !!a && !a.paused && !a.muted && a.volume > 0;
  };
  /** A clip stopped (left, paused, ended, no longer pinned): its poster is back, its download stops (or it is kept
   *  ready, one of the last three). */
  const rest = (a: HTMLMediaElement) => {
    clearTimeout(listen.current);
    setLive(false);
    leave(a);
  };
  /** The hovered one stops: a clip goes back to its poster and its bar goes; a sound fades out in about 150 ms and
   *  pauses where it is. */
  const stopHover = () => {
    const a = media.current;
    if (!a || mode.current !== 'hover') return;
    mode.current = null;
    pending.current = null;
    setOn(false);
    if (video) {
      setDone(0);
      return rest(a);
    }
    cancelAnimationFrame(fade.current);
    const from = a.volume;
    const t0 = performance.now();
    const step = () => {
      const t = Math.min(1, (performance.now() - t0) / 150);
      a.volume = from * (1 - t);
      if (t < 1) fade.current = requestAnimationFrame(step);
      else a.pause();
    };
    step();
  };
  /** The pinned one pauses (another is pinned, the viewer opens): no longer pinned. */
  const pause = () => {
    const a = media.current;
    if (!a) return;
    unpin(a);
    mode.current = null;
    if (video) rest(a);
    else a.pause();
  };
  // what hover.ts knows of this frame's player: it calls through to this render's own stop and pause
  const acts = useRef({ stop: stopHover, pause });
  useLayoutEffect(() => {
    acts.current = { stop: stopHover, pause };
  });
  const [player] = useState<Player>(() => ({
    get el() {
      return media.current as HTMLMediaElement;
    },
    stop: () => acts.current.stop(),
    pause: () => acts.current.pause(),
    audible,
  }));
  // what the sound check needs, as it is now (not as it was when the clip was wired)
  const known = useRef(withSound);
  useLayoutEffect(() => {
    known.current = withSound;
  });

  const wire = (a: HTMLMediaElement) => {
    a.preload = 'none';
    a.addEventListener('play', () => setOn(true));
    a.addEventListener('playing', () => {
      setLive(true);
      if (!video || known.current !== undefined) return;
      // an item from before Studio kept it: is there a sound track? (looked at once it has played a moment)
      clearTimeout(listen.current);
      listen.current = window.setTimeout(() => {
        if (a.paused || !a.getAttribute('src') || known.current === true) return;
        const has = findSound(url, a);
        if (has !== null) setFound((was) => (was === true ? true : has));
      }, 600);
    });
    a.addEventListener('pause', () => setOn(false));
    a.addEventListener('volumechange', () => setMuted(a.muted));
    a.addEventListener('ended', () => {
      setOn(false);
      setDone(0);
      const was = mode.current;
      mode.current = null;
      if (was === 'pin') {
        unpin(a);
        if (video) rest(a);
      }
    });
    a.addEventListener('timeupdate', () => {
      if (a.duration) setDone(a.currentTime / a.duration);
    });
    media.current = a;
    setMuted(a.muted);
  };

  const begin = (how: 'hover' | 'pin') => {
    const a = media.current;
    if (!a) {
      pending.current = how;
      if (video) setShown(true);
      else {
        wire(new Audio());
        begin(how);
      }
      return;
    }
    cancelAnimationFrame(fade.current);
    if (!a.getAttribute('src')) {
      a.setAttribute('src', url); // loaded only now
      onFirstPlay?.();
    } else if (a.paused && a.getAttribute('src') !== url) a.setAttribute('src', url); // its preview came meanwhile
    if (how === 'hover') {
      if (!video && pinnedHeard()) return; // something pinned is heard: no second sound
      hover(player);
      a.loop = video;
      if (video) {
        a.muted = !sound.on() || pinnedHeard();
        a.currentTime = 0;
      } else a.volume = 1;
    } else {
      pin(player);
      a.loop = false;
      a.muted = false;
      a.volume = 1;
    }
    setMuted(a.muted);
    mode.current = how;
    void a.play().then(
      () => setBlocked(false),
      (e: unknown) => {
        setOn(false);
        if (mode.current === how) mode.current = null;
        if (how === 'pin') unpin(a);
        // the browser wants a click first: say so on the play button, no error
        if ((e as { name?: string })?.name === 'NotAllowedError') setBlocked(true);
      },
    );
  };
  // A clip's <video> mounts on the first play; what was asked starts as soon as it is there.
  const mountVideo = (el: HTMLVideoElement | null) => {
    if (!el || media.current === el) return;
    el.playsInline = true;
    wire(el);
    const how = pending.current;
    pending.current = null;
    if (how) begin(how);
  };

  // The pointer resting on the frame: it plays after a moment; leaving stops it. Only a mouse (a finger has no hover).
  // The moment starts at the pointer's own movement over the frame, never at a frame arriving under a still pointer
  // (a drop, a glide, new work). Wired once: a redraw never forgets that the pointer is inside.
  const starts = useRef(begin);
  useLayoutEffect(() => {
    starts.current = begin;
  });
  useEffect(() => {
    const frame = box.current?.closest<HTMLElement>('[data-picture]');
    if (!frame) return;
    let timer = 0;
    let inside = false;
    const may = () =>
      inside && mayHover() && !(video && systemCalm()) && !(!video && pinnedHeard()) && mode.current === null;
    const enter = (e: PointerEvent) => {
      if (e.pointerType === 'mouse') inside = true;
    };
    const move = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse' || mode.current) return;
      inside = true;
      clearTimeout(timer); // resting means not moving: the moment starts again
      timer = window.setTimeout(() => may() && starts.current('hover'), REST);
    };
    const out = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse') return;
      inside = false;
      clearTimeout(timer);
      if (mode.current === 'hover') {
        if (playing.hovered?.el === media.current) playing.hovered = null;
        acts.current.stop();
      }
    };
    frame.addEventListener('pointerenter', enter);
    frame.addEventListener('pointermove', move);
    frame.addEventListener('pointerleave', out);
    return () => {
      clearTimeout(timer);
      frame.removeEventListener('pointerenter', enter);
      frame.removeEventListener('pointermove', move);
      frame.removeEventListener('pointerleave', out);
    };
  }, [video]);

  useEffect(
    () => () => {
      cancelAnimationFrame(fade.current);
      clearTimeout(listen.current);
      const a = media.current;
      if (!a) return;
      if (playing.hovered?.el === a) playing.hovered = null;
      unpin(a);
      forget(a);
      unload(a);
    },
    [],
  );

  const toggle = () => {
    const a = media.current;
    if (a && mode.current === 'pin' && !a.paused) return pause();
    begin('pin'); // from where it is; a hovered one goes on, now pinned and heard
  };
  const seek = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    const a = media.current;
    if (!a || !a.duration) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const at = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    a.currentTime = at * a.duration;
    setDone(at);
  };
  // the sound button: what it says follows this clip while it plays, else the choice for this visit; it stands out
  // only while this clip is heard
  const heardNow = on ? !muted : sound.on();
  const toggleSound = () => {
    const turnOn = !heardNow;
    sound.set(turnOn);
    const a = media.current;
    if (!a || !on) return;
    if (turnOn) {
      // never two sounds: what else is heard stops
      if (playing.pinned && playing.pinned.el !== a && playing.pinned.audible()) playing.pinned.pause();
      if (playing.hovered && playing.hovered.el !== a && playing.hovered.audible()) stopHovered();
    }
    a.muted = !turnOn;
  };
  const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
  return (
    <span ref={box} className={s['frame-media']} data-media={video ? 'video' : 'audio'}>
      {video && shown ? (
        <video ref={mountVideo} className={cx(s['frame-video'], live && s.live)} preload="none" />
      ) : null}
      {on || done > 0 ? (
        <div
          className={cx(s['frame-progress'], video && withSound && s['after-sound'])}
          data-progress
          role="slider"
          aria-label={`Where ${name} is`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(done * 100)}
          title="Click to jump"
          onPointerDown={seek}
          onDoubleClick={stop}
        >
          <span style={{ width: `${done * 100}%` }} />
        </div>
      ) : null}
      <button
        type="button"
        className={cx(
          mt.over,
          mt.flat,
          s['frame-play'],
          on && s['frame-play-on'],
          blocked && !soundAllowed() && s.hint,
        )}
        data-play
        title={blocked && !soundAllowed() ? 'Click once to allow sound' : on ? 'Pause' : 'Play'}
        aria-label={on ? `Pause ${name}` : `Play ${name}`}
        aria-pressed={on}
        onPointerDown={stop}
        onDoubleClick={stop}
        onClick={(e) => {
          e.stopPropagation();
          toggle();
        }}
      >
        <Icon name={on ? 'pause' : 'play'} />
      </button>
      {video && withSound ? (
        <button
          type="button"
          className={cx(mt.over, mt.flat, s['frame-sound'], on && !muted && s['frame-sound-on'])}
          data-sound
          title={heardNow ? 'Turn sound off' : 'Turn sound on'}
          aria-label={heardNow ? `Turn sound off for ${name}` : `Turn sound on for ${name}`}
          aria-pressed={heardNow}
          onPointerDown={stop}
          onDoubleClick={stop}
          onClick={(e) => {
            e.stopPropagation();
            toggleSound();
          }}
        >
          <Icon name={heardNow ? 'volume' : 'mute'} />
        </button>
      ) : null}
    </span>
  );
}

/** "‹ 2 / 3 ›" on the take on top of a stack: the earlier take, which one this is, the later take. Takes count from
 *  the oldest, so the newest has the highest number. */
function TakeSwitch({ stack, id, onPick }: { stack: Stack; id: Key; onPick: (stack: Stack, key: Key) => void }) {
  const index = stack.members.indexOf(id); // members are newest first
  const total = stack.members.length;
  const button = (icon: 'back' | 'right', by: number, hint: string) => (
    <button
      type="button"
      className={s['stack-step']}
      title={hint}
      aria-label={hint}
      onPointerDown={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
      onClick={(e) => {
        e.stopPropagation();
        onPick(stack, stack.members[(index + by + total) % total]);
      }}
    >
      <Icon name={icon} />
    </button>
  );
  return (
    <div className={s['stack-switch']} role="group" aria-label="Takes of this shot">
      {button('back', 1, 'The earlier take')}
      <span>{`${total - index} / ${total}`}</span>
      {button('right', -1, 'The later take')}
    </div>
  );
}

type FileProps = {
  id: Key;
  entry: KitEntry;
  spot: Spot;
  at: { x: number; y: number };
  selected: boolean;
  lifted: boolean;
  glide: number;
  dropped: boolean;
  onGrab: (e: ReactPointerEvent, id: Key) => void;
};

/** A NeuralCore entry that is a file of its own (uploaded, or kept from a reference): a frame on its board, selected
 *  and moved as any frame. A double click opens the file. A picture shows itself; a clip, a sound or a script shows
 *  what it is. */
export const FileFrame = memo(function FileFrame({
  id,
  entry,
  spot,
  at,
  selected,
  lifted,
  glide,
  dropped,
  onGrab,
}: FileProps) {
  const node = useGlide(at, glide, dropped);
  const file = entry.url || `/api/kit/${entry.id}/file`; // its poster is /api/kit/<id>/poster (Still)
  return (
    <div
      ref={node}
      data-picture
      data-frame={id}
      className={cx(s.frame, s['on-board'], s['file-frame'], selected && s.selected, lifted && s.lifted)}
      style={{ left: at.x, top: at.y, zIndex: lifted ? LIFTED : spot.free ? spot.z : undefined }}
      title={`${entry.name} (NeuralCore)`}
      onPointerDown={(e) => onGrab(e, id)}
      onDoubleClick={() => window.open(entry.url, '_blank', 'noopener')}
    >
      <div className={cx(s.shot, s.gate)} style={{ height: spot.h }}>
        {entry.kind === 'image' || entry.kind === 'video' ? (
          <Still url={entry.kind === 'video' ? file : (entry.url ?? '')} kind={entry.kind} name={entry.name} />
        ) : (
          <div className={css('sound')}>
            <Icon name={entry.kind === 'video' ? 'video' : entry.kind === 'audio' ? 'audio' : 'book'} />
            <span>{entry.name}</span>
          </div>
        )}
        {entry.kind === 'video' || entry.kind === 'audio' ? (
          <MediaPlay url={file} name={entry.name} video={entry.kind === 'video'} />
        ) : null}
      </div>
      <div className={s.slate}>
        <b>{entry.name}</b>
        <span>{entry.type || ''}</span>
      </div>
    </div>
  );
});

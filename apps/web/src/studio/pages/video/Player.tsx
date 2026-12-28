// The shared video's player (/v/<id>): the video, and under it play and pause, a timeline that can be dragged, the time
// and length, volume and mute, speed and full screen. Space plays and pauses and the arrow keys move 5 seconds, from
// anywhere on the page but a field. Nothing starts by itself. It says when it is loading, when the browser can't play
// the file and when the file is missing. The public link's page has the same controls, made without React
// (backend/scene/share_page/player.js).

import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent } from 'react';
import { Icon } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import { Spinner } from '../../../common/components/States';
import s from './Player.module.css';

const SPEEDS = [0.5, 1, 1.25, 1.5, 2];
const STEP = 5; // seconds an arrow key moves

export const clock = (seconds: number) => {
  const whole = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
};

/** Whether a key press is the player's to take: not typed into a field or a menu, not in a dialog, and not Space on a
 *  button or a link (Space presses that one); the timeline's arrow keys are its own. */
function forPlayer(e: KeyboardEvent, player: HTMLElement | null) {
  const t = e.target as HTMLElement | null;
  if (e.metaKey || e.ctrlKey || e.altKey || !t || !t.closest) return false;
  if (t.closest('input, textarea, select, [contenteditable], dialog')) return false;
  if (e.key === ' ' && t.closest('button, a, summary')) return false;
  if (e.key === ' ' || e.key === 'k') return true;
  if (t.getAttribute('role') === 'slider') return false;
  // the arrow keys seek only from the page itself or inside the player; anywhere else they scroll
  return t === document.body || t === document.documentElement || !!player?.contains(t);
}

export function Player({
  src,
  poster,
  name,
  audio = false,
  portrait = false,
  recheck,
}: {
  src: string;
  poster?: string;
  name: string;
  audio?: boolean;
  portrait?: boolean;
  recheck?: () => void; // the file answered 404: ask the page whether the person may still watch
}) {
  const box = useRef<HTMLDivElement>(null);
  const whole = useRef<HTMLDivElement>(null); // the picture and its controls: what full screen shows
  const [full, setFull] = useState(false);
  useEffect(() => {
    const changed = () => setFull(!!whole.current && document.fullscreenElement === whole.current);
    document.addEventListener('fullscreenchange', changed);
    return () => document.removeEventListener('fullscreenchange', changed);
  }, []);
  const media = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [length, setLength] = useState(0);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState('');
  const [tall, setTall] = useState(portrait);
  const [dragging, setDragging] = useState(false);
  const canFull = !audio && typeof document !== 'undefined' && document.fullscreenEnabled;

  const toggle = () => {
    const m = media.current;
    if (!m || failed) return;
    if (m.paused) void m.play().catch(() => setPlaying(false));
    else m.pause();
  };
  const seekTo = (at: number) => {
    const m = media.current;
    if (!m || !Number.isFinite(m.duration)) return;
    m.currentTime = Math.min(m.duration, Math.max(0, at));
    setTime(m.currentTime);
  };
  const jump = (by: number) => seekTo((media.current?.currentTime ?? 0) + by);

  // Space and the arrow keys, from anywhere on the page (the keys of the timeline itself are its own)
  const keys = useRef({ toggle, jump });
  useEffect(() => {
    keys.current = { toggle, jump };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!forPlayer(e, whole.current)) return;
      if (e.key === ' ' || e.key === 'k') {
        e.preventDefault();
        keys.current.toggle();
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        keys.current.jump(e.key === 'ArrowLeft' ? -STEP : STEP);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const fail = (code: number | undefined) => {
    setLoading(false);
    void fetch(src, { headers: { Range: 'bytes=0-0' } })
      .then((r) =>
        setFailed(
          r.ok
            ? code === 4
              ? "This browser can't play this video."
              : 'The video stopped loading. Try again.'
            : r.status === 404
              ? 'The video file is missing.'
              : `The studio couldn't send the video (${r.status}).`,
        ),
      )
      .then(() => recheck?.())
      .catch(() => setFailed("The studio couldn't be reached."));
  };

  const fromPointer = (e: PointerEvent<HTMLDivElement>) => {
    const bar = e.currentTarget.getBoundingClientRect();
    return (Math.min(1, Math.max(0, (e.clientX - bar.left) / bar.width)) || 0) * length;
  };
  const timelineKey = (e: ReactKeyboardEvent) => {
    const by = { ArrowLeft: -STEP, ArrowDown: -STEP, ArrowRight: STEP, ArrowUp: STEP }[e.key];
    if (by) {
      e.preventDefault();
      jump(by);
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      seekTo(e.key === 'Home' ? 0 : length);
    }
  };
  const done = length ? Math.min(1, time / length) : 0;
  const mediaProps = {
    ref: media,
    src,
    preload: 'metadata' as const,
    'aria-label': name,
    onLoadedMetadata: () => {
      const m = media.current;
      if (!m) return;
      setLength(m.duration || 0);
      setLoading(false);
      if (!audio && m.videoHeight > m.videoWidth) setTall(true);
    },
    onTimeUpdate: () => !dragging && setTime(media.current?.currentTime ?? 0),
    onPlay: () => setPlaying(true),
    onPause: () => setPlaying(false),
    onEnded: () => setPlaying(false),
    onWaiting: () => setLoading(true),
    onCanPlay: () => setLoading(false),
    onPlaying: () => setLoading(false),
    onVolumeChange: () => {
      setMuted(!!media.current?.muted);
      setVolume(media.current?.volume ?? 1);
    },
    onError: () => fail(media.current?.error?.code),
  };

  return (
    <div ref={whole} className={s.player}>
      <div
        ref={box}
        className={cx(s.stage, audio && s.audio, tall && s.portrait, loading && !failed && s.loading)}
        aria-busy={loading && !failed}
      >
        {audio ? <audio {...mediaProps} /> : <video {...mediaProps} poster={poster} playsInline onClick={toggle} />}
        {!audio && !playing && !failed && !loading && (
          <button type="button" className={s.big} aria-label={`Play ${name}`} onClick={toggle}>
            <Icon name="play" />
          </button>
        )}
        {loading && !failed && <Spinner size={30} className={s.spin} />}
        {failed && (
          <div className={s.failed} role="alert">
            <p>{failed}</p>
          </div>
        )}
      </div>
      <div className={s.bar} role="group" aria-label="Player">
        <button
          type="button"
          className={s.btn}
          aria-label={playing ? 'Pause' : 'Play'}
          title={playing ? 'Pause (Space)' : 'Play (Space)'}
          onClick={toggle}
          disabled={!!failed}
        >
          <Icon name={playing ? 'pause' : 'play'} />
        </button>
        <span className={s.time} aria-label="Time">
          {clock(time)}
        </span>
        <div
          className={cx(s.timeline, dragging && s.dragging)}
          role="slider"
          tabIndex={failed ? -1 : 0}
          aria-label="Timeline"
          aria-valuemin={0}
          aria-valuemax={Math.round(length)}
          aria-valuenow={Math.round(time)}
          aria-valuetext={`${clock(time)} of ${clock(length)}`}
          onKeyDown={timelineKey}
          onPointerDown={(e) => {
            if (!length) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            setDragging(true);
            setTime(fromPointer(e));
          }}
          onPointerMove={(e) => dragging && setTime(fromPointer(e))}
          onPointerUp={(e) => {
            if (!dragging) return;
            setDragging(false);
            seekTo(fromPointer(e));
          }}
          onPointerCancel={() => setDragging(false)}
        >
          <span className={s.track}>
            <span className={s.done} style={{ width: `${done * 100}%` }} />
          </span>
          <span className={s.knob} style={{ left: `${done * 100}%` }} />
        </div>
        <span className={s.time} aria-label="Length">
          {clock(length)}
        </span>
        <button
          type="button"
          className={s.btn}
          aria-label={muted || volume === 0 ? 'Unmute' : 'Mute'}
          title={muted || volume === 0 ? 'Unmute' : 'Mute'}
          onClick={() => {
            const m = media.current;
            if (!m) return;
            m.muted = !m.muted;
            if (!m.muted && m.volume === 0) m.volume = 1;
          }}
        >
          <Icon name={muted || volume === 0 ? 'mute' : 'volume'} />
        </button>
        <input
          className={s.volume}
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={muted ? 0 : volume}
          aria-label="Volume"
          onChange={(e) => {
            const m = media.current;
            if (!m) return;
            m.volume = Number(e.target.value);
            m.muted = m.volume === 0;
          }}
        />
        <select
          className={s.speed}
          aria-label="Speed"
          value={speed}
          onChange={(e) => {
            const next = Number(e.target.value);
            setSpeed(next);
            if (media.current) media.current.playbackRate = next;
          }}
        >
          {SPEEDS.map((rate) => (
            <option key={rate} value={rate}>{`${rate}×`}</option>
          ))}
        </select>
        {canFull && (
          <button
            type="button"
            className={s.btn}
            aria-label={full ? 'Exit full screen' : 'Full screen'}
            title={full ? 'Exit full screen' : 'Full screen'}
            onClick={() => {
              if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
              else void whole.current?.requestFullscreen().catch(() => {});
            }}
          >
            <Icon name={full ? 'shrink' : 'expand'} />
          </button>
        )}
      </div>
    </div>
  );
}

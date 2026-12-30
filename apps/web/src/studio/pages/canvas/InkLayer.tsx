// Texts and drawings on the canvas (ink.ts), drawn over the frames in canvas units: every stroke in one SVG layer
// (a thousand strokes pan as smoothly as none: the layer moves with the world, nothing is drawn again), the texts as
// text (never as HTML), the box a text is typed in, the bar of a selected text and the width handle; and the brush's
// bar beside the tools. What the pointer does with them (select, drag, draw, erase) is the board's (Board.tsx).

import { memo, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { Icon } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import { track, type Camera } from './camera';
import type { Tool } from './tools';
import type { Key } from './geometry';
import {
  COLOR_NAMES,
  COLORS,
  FONTS,
  MAX_SIZE,
  MAX_TEXT,
  MIN_SIZE,
  WIDTH_NAMES,
  WIDTHS,
  clampSize,
  inkKey,
  isInk,
  MAX_WIDTH,
  pathOf,
  strokeBox,
  type InkMark,
  type StrokeMark,
  type TextMark,
} from './ink';
import s from './InkLayer.module.css';

/** The canvas's own line icons for the tools this file adds (drawn as the studio's Icon is). */
export function InkIcon({ name }: { name: 'brush' | 'text' | 'eraser' | 'left' | 'center' | 'right' }) {
  const d = {
    brush: 'M4 20c3 0 4.5-1.2 4.5-3.4 0-1.2 1-2.1 2.1-2.1l8.9-8.9a1.6 1.6 0 0 0-2.3-2.3l-8.9 8.9c-1.1 0-2.1 1-2.1 2.1',
    text: 'M5 6V4.5h14V6M12 4.5v15M9 19.5h6',
    eraser:
      'M8.5 19.5h11M4.6 14.6l9-9a2 2 0 0 1 2.8 0l3 3a2 2 0 0 1 0 2.8l-8.4 8.4H8.4l-3.8-3.8a1 1 0 0 1 0-1.4zM9 10l5 5',
    left: 'M4 6h16M4 10h10M4 14h16M4 18h10',
    center: 'M4 6h16M7 10h10M4 14h16M7 18h10',
    right: 'M4 6h16M10 10h10M4 14h16M10 18h10',
  }[name];
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="icon"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}

export type Live = { points: number[]; color: string; width: number } | null;
type Shift = { ids: Key[]; ddx: number; ddy: number } | null;

type Props = {
  ink: Record<string, InkMark>;
  selected: Set<Key>;
  shift: Shift; // a drag going on: these marks drawn moved
  live: Live; // the stroke being drawn
  erasing: Set<string>; // strokes the eraser has gone over (gone when it is let go)
  editing: { id: string; fresh?: TextMark } | null;
  readOnly: boolean;
  tool: Tool; // a text's bar and width handle are Move's only
  camera: Camera; // to keep a text's bar on the screen
  onGrab: (e: ReactPointerEvent, key: Key) => void;
  onEdit: (id: string | null) => void;
  onChange: (id: string, mark: InkMark | null) => void;
};

const fontClass = (font: string) => s['font-' + font] || s['font-archivo'];

function textStyle(t: TextMark, x: number, y: number) {
  return {
    left: x,
    top: y,
    width: t.w ? t.w : undefined,
    fontSize: t.size,
    color: t.color,
    fontWeight: t.bold ? 700 : 400,
    fontStyle: t.italic ? 'italic' : undefined,
    textDecoration: t.underline ? 'underline' : undefined,
    textAlign: t.align ?? 'left',
  } as const;
}

/** Every kept stroke, in one SVG layer: drawn again only when the strokes change, some are being erased or dragged,
 *  never while a new one is drawn or the board pans. */
const Strokes = memo(function Strokes({
  strokes,
  erasing,
  shift,
  onGrab,
}: {
  strokes: [string, StrokeMark][];
  erasing: Set<string>;
  shift: Shift;
  onGrab: (e: ReactPointerEvent, key: Key) => void;
}) {
  if (!strokes.length) return null;
  return (
    <svg className={cx(s.strokes, s.kept)} width="1" height="1" aria-hidden="true">
      {strokes.map(([id, mark]) => {
        if (erasing.has(id)) return null;
        const moved = shift && shift.ids.includes(inkKey(id));
        return (
          <path
            key={id}
            d={pathOf(mark.points)}
            className={s.hit}
            data-ink={id}
            transform={moved ? `translate(${shift.ddx} ${shift.ddy})` : undefined}
            fill="none"
            stroke={mark.color}
            strokeWidth={mark.width}
            strokeLinecap="round"
            strokeLinejoin="round"
            onPointerDown={(e) => onGrab(e, inkKey(id))}
          />
        );
      })}
    </svg>
  );
});

export const InkLayer = memo(function InkLayer({
  ink,
  selected,
  shift,
  live,
  erasing,
  editing,
  readOnly,
  tool,
  camera,
  onGrab,
  onEdit,
  onChange,
}: Props) {
  const entries = useMemo(() => Object.entries(ink).sort(([a, ma], [b, mb]) => ma.z - mb.z || (a < b ? -1 : 1)), [ink]);
  const strokes = useMemo(() => entries.filter((e): e is [string, StrokeMark] => e[1].type === 'stroke'), [entries]);
  const texts = entries.filter((e): e is [string, TextMark] => e[1].type === 'text');
  // a drag of frames alone moves no mark: the strokes are not drawn again for it
  const inkShift = useMemo(() => (shift && shift.ids.some(isInk) ? shift : null), [shift]);
  const at = (id: string) =>
    inkShift && inkShift.ids.includes(inkKey(id)) ? { dx: inkShift.ddx, dy: inkShift.ddy } : null;
  const chosen = entries.filter(([id]) => selected.has(inkKey(id)));
  const one = chosen.length === 1 && !shift && !readOnly && tool === 'move' ? chosen[0] : null;
  return (
    <div className={s.ink}>
      <Strokes strokes={strokes} erasing={erasing} shift={inkShift} onGrab={onGrab} />
      {live ? (
        <svg className={s.strokes} width="1" height="1" aria-hidden="true">
          <path
            d={pathOf(live.points)}
            fill="none"
            stroke={live.color}
            strokeWidth={live.width}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      ) : null}
      {chosen
        .filter(([, mark]) => mark.type === 'stroke')
        .map(([id, mark]) => {
          const box = strokeBox(mark as StrokeMark);
          const moved = at(id);
          return (
            <i
              key={'box:' + id}
              className={s['stroke-box']}
              style={{ left: box.x + (moved?.dx ?? 0), top: box.y + (moved?.dy ?? 0), width: box.w, height: box.h }}
            />
          );
        })}
      {texts.map(([id, mark]) => {
        const moved = at(id);
        return (
          <div
            key={id}
            data-ink={id}
            className={cx(
              s.text,
              fontClass(mark.font),
              mark.w > 0 && s.wraps,
              selected.has(inkKey(id)) && s.selected,
              editing?.id === id && s.hidden,
            )}
            style={textStyle(mark, mark.x + (moved?.dx ?? 0), mark.y + (moved?.dy ?? 0))}
            onPointerDown={(e) => onGrab(e, inkKey(id))}
            onDoubleClick={() => !readOnly && onEdit(id)}
          >
            {mark.text}
          </div>
        );
      })}
      {editing ? (
        <TextEditor
          key={editing.id}
          mark={editing.fresh ?? (ink[editing.id] as TextMark | undefined)}
          onDone={(text) => {
            const mark = editing.fresh ?? (ink[editing.id] as TextMark | undefined);
            onEdit(null);
            if (!mark) return;
            if (!text.trim()) return onChange(editing.id, null); // an empty text goes
            if (text !== mark.text || editing.fresh) onChange(editing.id, { ...mark, text });
          }}
        />
      ) : null}
      {one && one[1].type === 'text' && editing?.id !== one[0] ? (
        <TextTools id={one[0]} mark={one[1]} camera={camera} onChange={onChange} />
      ) : null}
    </div>
  );
});

/** The box a text is typed in, over its place: Esc or a click elsewhere ends it. Pasted words come in plain; Ctrl+Z
 *  there is the browser's own. */
function TextEditor({ mark, onDone }: { mark: TextMark | undefined; onDone: (text: string) => void }) {
  const [draft, setDraft] = useState(mark?.text ?? '');
  const done = useRef(false);
  const box = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    el.setSelectionRange(el.value.length, el.value.length);
  }, []);
  if (!mark) return null;
  const end = () => {
    if (done.current) return;
    done.current = true;
    onDone(draft);
  };
  return (
    <div
      className={cx(s.editor, fontClass(mark.font))}
      style={textStyle(mark, mark.x, mark.y)}
      onPointerDown={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
    >
      {/* the words again, unseen: they give the box its size, so it grows as it is typed */}
      <div className={cx(s.text, mark.w > 0 && s.wraps)} aria-hidden="true">
        {draft + '​'}
      </div>
      <textarea
        ref={box}
        aria-label="Text on the canvas"
        data-keep-typed=""
        value={draft}
        maxLength={MAX_TEXT}
        spellCheck={false}
        style={{ whiteSpace: mark.w > 0 ? 'pre-wrap' : 'pre' }}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={end}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault();
            end();
          }
        }}
      />
    </div>
  );
}

/** A selected text's bar, above it: colour, font, size (−, the number, +), bold, italic, underline, alignment, delete;
 *  and the handle at its right that sets the width it wraps at. */
function TextTools({
  id,
  mark,
  camera,
  onChange,
}: {
  id: string;
  mark: TextMark;
  camera: Camera;
  onChange: (id: string, mark: InkMark | null) => void;
}) {
  const bar = useRef<HTMLDivElement>(null);
  const colour = useRef<HTMLInputElement>(null);
  const latest = useRef({ mark, onChange });
  useLayoutEffect(() => {
    latest.current = { mark, onChange };
  });
  // The colour is taken when the picker is closed (its "change"), not at every step of the picker: one change to undo.
  useLayoutEffect(() => {
    const input = colour.current;
    if (!input) return;
    const pick = () => {
      const { mark: now, onChange: change } = latest.current;
      const value = input.value.toLowerCase();
      if (value !== now.color) change(id, { ...now, color: value });
    };
    input.addEventListener('change', pick);
    return () => input.removeEventListener('change', pick);
  }, [id]);
  // Kept on the screen: above the text, or below it when there is no room, and slid
  // in from the edges, clear of the tools on the left and the panel on the right. Placed again as the board moves.
  useLayoutEffect(() => {
    const node = bar.current;
    if (!node) return;
    const place = () => {
      node.style.translate = '';
      const stage = camera.rect();
      const r = node.getBoundingClientRect();
      const words = document.querySelector(`[data-ink="${CSS.escape(id)}"]`)?.getBoundingClientRect();
      const k = camera.cam.k || 1;
      let dx = 0;
      let dy = 0;
      const left = stage.left + 76;
      const right = stage.right - camera.covered - 8;
      if (r.right > right) dx = right - r.right;
      if (r.left + dx < left) dx = left - r.left;
      if (r.top < stage.top + 60 && words) dy = words.bottom + 10 - r.top; // no room above: below the text
      if (r.bottom + dy > stage.bottom - 64) dy = stage.bottom - 64 - r.bottom;
      if (r.top + dy < stage.top + 60) dy = stage.top + 60 - r.top;
      if (dx || dy) node.style.translate = `${dx / k}px ${dy / k}px`;
    };
    place();
    return camera.subscribe(place);
  });
  const [typed, setTyped] = useState<string | null>(null); // the size being typed, until Enter or leaving the box
  const size = typed ?? String(mark.size);
  const [width, setWidth] = useState<number | null>(null); // while the handle is dragged
  const set = (change: Partial<TextMark>) => onChange(id, { ...mark, ...change });
  const sizeTo = (n: number) => {
    setTyped(null);
    set({ size: clampSize(n) });
  };
  const text = document.querySelector<HTMLElement>(`[data-ink="${CSS.escape(id)}"]`);
  const shown = width ?? (mark.w || text?.offsetWidth || 0);
  const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
  const toggle = (name: 'bold' | 'italic' | 'underline', label: string, letter: string, style: object) => (
    <button
      type="button"
      className={s['bar-btn']}
      aria-label={label}
      title={label}
      aria-pressed={!!mark[name]}
      style={style}
      onClick={() => set({ [name]: !mark[name] })}
    >
      {letter}
    </button>
  );
  const grabWidth = (e: ReactPointerEvent) => {
    e.stopPropagation();
    e.preventDefault();
    const from = e.clientX;
    const start = shown;
    // the zoom: how wide the text is on the screen against its width in canvas units
    const k = text && text.offsetWidth ? text.getBoundingClientRect().width / text.offsetWidth : 1;
    let now = start;
    track(
      (ev) => {
        now = Math.min(MAX_WIDTH, Math.max(40, Math.round(start + (ev.clientX - from) / (k || 1))));
        setWidth(now);
      },
      () => {
        setWidth(null);
        if (now !== start) set({ w: now });
      },
    );
  };
  return (
    <>
      <div
        ref={bar}
        className={cx('float', s['text-bar'])}
        role="toolbar"
        aria-label="Text"
        style={{ left: mark.x, bottom: `calc(${-mark.y}px + 10px * var(--inv, 1))` }}
        onPointerDown={stop}
        onDoubleClick={stop}
      >
        <label className={s['bar-color']} title="Colour">
          <input
            ref={colour}
            key={mark.color}
            type="color"
            aria-label="Colour"
            defaultValue={mark.color}
            style={{ width: 24, height: 24, padding: 0, border: 0, background: 'none' }}
          />
        </label>
        <select
          className={s['bar-select']}
          aria-label="Font"
          value={mark.font}
          onChange={(e) => set({ font: e.target.value })}
        >
          {FONTS.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
        <span className={s['bar-sep']} />
        <button
          type="button"
          className={s['bar-btn']}
          aria-label="Smaller"
          title="Smaller"
          disabled={mark.size <= MIN_SIZE}
          onClick={() => sizeTo(mark.size - Math.max(1, Math.round(mark.size / 8)))}
        >
          −
        </button>
        <input
          className={s['bar-size']}
          type="number"
          aria-label="Size"
          min={MIN_SIZE}
          max={MAX_SIZE}
          value={size}
          onChange={(e) => setTyped(e.target.value)}
          onBlur={() => (size.trim() && Number.isFinite(Number(size)) ? sizeTo(Number(size)) : setTyped(null))}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              if (size.trim() && Number.isFinite(Number(size))) sizeTo(Number(size));
              else setTyped(null); // nothing typed: the size it had
            }
          }}
        />
        <button
          type="button"
          className={s['bar-btn']}
          aria-label="Larger"
          title="Larger"
          disabled={mark.size >= MAX_SIZE}
          onClick={() => sizeTo(mark.size + Math.max(1, Math.round(mark.size / 8)))}
        >
          +
        </button>
        <span className={s['bar-sep']} />
        {toggle('bold', 'Bold', 'B', { fontWeight: 700 })}
        {toggle('italic', 'Italic', 'I', { fontStyle: 'italic' })}
        {toggle('underline', 'Underline', 'U', { textDecoration: 'underline' })}
        <span className={s['bar-sep']} />
        {(['left', 'center', 'right'] as const).map((align) => (
          <button
            key={align}
            type="button"
            className={s['bar-btn']}
            aria-label={`Align ${align}`}
            title={`Align ${align}`}
            aria-pressed={(mark.align ?? 'left') === align}
            onClick={() => set({ align })}
          >
            <InkIcon name={align} />
          </button>
        ))}
        <span className={s['bar-sep']} />
        <button
          type="button"
          className={s['bar-btn']}
          aria-label="Delete text"
          title="Delete (Delete)"
          onClick={() => onChange(id, null)}
        >
          <Icon name="trash" />
        </button>
      </div>
      {shown > 0 ? (
        <span
          className={s['width-handle']}
          role="slider"
          aria-label="Width of the text"
          aria-valuenow={Math.round(shown)}
          title="Drag to set the width the text wraps at"
          style={{ left: mark.x + shown + 6, top: mark.y + (text?.offsetHeight ?? mark.size) / 2 }}
          onPointerDown={grabWidth}
          onDoubleClick={stop}
        />
      ) : null}
    </>
  );
}

/** The brush's bar, beside the tools while Brush is on: seven colours and a picker, three thicknesses, the eraser
 *  (it takes away whole strokes). */
export function BrushBar({
  color,
  width,
  eraser,
  onColor,
  onWidth,
  onEraser,
}: {
  color: string;
  width: number;
  eraser: boolean;
  onColor: (color: string) => void;
  onWidth: (width: number) => void;
  onEraser: (on: boolean) => void;
}) {
  return (
    <div className={cx('float', s['brush-bar'])} role="toolbar" aria-label="Brush" aria-orientation="vertical">
      {COLORS.map((c) => (
        <button
          key={c}
          type="button"
          className={s.swatch}
          style={{ background: c }}
          aria-label={COLOR_NAMES[c]}
          title={COLOR_NAMES[c]}
          aria-pressed={!eraser && color === c}
          onClick={() => onColor(c)}
        />
      ))}
      <label className={s['bar-color']} title="Another colour">
        <input
          type="color"
          aria-label="Another colour"
          value={color}
          onChange={(e) => onColor(e.target.value.toLowerCase())}
          style={{ width: 24, height: 24, padding: 0, border: 0, background: 'none' }}
        />
      </label>
      <span className={s['bar-sep']} style={{ width: 22, height: 1, margin: '4px 0' }} />
      {WIDTHS.map((w, i) => (
        <button
          key={w}
          type="button"
          className={s.thickness}
          aria-label={WIDTH_NAMES[i]}
          title={WIDTH_NAMES[i]}
          aria-pressed={!eraser && width === w}
          onClick={() => onWidth(w)}
        >
          <i style={{ height: [2, 5, 9][i] }} />
        </button>
      ))}
      <span className={s['bar-sep']} style={{ width: 22, height: 1, margin: '4px 0' }} />
      <button
        type="button"
        className={s['bar-btn']}
        aria-label="Eraser"
        title="Eraser: takes away whole strokes"
        aria-pressed={eraser}
        onClick={() => onEraser(!eraser)}
      >
        <InkIcon name="eraser" />
      </button>
    </div>
  );
}

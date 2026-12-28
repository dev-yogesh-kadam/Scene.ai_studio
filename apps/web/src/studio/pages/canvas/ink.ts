// Notes for people on the canvas (Task 12 Part 3): texts and brush strokes, kept with the frames moved freely in the
// canvas's marks (marks.ts, `items`, by an id made in the page). They are not library items: they cost nothing, are in
// no film or download, and the agent is not told of them. A stroke is its points in canvas units, simplified before it
// is kept; a text has its own size in canvas units, so both zoom with the canvas. Pure, so it is tested on its own
// (ink.test.ts). The server checks the same shapes (backend/scene/canvas_marks.py).

export type TextMark = {
  type: 'text';
  x: number;
  y: number;
  w: number; // the width it wraps at, in canvas units; 0: one line for each line typed, as wide as it is
  text: string;
  size: number;
  font: string;
  color: string;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  align?: 'left' | 'center' | 'right';
  z: number;
  at: number;
};
export type StrokeMark = { type: 'stroke'; points: number[]; color: string; width: number; z: number; at: number };
export type InkMark = TextMark | StrokeMark;

export const INK = 'ink:'; // an ink mark's key in the canvas's selection: 'ink:<id>'
export const inkKey = (id: string) => INK + id;
export const isInk = (key: unknown): key is string => typeof key === 'string' && key.startsWith(INK);
export const inkId = (key: string) => key.slice(INK.length);

/** The fonts a text can have: Studio's own and two more that show Hindi; ₹ and Devanagari in every one of them, by
 *  Noto Sans Devanagari behind each. Served from the app (public/fonts), never from Google. */
export const FONTS: { id: string; name: string }[] = [
  { id: 'archivo', name: 'Archivo' },
  { id: 'poppins', name: 'Poppins' },
  { id: 'devanagari', name: 'Noto Sans Devanagari' },
  { id: 'anton', name: 'Anton' },
  { id: 'mono', name: 'Martian Mono' },
];
export const FONT_IDS = FONTS.map((f) => f.id);

export const COLORS = ['#ff453a', '#ff9f0a', '#ffd60a', '#32d74b', '#0a84ff', '#ffffff', '#000000'];
export const COLOR_NAMES: Record<string, string> = {
  '#ff453a': 'Red',
  '#ff9f0a': 'Orange',
  '#ffd60a': 'Yellow',
  '#32d74b': 'Green',
  '#0a84ff': 'Blue',
  '#ffffff': 'White',
  '#000000': 'Black',
};
export const WIDTHS = [4, 10, 24]; // the brush's three thicknesses, in canvas units
export const WIDTH_NAMES = ['Thin', 'Medium', 'Thick'];
export const MIN_SIZE = 8;
export const MAX_SIZE = 500;
export const MAX_TEXT = 5000;
export const MAX_POINTS = 4000; // numbers in one stroke (x and y each count)
export const MAX_WIDTH = 20000; // the widest a text may wrap at, in canvas units
const COORD = 10_000_000;

export const HEX = /^#[0-9a-f]{6}$/;
const ID = /^[A-Za-z0-9_-]{1,40}$/;

/** A new id, made in the page: two people drawing at once never make the same one. */
export function newId() {
  const bytes = new Uint8Array(9);
  crypto.getRandomValues(bytes);
  return [...bytes].map((b) => (b % 36).toString(36)).join('');
}

export const clampSize = (n: number) => Math.max(MIN_SIZE, Math.min(MAX_SIZE, Math.round(n) || MIN_SIZE));

const fine = (n: unknown, low = -COORD, high = COORD): n is number =>
  typeof n === 'number' && Number.isFinite(n) && n >= low && n <= high;

/** An ink mark as it is kept, or null when it doesn't fit (the server drops the same ones). */
export function readInk(id: string, value: unknown): InkMark | null {
  type Loose = Omit<Partial<TextMark>, 'type'> & Omit<Partial<StrokeMark>, 'type'> & { type?: string };
  const v = value as Loose | null;
  if (!ID.test(id) || !v || typeof v !== 'object' || !fine(v.z, 0, 1e9) || !fine(v.at, 0, 1e11)) return null;
  if (typeof v.color !== 'string' || !HEX.test(v.color)) return null;
  if (v.type === 'text') {
    if (!fine(v.x) || !fine(v.y) || !fine(v.w, 0, MAX_WIDTH) || typeof v.text !== 'string') return null;
    if (v.text.length > MAX_TEXT || !fine(v.size, MIN_SIZE, MAX_SIZE) || !FONT_IDS.includes(String(v.font)))
      return null;
    const align = v.align === 'center' || v.align === 'right' ? v.align : undefined;
    return {
      type: 'text',
      x: v.x,
      y: v.y,
      w: v.w,
      text: v.text,
      size: v.size,
      font: String(v.font),
      color: v.color,
      ...(v.bold === true ? { bold: true } : {}),
      ...(v.italic === true ? { italic: true } : {}),
      ...(v.underline === true ? { underline: true } : {}),
      ...(align ? { align } : {}),
      z: v.z,
      at: v.at,
    };
  }
  if (v.type === 'stroke') {
    const p = v.points;
    if (!Array.isArray(p) || p.length < 2 || p.length > MAX_POINTS || p.length % 2 || !p.every((n) => fine(n)))
      return null;
    if (!fine(v.width, 1, 200)) return null;
    return { type: 'stroke', points: [...p], color: v.color, width: v.width, z: v.z, at: v.at };
  }
  return null;
}

/** Every ink mark that fits, the rest left out. */
export function readInks(items: Record<string, unknown>) {
  const found: Record<string, InkMark> = {};
  for (const [id, value] of Object.entries(items)) {
    const mark = readInk(id, value);
    if (mark) found[id] = mark;
  }
  return found;
}

/** Fewer points for the same line (Ramer–Douglas–Peucker), each rounded to a tenth of a unit. */
export function simplify(points: number[], tolerance = 0.75) {
  const n = points.length / 2;
  if (n <= 2) return points.map((v) => Math.round(v * 10) / 10);
  const keep = new Uint8Array(n);
  keep[0] = keep[n - 1] = 1;
  const stack: [number, number][] = [[0, n - 1]];
  while (stack.length) {
    const [a, b] = stack.pop()!;
    const ax = points[a * 2];
    const ay = points[a * 2 + 1];
    const dx = points[b * 2] - ax;
    const dy = points[b * 2 + 1] - ay;
    const len = Math.hypot(dx, dy) || 1;
    let far = -1;
    let most = tolerance;
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs((points[i * 2] - ax) * dy - (points[i * 2 + 1] - ay) * dx) / len;
      if (d > most) {
        most = d;
        far = i;
      }
    }
    if (far >= 0) {
      keep[far] = 1;
      stack.push([a, far], [far, b]);
    }
  }
  const out: number[] = [];
  for (let i = 0; i < n; i++)
    if (keep[i]) out.push(Math.round(points[i * 2] * 10) / 10, Math.round(points[i * 2 + 1] * 10) / 10);
  return out;
}

/** A smooth SVG path through the points: curves through the middles of the segments, so a quick hand reads as a line,
 *  not a chain of corners. One point: a dot. */
export function pathOf(p: number[]) {
  if (p.length <= 2) return p.length ? `M${p[0]} ${p[1]}h0.01` : '';
  if (p.length === 4) return `M${p[0]} ${p[1]}L${p[2]} ${p[3]}`;
  let d = `M${p[0]} ${p[1]}`;
  for (let i = 2; i < p.length - 2; i += 2) {
    const mx = (p[i] + p[i + 2]) / 2;
    const my = (p[i + 1] + p[i + 3]) / 2;
    d += `Q${p[i]} ${p[i + 1]} ${round(mx)} ${round(my)}`;
  }
  return d + `L${p[p.length - 2]} ${p[p.length - 1]}`;
}
const round = (n: number) => Math.round(n * 10) / 10;

/** A stroke's box, in canvas units. */
export function strokeBox(s: StrokeMark) {
  let x = Infinity;
  let y = Infinity;
  let right = -Infinity;
  let bottom = -Infinity;
  for (let i = 0; i < s.points.length; i += 2) {
    x = Math.min(x, s.points[i]);
    right = Math.max(right, s.points[i]);
    y = Math.min(y, s.points[i + 1]);
    bottom = Math.max(bottom, s.points[i + 1]);
  }
  const pad = s.width / 2;
  return { x: x - pad, y: y - pad, w: right - x + pad * 2, h: bottom - y + pad * 2 };
}

/** Whether the point (canvas units) is on the stroke's line, `slack` units either side of it counted. */
export function onStroke(s: StrokeMark, px: number, py: number, slack = 0) {
  const reach = s.width / 2 + slack;
  const p = s.points;
  if (p.length === 2) return Math.hypot(px - p[0], py - p[1]) <= reach;
  for (let i = 0; i < p.length - 2; i += 2) {
    const ax = p[i];
    const ay = p[i + 1];
    const dx = p[i + 2] - ax;
    const dy = p[i + 3] - ay;
    const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)));
    if (Math.hypot(px - ax - t * dx, py - ay - t * dy) <= reach) return true;
  }
  return false;
}

/** The mark moved by (dx, dy). */
export function moved(mark: InkMark, dx: number, dy: number): InkMark {
  if (mark.type === 'text') return { ...mark, x: round(mark.x + dx), y: round(mark.y + dy) };
  return { ...mark, points: mark.points.map((v, i) => round(v + (i % 2 ? dy : dx))) };
}

/** Where a mark starts (a text's corner, a stroke's box): what a drag of it is snapped by. */
export function originOf(mark: InkMark) {
  if (mark.type === 'text') return { x: mark.x, y: mark.y };
  const box = strokeBox(mark);
  return { x: box.x, y: box.y };
}

/** A stroke kept within MAX_POINTS: simplified again, more loosely each time, until it fits (a very long line drawn
 *  close up keeps its shape, only less finely). */
export function simplifyToFit(points: number[], tolerance: number) {
  let tol = tolerance;
  let kept = simplify(points, tol);
  while (kept.length > MAX_POINTS) {
    tol *= 2;
    kept = simplify(points, tol);
  }
  return kept;
}

const clampTo = (n: number, low: number, high: number) => Math.max(low, Math.min(high, Number.isFinite(n) ? n : 0));

/** A mark made to fit what is kept, never dropped for being a little out (a width dragged too far, a size typed too
 *  big, too many words). */
export function fitInk(mark: InkMark): InkMark {
  if (mark.type === 'stroke')
    return {
      ...mark,
      points: (mark.points.length > MAX_POINTS ? simplifyToFit(mark.points, 1) : mark.points).map((v) =>
        clampTo(v, -COORD, COORD),
      ),
      width: clampTo(mark.width, 1, 200),
    };
  return {
    ...mark,
    x: clampTo(mark.x, -COORD, COORD),
    y: clampTo(mark.y, -COORD, COORD),
    w: Math.round(clampTo(mark.w, 0, MAX_WIDTH)),
    size: clampSize(mark.size),
    text: mark.text.slice(0, MAX_TEXT),
  };
}

/** A mark's box in canvas units, for Fit and the camera's edges: a stroke's own; a text's from its lines (as wide as
 *  its wrap width, or about as wide as its longest line). */
export function inkBox(mark: InkMark) {
  if (mark.type === 'stroke') return strokeBox(mark);
  const lines = mark.text.split('\n');
  const longest = Math.max(1, ...lines.map((l) => l.length));
  return { x: mark.x, y: mark.y, w: mark.w || longest * mark.size * 0.6, h: lines.length * mark.size * 1.25 };
}

/** How many bytes the JSON of a value takes, as the studio counts it (UTF-8, compact): ॐ is 3, not 1. */
export const jsonBytes = (value: unknown) => new TextEncoder().encode(JSON.stringify(value)).length;

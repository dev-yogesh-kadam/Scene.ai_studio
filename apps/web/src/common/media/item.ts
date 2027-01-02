// A made item of the library, as /api/library gives it, and the facts about it worth showing.

import { duration, shownCredits } from '../format';

export type Item = {
  id: number;
  name: string;
  kind: string; // image, video, audio, text
  workflow: string;
  filename: string;
  size?: number;
  created: number;
  seconds?: number | null;
  cost?: number | null;
  job_id?: string | null;
  project_id?: number | null;
  project_name?: string | null;
  summary?: string;
  rating?: number | null;
  user_name?: string;
  user_email?: string;
  /** Whether the signed-in person made it (the library list says; maker-only actions follow it). */
  mine?: boolean;
  /** Listed light (the canvas, GET /api/library?view=canvas): no prompt, options or summary; wholeItem.ts asks for them. */
  light?: boolean;
  /** Its state in its project (Task 57, approval.ts): draft (shown as nothing), review, changes or approved (locked). */
  approval?: 'draft' | 'review' | 'changes' | 'approved' | string;
  /** The short note of "Changes requested". */
  approval_note?: string;
  /** When its state was set (seconds): of two approved takes of one shot, the latest approved counts. */
  approval_at?: number | null;
  /** A video's small preview is made (Task 48): the canvas plays /preview on hover and pin, never anywhere else. */
  has_preview?: boolean;
  settings?: {
    prompt?: string;
    /** Task 63: what the person typed in the direct generator, when Claude wrote the final prompt from it. */
    user_prompt?: string;
    /** Task 63: the exact words the model received (settings.prompt is the same words). */
    final_prompt?: string;
    /** Task 63: "Sent as typed: the final prompt could not be written." */
    final_prompt_note?: string;
    values?: Record<string, unknown>;
    refs?: Record<string, { name?: string; comfy_name?: string }>;
    options?: Record<string, string>;
    details?: [string, unknown][];
    workflow_title?: string;
    /** The model's plain name ("Seedance 2.5"), saved at submission since Task 16. */
    model_name?: string;
    /** The options that applied to the job, [label, choice label], saved at submission since Task 16. */
    chosen?: [string, string][];
    [key: string]: unknown;
  };
  context?: {
    seed?: number | null;
    width?: number;
    height?: number;
    resolution?: number | string;
    orientation?: string;
    duration?: number;
    clips?: number;
    audio?: boolean;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

const title = (text: unknown) =>
  String(text)
    .replace(/_/g, ' ')
    .replace(/^./, (c) => c.toUpperCase());
const fileSize = (bytes = 0) =>
  bytes >= 1e9
    ? (bytes / 1e9).toFixed(1) + ' GB'
    : bytes >= 1e6
      ? (bytes / 1e6).toFixed(1) + ' MB'
      : Math.round((bytes || 0) / 1e3) + ' KB';

/** The prompt a generation was made with. Older items don't store it separately: the longest text setting then. */
export function promptOf(item: Item) {
  const settings = item.settings || {};
  if (settings.prompt != null) return settings.prompt;
  return (
    Object.values(settings.values || {})
      .filter((v): v is string => typeof v === 'string')
      .sort((a, b) => b.length - a.length)[0] || ''
  );
}

/** One of the prompt sections a job or item shows (Task 63): "Prompt", what the person typed, when Claude wrote the final
 *  prompt from it; "Final prompt", the exact words the model received, or the note that they went as typed. */
export type PromptSection = { label: 'Prompt' | 'Final prompt'; text: string; note?: string };

type PromptSettings = { prompt?: unknown; user_prompt?: unknown; final_prompt?: unknown; final_prompt_note?: unknown };

/** The prompt sections of a job's or item's settings: a generator's job shows the person's prompt and, under it, the
 *  final prompt (or the note that it went as typed); any other job (the agent's) only the final prompt. `sent`: the
 *  words the job sent when the settings do not say (an older item: promptOf). [] when there are none. */
export function promptSections(settings: PromptSettings | null | undefined, sent = ''): PromptSection[] {
  const s = settings || {};
  const said = (v: unknown) => (typeof v === 'string' ? v : '');
  const final = said(s.final_prompt) || said(s.prompt) || sent;
  const typed = said(s.user_prompt);
  const note = said(s.final_prompt_note);
  if (!typed) return final ? [{ label: 'Final prompt', text: final }] : [];
  return [
    { label: 'Prompt', text: typed },
    note ? { label: 'Final prompt', text: '', note } : { label: 'Final prompt', text: final },
  ];
}

/** The seed it was made with, for "Reuse seed" (only work made with a seed has one). */
export const seedOf = (item: Item) => (item.context && item.context.seed != null ? item.context.seed : null);

const RATIOS: [number, number][] = [
  [16, 9],
  [9, 16],
  [1, 1],
  [4, 3],
  [3, 4],
  [21, 9],
  [4, 5],
  [5, 4],
  [3, 2],
  [2, 3],
];

/** A picture's shape as people say it ("9:16"): the common shape it is within 2% of, else its width to a height of 1. */
export function ratioOf(width?: number, height?: number) {
  if (!width || !height) return '';
  const shape = width / height;
  const near = RATIOS.find(([w, h]) => Math.abs(shape / (w / h) - 1) < 0.02);
  return near ? `${near[0]}:${near[1]}` : `${shape.toFixed(2).replace(/\.?0+$/, '')}:1`;
}

/** A resolution as people write it, once: 720, "720" and "720p" are "720p"; "2k" and "4K" are "2K" and "4K"; anything
 *  else as it was given. Empty for nothing. */
export function resolutionLabel(value: unknown): string {
  if (value == null) return '';
  const text = String(value).trim();
  if (!text || /^(none|null|undefined|nan)$/i.test(text)) return '';
  if (/^\d+$/.test(text)) return text + 'p';
  if (/^\d+p$/i.test(text)) return text.toLowerCase();
  if (/^\d+k$/i.test(text)) return text.toUpperCase();
  return text;
}

// A note on where a model runs, which people don't need in its name: "Seedance 2.5 (generation server)".
const PLACE_NOTE =
  /\s*\((?:generation server|generation|server|openrouter|comfyui|comfy|zoro|elevenlabs|on this pc|studio automation|provider|local|cloud)\)\s*$/i;

/** A model's name as people know it: "Seedance 2.5", without a note on where it runs. */
export const plainModelName = (title: unknown) =>
  typeof title === 'string' ? title.replace(PLACE_NOTE, '').trim() : '';

// What an older job's summary may begin with when its model is not first: a resolution, a ratio or a length.
const NOT_A_NAME = /^\d+p\b|^\d+:\d+|^\d+k$|\d+(\.\d+)? s$/i;

/** The name of the model that made an item ("Seedance 2.5"), or '' when it is not known or no model made it (an upload,
 *  an edit): never a workflow's name and never one made from an id. In a workflow of several models: the name saved
 *  with the job since Task 16 (`model_name`), else the chosen one's label, which begins the job's summary (never the
 *  workflow's title: that names the workflow, not the model chosen in it). A model of its own: its title. Mirrors
 *  `model_name` in backend/scene/comfy/workflows.py. */
export function modelOf(item: Pick<Item, 'workflow' | 'summary' | 'settings'>): string {
  if (/^(upload|edit)\//.test(String(item.workflow || ''))) return '';
  const s = item.settings || {};
  if (s.options?.model) {
    const saved = plainModelName(s.model_name);
    if (saved) return saved;
    const first = String(item.summary || '')
      .split(' · ')[0]
      .trim();
    return first && !NOT_A_NAME.test(first) ? plainModelName(first) : '';
  }
  // a model of its own: its title (today's, after a rename: api/library.py current_titles)
  return plainModelName(s.workflow_title) || plainModelName(s.model_name);
}

// Options of an older job that are not facts of this item: the model (its own row), its shape and resolution (the
// Resolution row) and every numbered switch (resolution_3, shape_2: one per model of a workflow of several models).
const NOT_SHOWN = /^(model|shape|aspect(_ratio)?|ratio|orientation|resolution|duration|seed)$|_\d+$/;
// The chosen options' labels that the Resolution row already says when it knows the ratio.
const SHAPE_LABELS = /^(shape|aspect ratio|ratio|orientation)$/i;
const EMPTY = /^(none|null|undefined|nan)$/i;

/** A value as the panel writes it: a yes or no as On or Off, nothing for nothing. */
const said = (value: unknown) => {
  if (value == null) return '';
  if (typeof value === 'boolean') return value ? 'On' : 'Off';
  if (typeof value === 'object') return '';
  const text = String(value).trim();
  return EMPTY.test(text) ? '' : text;
};

/** The facts about a generation that are worth showing: [label, value] pairs, each label once, empty ones left out. */
export function detailsOf(item: Item, { owner = false, madeBy = '' } = {}): [string, string][] {
  const s = item.settings || {};
  const c = item.context || {};
  const made = item.created > 0 ? new Date(item.created * 1000) : null; // a date we don't know is left out
  const refs = Object.values(s.refs || {})
    .map((r) => r && (r.name || r.comfy_name))
    .filter(Boolean);
  // the options that applied to this job: saved at submission since Task 16 ([label, choice label]); an older job's
  // own options, less those of the other models of its workflow
  const chosen: [string, string][] = Array.isArray(s.chosen)
    ? (s.chosen as unknown[])
        .filter((pair): pair is [unknown, unknown] => Array.isArray(pair) && pair.length >= 2)
        .map(([k, v]) => [said(k), said(v)])
    : Object.entries(s.options || {})
        .filter(([k]) => !NOT_SHOWN.test(k))
        .map(([k, v]) => [title(k), said(v) && title(said(v))]);
  const width = Number(c.width) || 0;
  const height = Number(c.height) || 0;
  const ratio = ratioOf(width, height);
  const resolution =
    resolutionLabel(c.resolution) || resolutionLabel(chosen.find(([k]) => /^resolution$/i.test(k))?.[1]);
  const orientation = said(c.orientation);
  const size = [
    resolution,
    width && height ? `${width} × ${height}` : '',
    ratio || (!width && orientation ? title(orientation) : ''),
  ].filter(Boolean);
  const upload = String(item.workflow || '').startsWith('upload/'); // a file uploaded or brought in from a link: no model made it
  const file =
    String(item.filename || '')
      .split(/[\\/]/)
      .pop() || '';
  const rows: ([string, unknown] | false)[] = [
    owner && ['Made by', [item.user_name, item.user_email].filter(Boolean).join(' · ')],
    !owner && !!madeBy && ['Made by', madeBy], // a name, in a project with more than one person; never an email
    ['Type', item.kind ? title(item.kind) : ''],
    upload ? ['Source', 'Uploaded'] : ['Model', modelOf(item)],
    // Task 54: made past a content filter, on a stand-in model or without its sound ("Made with X, because Y refused it")
    ['Content filter', typeof c.content_filter === 'string' ? c.content_filter : null],
    ['Resolution', size.join(' · ')],
    [
      'Length',
      c.duration ? (c.clips && c.clips > 1 ? `${c.clips} clips of ${c.duration} s` : `${c.duration} s`) : null,
    ],
    ['Seed', c.seed != null ? String(c.seed) : null],
    ['Sound', typeof c.audio === 'boolean' ? (c.audio ? 'On' : 'Off') : null], // measured on the file
    ...chosen.filter(([k]) => !/^(model|resolution)$/i.test(k) && !(ratio && SHAPE_LABELS.test(k))),
    ...(Array.isArray(s.details) ? s.details : [])
      .filter((pair) => Array.isArray(pair))
      .map(([k, v]): [string, string] => [said(k), said(v)]),
    ['References', refs.join(', ')],
    ['Project', item.project_name],
    ['Date', made?.toLocaleDateString([], { dateStyle: 'long' })],
    ['Time', made?.toLocaleTimeString([], { timeStyle: 'short' })],
    ['Render time', item.seconds ? duration(item.seconds) : null],
    ['Credits', item.cost ? shownCredits(item.cost) : null],
    ['File', file && (item.size ? `${file} · ${fileSize(item.size)}` : file)],
    ['Generation ID', String(item.id)],
    ['Job ID', item.job_id],
  ];
  const seen = new Set<string>();
  const shown: [string, string][] = [];
  for (const row of rows) {
    if (!row) continue;
    const [label, value] = row;
    const text = said(value);
    if (!label || !text || seen.has(label.toLowerCase())) continue;
    seen.add(label.toLowerCase());
    shown.push([label, text]);
  }
  return shown;
}

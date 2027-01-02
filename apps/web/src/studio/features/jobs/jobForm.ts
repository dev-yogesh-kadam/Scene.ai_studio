// One rule for turning a form into a job (S1, on the client): Create, the composer on Home and the canvas, and Quick
// actions all describe a job with a JobForm and send it through these functions, so a new workflow field, reference
// slot or pricing input is added in one place. The server still checks and prices what it is sent (studio.create_job).

import type { Priced } from '../credits/credits';
import { api } from '../../../common/api';
import { currentOrgRef } from '../../orgs';
import type { PressFields } from './submitGeneration';

export type Choice = { id: string | number; label: string; hint?: string };
export type Control = {
  id: string;
  label: string;
  role?: string | null;
  type?: string;
  default?: unknown;
  choices?: (string | number)[];
  primary?: boolean;
};
type When = Record<string, string | string[]>;
/** `when`: the choices it is offered under, one set or a list of sets any one of which will do (Best upscale: with
 *  Upscale video or Sharpen first frame on). Not offered, it is left on its default (workflows.context). */
export type Option = {
  id: string;
  label: string;
  default: string;
  choices: Choice[];
  top?: boolean;
  when?: When | When[];
};
export type Slot = {
  id: string;
  label: string;
  kind: 'image' | 'video' | 'audio';
  optional?: boolean;
  order?: number;
  when?: When;
  default?: string;
  tag?: string;
  required?: boolean;
  node?: string;
};

/** How a model's prompt names its references ("image 1", <ref_image_0>): unique when each has a name of its own. */
export type RefNaming = { unique?: boolean; tokens?: string[]; hint?: string; license?: string };
export type Warning = {
  message: string;
  when: Record<string, unknown>;
  alt?: { label: string; set: Record<string, unknown> };
};

/** A workflow as GET /api/workflows/{kind}/{name} describes it: one provider model and its settings. */
export type Workflow = {
  id: string;
  title: string;
  description: string;
  controls: Control[];
  options: Option[];
  refs: Slot[];
  slots: Record<string, string>;
  size?: { resolution: number; orientation: string } | null;
  resolutions: number[];
  chain?: boolean;
  seeded?: boolean;
  confirm: Warning[];
  hints: string[];
  replaces?: string[];
  ref_naming?: RefNaming | null;
  /** The lengths its model makes, as its provider says; `allowed`: only these (Veo: 4, 6 or 8 s). {} when not said. */
  seconds?: { min?: number; max?: number; allowed?: number[] };
};

/** One row of GET /api/workflows: one provider model, a workflow of its own ("video/@seedance_2_5"). */
export type WorkflowRow = {
  id: string;
  kind: string;
  title: string;
  description?: string;
  error?: string;
  replaces?: string[];
  source?: 'generation' | 'comfyui'; // comfyui: a workflow run on the studio's own ComfyUI (Zoro)
  provider?: boolean;
  model?: string; // the provider's id of the model
  picture_refs?: number; // how many reference pictures it takes (0: it makes pictures from words only)
  resolution?: string; // its best resolution ("1080p", "4K"); '' when it takes none
  seconds?: { min: number; max: number } | null; // the lengths it makes
  sound?: boolean; // it can make sound
  featured?: boolean; // the console put it first in the model picker
  new?: boolean; // the console gave it a NEW badge
  /** Task 34: a paid model the organization can't use now (it is on ComfyUI models only): shown gray with a lock,
   *  after the others, never chosen. The server says so; the page never works it out. */
  locked?: 'purchase';
};
/** The pop-up's words for a locked model (Task 34): `text` holds "{model}" for the model's name. */
export type PurchaseWords = { title: string; text: string; ask: string };
/** The organization's model choice (Task 31): which kinds it may use, and the words for a kind with no model left.
 *  Task 34: the ids shown locked, the line for a kind with only locked models, and the pop-up's words. */
export type CatalogModels = {
  org: string | null;
  ref: string | null;
  choice: 'both' | 'comfyui' | 'paid';
  none_left: Record<string, string>;
  locked?: string[];
  need_credits?: Record<string, string>;
  purchase?: PurchaseWords;
};
export type Catalog = { workflows: WorkflowRow[]; kinds: string[]; default: string; models?: CatalogModels };

/** A reference in a slot: a file from this computer, one the studio already keeps, or a NeuralCore entry. */
export type RefValue = {
  file?: File;
  existing?: string; // the name the studio keeps it under (comfy_name)
  assetId?: number;
  name: string;
  url?: string;
  kind?: string;
};

export type JobForm = {
  wf: Workflow;
  values: Record<string, unknown>;
  options: Record<string, string>;
  resolution: number | null;
  orientation: string | null;
  seed: string; // empty = a new random one on every Generate
  name: string;
  clips: number; // more than 1 = a long video made of chained clips
  projectId: number | null;
  parent: number | null; // the library item this is made from, so the result joins its row on the canvas
  refs: Record<string, RefValue>;
  keep?: { as: string; name: string };
  /** Task 63: the final prompt a re-run loaded into the prompt box (an agent's words, or a job of before): sent again
   *  unchanged, it goes as its own final prompt and is never written again (nor charged again). */
  finalPrompt?: string;
};

export type Quote = Priced & {
  text: string;
  minutes?: number;
  choices?: Record<string, Record<string, number>>;
};

export const byRole = (wf: Workflow, role: string) => wf.controls.find((c) => c.role === role);

/** A new form for `wf`, with its defaults; `keep` carries over what was typed into the prompt. */
export function newForm(
  wf: Workflow,
  keep: Partial<Pick<JobForm, 'projectId' | 'parent'>> & { prompt?: string } = {},
): JobForm {
  const form: JobForm = {
    wf,
    values: Object.fromEntries(wf.controls.map((c) => [c.id, c.default])),
    options: Object.fromEntries(wf.options.map((o) => [o.id, o.default])),
    resolution: wf.size ? wf.size.resolution : null,
    orientation: wf.size ? wf.size.orientation : null,
    seed: '',
    name: wf.id.split('/')[1],
    clips: 1,
    projectId: keep.projectId ?? null,
    parent: keep.parent ?? null,
    refs: {},
  };
  const prompt = byRole(wf, 'prompt');
  if (prompt && keep.prompt !== undefined) form.values[prompt.id] = keep.prompt;
  return form;
}

/** Whether the workflow reads this box with the choices made: some belong to one mode only. A file left in a box
 *  that is out of use stays there for when the choice is switched back, and is not sent. */
export const inUse = (slot: Slot, options: Record<string, string>) => matches(slot.when || {}, options);

/** A picker's entries: every model, each a workflow of its own. */
export const pickerEntries = (rows: WorkflowRow[], label: (w: WorkflowRow) => string = (w) => w.title) =>
  rows.map((w) => ({ value: w.id, label: label(w) }));

/** The lengths to offer: 5, 10 and 15 seconds, and the one set now. The server says when a model can't make one. A
 *  model of a few lengths only (`seconds.allowed`: Veo's 4, 6 or 8 s) offers those and nothing else. */
export const lengthChoices = (current: number, seconds?: Workflow['seconds']) =>
  seconds?.allowed?.length
    ? [...seconds.allowed].sort((a, b) => a - b)
    : [...new Set([5, 10, 15, current])].filter((d) => Number.isFinite(d) && d > 0).sort((a, b) => a - b);

/** Whether a length may be typed in: not for a model of a few lengths only. */
export const lengthTyped = (seconds?: Workflow['seconds']) => !seconds?.allowed?.length;

const matches = (when: When, options: Record<string, string>) =>
  Object.entries(when).every(([k, v]) => ([] as string[]).concat(v).includes(options[k]));

/** Whether an option is offered with the choices made (the server's workflows.shown). */
export const offered = (option: Option, options: Record<string, string>) =>
  !option.when || ([] as When[]).concat(option.when).some((when) => matches(when, options));

/** The options to show, in their order. */
export const optionsShown = (form: Pick<JobForm, 'wf' | 'options'>) =>
  form.wf.options.filter((o) => offered(o, form.options));

const usedSlots = (form: JobForm) => new Set(form.wf.refs.filter((s) => inUse(s, form.options)).map((s) => s.id));

/** A reference the studio already keeps, as a slot holds it. */
export const existingRef = (ref: { comfy_name: string; name: string }): RefValue => ({
  existing: ref.comfy_name,
  name: ref.name,
  url: '/api/ref-preview?name=' + encodeURIComponent(ref.comfy_name),
});

/** The job's settings, as POST /api/jobs and POST /api/estimate take them. */
export function jobSettings(form: JobForm) {
  const used = usedSlots(form);
  const refs: Record<string, { comfy_name?: string; name?: string; asset_id?: number }> = {};
  for (const [id, r] of Object.entries(form.refs)) {
    if (!used.has(id)) continue;
    if (r.existing) refs[id] = { comfy_name: r.existing, name: r.name };
    else if (r.assetId) refs[id] = { asset_id: r.assetId };
    // a file from this computer goes as a file of its own (submitJob); named here so the price counts it (a paid
    // model's price per picture given), as the job is charged for it (Task 41)
    else if (r.file) refs[id] = { name: r.name };
  }
  const seed = String(form.seed).trim();
  return {
    workflow: form.wf.id,
    name: form.name,
    values: form.values,
    options: form.options,
    resolution: form.resolution,
    orientation: form.orientation,
    seed_mode: seed ? 'fixed' : 'random',
    seed: seed ? Number(seed) : null,
    clips: form.wf.chain ? form.clips : 1,
    project_id: form.projectId,
    // with no project: the person's Quick creations in the organization shown now (the server checks they are in it)
    org: currentOrgRef() || undefined,
    parent: form.parent,
    refs,
    keep: form.keep,
  };
}

/** The settings with a start frame named in its slot (the composer's "Start on"), as jobSettings names a file: the
 *  price counts it as the job is charged for it (a paid model's price per picture); the frame itself is made a
 *  reference only on Generate. */
export function withStartFrame<S extends { refs: Record<string, unknown> }>(
  settings: S,
  slot: string | null | undefined,
  name: string,
) {
  return slot ? { ...settings, refs: { ...settings.refs, [slot]: { name } } } : settings;
}

/** What it would cost and take, and the balance. */
export const estimate = (form: JobForm, signal?: AbortSignal) =>
  api<Quote>('/api/estimate', { method: 'POST', json: jobSettings(form), signal });

/** The warnings of the workflow that apply to these settings ("a 15 s clip at 1080p takes an hour"). */
export function warningsOf(form: JobForm) {
  const dur = byRole(form.wf, 'duration');
  const res = byRole(form.wf, 'resolution'); // a workflow with a RESOLUTION field instead of a size (MiniMax H3)
  const ctx: Record<string, unknown> = {
    ...form.options,
    resolution: form.resolution ?? (res ? Number(form.values[res.id]) : null),
    orientation: form.orientation,
    clips: form.wf.chain ? form.clips : 1,
    duration: dur ? Number(form.values[dur.id]) : undefined,
  };
  return form.wf.confirm.filter((c) =>
    Object.entries(c.when).every(([k, v]) => ([] as unknown[]).concat(v).some((x) => x === ctx[k])),
  );
}

/** Task 63: the mark of a job whose prompt a person typed in the direct generator (the Create page, the composer, the
 *  quick bar): the studio has Claude write its final prompt. Nothing else is marked (an agent's step or retake, Run
 *  again), so nothing else is ever written again. */
export const GENERATOR = 'generator';

/** Queue the job: its settings and a file for each filled slot in use, as multipart (studio.create_job). `extra`: the
 *  press's submission id and the credits shown (submitGeneration, Task 41). `source`: GENERATOR from the direct
 *  generator. */
export function submitJob(form: JobForm, extra: PressFields | Record<string, never> = {}, source?: typeof GENERATOR) {
  const data = new FormData();
  const prompt = byRole(form.wf, 'prompt');
  const same = !!source && !!prompt && !!form.finalPrompt && form.values[prompt.id] === form.finalPrompt;
  data.append(
    'settings',
    JSON.stringify({
      ...jobSettings(form),
      ...extra,
      ...(source ? { source } : {}),
      ...(same ? { final_prompt: form.finalPrompt } : {}),
    }),
  );
  const used = usedSlots(form);
  for (const [id, r] of Object.entries(form.refs)) if (r.file && used.has(id)) data.append('ref:' + id, r.file, r.name);
  return api<{ id: string; credits: number; resolution_note?: string }>('/api/jobs', { method: 'POST', body: data });
}

/** The models offered here: on for the whole Studio and (Task 31) allowed in the organization of `project` when it is
 *  given (a shared project follows its own organization), else of the organization shown now. */
export const loadCatalog = (project?: number | null) => {
  const where = new URLSearchParams();
  if (project) where.set('project', String(project));
  const org = currentOrgRef();
  if (org) where.set('org', org);
  const q = where.toString();
  return api<Catalog>('/api/workflows' + (q ? '?' + q : ''));
};
/** The words for a kind the organization has no model of ("North Films has no video model available. Ask the Studio
 *  admin."), or ''. Kinds: video, image, audio (voice, music, sound), upscaler. */
export const noneLeft = (list: Catalog, kind: string) => {
  const words = list.models?.none_left || {};
  const group = kind === 'upscaler' ? 'upscale' : kind;
  return words[group] || (kind === 'audio' ? words.voice || words.sound || words.music || words.audio : '') || '';
};
/** "These need purchased credits." for a kind whose only models are locked (Task 34), or ''. */
export const needCredits = (list: Catalog | null | undefined, kind: string) => {
  const words = list?.models?.need_credits || {};
  const group = kind === 'upscaler' ? 'upscale' : kind;
  return words[group] || (kind === 'audio' ? words.voice || words.sound || words.music || words.audio : '') || '';
};
/** Whether a row is a locked model (Task 34): listed, never chosen. */
export const isLocked = (w: Pick<WorkflowRow, 'locked'> | null | undefined) => !!w?.locked;
/** The rows that can be chosen: no locked model, none that can't be read. */
export const choosable = (rows: WorkflowRow[]) => rows.filter((w) => !w.error && !w.locked);
export const loadWorkflow = (id: string) => api<Workflow>('/api/workflows/' + id);

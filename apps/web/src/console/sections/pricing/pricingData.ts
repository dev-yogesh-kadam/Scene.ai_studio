// What the Pricing section reads, and how its numbers are written.

export const KINDS = [
  { id: 'image', label: 'Image' },
  { id: 'video', label: 'Video' },
  { id: 'audio', label: 'Audio' },
  { id: 'motion', label: 'Motion graphics' },
  { id: 'overlay', label: 'Motion graphics over a video' },
  { id: 'upscaler', label: 'Upscale' },
  { id: 'capture', label: 'Website capture' },
];
export const trim = (value: number) => Number(Number(value).toFixed(2)).toLocaleString();
export const rupees = (value: number) => '₹' + trim(value);

/** What the chosen resolution and quality multiply a price by. */
export const GROUPS = [
  {
    id: 'resolution',
    label: 'Resolution',
    keys: ['480', '720', '1080'],
    name: (k: string) => k + 'p',
    about: '768p counts as 720p. Pictures are not priced by size.',
  },
  {
    id: 'quality',
    label: 'Quality',
    keys: ['draft', 'final', 'low', 'medium', 'high'],
    name: (k: string) => k[0].toUpperCase() + k.slice(1),
    about: 'Draft and Final for most models; Low, Medium and High for some video ones.',
  },
];

type Own = Record<string, Record<string, number>>;
export type WorkflowRow = {
  id: string;
  title: string;
  kind: string;
  base?: number;
  per_second?: number;
  credits_per_second?: number | null;
  base_credits?: number | null;
  multiplier: number;
  own_factors?: Own;
  example: number;
  preferred_server?: string;
  enabled: boolean | number;
  admins_only?: boolean | number;
  paid?: PaidCosts | null; // a paid model (OpenRouter's): what a second costs the studio beside its price
  credits_per_1000_chars?: number | null; // a voiceover priced by its characters (ElevenLabs, migration 0031)
  min_credits?: number | null; // the least such a job costs
  eleven?: ElevenCosts | null; // an ElevenLabs model: what it costs the studio beside its price
};
/** An ElevenLabs model's cost to the studio beside its price, in credits: for 1,000 characters, or one sound effect. */
export type ElevenCosts = {
  unit: string;
  usd: number;
  cost: number;
  price: number | null;
  margin: number | null;
  warnings: string[];
};
/** A paid model's cost to the studio beside its price, in credits a second at each resolution (a picture model: credits
 *  a picture at each size and quality, unit "image"), and what is wrong. */
export type PaidCosts = {
  rows: { resolution: string; cost: number; price: number | null; usd: number; unit: string; margin: number | null }[];
  warnings: string[];
};
export type PackageRow = {
  id: number;
  name: string;
  price_inr: number;
  credits: number;
  bonus_credits: number;
  active: boolean | number;
  /** Task 15: one short line on the plan's card (120 characters at most), and the one plan marked Popular */
  description?: string;
  popular?: boolean | number;
};
export type ServerRow = {
  id: number;
  name: string;
  role: string;
  gpu: string;
  vram_gb: number;
  cpu: string;
  generation_power_w?: number;
  preferred_workflows?: string;
  active: boolean | number;
  renders?: boolean | number;
};
export type Data = {
  inr_per_1000_credits: number;
  electricity_inr_per_kwh: number;
  inr_per_usd: number; // the landed dollar (Task 9)
  low_inr_per_usd: number; // below this the console warns
  paid_markup: number;
  agent_markup: number;
  least_markup: number;
  rates: Record<string, number>;
  per_job: string[];
  workflows: WorkflowRow[];
  packages: PackageRow[];
  servers: ServerRow[];
};
export type Factors = { factors: Own; suggested: Own; samples: Own; defaults: Own };

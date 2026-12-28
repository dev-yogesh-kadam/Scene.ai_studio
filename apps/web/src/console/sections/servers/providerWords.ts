// The Providers part of Servers & APIs, in words and types: what the console is sent by /api/admin/providers
// (backend/scene/api/providers.py) and how a key's check and status are said. A key itself is never sent: only its
// label and last 4 characters.

import { unitsFromTyped } from '../../../common/creditTyping';

export type ProviderKey = {
  id: number; // below 0: set by an environment variable (fixed), shown but not changed here
  provider_id: number;
  label: string;
  last4: string;
  has_secret: boolean;
  active: boolean;
  priority: number;
  max_concurrent: number | null;
  daily_cap: number | null;
  status: 'ok' | 'invalid' | 'no_credit' | 'rate_limited' | 'unknown';
  cooldown_until: number | null;
  last_error: string;
  last_checked: number | null;
  last_used: number | null;
  fixed: boolean;
  credits: { available?: number; used_today?: number } | null;
  usd?: KeyDollars | null; // OpenRouter: US dollars on the key's own limit, never studio credits
  eleven?: ElevenPlan | null; // ElevenLabs: the plan and its own credits, never called credits alone
  alerts: string[];
  mode: string; // "live" or "test", as the provider said
  said_max_concurrent: number | null;
  unlocks?: Unlocked[]; // a Scene provider's key: the models it unlocks, by capability
};

/** What OpenRouter says of a key's own spending limit, in US dollars (null: no limit, or not said). */
export type KeyDollars = { limit: number | null; left: number | null; used: number | null; resets: string };

/** What ElevenLabs says of a key's plan: its name, and ElevenLabs credits used, in the plan and left, until `resets`. */
export type ElevenPlan = {
  tier: string;
  plan: string;
  used: number | null;
  limit: number | null;
  left: number | null;
  resets_at: number | null;
  resets: string; // "01 Jan 2027"
};

/** One capability a key unlocks, with its models. */
export type Unlocked = { capability: string; words: string; models: { id: string; name: string }[] };

/** One line of a paste of several keys, as /keys/many answered it. */
export type ManyResult = { line: number; label: string; saved: boolean; check: Check; words?: string };

/** One capability of What makes what (/api/admin/providers/capabilities): the models that make it, and their keys. */
export type Capability = {
  capability: string;
  words: string;
  models: { id: string; name: string; providers: string[]; keys: { label: string; mode: string; status: string }[] }[];
  live: boolean; // a live key makes it (not only test keys)
  state: 'provider' | 'none';
};

export type CoverageData = { capabilities: Capability[] };

/** "Video: Seedance 2.5, Kling 3 · Voiceover: Speech". */
export function unlockWords(unlocks: Unlocked[] | undefined): string {
  return (unlocks ?? []).map((u) => `${u.words}: ${u.models.map((m) => m.name).join(', ')}`).join(' · ');
}

/** "Saved", "Already here as Video key", or the check's words, for one pasted line. */
export function manyWords(r: ManyResult): string {
  if (r.words) return r.words;
  if (r.saved)
    return r.check.ok ? 'Saved · ' + checkWords(r.check) : 'Saved, though ' + checkWords(r.check).replace(/^It/, 'it');
  return checkWords(r.check);
}

export type Provider = {
  id: number;
  kind: string;
  kind_name: string;
  name: string;
  base_url: string;
  active: boolean;
  priority: number;
  legacy: string;
  keys: ProviderKey[];
  models: number;
  agent: boolean;
  keyless?: boolean; // no key and no address: Claude on this PC
  one_only?: boolean; // one of its kind, always listed (OpenRouter): switched off, never removed
  catalog?: CatalogModel[]; // OpenRouter: every model of its allow-list, offered or not and why
};

/** One OpenRouter model on its card: a video or a picture model, offered now or not (and why), and who it is offered to. */
export type CatalogModel = {
  id: string;
  name: string;
  kind?: 'video' | 'image'; // missing: a video model (the card before picture models)
  offered: boolean;
  why: string;
  workflow: string;
  audience: 'everyone' | 'admins' | 'off';
};

/** "33 of 37 video models offered · all admins only" for OpenRouter's card. */
/** The card's picture models (kind "image"); the rest are its video models. */
export const pictureModels = (models: CatalogModel[]) => models.filter((m) => m.kind === 'image');
export const videoModels = (models: CatalogModel[]) => models.filter((m) => m.kind !== 'image');

export function catalogWords(models: CatalogModel[]) {
  const pictures = pictureModels(models);
  const offered = models.filter((m) => m.offered);
  const open = offered.filter((m) => m.audience === 'everyone').length;
  const who = !offered.length
    ? ''
    : open === 0
      ? ' · admins only'
      : open === offered.length
        ? ' · offered to everyone'
        : ` · ${open} offered to everyone`;
  if (!pictures.length) return `${offered.length} of ${models.length} video models offered${who}. Paid per clip.`;
  const videos = videoModels(models);
  const count = (list: CatalogModel[]) => `${list.filter((m) => m.offered).length} of ${list.length}`;
  return `${count(videos)} video and ${count(pictures)} picture models offered${who}. Paid per clip or picture.`;
}

export type Check = {
  ok: boolean;
  status: string;
  error: string;
  models: number;
  credits?: number | null;
  usd?: KeyDollars | null;
  eleven?: ElevenPlan | null;
  alerts?: string[];
};

export type ProvidersData = {
  kinds: Record<string, string>;
  self_hosted: string[];
  keyless?: string[]; // the kinds with no key (claude_local)
  built_in?: string[]; // the kinds the studio makes itself, one each, never added here
  one_only?: string[]; // the kinds with one provider made by the studio (openrouter): never a second "New: …"
  providers: Provider[];
  agent_provider: number | null;
  testing: string;
  check?: Check;
  saved?: boolean | number; // one key: whether it was saved; several: how many were
  results?: ManyResult[];
  provider_id?: number | null; // the provider a key was added to (made by the first key of a new one)
};

export const STATUS_WORDS: Record<string, string> = {
  ok: 'Works',
  invalid: 'Invalid: paste a new key, or remove it',
  no_credit: 'Out of credit',
  rate_limited: 'Rate limited',
  unknown: 'Not checked yet',
};

const plural = (n: number, word: string) => `${n.toLocaleString('en-US')} ${word}${n === 1 ? '' : 's'}`;

/** "Works · 22 models · 91,296 credits", or "It does not work: <the provider's words>". */
export function checkWords(check: Check): string {
  if (!check.ok) return 'It does not work: ' + (check.error || 'no reason given');
  return [
    'Works',
    plural(check.models, 'model'),
    typeof check.credits === 'number' ? plural(check.credits, 'credit') : '',
    dollarsWords(check.usd),
    elevenWords(check.eleven),
    ...(check.alerts ?? []),
  ]
    .filter(Boolean)
    .join(' · ');
}

/** How one key is now, in a few words: its status, a cooldown's end, its mode and credits. */
export function keyWords(key: ProviderKey, now = Date.now() / 1000): string {
  const resting = key.cooldown_until && key.cooldown_until > now ? Math.ceil((key.cooldown_until - now) / 60) : 0;
  return [
    key.active ? (STATUS_WORDS[key.status] ?? key.status) : 'Off',
    resting ? `resting ${resting} min` : '',
    key.mode === 'test' ? 'test key' : '',
    typeof key.credits?.available === 'number' ? plural(key.credits.available, 'credit') : '',
    dollarsWords(key.usd),
    elevenWords(key.eleven),
  ]
    .filter(Boolean)
    .join(' · ');
}

const usd = (n: number) => '$' + n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** "US$42.50 left of a US$50.00 limit", "No spending limit", or "" when the key says nothing in dollars. */
export function dollarsWords(d: KeyDollars | null | undefined): string {
  if (!d) return '';
  if (d.limit == null) return 'No spending limit';
  const left = d.left == null ? '' : `US${usd(d.left)} left of a `;
  return `${left}US${usd(d.limit)} limit${d.resets ? ` (resets ${d.resets})` : ''}`;
}

/** "Scale plan · 1,812,000 ElevenLabs credits left of 2,000,000 · resets 01 Jan 2027", or "" when not said. */
export function elevenWords(e: ElevenPlan | null | undefined): string {
  if (!e) return '';
  const n = (v: number) => Math.round(v).toLocaleString('en-US');
  return [
    e.plan ? `${e.plan} plan` : '',
    e.left == null ? '' : `${n(e.left)} ElevenLabs credits left` + (e.limit == null ? '' : ` of ${n(e.limit)}`),
    e.resets ? `resets ${e.resets}` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

/** The dot's colour class for a key. */
export function keyDot(key: ProviderKey): string {
  if (!key.active) return '';
  if (key.status === 'ok') return 'online';
  return key.status === 'unknown' ? '' : 'offline';
}

/** "Some value", or null when the field was left empty; throws on what is not a whole number. */
/** A daily cap typed in credits (one decimal) as stored units (Task 8); empty is none; saved unchanged, what was stored. */
export function capOrNull(text: string, was?: number | null): number | null {
  const found = unitsFromTyped(text, { was });
  if (found.error) throw new Error(`Daily cap: ${found.error}`);
  if (found.units != null && found.units < 0) throw new Error('Daily cap: 0 or more credits.');
  return found.units ?? null;
}

export function wholeOrNull(text: string): number | null {
  const t = text.trim();
  if (!t) return null;
  if (!/^\d+$/.test(t)) throw new Error(`"${t}" is not a whole number.`);
  return Number(t);
}

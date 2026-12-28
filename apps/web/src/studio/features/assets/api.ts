// A project's Assets (backend/scene/api/project_assets.py): one place of its own under each project, apart from its
// modules, for the characters, places, props, voices and scripts every module can take a copy of.

import { api } from '../../../common/api';

/** One asset, as GET /api/projects/{id}/assets lists it: a NeuralCore entry of the place, with its looks. */
export type Asset = {
  id: number;
  name: string;
  tag: string; // character, background, prop, outfit, style, voice, script, other
  type: string; // as people say it: location for background
  kind: string; // image, video, audio, text
  about: string;
  use_note: string;
  created: number;
  variant?: string;
  version: number;
  looks: Asset[];
  used_in: number[]; // the modules that have a copy
  in_module: number | null; // with ?module=: that module's copy of it
  copies?: AssetCopy[]; // where each copy is used, with the version it has
};

/** A module's copy of an asset: the version it has, and whether a newer one is there (offered: not kept instead). */
export type AssetCopy = { module: number; entry: number; version: number; newer: boolean; offered: boolean };

export type AssetModule = { id: number; ref: string; name: string; number: number };

export type Assets = {
  place: { id: number; ref: string; name: string } | null;
  project: { id: number; ref: string; name: string; role: string };
  may_add: boolean;
  entries: Asset[];
  counts: Record<string, number>;
  groups: { tag: string; label: string; count: number }[];
  modules: AssetModule[];
  updated: number | null;
  module_one: { items: number; covers: { id: number; kind: string }[] };
};

export type ModuleHolds = {
  module: { id: number; ref: string; name: string };
  items: { id: number; name: string; kind: string; created: number }[];
  entries: { id: number; name: string; type: string; kind: string; source?: number | null }[];
};

/** The groups of the page, in order, and the words for a count of each ("2 characters"). */
export const GROUPS: { tag: string; label: string; one: string; many: string; icon: string }[] = [
  { tag: 'character', label: 'Characters', one: 'character', many: 'characters', icon: 'people' },
  { tag: 'background', label: 'Locations', one: 'location', many: 'locations', icon: 'map' },
  { tag: 'prop', label: 'Props', one: 'prop', many: 'props', icon: 'target' },
  { tag: 'outfit', label: 'Outfits', one: 'outfit', many: 'outfits', icon: 'layers' },
  { tag: 'style', label: 'Styles', one: 'style', many: 'styles', icon: 'sliders' },
  { tag: 'voice', label: 'Voices and sound', one: 'voice', many: 'voices', icon: 'audio' },
  { tag: 'script', label: 'Scripts and documents', one: 'script', many: 'scripts', icon: 'book' },
  { tag: 'other', label: 'Other', one: 'other', many: 'others', icon: 'image' },
];

export const assetsKey = (project: number, module = 0) => ['assets', project, module] as const;

export const assetsOf = (project: number, module = 0) =>
  api<Assets>(`/api/projects/${project}/assets` + (module ? `?module=${module}` : ''));

/** The project's Assets place, made now if it has none. */
export const placeOf = (project: number) =>
  api<{ id: number; ref: string; name: string }>(`/api/projects/${project}/assets/place`, { method: 'POST' });

/** Copies of these assets in a module's NeuralCore (free; one taken twice is the copy it has). */
export const copyIntoModule = (project: number, module: number, assets: number[]) =>
  api<{ added: number[]; already: number[]; entries: { id: number; name: string; kind: string; source: number }[] }>(
    `/api/projects/${project}/assets/use`,
    { method: 'POST', json: { module, assets } },
  );

export const moduleHolds = (project: number, module = 0) =>
  api<ModuleHolds>(`/api/projects/${project}/assets/module` + (module ? `?module=${module}` : ''));

/** Files and NeuralCore entries of a module copied into Assets: the module doesn't change. */
export const takeFromModule = (project: number, module: number, items: number[], entries: number[], type = '') =>
  api<{ added: number[] }>(`/api/projects/${project}/assets/take`, {
    method: 'POST',
    json: { module, items, entries, ...(type ? { type } : {}) },
  });

/** A module's NeuralCore entry kept in its project's Assets. */
export const saveEntryToAssets = (entry: number) =>
  api<{ asset: number; place: { id: number; ref: string } }>(`/api/kit/${entry}/to-assets`, { method: 'POST' });

/** An uploaded file as an asset: its type guessed from the file unless given. */
export function uploadAsset(place: number, file: File, type = '') {
  const data = new FormData();
  data.append('file', file, file.name);
  data.append('name', file.name.replace(/\.[^.]+$/, '').slice(0, 60));
  const guessed = /^audio\//.test(file.type)
    ? 'voice'
    : /\.(txt|md|docx|pdf|srt)$/i.test(file.name)
      ? 'script'
      : 'other';
  data.append('type', type || guessed);
  data.append('project_id', String(place));
  return api<{ id: number }>('/api/kit', { method: 'POST', body: data });
}

/** A library item kept as an asset (a copy: the item stays where it is). */
export const libraryItemToAssets = (place: number, item: { id: number; name: string }, type = '') =>
  api<{ id: number }>('/api/kit', {
    method: 'POST',
    json: { project_id: place, item: item.id, name: item.name.slice(0, 60), ...(type ? { type } : {}) },
  });

/** "2 characters · 1 location": the counts by type, in the groups' order. */
export function countWords(counts: Record<string, number>) {
  return GROUPS.filter((g) => counts[g.tag]).map((g) => ({
    tag: g.tag,
    n: counts[g.tag],
    words: counts[g.tag] === 1 ? g.one : g.many,
  }));
}

/** "Module 1 and Module 2": the names of the modules an asset (or any of them) is used in. */
export function usedIn(ids: number[], modules: AssetModule[]) {
  const names = modules.filter((m) => ids.includes(m.id)).map((m) => m.name);
  if (names.length <= 1) return names[0] || '';
  return names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1];
}

export const assetFile = (id: number) => `/api/kit/${id}/file`;

/** Update: a module's copy brought up to its asset's newest version (free; nothing is read again). */
export const updateCopy = (entry: number, confirm = false) =>
  api<{ entry: unknown }>(`/api/kit/${entry}/update-copy`, { method: 'POST', json: confirm ? { confirm: true } : {} });

/** Keep this one: the module keeps its version; the notice comes back with the asset's next version. */
export const keepCopy = (entry: number) => api<{ ok: true }>(`/api/kit/${entry}/keep-copy`, { method: 'POST' });

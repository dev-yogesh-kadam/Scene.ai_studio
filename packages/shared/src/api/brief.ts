// Task 51: the brief card's calls, in a file of their own so they load with the card (lazily), never in the first load.

import { api } from './client';

/** Task 51: the brief one module (or a project's main canvas) works to (backend api/brief.py). */
export type BriefView = {
  project: Record<string, unknown>;
  module: Record<string, unknown>;
  fields: Record<string, unknown>;
  own: string[];
  versions: { project: number; module: number };
  can_edit: boolean;
  where: 'module' | 'project' | 'assets';
  labels: Record<string, string>;
  makes: string[];
};
export const briefRead = (project: number) => api<BriefView>('/api/brief/' + project);
export const briefSave = (
  project: number,
  scope: 'project' | 'module',
  fields: Record<string, unknown>,
  version: number,
) => api<BriefView>('/api/brief/' + project, { method: 'PUT', json: { scope, fields, version } });

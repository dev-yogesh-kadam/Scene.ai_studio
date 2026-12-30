// Projects and modules.
import { request } from './client';
import type { ProjectDetail, ProjectRow } from '../types/api';

/** Every project and module you have or that was shared with you. */
/** `org`: for a Studio admin, also every project of an organization they opened and are not in (Task 32). */
export function listProjects(org = '') {
  return request<{ projects: ProjectRow[] }>('/api/projects' + (org ? '?org=' + encodeURIComponent(org) : ''));
}

export function getProject(id: number) {
  return request<ProjectDetail>(`/api/projects/${id}`);
}

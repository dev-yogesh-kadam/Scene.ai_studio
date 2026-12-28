// Projects and modules.
import { request } from './client';
import type { ProjectDetail, ProjectRow } from '../types/api';

/** Every project and module you have or that was shared with you. */
export function listProjects() {
  return request<{ projects: ProjectRow[] }>('/api/projects');
}

export function getProject(id: number) {
  return request<ProjectDetail>(`/api/projects/${id}`);
}

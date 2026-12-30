// The project (and module) a page's address names, for the shell's bar (Project › Module) and the project's menu. Apart
// from the menu itself (ProjectMenu.tsx), which is loaded only on a project's canvas.

import { useQuery } from '@tanstack/react-query';
import { useLocation } from 'react-router';
import { listProjects } from '@scene/shared/api/projects';
import type { ProjectRow } from '@scene/shared/types/api';
import { placeIds } from '../place';
import { visitingRef } from '../orgs';

/** The project (and module) the address names, from the projects list; null on a page that names none. */
export function useOpenProject() {
  const location = useLocation();
  const ids = placeIds(location.pathname);
  const ref = ids.module || ids.project;
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: () => listProjects(visitingRef()).then((found) => found.projects),
    enabled: !!ref,
  });
  const rows = projects.data ?? [];
  const here = rows.find((p) => p.ref === ref) ?? null;
  const top = here ? (here.parent_id ? (rows.find((p) => p.id === here.parent_id) ?? null) : here) : null;
  return { here, top, rows };
}

/** A module's name: a module's own, or for the project's own canvas its canvas name ("Module 1"). */
export const moduleName = (p: ProjectRow) => (p.parent_id ? p.name : p.canvas_name || 'Module 1');

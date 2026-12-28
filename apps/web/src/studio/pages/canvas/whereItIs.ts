// Where an item is when it is not on the canvas open now (Task 29 Fix 4), so the note can say it truly: gone from the
// library; in a module (named, with its address when the person may open it); kept with a conversation of this module
// (a working file of its run); or, when nothing more is known, only that it is not on this canvas. The server's own
// record of the item says which: its project_id and run.

import { oneItem } from '@scene/shared/api/items';
import { api } from '../../../common/api';
import type { Item } from '../../../common/media/item';
import { placePath } from '../../place';

type ProjectPage = {
  project: { id: number; ref: string; name: string };
  modules: { id: number; ref: string; name: string }[];
};

/** gone: no longer in the library (or not the person's to open). module and path: the module it is in, and its
 *  address when the person may open it. kept: a working file of a conversation of this module. None of them: it is only
 *  known not to be on this canvas. */
export type Where = { gone?: boolean; module?: string; path?: string; kept?: boolean };

/** project: the module (or project canvas) open now, 0 for All work. */
export async function whereItIs(id: number, project: number): Promise<Where> {
  let item: Item & { run?: string | null };
  try {
    item = await oneItem<Item & { run?: string | null }>(id);
  } catch {
    return { gone: true };
  }
  if (!item.project_id) return {}; // in no project: it is not on this canvas, and that is all that is known
  if (item.project_id === project) return item.run ? { kept: true } : {};
  // in another module, or seen from All work: which one, from the project's own page, when the person may open it
  try {
    const page = await api<ProjectPage>(`/api/projects/${item.project_id}`);
    const module = page.modules.find((m) => m.id === item.project_id);
    if (!module) return { module: item.project_name || 'another module' };
    return {
      module: `${page.project.name} › ${module.name}`,
      path: placePath('/canvas', { ref: module.ref, parent_ref: page.project.ref }),
    };
  } catch {
    return { module: item.project_name || 'another module' }; // not one the person may open: no button
  }
}

// What the canvas tests start from: a project with two shots of their own, one numbered shot with two takes, and a
// NeuralCore entry made from the first picture (so that picture sits on the Characters board, not in a shot row).

import { expect, type Page } from '@playwright/test';
import { done, makeImage } from './signin';

export type Seeded = { id: number; ref: string; items: Record<string, number> };

/** The signed-in person's first organization (since 0039 projects are made only in one), made when they have none. */
export async function orgOf(page: Page) {
  const found = (await (await page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] };
  if (found.orgs.length) return found.orgs[0];
  const made = await page.request.post('/api/orgs', { data: { name: 'Test team' } });
  expect(made.ok(), await made.text()).toBe(true);
  return (await made.json()) as { ref: string; name: string };
}

export async function project(page: Page, name: string) {
  const org = await orgOf(page);
  const answer = await page.request.post('/api/projects', { data: { name, org: org.ref } });
  expect(answer.ok(), await answer.text()).toBe(true);
  return (await answer.json()) as { id: number; ref: string };
}

export async function seedCanvas(page: Page, name: string): Promise<Seeded> {
  // Made once per run: a test file started again after a failure finds the project it made before.
  const known = (await (await page.request.get('/api/projects')).json()) as {
    projects: { id: number; ref: string; name: string }[];
  };
  const before = known.projects.find((p) => p.name === name);
  if (before) {
    const library = (await (await page.request.get(`/api/library?project=${before.id}`)).json()) as {
      items: { id: number; name: string }[];
    };
    const items = Object.fromEntries(library.items.map((i) => [i.name, i.id]));
    if (['First', 'Second', 'Take A', 'Take B'].every((n) => n in items))
      return { id: before.id, ref: before.ref, items };
  }
  const place = await project(page, name);
  const items: Record<string, number> = {};
  for (const [title, extra] of [
    ['First', {}],
    ['Second', {}],
    ['Take A', { shot_number: 1 }],
    ['Take B', { shot_number: 1 }],
  ] as const) {
    const job = await makeImage(page, { name: title, project_id: place.id, ...extra });
    await done(page, job.id);
    const library = (await (await page.request.get(`/api/library?project=${place.id}`)).json()) as {
      items: { id: number; job_id: string }[];
    };
    items[title] = library.items.find((i) => i.job_id === job.id)!.id;
  }
  const kit = await page.request.post('/api/kit', {
    data: { project_id: place.id, name: 'Meera', type: 'character', item: items.First },
  });
  expect(kit.ok()).toBe(true);
  return { ...place, items };
}

/** The canvas's saved layout (GET /api/boards/canvas). */
export async function canvasBoard(page: Page, projectId: number) {
  const answer = (await (await page.request.get(`/api/boards/canvas?project=${projectId}`)).json()) as {
    data: {
      rows?: { id: number; name: string; keys: (string | number)[]; shot?: number }[];
      count?: number;
      picks?: Record<string, { key: number | string; count: number }>;
    };
  };
  return answer.data;
}

/** A click on an empty spot of the canvas, as a person does before using its keys: on a fresh canvas with the Agent
 *  tab open, the agent's message box has the cursor (AgentTabs.tsx), so keys are typed there until the canvas is
 *  clicked. The spot is one where the canvas itself is under the pointer (no frame, button, bar, panel or note). */
export async function clickEmptyCanvas(page: Page) {
  const spot = await page.evaluate(() => {
    const stage = document.querySelector('[data-tool]');
    if (!stage) return null;
    const box = stage.getBoundingClientRect();
    const busy =
      'button, a, input, textarea, [contenteditable], [data-picture], [role="toolbar"], [role="complementary"], [role="dialog"], [role="group"]';
    for (let fy = 0.9; fy > 0.1; fy -= 0.05)
      for (let fx = 0.15; fx < 0.9; fx += 0.05) {
        const x = box.left + box.width * fx;
        const y = box.top + box.height * fy;
        const under = document.elementFromPoint(x, y);
        if (under && stage.contains(under) && !under.closest(busy)) return { x, y };
      }
    return null;
  });
  expect(spot, 'an empty spot of the canvas').not.toBeNull();
  await page.mouse.click(spot!.x, spot!.y);
}

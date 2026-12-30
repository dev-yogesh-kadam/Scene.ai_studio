// What the Home page part of Site media reads, how an item is opened in the studio's viewer, and its upload.

import { reasonOf, unauthorized } from '@scene/shared/api/client';
import type { Item } from '../../../common/media/item';

export type ShowItem = {
  key: string;
  from?: number;
  kind: string;
  name: string;
  section: string;
  show_prompt?: boolean;
  prompt?: string;
  workflow?: string;
  workflow_title?: string;
  added?: number;
  width?: number;
  height?: number;
  duration?: number;
};
export type Data = { sections: string[]; items: ShowItem[]; limit: number };
export const BASE = '/api/admin/showcase';

/** An item as the studio's viewer reads it (showcase.public on the server). */
export const viewed = (item: ShowItem) =>
  ({
    id: item.key,
    kind: item.kind,
    name: item.name,
    workflow: item.workflow || '',
    created: item.added,
    settings: {
      workflow_title: item.workflow_title,
      ...(item.show_prompt && item.prompt ? { prompt: item.prompt } : {}),
    },
    context: { width: item.width, height: item.height, duration: item.duration },
  }) as unknown as Item;

export function moved<T>(list: T[], at: number, by: number) {
  const next = [...list];
  const [item] = next.splice(at, 1);
  next.splice(Math.max(0, Math.min(next.length, at + by)), 0, item);
  return next;
}

/** Upload one file to "Made on Scene.ai" (Task 35A: upload only), into `section` ('' for none), at the end:
 *  `onProgress` hears the share sent (0 to 1), `onSent` when it is all sent and the server converts it. Resolves with
 *  the section's data. */
export function uploadShowcase(
  file: File,
  section: string,
  onProgress: (share: number) => void,
  onSent: () => void,
): Promise<Data> {
  const form = new FormData();
  form.append('section', section);
  form.append('file', file, file.name);
  return new Promise<Data>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE}/upload`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total) onProgress(e.loaded / e.total);
    };
    xhr.upload.onload = () => onSent();
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        // not JSON: a proxy's own page (one that refuses large uploads)
      }
      if (xhr.status === 200 && body) return resolve(body as Data);
      if (xhr.status === 401) unauthorized(BASE);
      if (xhr.status === 413 && !body)
        return reject(new Error(`${file.name} is too large for the way this console is reached.`));
      reject(
        new Error(body ? reasonOf(xhr.status, body) : `${file.name} was not uploaded (${xhr.status}). Try again.`),
      );
    };
    xhr.onerror = () => reject(new Error("Can't reach the studio. Check your connection and try again."));
    xhr.send(form);
  });
}

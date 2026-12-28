// "Plan it" and "Start" on Home (Task 25): a new project in the organization shown, named from the prompt's first words;
// what was attached is filed on its Main canvas; then the project's page opens with the brief in the navigation's
// state. Its Scene Director panel sends the brief once, as if it had been typed there (ProjectPage, Director.tsx). The
// Director plans; nothing is made until a module's plan is approved, as on the project page.

import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { placePath } from '../../place';
import { briefOf, nameFrom, type Kind } from './kinds';

/** What the project page is handed: the brief for its Scene Director. */
export type Handed = { director: string };

export function useStartFilm(org: string | undefined) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const start = async (prompt: string, kind: Kind | null, files: File[] = []) => {
    if (!org || busy || !prompt.trim()) return;
    setBusy(true);
    setError('');
    try {
      const made = await api<{ id: number; ref: string }>('/api/projects', {
        method: 'POST',
        json: { name: nameFrom(prompt), org },
      });
      for (const file of files) {
        const form = new FormData();
        form.append('file', file);
        form.append('project_id', String(made.id));
        await api('/api/library/upload', { method: 'POST', body: form });
      }
      void client.invalidateQueries({ queryKey: ['projects'] });
      const handed: Handed = { director: briefOf(prompt, kind) };
      void navigate(placePath('/project', made), { state: handed });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  return { start, busy, error };
}

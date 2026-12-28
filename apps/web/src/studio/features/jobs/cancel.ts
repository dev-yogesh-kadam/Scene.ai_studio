// Cancelling a job. A paid model's clip that was already sent (Seedance 2.6 through OpenRouter) is made and charged
// anyway: the studio answers 409 with the question, and only on "Stop waiting" is it asked again with confirm, which
// stops waiting for it (the clip still goes into the library). See backend/scene/jobs.py, JobManager.remove.

import { ApiError, api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';

/** Cancel (or take off the list) one job, asking first when it is a paid clip already being made. Resolves true when
 *  something was done, false when the person kept waiting. */
export async function cancelJob(path: string): Promise<boolean> {
  try {
    await api(path, { method: 'DELETE' });
    return true;
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 409) throw e;
    const yes = await ask({ title: e.message, confirm: 'Stop waiting', cancel: 'Keep waiting' });
    if (!yes) return false;
    await api(path + '?confirm=true', { method: 'DELETE' });
    return true;
  }
}

import { afterEach, describe, expect, it, vi } from 'vitest';

const asked: string[] = [];
let answer = true;
vi.mock('../../../common/components/Dialog', () => ({
  ask: vi.fn(async (q: { title: string }) => {
    asked.push(q.title);
    return answer;
  }),
}));

import { cancelJob } from './cancel';

const QUESTION = 'This clip is already being made and will still be charged. Stop waiting for it?';

function serve(...statuses: number[]) {
  const sent: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      sent.push(String(input));
      const status = statuses.shift() ?? 200;
      return new Response(JSON.stringify(status === 409 ? { detail: QUESTION } : { ok: true }), {
        status,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return sent;
}

describe('cancelling a job', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    asked.length = 0;
  });

  it('cancels at once when the studio does not ask', async () => {
    const sent = serve(200);
    expect(await cancelJob('/api/jobs/a1')).toBe(true);
    expect(sent).toEqual(['/api/jobs/a1']);
    expect(asked).toEqual([]);
  });

  it('asks first for a paid clip already being made, and stops waiting only on yes', async () => {
    answer = true;
    let sent = serve(409, 200);
    expect(await cancelJob('/api/jobs/a1')).toBe(true);
    expect(asked).toEqual([QUESTION]);
    expect(sent).toEqual(['/api/jobs/a1', '/api/jobs/a1?confirm=true']);
    answer = false;
    sent = serve(409);
    expect(await cancelJob('/api/jobs/a2')).toBe(false);
    expect(sent).toEqual(['/api/jobs/a2']);
  });
});

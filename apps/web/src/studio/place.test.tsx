import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RouterProvider, createMemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { makeQueryClient } from './App';
import { PlaceGate } from './place';
import { SessionGate } from './session';

const PRJ = 'PRJ7fK2mQ9xLt4wA';
const MOD = 'MODa83JdpQ0zR1cX';
const ADA = { id: 1, email: 'ada@example.com', name: 'Ada', role: 'user', credits: 10, created: 0, mfa_enabled: 0 };

type Answer = { status?: number; body: unknown } | (() => Promise<Response>);
let calls: string[] = [];

function serve(answers: Record<string, Answer>) {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      calls.push(String(input));
      const path = String(input).split('?')[0];
      const found = answers[path] ?? { status: 404, body: { detail: 'Not Found' } };
      if (typeof found === 'function') return found();
      return new Response(JSON.stringify(found.body), {
        status: found.status ?? 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
}

function open(path: string) {
  const client = makeQueryClient();
  const router = createMemoryRouter(
    [
      {
        path: '*',
        element: (
          <SessionGate
            signedIn={
              <PlaceGate>
                <p>The canvas</p>
              </PlaceGate>
            }
            signedOut={() => <p>Sign in</p>}
          />
        ),
      },
      { path: '/projects', element: <p>All projects page</p> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { client, router };
}

const ME = { body: ADA };
const PREFS = { body: {} };

describe('a link to a place', () => {
  beforeEach(() => vi.stubGlobal('WebSocket', class {}));
  afterEach(() => vi.unstubAllGlobals());

  it('shows a quiet loading state, then the canvas for someone in the project', async () => {
    let answer: (r: Response) => void = () => {};
    serve({
      '/api/auth/me': ME,
      '/api/prefs': PREFS,
      [`/api/refs/${MOD}`]: () => new Promise<Response>((done) => (answer = done)),
    });
    open(`/canvas/${PRJ}/module/${MOD}`);
    const slow = { timeout: 5000 }; // a busy machine (the backend suite beside it) can take a while to draw
    expect(await screen.findByText('Loading…', {}, slow)).toBeInTheDocument();
    await waitFor(() => expect(calls).toContain(`/api/refs/${MOD}?project=${PRJ}`), slow);
    answer(new Response(JSON.stringify({ id: 7 }), { headers: { 'Content-Type': 'application/json' } }));
    expect(await screen.findByText('The canvas', {}, slow)).toBeInTheDocument();
    expect(calls).toContain(`/api/refs/${MOD}?project=${PRJ}`); // the module must be in the project the link names
  });

  it('says Access required, with who is signed in and no word about the project', async () => {
    serve({ '/api/auth/me': ME, '/api/prefs': PREFS, [`/api/refs/${PRJ}`]: { status: 404, body: { detail: 'No such project.' } } });
    open(`/canvas/${PRJ}`);
    const heading = await screen.findByRole('heading', { level: 1, name: 'Access required' });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByText('ada@example.com')).toBeInTheDocument();
    expect(screen.queryByText('No such project.')).toBeNull();
    expect(screen.getByRole('button', { name: 'Switch account' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'All projects' })).toHaveAttribute('href', '/projects');
    expect(document.title).toBe('Access required · Scene.ai');
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });

  it("says Couldn't open, with Try again, when the studio fails or is out of reach", async () => {
    for (const failing of [{ status: 500, body: { detail: 'boom' } }, { status: 429, body: { detail: 'slow down' } }]) {
      let n = 0;
      serve({
        '/api/auth/me': ME,
        '/api/prefs': PREFS,
        [`/api/refs/${PRJ}`]: async () => {
          n += 1;
          const ok = n > 1;
          return new Response(JSON.stringify(ok ? { id: 3 } : failing.body), {
            status: ok ? 200 : failing.status,
            headers: { 'Content-Type': 'application/json' },
          });
        },
      });
      open(`/canvas/${PRJ}`);
      expect(await screen.findByRole('heading', { name: "Couldn't open this canvas" })).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
      expect(await screen.findByText('The canvas')).toBeInTheDocument();
      document.body.innerHTML = '';
    }
  });

  it('opens by itself when the user is added while Access required shows', async () => {
    let inIt = false;
    serve({
      '/api/auth/me': ME,
      '/api/prefs': PREFS,
      [`/api/refs/${PRJ}`]: async () =>
        new Response(JSON.stringify(inIt ? { id: 3 } : { detail: 'No such project.' }), {
          status: inIt ? 200 : 404,
          headers: { 'Content-Type': 'application/json' },
        }),
    });
    const { client } = open(`/canvas/${PRJ}`);
    await screen.findByRole('heading', { name: 'Access required' });
    inIt = true;
    // what live.ts does on library_changed
    await client.invalidateQueries({ queryKey: ['ref'], predicate: (q) => q.state.status === 'error' });
    expect(await screen.findByText('The canvas')).toBeInTheDocument();
  });

  it('Switch account signs out and stays at the same address', async () => {
    serve({
      '/api/auth/me': ME,
      '/api/prefs': PREFS,
      '/api/auth/logout': { body: {} },
      [`/api/refs/${PRJ}`]: { status: 404, body: { detail: 'No such project.' } },
    });
    const { router } = open(`/canvas/${PRJ}`);
    await userEvent.click(await screen.findByRole('button', { name: 'Switch account' }));
    expect(await screen.findByText('Sign in')).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/canvas/${PRJ}`);
    expect(calls).toContain('/api/auth/logout');
  });
  it('Request access sends the link and a note, then says the same thing whatever the link names', async () => {
    const sent: unknown[] = [];
    serve({
      '/api/auth/me': ME,
      '/api/prefs': PREFS,
      [`/api/refs/${MOD}`]: { status: 404, body: { detail: 'No such project.' } },
      '/api/access-requests': { body: { sent: true } },
    });
    const real = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      if (String(input).startsWith('/api/access-requests')) sent.push(JSON.parse(String(init?.body)));
      return real(input, init);
    });
    open(`/canvas/${PRJ}/module/${MOD}`);
    await userEvent.click(await screen.findByRole('button', { name: 'Request access' }));
    await userEvent.type(screen.getByLabelText('Note for the owner (optional)'), 'From the edit team');
    await userEvent.click(screen.getByRole('button', { name: 'Send request' }));
    expect(
      await screen.findByText("Request sent. If this link is right, the project's owner will see it."),
    ).toBeInTheDocument();
    expect(sent).toEqual([{ ref: MOD, project: PRJ, note: 'From the edit team' }]);
    expect(screen.queryByRole('button', { name: 'Request access' })).toBeNull();
    expect(localStorage.getItem(`scene.asked.1.${MOD}`)).toBe('1'); // remembered here, never asked of the server
    localStorage.clear();
  });
});

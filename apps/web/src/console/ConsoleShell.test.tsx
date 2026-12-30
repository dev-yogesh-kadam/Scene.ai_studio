// Task 45, Part 2: the console loads one section at a time. The section under the address loads (and only it); a
// section's own pages (a user, an organization, a model, a provider, a session) open on refresh and Back; the pointer
// resting on a menu item fetches that section before it is clicked.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RouterProvider, createMemoryRouter } from 'react-router';
import { ConsoleShell } from './ConsoleShell';
import { Failsafe } from './Failsafe';
import { sectionAt } from './sectionList';
import type { ConsoleUser } from './sections/shared/context';

// Each section stands in as a word: `loaded` says which sections' code was asked for, in order.
const { loaded, page } = vi.hoisted(() => {
  const loaded: string[] = [];
  const page = (id: string) => {
    loaded.push(id);
    return { default: () => `${id} section` };
  };
  return { loaded, page };
});
vi.mock('./sections/overview/Overview', () => page('overview'));
vi.mock('./sections/jobs/Jobs', () => page('jobs'));
vi.mock('./sections/system/System', () => page('system'));
vi.mock('./sections/users/Users', () => page('users'));
vi.mock('./sections/organizations/Organizations', () => page('organizations'));
vi.mock('./sections/moderation/Moderation', () => page('moderation'));
vi.mock('./sections/pricing/Pricing', () => page('pricing'));
vi.mock('./sections/economics/Economics', () => page('economics'));
vi.mock('./sections/workflows/Workflows', () => page('workflows'));
vi.mock('./sections/agent/Agent', () => page('agent'));
vi.mock('./sections/skills/Skills', () => page('skills'));
vi.mock('./sections/sitemedia/SiteMedia', () => page('sitemedia'));
vi.mock('./sections/servers/Servers', () => page('endpoints'));
// Roles stands in for a section that stops with an error when drawn.
vi.mock('./sections/roles/Roles', () => {
  page('roles');
  return {
    default: () => {
      throw new Error('Roles broke');
    },
  };
});
vi.mock('./sections/audit/Audit', () => page('audit'));
vi.mock('./sections/settings/Settings', () => page('settings'));

const ADMIN: ConsoleUser = { id: 1, name: 'Ada', email: 'ada@example.com', role: 'admin', studio: { port: 8080 } };

class Socket {
  static last: Socket | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: unknown = null;
  constructor() {
    Socket.last = this;
  }
  close() {}
}

function open(address: string) {
  const router = createMemoryRouter([{ path: '*', element: <ConsoleShell user={ADMIN} onSignOut={() => {}} /> }], {
    initialEntries: [address],
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', Socket);
  vi.stubGlobal(
    'fetch',
    vi.fn(() => new Promise<Response>(() => {})),
  );
  window.scrollTo = () => {};
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the console loads one section at a time', () => {
  it('opens the section under the address, loading no other, then another by its menu and Back', async () => {
    const router = open('/system');
    expect(await screen.findByText('system section')).toBeTruthy();
    expect(loaded.filter((id) => id !== 'system')).toEqual([]);
    expect(screen.getAllByRole('link').filter((a) => a.closest('nav'))).toHaveLength(16);
    fireEvent.click(screen.getByRole('link', { name: /Audit log/ }));
    expect(await screen.findByText('audit section')).toBeTruthy();
    expect(router.state.location.pathname).toBe('/audit');
    await act(() => router.navigate(-1));
    expect(await screen.findByText('system section')).toBeTruthy();
    expect(router.state.location.pathname).toBe('/system');
  });

  it("opens a section's own pages at their addresses (refresh)", async () => {
    for (const [address, section] of [
      ['/users/12', 'users'],
      ['/organizations/ORG12', 'organizations'],
      ['/workflows/video%2F%40seedance_2_5', 'workflows'],
      ['/endpoints/7', 'endpoints'],
      ['/sessions/SES12', 'agent'],
    ] as const) {
      const router = open(address);
      expect(await screen.findByText(`${section} section`)).toBeTruthy();
      expect(router.state.location.pathname).toBe(address);
      expect(sectionAt(address)?.id).toBe(section);
      document.body.innerHTML = '';
    }
  });

  it('fetches a section when the pointer rests on its menu item, not when it passes', async () => {
    open('/overview');
    expect(await screen.findByText('overview section')).toBeTruthy();
    const pricing = screen.getByRole('link', { name: /Pricing/ });
    const economics = screen.getByRole('link', { name: /Economics/ });
    fireEvent.pointerEnter(economics);
    fireEvent.pointerLeave(economics); // passing over it
    fireEvent.pointerEnter(pricing);
    await act(() => new Promise((done) => setTimeout(done, 250)));
    expect(loaded).toContain('pricing');
    expect(loaded).not.toContain('economics');
    expect(screen.getByText('overview section')).toBeTruthy(); // still where it was
  });
});

describe('what the console fetches later, and an error', () => {
  it('a note that arrives before the notes file is shown once the file is fetched', async () => {
    open('/overview');
    expect(await screen.findByText('overview section')).toBeTruthy();
    expect(screen.queryByText('Disk nearly full')).toBeNull();
    act(() =>
      Socket.last?.onmessage?.({ data: JSON.stringify({ news: [{ level: 'warning', text: 'Disk nearly full' }] }) }),
    );
    expect(await screen.findByText('Disk nearly full')).toBeTruthy();
  });

  it('Ctrl+K opens search, its file fetched when it opens or ahead', async () => {
    open('/overview');
    expect(await screen.findByText('overview section')).toBeTruthy();
    expect(screen.queryByRole('dialog', { name: 'Search' })).toBeNull();
    fireEvent.keyDown(document, { key: 'k', ctrlKey: true });
    expect(await screen.findByRole('dialog', { name: 'Search' })).toBeTruthy();
    expect(screen.getByPlaceholderText(/Search people, jobs/)).toBeTruthy();
  });

  it('a section that stops with an error shows a message and Reload; the menu stays, and another section opens', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {}); // React tells the error it caught
    open('/roles');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('This section stopped with an error.');
    expect(alert.textContent).toContain('Roles broke');
    const reload = vi.fn();
    vi.stubGlobal('location', { ...window.location, reload });
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }));
    expect(reload).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('link', { name: /Audit log/ }));
    expect(await screen.findByText('audit section')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('an error outside a section shows the console-wide message, not an empty page', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const Broken = () => {
      throw new Error('Shell broke');
    };
    render(
      <Failsafe where="console">
        <Broken />
      </Failsafe>,
    );
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('The console stopped with an error.');
    expect(alert.textContent).toContain('Shell broke');
    expect(screen.getByRole('button', { name: 'Reload' })).toBeTruthy();
  });
});

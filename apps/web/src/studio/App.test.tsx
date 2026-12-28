import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App, createRouter, makeQueryClient } from './App';

// The studio's answers, by path; anything else is a 404.
function serve(answers: Record<string, { status?: number; body: unknown }>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      const path = String(input).split('?')[0];
      const found = answers[path] ?? { status: 404, body: { detail: 'Not Found' } };
      return new Response(JSON.stringify(found.body), {
        status: found.status ?? 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
}

// A live connection that never opens: the shell polls instead.
class QuietSocket {
  static OPEN = 1;
  readyState = 0;
  onopen = null;
  onmessage = null;
  onclose = null;
  send() {}
  close() {}
}

const ADA = { id: 1, email: 'ada@example.com', name: 'Ada', role: 'admin', credits: 1250, created: 0, mfa_enabled: 0 };

function open(path: string) {
  history.replaceState(null, '', path);
  return render(<App client={makeQueryClient()} router={createRouter()} />);
}

describe('the studio', () => {
  beforeEach(() => vi.stubGlobal('WebSocket', QuietSocket));
  afterEach(() => vi.unstubAllGlobals());

  it('asks someone who is not signed in to sign in', async () => {
    serve({
      '/api/auth/me': { status: 401, body: { detail: 'Not signed in.' } },
      '/api/auth/state': { body: { first_run: false, signup_open: true } },
    });
    open('/library');
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).toBeInTheDocument();
    const card = document.querySelector<HTMLElement>('.auth-card')!; // the landing's sections below have their own buttons
    expect(within(card).getByRole('button', { name: 'Create an account' })).toBeInTheDocument();
  });

  it('opens Create account at /signup', async () => {
    serve({
      '/api/auth/me': { status: 401, body: {} },
      '/api/auth/state': { body: { first_run: true, signup_open: true } },
    });
    open('/signup');
    expect(await screen.findByRole('heading', { name: 'Set up Scene.ai' })).toBeInTheDocument();
  });

  it('draws the shell for a signed-in user: pages, balance, queue and account', async () => {
    serve({
      '/api/auth/me': { body: ADA },
      '/api/jobs': {
        body: {
          jobs: [
            { id: 'a', status: 'running' },
            { id: 'b', status: 'done' },
          ],
        },
      },
      '/api/status': { body: { page: 5 } },
      '/api/announcement': { body: {} },
      // Task 5: the balance is the organization's (the one shown), never the person's own
      '/api/orgs': {
        body: {
          orgs: [{ ref: 'ORGabcdefghijklm', name: 'North Films', role: 'owner', public_links: true, people: 1 }],
        },
      },
      '/api/orgs/ORGabcdefghijklm/credits': {
        body: { name: 'North Films', role: 'owner', balance: 1250, left_today: null, left_month: null },
      },
    });
    open('/home');
    const sidebar = await screen.findByRole('complementary', { name: 'Scene.ai' });
    expect(within(sidebar).getByRole('link', { name: 'Home' })).toHaveClass('on');
    expect(within(sidebar).getByRole('link', { name: 'All projects' })).toBeInTheDocument();
    expect(await within(sidebar).findByText('1 job in the queue')).toBeInTheDocument();
    expect(within(sidebar).queryByText(/render server/i)).toBeNull(); // there is none: every model is a provider's
    // Task 8: 1,250 stored units are 125 credits. Task 23: at the sidebar's foot, its name starting with what it shows.
    const balance = await screen.findByTitle('Credits of North Films');
    expect(balance).toHaveTextContent('125 credits');
    expect(balance).toHaveAccessibleName(/^125 credits of North Films/);
    expect(within(sidebar).getByTestId('credit-badge')).toBe(balance);
    expect(screen.getByRole('button', { name: /^Ada ?: your account$/ })).toHaveTextContent('Ada');
    expect(document.title).toBe('Home · Scene.ai');
  });

  // Task 29, Fix 1: where the bar runs across the top, the logo is the menu's button; no sidebar button beside it
  it('opens the menu from the logo on a page with the bar, and gives the focus back to it on Escape', async () => {
    serve({
      '/api/auth/me': { body: ADA },
      '/api/jobs': { body: { jobs: [{ id: 'a', status: 'running' }] } },
      '/api/announcement': { body: {} },
      '/api/orgs': { body: { orgs: [] } },
    });
    open('/project/PRJ7fK2mQ9xLt4wA');
    const bar = await screen.findByRole('banner');
    const logo = within(bar).getByRole('button', { name: 'Open the menu' });
    expect(logo).toHaveAttribute('aria-haspopup', 'menu');
    expect(logo).toHaveAttribute('aria-expanded', 'false');
    expect(logo.firstElementChild?.tagName).toBe('IMG'); // the logo itself is the button
    expect(bar.firstElementChild?.firstElementChild).toBe(logo); // at the far left
    // the dot that says jobs are running is on the logo
    await waitFor(() => expect(logo.querySelector('.app-menu-badge:not(.hidden)')).not.toBeNull());
    // the sidebar button (an icon alone) is gone
    expect(within(bar).queryByRole('link', { name: 'Home' })).toBeNull();
    expect(bar.querySelectorAll('img').length).toBe(1);
    fireEvent.click(logo);
    expect(logo).toHaveAttribute('aria-expanded', 'true');
    const menu = screen.getByRole('menu', { name: 'Pages' });
    expect(within(menu).getByRole('menuitem', { name: 'Home' })).toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toBe(within(menu).getAllByRole('menuitem')[0]));
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    await waitFor(() => expect(logo).toHaveAttribute('aria-expanded', 'false'));
    expect(document.activeElement).toBe(logo);
  });

  it('at a shared link, asks to sign in to open it, with Create account while sign-up is open', async () => {
    serve({
      '/api/auth/me': { status: 401, body: {} },
      '/api/auth/state': { body: { first_run: false, signup_open: true } },
    });
    open('/canvas/PRJ7fK2mQ9xLt4wA');
    expect(await screen.findByText('Sign in to open the shared canvas.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create an account' })).toBeInTheDocument();
    expect(location.pathname).toBe('/canvas/PRJ7fK2mQ9xLt4wA');
  });

  it('at a shared link with sign-up closed, says to ask the sender', async () => {
    serve({
      '/api/auth/me': { status: 401, body: {} },
      '/api/auth/state': { body: { first_run: false, signup_open: false } },
    });
    open('/canvas/PRJ7fK2mQ9xLt4wA/module/MODa83JdpQ0zR1cX');
    expect(
      await screen.findByText('No account? Ask the person who sent the link to get you invited.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create an account' })).toBeNull();
  });

  // Changed on purpose in Task 25 (I1): where signing in lands, Home, is also where an unknown address goes
  it('moves an address with no page to Home', async () => {
    serve({ '/api/auth/me': { body: ADA }, '/api/jobs': { body: { jobs: [] } }, '/api/announcement': { body: {} } });
    open('/nowhere');
    await waitFor(() => expect(location.pathname).toBe('/home'));
  });
});

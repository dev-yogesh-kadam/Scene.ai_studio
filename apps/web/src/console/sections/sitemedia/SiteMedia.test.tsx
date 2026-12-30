import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SiteMediaView } from './SiteMedia';
import type { AdminItem, Data } from './siteMediaData';

const clip = (key: string, extra: Partial<AdminItem> = {}): AdminItem => ({
  key,
  kind: 'video',
  src: `/api/site-media/file/${key}.mp4`,
  poster: `/api/site-media/file/${key}-poster.webp`,
  width: 1920,
  height: 1080,
  duration: 6.2,
  title: '',
  sentence: '',
  label: '',
  note: '',
  name: 'clip.mp4',
  ...extra,
});

const DATA: Data = {
  version: 'v1',
  places: {
    'landing-hero': [clip('k000000001', { title: 'Night market' }), clip('k000000002', { title: 'Rooftop' })],
    signin: [
      clip('k000000003', {
        kind: 'image',
        src: '/api/site-media/file/k000000003.webp',
        poster: '/api/site-media/file/k000000003.webp',
        duration: undefined,
        name: 'door.png',
      }),
    ],
  },
  limits: {
    'landing-hero': 4,
    'landing-plan': 3,
    'landing-takes': 4,
    'landing-same-face': 3,
    'landing-wall': 12,
    signin: 1,
    'home-hero': 4,
    welcome: 24,
    'first-steps': 4,
  },
};

type Sent = { url: string; method: string; body: unknown };

function serve() {
  const sent: Sent[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      sent.push({
        url: String(input),
        method: init?.method ?? 'GET',
        body: typeof init?.body === 'string' ? JSON.parse(init.body) : null,
      });
      return new Response(JSON.stringify(DATA), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  return sent;
}

/** An XMLHttpRequest the test plays: the upload's progress, its end, and the server's answer. */
class FakeXhr {
  static made: FakeXhr[] = [];
  upload: { onprogress: ((e: Partial<ProgressEvent>) => void) | null; onload: (() => void) | null } = {
    onprogress: null,
    onload: null,
  };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 0;
  responseText = '';
  method = '';
  url = '';
  body: FormData | null = null;
  constructor() {
    FakeXhr.made.push(this);
  }
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  send(body: FormData) {
    this.body = body;
  }
}

const group = (title: string) => screen.getByRole('region', { name: title });

function show(changed = vi.fn(async () => {}), confirm = vi.fn(async () => true)) {
  const fail = vi.fn();
  render(
    <SiteMediaView data={DATA} studio="http://studio.test:8080" changed={changed} confirm={confirm} fail={fail} />,
  );
  return { changed, confirm, fail };
}

describe('the Site media section', () => {
  beforeEach(() => {
    FakeXhr.made = [];
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('shows every place in the pages’ order, how full each is, and what an empty one shows', () => {
    serve();
    show();
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent);
    expect(titles).toEqual([
      'Landing · hero scenes',
      "Landing · How it works: the plan's shots",
      'Landing · How it works: takes of one shot',
      'Landing · the same face in three shots',
      'Landing · Made on Scene.ai wall',
      'Sign-in and sign-up · background',
      'Home · Screening Room hero',
      'Home · Welcome wall',
      'Home · First Steps examples',
    ]);
    const hero = group('Landing · hero scenes');
    expect(within(hero).getByText('2 of 4')).toBeInTheDocument();
    expect(
      within(hero)
        .getAllByRole('listitem')
        .map((li) => li.getAttribute('aria-label')),
    ).toEqual(['Night market', 'Rooftop']);
    expect(within(hero).getAllByText('Video · 6.2 s')).toHaveLength(2);
    expect(hero.querySelector('img')).toHaveAttribute('src', '/api/site-media/file/k000000001-poster.webp');
    expect(within(hero).getByRole('link', { name: 'Open Night market' })).toHaveAttribute(
      'href',
      '/api/site-media/file/k000000001.mp4',
    );
    // the words the hero's page shows, as boxes
    const first = within(hero).getAllByRole('listitem')[0];
    for (const label of ['Scene name', 'Example for "Make this"', 'Take card', 'Camera readout'])
      expect(within(first).getByLabelText(label)).toBeInTheDocument();
    expect(within(group('Landing · hero scenes')).getByRole('button', { name: /Upload/ })).toBeEnabled();
    // full: no more uploads; its pictures carry no words
    const signin = group('Sign-in and sign-up · background');
    expect(within(signin).getByText('1 of 1')).toBeInTheDocument();
    expect(within(signin).getByRole('button', { name: /Upload/ })).toBeDisabled();
    expect(within(signin).queryAllByRole('textbox')).toHaveLength(0);
    expect(within(signin).getByText('Picture')).toBeInTheDocument();
    // empty
    expect(within(group('Home · Welcome wall')).getByText(/^Empty: the Welcome wall shows its built-in/)).toBeVisible();
    expect(within(group("Landing · How it works: the plan's shots")).getByText('0 of 3')).toBeInTheDocument();
    // Task 35A: each place says where it shows, with a Preview of its page in a new tab
    const preview = within(hero).getByRole('link', { name: 'Preview Landing · hero scenes' });
    expect(preview).toHaveAttribute('href', 'http://studio.test:8080/');
    expect(preview).toHaveAttribute('target', '_blank');
    expect(within(hero).getByTestId('place-shows')).toHaveTextContent('Shows on: The landing page, at the top');
    expect(
      within(group('Home · Welcome wall')).getByRole('link', { name: 'Preview Home · Welcome wall' }),
    ).toHaveAttribute('href', 'http://studio.test:8080/home');
    expect(within(signin).getByRole('link', { name: 'Preview Sign-in and sign-up · background' })).toHaveAttribute(
      'href',
      'http://studio.test:8080/signin',
    );
    expect(screen.queryByText(/Add from library/)).not.toBeInTheDocument();
  });

  it('saves a word when it is done being typed, once', async () => {
    const sent = serve();
    const { changed } = show();
    const box = within(within(group('Landing · hero scenes')).getAllByRole('listitem')[0]).getByLabelText('Take card');
    await userEvent.type(box, '  Shot 02 ·   Take 3 {Enter}');
    await userEvent.tab(); // leaving the box after Enter does not save it again
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(sent).toEqual([
      { url: '/api/admin/site-media/k000000001', method: 'PUT', body: { label: 'Shot 02 · Take 3' } },
    ]);
  });

  it('moves an item later, to another place, and deletes it after asking', async () => {
    const sent = serve();
    const { confirm } = show();
    const hero = group('Landing · hero scenes');
    const [first, second] = within(hero).getAllByRole('listitem');
    expect(within(first).getByRole('button', { name: 'Show it earlier' })).toBeDisabled();
    expect(within(second).getByRole('button', { name: 'Show it later' })).toBeDisabled();
    await userEvent.click(within(first).getByRole('button', { name: 'Show it later' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({
      url: '/api/admin/site-media/order',
      method: 'PUT',
      body: { place: 'landing-hero', keys: ['k000000002', 'k000000001'] },
    });

    const move = within(second).getByRole('combobox', { name: 'Move to another place' });
    expect(within(move).getByRole('option', { name: 'Sign-in and sign-up · background (full)' })).toBeDisabled();
    expect(within(move).queryByRole('option', { name: 'Landing · hero scenes' })).toBeNull(); // not its own place
    await userEvent.selectOptions(move, 'home-hero');
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toEqual({ url: '/api/admin/site-media/k000000002', method: 'PUT', body: { place: 'home-hero' } });

    await userEvent.click(within(first).getByRole('button', { name: 'Delete' }));
    expect(confirm).toHaveBeenCalledWith(
      expect.stringMatching(/^Delete "Night market" from Landing · hero scenes\? Its files are deleted too\./),
    );
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent[2]).toMatchObject({ url: '/api/admin/site-media/k000000001', method: 'DELETE' });
  });

  it('keeps an item when the deletion is not confirmed; the last one says what the page shows then', async () => {
    const sent = serve();
    const confirm = vi.fn(async () => false);
    show(undefined, confirm);
    const signin = group('Sign-in and sign-up · background');
    await userEvent.click(within(signin).getByRole('button', { name: 'Delete' }));
    expect(confirm).toHaveBeenCalledWith(
      'Delete "door.png" from Sign-in and sign-up · background? Its files are deleted too. ' +
        'Visitors who already opened the page may keep a copy in their browser. ' +
        'Then sign-in and sign-up show their built-in background.',
    );
    await act(async () => {});
    expect(sent).toEqual([]);
  });

  it('uploads with its progress, then "Converting…", then shows the item', async () => {
    serve();
    let done = () => {};
    const changed = vi.fn(() => new Promise<void>((resolve) => (done = resolve)));
    show(changed);
    const wall = group('Landing · Made on Scene.ai wall');
    const file = new File([new Uint8Array(2048)], 'clip.mp4', { type: 'video/mp4' });
    fireEvent.change(within(wall).getByLabelText('Upload to Landing · Made on Scene.ai wall'), {
      target: { files: [file] },
    });
    const xhr = FakeXhr.made[0];
    expect([xhr.method, xhr.url]).toEqual(['POST', '/api/admin/site-media?place=landing-wall']);
    expect(xhr.body?.get('place')).toBe('landing-wall');
    expect((xhr.body?.get('file') as File).name).toBe('clip.mp4');
    expect(within(wall).getByRole('status')).toHaveTextContent('Uploading clip.mp4 · 0%');
    expect(within(wall).getByRole('button', { name: /Upload/ })).toBeDisabled();

    act(() => xhr.upload.onprogress?.({ lengthComputable: true, loaded: 42, total: 100 }));
    expect(within(wall).getByRole('status')).toHaveTextContent('Uploading clip.mp4 · 42%');
    act(() => xhr.upload.onload?.());
    expect(within(wall).getByRole('status')).toHaveTextContent('Converting clip.mp4…');

    xhr.status = 200;
    xhr.responseText = JSON.stringify(DATA);
    act(() => xhr.onload?.());
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(within(wall).getByRole('status')).toHaveTextContent('Converting clip.mp4…'); // until the item shows
    await act(async () => done());
    expect(within(wall).queryByRole('status')).toBeNull();
  });

  it('says why a file is refused: before sending, or as the server says', async () => {
    serve();
    show();
    const welcome = group('Home · Welcome wall');
    const input = within(welcome).getByLabelText('Upload to Home · Welcome wall');
    fireEvent.change(input, { target: { files: [new File(['x'], 'anim.gif', { type: 'image/gif' })] } });
    expect(within(welcome).getByRole('alert')).toHaveTextContent(
      "anim.gif can't be used: upload an mp4, mov, webm, jpg, png or webp file.",
    );
    expect(FakeXhr.made).toHaveLength(0);

    fireEvent.change(input, { target: { files: [new File(['x'], 'long.mp4', { type: 'video/mp4' })] } });
    const xhr = FakeXhr.made[0];
    xhr.status = 400;
    xhr.responseText = JSON.stringify({ detail: 'long.mp4 is 41.0 s long: a clip may be 30 s at most.' });
    act(() => xhr.onload?.());
    await waitFor(() =>
      expect(within(welcome).getByRole('alert')).toHaveTextContent(
        'long.mp4 is 41.0 s long: a clip may be 30 s at most.',
      ),
    );
    expect(within(welcome).queryByRole('status')).toBeNull();
  });
});

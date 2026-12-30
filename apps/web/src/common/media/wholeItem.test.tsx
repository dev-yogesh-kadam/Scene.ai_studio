// Task 46B: the canvas lists its items light; the whole item (prompt, options) is asked for on demand, once, kept under
// the key Create reads it by; a frame's poster address names the file's version so the browser keeps it.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { canvasItems } from '@scene/shared/api/canvas';
import { OverlayHost } from '../components/OverlayHost';
import { posterVersion, stillSrc } from '../components/Still';
import { openViewer } from './Viewer';
import { promptOf, type Item } from './item';
import { fetchAhead, itemKey, useWholeItem } from './wholeItem';

const LIGHT: Item = {
  id: 7,
  name: 'Kite',
  kind: 'video',
  workflow: 'video/x',
  filename: 'kite.mp4',
  created: 1700000000.5,
  size: 4096,
  light: true,
  settings: { shot_number: 2 },
  context: { width: 1280, height: 720 },
};
const WHOLE: Item = { ...LIGHT, light: undefined, settings: { prompt: 'a red kite', shot_number: 2 }, summary: 'x' };

/** The studio: GET /api/library/7 answers the whole item (or, `broken`, a 500); /about nothing more to show. */
function studio(broken = false) {
  const asked: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      asked.push(url);
      if (url.endsWith('/about'))
        return new Response(JSON.stringify({ made_by: '', made_from: [], uploaded: false }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      if (broken && url === '/api/library/7')
        return new Response(JSON.stringify({ detail: 'down' }), {
          status: 500,
          headers: { 'Content-Type': 'application/json' },
        });
      return new Response(JSON.stringify(url.startsWith('/api/library/7') ? WHOLE : { items: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return asked;
}

const wrapper = (client: QueryClient) =>
  function Wrap({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
const newClient = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

afterEach(() => vi.unstubAllGlobals());

describe('the whole item on demand', () => {
  it('a light item shows at once, then the prompt once the one item comes', async () => {
    const asked = studio();
    const client = newClient();
    const { result } = renderHook(() => useWholeItem(LIGHT), { wrapper: wrapper(client) });
    expect(result.current.item).toBe(LIGHT);
    expect(result.current.pending).toBe(true);
    expect(promptOf(result.current.item)).toBe('');
    await waitFor(() => expect(result.current.pending).toBe(false));
    expect(promptOf(result.current.item)).toBe('a red kite');
    expect(asked).toEqual(['/api/library/7']);
    expect(client.getQueryData(itemKey(7))).toEqual(WHOLE); // kept where Create's Re-run reads it
  });

  it('a whole item (the library, the shelf) asks for nothing', () => {
    const asked = studio();
    const { result } = renderHook(() => useWholeItem(WHOLE), { wrapper: wrapper(newClient()) });
    expect(result.current.item).toBe(WHOLE);
    expect(result.current.pending).toBe(false);
    expect(asked).toEqual([]);
  });

  it('a frame selected for a moment is asked for ahead, once; the viewer then has it at once', async () => {
    const asked = studio();
    const client = newClient();
    fetchAhead(client, LIGHT);
    fetchAhead(client, WHOLE); // whole already: nothing
    fetchAhead(client, undefined);
    await waitFor(() => expect(client.getQueryData(itemKey(7))).toEqual(WHOLE));
    fetchAhead(client, LIGHT); // kept: not asked again
    const { result } = renderHook(() => useWholeItem(LIGHT), { wrapper: wrapper(client) });
    expect(result.current.pending).toBe(false);
    expect(promptOf(result.current.item)).toBe('a red kite');
    expect(asked).toEqual(['/api/library/7']);
  });
});

describe('the canvas list and its posters', () => {
  it('the canvas asks for the light list', async () => {
    const asked = studio();
    await canvasItems(12);
    await canvasItems(0);
    expect(asked).toEqual(['/api/library?all=1&view=canvas&project=12', '/api/library?all=1&view=canvas']);
  });

  it("a frame's poster names the file's version; other thumbnails stay as they were", () => {
    const v = posterVersion(LIGHT);
    expect(v).toBe('4096-1700000000.5');
    expect(stillSrc('/api/library/7/file', 'video', v)).toBe('/api/library/7/poster?v=4096-1700000000.5');
    expect(stillSrc('/api/library/7/file', 'image', v)).toBe('/api/library/7/poster?v=4096-1700000000.5');
    expect(stillSrc('/api/library/7/file', 'video')).toBe('/api/library/7/poster');
    expect(stillSrc('/v/abc/file', 'image', v)).toBe('/v/abc/file'); // not a library poster: as it is
    expect(posterVersion({ size: null, created: 0 })).toBe('');
  });
});

describe('the viewer of a light item', () => {
  // jsdom has no modal dialogs: open and close as a browser would
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute('open');
    this.dispatchEvent(new Event('close'));
  };

  const open = () => {
    const view = render(
      <QueryClientProvider client={newClient()}>
        <OverlayHost />
      </QueryClientProvider>,
    );
    act(() => openViewer(LIGHT));
    return view;
  };

  it('fills in the prompt when the one item comes', async () => {
    studio();
    const view = open();
    expect(screen.getByRole('dialog', { name: 'Viewer' })).toBeTruthy();
    await waitFor(() => expect(screen.getByText('a red kite')).toBeTruthy());
    expect(screen.queryByText(/Could not load details/)).toBeNull();
    act(() => (document.querySelector('dialog[open]') as HTMLDialogElement).close());
    view.unmount();
  });

  it('says it could not load the details when the one item does not come', async () => {
    studio(true);
    const view = open();
    await waitFor(() => expect(screen.getByText(/Could not load details/)).toBeTruthy());
    expect(screen.queryByText('a red kite')).toBeNull();
    expect(screen.queryByTestId('viewer-prompt-loading')).toBeNull();
    act(() => (document.querySelector('dialog[open]') as HTMLDialogElement).close());
    view.unmount();
  });
});

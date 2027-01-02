// Task 63: every job has one final prompt, the words its model received. The studio's viewer and the Create page's
// queue show the person's prompt and under it the final prompt Claude wrote (or that it went as typed); an agent's
// work shows only its final prompt.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Job } from '@scene/shared/types/api';
import { OverlayHost } from '../components/OverlayHost';
import { JobList } from '../../studio/features/jobs/JobList';
import { openViewer } from './Viewer';
import { promptSections, type Item } from './item';

const NOTE = 'Sent as typed: the final prompt could not be written.';
const FINAL = 'Studio photograph of a red kite over a green hill, the string held frame-left.';

describe('promptSections', () => {
  it('a generator job: Prompt, then Final prompt', () => {
    expect(promptSections({ prompt: FINAL, final_prompt: FINAL, user_prompt: 'a kite' })).toEqual([
      { label: 'Prompt', text: 'a kite' },
      { label: 'Final prompt', text: FINAL },
    ]);
  });
  it('the words went as typed: the note in place of the final prompt', () => {
    expect(
      promptSections({ prompt: 'a kite', final_prompt: 'a kite', user_prompt: 'a kite', final_prompt_note: NOTE }),
    ).toEqual([
      { label: 'Prompt', text: 'a kite' },
      { label: 'Final prompt', text: '', note: NOTE },
    ]);
  });
  it("an agent's job or an older item: only the final prompt", () => {
    expect(promptSections({ prompt: FINAL })).toEqual([{ label: 'Final prompt', text: FINAL }]);
    expect(promptSections({}, 'the longest value')).toEqual([{ label: 'Final prompt', text: 'the longest value' }]);
    expect(promptSections(undefined)).toEqual([]);
  });
});

const ITEM: Item = {
  id: 8,
  name: 'Kite',
  kind: 'image',
  workflow: 'image/@x',
  filename: 'kite.png',
  created: 1700000000,
  settings: { prompt: FINAL, final_prompt: FINAL, user_prompt: 'a kite on a hill' },
  context: { width: 1024, height: 1024 },
};

function studio() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      const body = url.endsWith('/about') ? { made_by: '', made_from: [], uploaded: false } : { items: [] };
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe('the viewer', () => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute('open');
    this.dispatchEvent(new Event('close'));
  };

  const open = (item: Item) => {
    studio();
    const view = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <OverlayHost />
      </QueryClientProvider>,
    );
    act(() => openViewer(item));
    return view;
  };
  const close = (view: ReturnType<typeof render>) => {
    act(() => (document.querySelector('dialog[open]') as HTMLDialogElement).close());
    view.unmount();
  };

  it('shows the prompt typed and the final prompt, in that order', async () => {
    const view = open(ITEM);
    await waitFor(() => expect(screen.getByTestId('viewer-final-prompt')).toBeTruthy());
    expect(within(screen.getByTestId('viewer-prompt')).getByText('a kite on a hill')).toBeTruthy();
    expect(within(screen.getByTestId('viewer-final-prompt')).getByText(FINAL)).toBeTruthy();
    const order = Array.from(document.querySelectorAll('[data-testid^="viewer-"]')).map((n) =>
      n.getAttribute('data-testid'),
    );
    expect(order.indexOf('viewer-prompt')).toBeLessThan(order.indexOf('viewer-final-prompt'));
    close(view);
  });

  it("shows an agent's work with its final prompt alone", async () => {
    const view = open({ ...ITEM, id: 9, settings: { prompt: FINAL } });
    await waitFor(() => expect(screen.getByTestId('viewer-final-prompt')).toBeTruthy());
    expect(screen.queryByTestId('viewer-prompt')).toBeNull();
    close(view);
  });
});

describe("the Create page's queue", () => {
  const job = (settings: Job['settings']): Job => ({
    id: 'j1',
    name: 'Kite',
    workflow: 'image/@x',
    kind: 'image',
    status: 'queued',
    created: 1,
    started: null,
    finished: null,
    est_seconds: null,
    eta_seconds: null,
    step: 0,
    steps: 0,
    node: '',
    clip: 0,
    clips: 1,
    position: 1,
    cost: 20,
    project_id: 1,
    prompt: '',
    workflow_title: '',
    items: [],
    settings,
  });
  const shown = (settings: Job['settings']) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <JobList jobs={[job(settings)]} />
      </QueryClientProvider>,
    );

  it('shows the prompt typed and under it the final prompt, or the note', () => {
    const view = shown({ prompt: FINAL, final_prompt: FINAL, user_prompt: 'a kite' });
    expect(within(screen.getByTestId('job-prompt')).getByText('a kite')).toBeTruthy();
    expect(within(screen.getByTestId('job-final-prompt')).getByText(FINAL)).toBeTruthy();
    view.unmount();
    shown({ prompt: 'a kite', final_prompt: 'a kite', user_prompt: 'a kite', final_prompt_note: NOTE });
    expect(within(screen.getByTestId('job-final-prompt')).getByText(NOTE)).toBeTruthy();
  });

  it('shows nothing of the kind for a job not typed in the generator', () => {
    shown({ prompt: FINAL });
    expect(screen.queryByTestId('job-final-prompt')).toBeNull();
  });
});

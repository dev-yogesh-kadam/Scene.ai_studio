import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RenderMachine, testWords, type RenderMachineData } from './RenderMachine';

const OFF: RenderMachineData = { name: 'Zoro', url: '', on: false, has_token: false };
const TOKEN = 'abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG';

function serve(...answers: { status?: number; body: unknown }[]) {
  const sent: { url: string; method: string; body: string }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      sent.push({ url: String(input), method: init?.method ?? 'GET', body: String(init?.body ?? '') });
      const next = answers.shift() ?? { body: OFF };
      return new Response(JSON.stringify(next.body), {
        status: next.status ?? 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return sent;
}

describe('the render machine card', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('is off by default and cannot be switched on without an address and a token', async () => {
    serve({ body: OFF });
    render(<RenderMachine />);
    expect(await screen.findByText(/Now: off\./)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Switch on' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('sends the token once, then shows only that one is kept', async () => {
    const saved = { name: 'Zoro', url: 'http://100.64.0.5:8790', on: false, has_token: true, tailscale: true };
    const sent = serve({ body: OFF }, { body: saved }, { body: { ...saved, on: true } });
    render(<RenderMachine />);
    await screen.findByText(/Now: off\./);
    await userEvent.click(screen.getByLabelText('On Tailscale'));
    await userEvent.type(screen.getByLabelText('Render service address'), 'http://100.64.0.5:8790');
    await userEvent.type(screen.getByLabelText('Render service token'), TOKEN);
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved.');
    expect(sent[1].method).toBe('PUT');
    expect(JSON.parse(sent[1].body)).toEqual({ tailscale: true, url: 'http://100.64.0.5:8790', token: TOKEN });
    expect((screen.getByLabelText('Render service token') as HTMLInputElement).value).toBe('');
    expect(screen.queryByText(TOKEN)).toBeNull();
    expect(screen.getByText(/A token is kept\./)).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Switch on' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Switch off' })).toBeTruthy());
    expect(JSON.parse(sent[2].body)).toEqual({ on: true });
  });

  it('says what a test found', () => {
    const base = {
      ok: true,
      said: '',
      comfy_busy: false,
      rendering: false,
      same_install: true,
      hyperframes: '0.9.22',
      workers: 4,
    };
    expect(testWords(base)).toBe('Connected · HyperFrames 0.9.22 · 4 workers · ready');
    expect(testWords({ ...base, comfy_busy: true })).toContain('ComfyUI is busy');
    expect(testWords({ ...base, same_install: false })).toContain('not the same as this one');
    expect(testWords({ ...base, ok: false, said: 'Node.js is not installed' })).toContain('Node.js is not installed');
  });
});

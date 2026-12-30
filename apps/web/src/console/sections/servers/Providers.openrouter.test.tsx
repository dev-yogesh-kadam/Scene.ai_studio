// The OpenRouter card's (on its page in APIs & servers, Task 35A) list of its video models and its Offer all to everyone / Admins only buttons (api/providers.py,
// openrouter_audience). The dialog is mocked: what it asks is kept, and it answers yes.
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

const asked: string[] = [];
vi.mock('../../../common/components/Dialog', () => ({
  ask: vi.fn(async (q: { title: string; message?: string }) => {
    asked.push([q.title, q.message].filter(Boolean).join(' '));
    return true;
  }),
  askText: vi.fn(async () => null),
}));

import { MemoryRouter } from 'react-router';
import { ProviderPage } from './Providers';
import { catalogWords, type CatalogModel, type Provider, type ProviderKey, type ProvidersData } from './providerWords';

const MODELS: CatalogModel[] = [
  { id: 'veo_3_1', name: 'Veo 3.1', offered: true, why: '', workflow: 'video/@veo_3_1', audience: 'admins' },
  {
    id: 'veo_3_1_fast',
    name: 'Veo 3.1 Fast',
    offered: true,
    why: '',
    workflow: 'video/@veo_3_1_fast',
    audience: 'admins',
  },
  {
    id: 'runway_aleph_2',
    name: 'Runway Aleph 2.0',
    offered: false,
    why: 'OpenRouter takes the source video only as a public https link, and Studio never makes one of a user’s file.',
    workflow: 'video/@runway_aleph_2',
    audience: 'admins',
  },
];
const KEY: ProviderKey = {
  id: 21,
  provider_id: 9,
  label: 'Studio',
  last4: 'TEST',
  has_secret: true,
  active: true,
  priority: 0,
  max_concurrent: null,
  daily_cap: null,
  status: 'ok',
  cooldown_until: null,
  last_error: '',
  last_checked: 1,
  last_used: null,
  fixed: false,
  credits: null,
  usd: { limit: 50, left: 40, used: 10, resets: '' },
  alerts: [],
  mode: 'live',
  said_max_concurrent: 2,
};
const OPENROUTER: Provider = {
  id: 9,
  kind: 'openrouter',
  kind_name: 'OpenRouter',
  name: 'OpenRouter',
  base_url: '',
  active: true,
  priority: 0,
  legacy: 'openrouter:main',
  keys: [KEY],
  models: 2,
  agent: false,
  one_only: true,
  catalog: MODELS,
};
const DATA = (catalog: CatalogModel[]): ProvidersData => ({
  kinds: { openrouter: 'OpenRouter' },
  self_hosted: [],
  one_only: ['openrouter'],
  providers: [{ ...OPENROUTER, catalog }],
  agent_provider: null,
  testing: '',
});

/** A fetch that answers each PUT with the next of `answers` ({status, body}); everything else with {}. */
function serve(...answers: { status: number; body: unknown }[]) {
  const sent: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      if ((init?.method ?? 'GET') !== 'PUT') {
        const url = String(input);
        const body = url.endsWith('/claude-connection/accounts')
          ? { accounts: [], owners: [], parallel: 6, running: 0, subscriptions_off: false }
          : url.endsWith('/capabilities')
            ? { capabilities: [] }
            : {};
        return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      sent.push({ url: String(input), body: JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown> });
      const next = answers.shift() ?? { status: 200, body: {} };
      return new Response(JSON.stringify(next.body), {
        status: next.status,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return sent;
}

describe('the OpenRouter models on its card', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    asked.length = 0;
  });

  it('counts them and lists each, with why one is not offered', () => {
    serve();
    render(
      <MemoryRouter>
        <ProviderPage data={DATA(MODELS)} provider={DATA(MODELS).providers[0]} refresh={async () => undefined} />
      </MemoryRouter>,
    );
    const card = screen.getByTestId('openrouter-card');
    expect(within(card).getByText('2 of 3 video models offered · admins only. Paid per clip.')).toBeTruthy();
    const list = within(card).getByTestId('openrouter-models');
    expect(list.textContent).toContain('Video models (3)');
    expect(list.textContent).toContain('Veo 3.1 Fast · admins only');
    expect(list.textContent).toContain('Runway Aleph 2.0 · not offered: OpenRouter takes the source video only');
    expect(within(card).queryByTestId('openrouter-admins')).toBeNull(); // none is offered to everyone yet
  });

  it('Offer all to everyone asks first, saying how many and who pays, then sends the confirmation', async () => {
    const user = userEvent.setup();
    const words =
      "Offer all 33 OpenRouter video models to everyone? Each clip anyone makes on them is paid from the studio's OpenRouter balance, in US dollars.";
    const opened = MODELS.map((m) => ({ ...m, audience: m.offered ? ('everyone' as const) : m.audience }));
    const sent = serve({ status: 409, body: { detail: words } }, { status: 200, body: DATA(opened) });
    render(
      <MemoryRouter>
        <ProviderPage data={DATA(MODELS)} provider={DATA(MODELS).providers[0]} refresh={async () => undefined} />
      </MemoryRouter>,
    );
    await user.click(screen.getByTestId('openrouter-everyone'));
    await screen.findByTestId('openrouter-admins');
    expect(asked).toEqual([words]);
    expect(sent.map((s) => s.body)).toEqual([
      { audience: 'everyone', what: 'video' },
      { audience: 'everyone', confirm: true, what: 'video' },
    ]);
    expect(sent[0].url).toBe('/api/admin/providers/openrouter/audience');
    expect(screen.getByText('2 of 3 video models offered · offered to everyone. Paid per clip.')).toBeTruthy();
  });

  it('a price below cost is shown and nothing is asked', async () => {
    const user = userEvent.setup();
    const refused =
      'Not opened: set a price at or above cost first. Veo 3.1: 300 credits a second at 720p is below its cost of 352.0.';
    const sent = serve({ status: 400, body: { detail: refused } });
    render(
      <MemoryRouter>
        <ProviderPage data={DATA(MODELS)} provider={DATA(MODELS).providers[0]} refresh={async () => undefined} />
      </MemoryRouter>,
    );
    await user.click(screen.getByTestId('openrouter-everyone'));
    await vi.waitFor(() => expect(asked).toEqual([refused])); // said, never asked as a question to confirm
    expect(sent).toHaveLength(1);
  });

  it('Admins only takes them back', async () => {
    const user = userEvent.setup();
    const opened = MODELS.map((m) => ({ ...m, audience: 'everyone' as const }));
    const sent = serve({ status: 200, body: DATA(MODELS) });
    render(
      <MemoryRouter>
        <ProviderPage data={DATA(opened)} provider={DATA(opened).providers[0]} refresh={async () => undefined} />
      </MemoryRouter>,
    );
    await user.click(screen.getByTestId('openrouter-admins'));
    expect(sent.map((s) => s.body)).toEqual([{ audience: 'admins', what: 'video' }]);
    expect(catalogWords(opened)).toBe('2 of 3 video models offered · offered to everyone. Paid per clip.');
  });
  it('lists picture models apart and offers the kind chosen, saying how many', async () => {
    const user = userEvent.setup();
    const pictures: CatalogModel[] = [
      {
        id: 'nano_banana_3',
        name: 'Nano Banana 3',
        kind: 'image',
        offered: true,
        why: '',
        workflow: 'image/@nano_banana_3',
        audience: 'admins',
      },
      {
        id: 'gpt_image_2',
        name: 'GPT Image 2',
        kind: 'image',
        offered: false,
        why: 'OpenAI publishes no tokens per picture.',
        workflow: 'image/@gpt_image_2',
        audience: 'admins',
      },
    ];
    const all = [...MODELS, ...pictures];
    const words =
      "Offer all 1 OpenRouter picture models to everyone? Each one anyone makes on them is paid from the studio's OpenRouter balance, in US dollars.";
    const sent = serve({ status: 409, body: { detail: words } }, { status: 200, body: DATA(all) });
    render(
      <MemoryRouter>
        <ProviderPage data={DATA(all)} provider={DATA(all).providers[0]} refresh={async () => undefined} />
      </MemoryRouter>,
    );
    const card = screen.getByTestId('openrouter-card');
    expect(
      within(card).getByText('2 of 3 video and 1 of 2 picture models offered · admins only. Paid per clip or picture.'),
    ).toBeTruthy();
    expect(within(card).getByTestId('openrouter-picture-models').textContent).toContain('Picture models (2)');
    expect(within(card).getByTestId('openrouter-models').textContent).toContain('Video models (3)');
    await user.selectOptions(within(card).getByTestId('openrouter-what'), 'image');
    await user.click(within(card).getByTestId('openrouter-everyone'));
    await vi.waitFor(() => expect(sent).toHaveLength(2));
    expect(asked).toEqual([words]);
    expect(sent.map((s) => s.body)).toEqual([
      { audience: 'everyone', what: 'image' },
      { audience: 'everyone', confirm: true, what: 'image' },
    ]);
  });
});

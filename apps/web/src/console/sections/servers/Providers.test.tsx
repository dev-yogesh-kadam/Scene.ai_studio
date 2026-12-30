import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { ProviderPage, ProvidersPart } from './Providers';
import {
  checkWords,
  keyWords,
  manyWords,
  unlockWords,
  wholeOrNull,
  type CoverageData,
  type ProviderKey,
  type ProvidersData,
} from './providerWords';

// Task 35A: the list (ProvidersPart) shows one short card a provider and What makes what; each provider's page
// (ProviderPage) has its keys, models and options. Both use links, so both are drawn in a router.
const routed = (ui: ReactNode) => render(<MemoryRouter>{ui}</MemoryRouter>);
const list = (data: ProvidersData) => routed(<ProvidersPart data={data} refresh={async () => undefined} />);
const page = (data: ProvidersData, id: number) =>
  routed(
    <ProviderPage data={data} provider={data.providers.find((p) => p.id === id)!} refresh={async () => undefined} />,
  );

const KEY: ProviderKey = {
  id: 7,
  provider_id: 3,
  label: 'studio A',
  last4: '1234',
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
  credits: { available: 91296 },
  alerts: [],
  mode: 'live',
  said_max_concurrent: 2,
};

const DATA: ProvidersData = {
  kinds: {
    model_server: 'Model server',
    anthropic: 'Anthropic',
  },
  self_hosted: ['model_server'],
  providers: [
    {
      id: 1,
      kind: 'anthropic',
      kind_name: 'Anthropic',
      name: 'Anthropic',
      base_url: '',
      active: true,
      priority: 0,
      legacy: 'claude:anthropic',
      keys: [],
      models: 0,
      agent: true,
    },
  ],
  agent_provider: 1,
  testing: '',
};

const WITH_V1: ProvidersData = {
  ...DATA,
  providers: [
    ...DATA.providers,
    {
      id: 3,
      kind: 'model_server',
      kind_name: 'Model server',
      name: 'Zoro',
      base_url: 'http://100.64.0.30:8188',
      active: true,
      priority: 0,
      legacy: '',
      keys: [KEY],
      models: 22,
      agent: false,
    },
  ],
};

const COVERAGE: CoverageData = {
  capabilities: [
    {
      capability: 'transcribe',
      words: 'Transcription',
      models: [
        {
          id: 'transcribe',
          name: 'Transcription',
          providers: ['Zoro'],
          keys: [
            { label: 'A', mode: 'live', status: 'ok' },
            { label: 'B', mode: 'test', status: 'ok' },
          ],
        },
      ],
      live: true,
      state: 'provider',
    },
    {
      capability: 'music',
      words: 'Music',
      models: [],
      live: false,
      state: 'none',
    },
  ],
};

// What was sent to the studio; each answer is the next of `answers`. What makes what (asked when the part shows) is
// answered with `coverage` and not counted.
function serve(...answers: unknown[]) {
  return serveWith(COVERAGE, ...answers);
}

const NO_ACCOUNTS = { accounts: [], owners: [], parallel: 6, running: 0, subscriptions_off: false };

function serveWith(coverage: CoverageData, ...answers: unknown[]) {
  const sent: { url: string; method: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      if (String(input).endsWith('/capabilities') && (init?.method ?? 'GET') === 'GET')
        return new Response(JSON.stringify(coverage), { status: 200, headers: { 'Content-Type': 'application/json' } });
      if (String(input).endsWith('/claude-connection/accounts') && (init?.method ?? 'GET') === 'GET')
        // the Claude accounts' own list
        return new Response(JSON.stringify(NO_ACCOUNTS), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      sent.push({
        url: String(input),
        method: init?.method ?? 'GET',
        body: JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>,
      });
      return new Response(JSON.stringify(answers.shift() ?? {}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return sent;
}

describe('the words of the Providers part', () => {
  it('says a check as the console shows it', () => {
    expect(checkWords({ ok: true, status: 'ok', error: '', models: 22, credits: 91296 })).toBe(
      'Works · 22 models · 91,296 credits',
    );
    expect(checkWords({ ok: false, status: 'invalid', error: 'This key was revoked.', models: 0 })).toBe(
      'It does not work: This key was revoked.',
    );
  });

  it('says a key: its status, a rest, a test key, its credits', () => {
    expect(keyWords(KEY)).toBe('Works · 91,296 credits');
    expect(
      keyWords({ ...KEY, status: 'rate_limited', cooldown_until: 1000 + 90, mode: 'test', credits: null }, 1000),
    ).toBe('Rate limited · resting 2 min · test key');
    expect(keyWords({ ...KEY, active: false })).toBe('Off · 91,296 credits');
  });

  it('reads a limit typed or left empty', () => {
    expect(wholeOrNull(' ')).toBeNull();
    expect(wholeOrNull('4')).toBe(4);
    expect(() => wholeOrNull('4.5')).toThrow('not a whole number');
  });
});

describe('the Providers part', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('adds a key: the address once, then the check says it works and the key is never shown', async () => {
    const user = userEvent.setup();
    const sent = serve({
      ...WITH_V1,
      saved: true,
      check: { ok: true, status: 'ok', error: '', models: 22, credits: 91296 },
    });
    list(DATA);
    await user.click(screen.getByRole('button', { name: 'Add key' }));
    await user.selectOptions(screen.getByLabelText('Provider'), 'new:model_server');
    await user.type(screen.getByLabelText('Name'), 'Zoro');
    await user.type(screen.getByLabelText('Address'), 'http://100.64.0.30:8188');
    await user.type(screen.getByLabelText('Label'), 'studio A');
    await user.type(screen.getByLabelText('Key'), 'mk_live_alpha1234');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(sent[0]).toMatchObject({
      url: '/api/admin/providers/keys',
      method: 'POST',
      body: {
        kind: 'model_server',
        name: 'Zoro',
        base_url: 'http://100.64.0.30:8188',
        label: 'studio A',
        secret: 'mk_live_alpha1234',
        save_anyway: false,
        max_concurrent: null,
        daily_cap: null,
      },
    });
    expect(screen.queryByTestId('add-key')).not.toBeInTheDocument(); // it worked: the form closes
    // the new provider's short card: its line, and its page link (where its key shows its label and last 4)
    expect(screen.getByTestId('tile-3-line')).toHaveTextContent('22 models · 1 key');
    expect(within(screen.getByTestId('tile-3')).getByRole('link', { name: 'Zoro' })).toHaveAttribute(
      'href',
      '/endpoints/3',
    );
    expect(document.body.textContent).not.toContain('mk_live_alpha1234');
  });

  it("a key that fails is not saved; it shows the provider's words, and Save anyway saves it", async () => {
    const user = userEvent.setup();
    const failing = { ok: false, status: 'invalid', error: 'This key is not known.', models: 0 };
    const sent = serve({ ...DATA, saved: false, check: failing }, { ...WITH_V1, saved: true, check: failing });
    list(WITH_V1);
    await user.click(screen.getByRole('button', { name: 'Add key' }));
    await user.selectOptions(screen.getByLabelText('Provider'), '3');
    expect(screen.queryByLabelText('Address')).not.toBeInTheDocument(); // an existing provider: only the key
    await user.type(screen.getByLabelText('Key'), 'mk_live_wrong0000');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByText('It does not work: This key is not known.')).toBeInTheDocument();
    expect(sent[0].body).toMatchObject({ provider_id: 3, save_anyway: false });
    await user.click(screen.getByRole('button', { name: 'Save anyway' }));
    expect(sent[1].body).toMatchObject({ provider_id: 3, save_anyway: true, secret: 'mk_live_wrong0000' });
  });

  it('shows what a key unlocks', () => {
    serve();
    const unlocks = [
      { capability: 'text_to_video', words: 'Video', models: [{ id: 'seedance_2_5', name: 'Seedance 2.5' }] },
      { capability: 'speech', words: 'Voiceover', models: [{ id: 'speech', name: 'Speech' }] },
    ];
    const data = {
      ...WITH_V1,
      providers: [DATA.providers[0], { ...WITH_V1.providers[1], keys: [{ ...KEY, unlocks }] }],
    };
    page(data, 3);
    expect(screen.getByTestId('unlocks-7')).toHaveTextContent('Unlocks Video: Seedance 2.5 · Voiceover: Speech');
    expect(screen.getByTestId('key-7')).toHaveTextContent('…1234');
    // its models by category, each folding
    expect(screen.getByTestId('provider-models-3')).toHaveTextContent('Video (1)');
    expect(screen.getByTestId('provider-models-3')).toHaveTextContent('Voiceover (1)');
  });

  it('pastes several keys: each line is said, and a new provider is made once', async () => {
    const user = userEvent.setup();
    const ok = { ok: true, status: 'ok', error: '', models: 3 };
    const bad = { ok: false, status: 'invalid', error: 'This key is not known.', models: 0 };
    const sent = serve(
      {
        ...WITH_V1,
        saved: 1,
        provider_id: 3,
        results: [
          { line: 1, label: 'Video key', saved: true, check: ok },
          { line: 2, label: '', saved: false, check: bad },
        ],
      },
      {
        ...WITH_V1,
        saved: 1,
        provider_id: 3,
        results: [{ line: 1, label: 'Video key', saved: false, check: ok, words: 'Already here as Video key' }],
      },
    );
    list(DATA);
    await user.click(screen.getByRole('button', { name: 'Add key' }));
    await user.selectOptions(screen.getByLabelText('Provider'), 'new:model_server');
    await user.click(screen.getByRole('button', { name: 'Several keys' }));
    expect(screen.queryByLabelText('Label')).not.toBeInTheDocument(); // labels come with the lines
    await user.type(screen.getByLabelText('Address'), 'http://100.64.0.20:8188');
    await user.type(screen.getByLabelText('Keys'), 'Video key\tmk_live_alpha1234{enter}mk_live_wrong0000');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(sent[0]).toMatchObject({
      url: '/api/admin/providers/keys/many',
      method: 'POST',
      body: { kind: 'model_server', base_url: 'http://100.64.0.20:8188', save_anyway: false },
    });
    expect(String(sent[0].body.text)).toContain('mk_live_wrong0000');
    const said = screen.getByTestId('paste-results');
    expect(said).toHaveTextContent('Line 1 · Video key: Saved · Works · 3 models');
    expect(said).toHaveTextContent('Line 2: It does not work: This key is not known.');
    await user.click(screen.getByRole('button', { name: 'Save anyway' }));
    expect(sent[1].body).toMatchObject({ provider_id: 3, save_anyway: true }); // to the provider just made
    expect(sent[1].body.kind).toBeUndefined();
  });

  it('says what makes what: each kind of work, its models and their keys, read only', async () => {
    const sent = serve();
    list(WITH_V1);
    const transcribe = await screen.findByTestId('capability-transcribe');
    expect(transcribe).toHaveTextContent('Transcription');
    expect(transcribe).toHaveTextContent('Zoro'); // who makes it
    expect(transcribe).toHaveTextContent('A, B (test key)');
    // the kinds nothing makes yet, under one fold
    expect(within(screen.getByTestId('nothing-makes')).getByTestId('capability-music')).toHaveTextContent(
      'Music: add a provider key',
    );
    expect(screen.getByTestId('nothing-makes')).toHaveTextContent('Nothing makes this yet (1)');
    expect(screen.getByTestId('what-makes-what')).toHaveTextContent('Nothing makes 1 kind of work yet');
    expect(within(screen.getByTestId('what-makes-what')).queryByRole('button')).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/ComfyUI|router/i);
    expect(sent).toEqual([]); // only read
  });

  it('what makes what: a search finds a model and who makes it; the filters narrow it', async () => {
    const user = userEvent.setup();
    serveWith({
      capabilities: [
        {
          capability: 'text_to_video',
          words: 'Video',
          models: [
            {
              id: 'h3',
              name: 'MiniMax H3',
              providers: ['Zoro'],
              keys: [{ label: 'No key', mode: 'live', status: 'ok' }],
            },
            { id: 'hailuo', name: 'MiniMax Hailuo 3', providers: ['OpenRouter'], keys: [] },
            { id: 'veo', name: 'Veo 3.1', providers: ['OpenRouter'], keys: [] },
          ],
          live: true,
          state: 'provider',
        },
      ],
    });
    list(WITH_V1);
    const table = await screen.findByTestId('what-makes-what');
    await user.type(within(table).getByPlaceholderText('Search model, work or provider'), 'minimax');
    await vi.waitFor(() => expect(within(table).queryByText('Veo 3.1')).toBeNull());
    expect(within(table).getByText('MiniMax H3')).toBeTruthy();
    expect(within(table).getByText('MiniMax Hailuo 3')).toBeTruthy();
    await user.selectOptions(within(table).getByLabelText('Made by'), 'OpenRouter');
    expect(within(table).queryByText('MiniMax H3')).toBeNull();
    await user.selectOptions(within(table).getByLabelText('Made by'), '');
    await user.selectOptions(within(table).getByLabelText('Has a key'), 'yes');
    expect(within(table).getByText('MiniMax H3')).toBeTruthy();
    expect(within(table).queryByText('MiniMax Hailuo 3')).toBeNull();
  });
});

describe('the words of a paste and of what a key unlocks', () => {
  it('says each', () => {
    expect(
      unlockWords([
        {
          capability: 'image',
          words: 'Pictures',
          models: [
            { id: 'a', name: 'A' },
            { id: 'b', name: 'B' },
          ],
        },
      ]),
    ).toBe('Pictures: A, B');
    expect(unlockWords(undefined)).toBe('');
    const ok = { ok: true, status: 'ok', error: '', models: 1 };
    expect(manyWords({ line: 1, label: '', saved: false, check: ok, words: 'Already here as A' })).toBe(
      'Already here as A',
    );
    expect(manyWords({ line: 1, label: '', saved: true, check: { ...ok, ok: false, error: 'Down' } })).toBe(
      'Saved, though it does not work: Down',
    );
  });
});

// OpenRouter's card (migration 0029): always there, its key added on it, dollars never shown as credits.
const OPENROUTER = {
  id: 9,
  kind: 'openrouter',
  kind_name: 'OpenRouter',
  name: 'OpenRouter',
  base_url: '',
  active: true,
  priority: 0,
  legacy: 'openrouter:main',
  keys: [],
  models: 0,
  agent: false,
  one_only: true,
};
const OR_KEY: ProviderKey = {
  ...KEY,
  id: 21,
  provider_id: 9,
  label: 'Studio',
  last4: 'TEST',
  credits: null,
  usd: { limit: null, left: null, used: 1.2, resets: '' },
  alerts: ['This OpenRouter key has no spending limit: set one on openrouter.ai (Settings → API keys) as a brake.'],
  unlocks: [
    {
      capability: 'text_to_video',
      words: 'Video',
      models: [
        { id: 'seedance_2_6', name: 'Seedance 2.6' },
        { id: 'seedance_2_6_flash', name: 'Seedance 2.6 Flash' },
      ],
    },
  ],
};
const WITH_OPENROUTER: ProvidersData = {
  ...DATA,
  kinds: { ...DATA.kinds, openrouter: 'OpenRouter' },
  one_only: ['openrouter'],
  providers: [...DATA.providers, OPENROUTER],
};

describe('the OpenRouter card', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('shows with no key: on the list a short card saying so, on its page a grey dot and its one line', () => {
    serve();
    list(WITH_OPENROUTER);
    expect(screen.getByTestId('tile-9-line')).toHaveTextContent('No key yet');
    expect(within(screen.getByTestId('tile-9')).queryByRole('button', { name: 'Switch off' })).toBeNull();
    page(WITH_OPENROUTER, 9);
    const card = screen.getByTestId('openrouter-card');
    expect(within(card).getByText('No key yet')).toBeTruthy();
    expect(
      within(card).getByText('Paid video and picture models, each paid from the OpenRouter balance.'),
    ).toBeTruthy();
    expect(within(card).getByTestId('openrouter-dot').className).not.toMatch(/online|offline/);
    expect(within(card).queryByRole('button', { name: 'Remove' })).toBeNull();
  });

  it('opens the form set to OpenRouter: key, label, max at once, daily cap, no provider list, no address', async () => {
    const user = userEvent.setup();
    const sent = serve({
      ...WITH_OPENROUTER,
      providers: [...DATA.providers, { ...OPENROUTER, keys: [OR_KEY], models: 2 }],
      saved: true,
      check: { ok: true, status: 'ok', error: '', models: 2, credits: null, usd: OR_KEY.usd },
    });
    page(WITH_OPENROUTER, 9);
    const card = screen.getByTestId('openrouter-card');
    await user.click(within(card).getByRole('button', { name: 'Add OpenRouter key' }));
    const form = within(card).getByTestId('add-key');
    expect(within(form).queryByLabelText('Provider')).toBeNull();
    expect(within(form).queryByLabelText('Address')).toBeNull();
    expect(within(form).getByLabelText('Key').getAttribute('placeholder')).toBe('sk-or-…');
    expect(within(form).getByLabelText('Key').getAttribute('type')).toBe('password');
    await user.type(within(form).getByLabelText('Key'), 'sk-or-v1-secretTEST');
    await user.type(within(form).getByLabelText('Label'), 'Studio');
    await user.type(within(form).getByLabelText('Max at once'), '2');
    await user.click(within(form).getByRole('button', { name: 'Save' }));
    expect(sent[0]).toMatchObject({
      url: '/api/admin/providers/keys',
      body: { provider_id: 9, secret: 'sk-or-v1-secretTEST', label: 'Studio', max_concurrent: 2 },
    });
    const line = await screen.findByTestId('key-21');
    expect(line.textContent).toContain('…TEST');
    expect(line.textContent).not.toContain('secret');
    expect(line.textContent).toContain('No spending limit');
    expect(line.textContent).toContain('Seedance 2.6 Flash');
    expect(line.textContent).not.toMatch(/credits?\b(?! a day)/);
  });

  it('with a key: green dot, dollars left and its limit; the general Add key offers no second OpenRouter', async () => {
    const user = userEvent.setup();
    serve();
    const keyed = { ...OR_KEY, usd: { limit: 50, left: 42.5, used: 7.5, resets: 'monthly' }, alerts: [] };
    const keyedData = {
      ...WITH_OPENROUTER,
      providers: [...DATA.providers, { ...OPENROUTER, keys: [keyed], models: 2 }],
    };
    page(keyedData, 9);
    const card = screen.getByTestId('openrouter-card');
    expect(within(card).getByTestId('openrouter-dot').className).toMatch(/online/);
    expect(within(card).getByTestId('key-21').textContent).toContain(
      'US$42.50 left of a US$50.00 limit (resets monthly)',
    );
    for (const name of ['Test', 'Edit', 'Remove']) expect(within(card).getByRole('button', { name })).toBeTruthy();
    list(keyedData);
    await user.click(screen.getByRole('button', { name: 'Add key' }));
    const options = Array.from((screen.getByLabelText('Provider') as HTMLSelectElement).options).map((o) => o.text);
    expect(options).toContain('OpenRouter (OpenRouter)');
    expect(options).not.toContain('New: OpenRouter');
  });
});

// ElevenLabs' card (migration 0031): right below OpenRouter's, always there, its key added on it; the plan and its
// ElevenLabs credits shown, never as "credits" alone.
const ELEVEN = {
  ...OPENROUTER,
  id: 10,
  kind: 'elevenlabs',
  kind_name: 'ElevenLabs',
  name: 'ElevenLabs',
  legacy: 'elevenlabs:main',
};
const EL_KEY: ProviderKey = {
  ...KEY,
  id: 31,
  provider_id: 10,
  label: 'Studio',
  last4: 'TEST',
  credits: null,
  said_max_concurrent: 3,
  eleven: {
    tier: 'scale_2024_08_10',
    plan: 'Scale',
    used: 200000,
    limit: 2000000,
    left: 1800000,
    resets_at: 1798761600,
    resets: '01 Jan 2027',
  },
  alerts: [],
  unlocks: [
    { capability: 'speech', words: 'Voiceover', models: [{ id: 'speech', name: 'Eleven v4' }] },
    {
      capability: 'sound_effect',
      words: 'Sound effects',
      models: [{ id: 'eleven_sound_effects', name: 'Eleven Sound Effects' }],
    },
  ],
};
const WITH_ELEVEN: ProvidersData = {
  ...WITH_OPENROUTER,
  kinds: { ...WITH_OPENROUTER.kinds, elevenlabs: 'ElevenLabs' },
  one_only: ['openrouter', 'elevenlabs'],
  providers: [...WITH_OPENROUTER.providers, ELEVEN],
};

describe('the ElevenLabs card', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('shows with no key, right below OpenRouter, grey, "No key yet", its line and Add ElevenLabs key', () => {
    serve();
    list(WITH_ELEVEN);
    const after = screen.getByTestId('tile-9').compareDocumentPosition(screen.getByTestId('tile-10'));
    expect(after & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByTestId('tile-10-line')).toHaveTextContent('No key yet');
    page(WITH_ELEVEN, 10);
    const card = screen.getByTestId('elevenlabs-card');
    expect(within(card).getByText('No key yet')).toBeTruthy();
    expect(within(card).getByText('Voiceovers and sound effects. Uses your ElevenLabs plan.')).toBeTruthy();
    expect(within(card).getByTestId('elevenlabs-dot').className).not.toMatch(/online|offline/);
    expect(within(card).getByRole('button', { name: 'Add ElevenLabs key' })).toBeTruthy();
  });

  it('adds a key on the card: key, label, max at once, daily cap; the key is never shown again', async () => {
    const user = userEvent.setup();
    const sent = serve({
      ...WITH_ELEVEN,
      providers: [...WITH_OPENROUTER.providers, { ...ELEVEN, keys: [EL_KEY], models: 2 }],
      saved: true,
      check: { ok: true, status: 'ok', error: '', models: 2, credits: null, eleven: EL_KEY.eleven },
    });
    page(WITH_ELEVEN, 10);
    const card = screen.getByTestId('elevenlabs-card');
    await user.click(within(card).getByRole('button', { name: 'Add ElevenLabs key' }));
    const form = within(card).getByTestId('add-key');
    expect(within(form).queryByLabelText('Provider')).toBeNull();
    expect(within(form).getByLabelText('Key').getAttribute('type')).toBe('password');
    for (const label of ['Label', 'Max at once', 'Daily cap']) expect(within(form).getByLabelText(label)).toBeTruthy();
    await user.type(within(form).getByLabelText('Key'), 'sk_secretsecretTEST');
    await user.type(within(form).getByLabelText('Label'), 'Studio');
    await user.click(within(form).getByRole('button', { name: 'Save' }));
    expect(sent[0]).toMatchObject({
      url: '/api/admin/providers/keys',
      body: { provider_id: 10, secret: 'sk_secretsecretTEST', label: 'Studio' },
    });
    const line = await screen.findByTestId('key-31');
    expect(line.textContent).toContain('…TEST');
    expect(line.textContent).not.toContain('secret');
    expect(line.textContent).toContain(
      'Scale plan · 1,800,000 ElevenLabs credits left of 2,000,000 · resets 01 Jan 2027',
    );
    expect(line.textContent).toContain('Eleven v4');
    expect(line.textContent).toContain('3 at once');
    expect(line.textContent).not.toMatch(/(?<!ElevenLabs )credits left/);
  });

  it('with a key: green dot, the plan note for a small plan, and Test, Edit, Switch off, Remove', () => {
    serve();
    const pro = { ...EL_KEY, alerts: ["This plan doesn't cover customer use. Use a Scale or Business key."] };
    page({ ...WITH_ELEVEN, providers: [...WITH_OPENROUTER.providers, { ...ELEVEN, keys: [pro], models: 2 }] }, 10);
    const card = screen.getByTestId('elevenlabs-card');
    expect(within(card).getByTestId('elevenlabs-dot').className).toMatch(/online/);
    expect(within(card).getByText("This plan doesn't cover customer use. Use a Scale or Business key.")).toBeTruthy();
    for (const name of ['Test', 'Edit', 'Switch off', 'Remove'])
      expect(within(card).getByRole('button', { name })).toBeTruthy();
  });

  it('replaces the key in Edit: the new key is sent in the old one’s place, label and settings kept', async () => {
    const user = userEvent.setup();
    const sent = serve({ ...WITH_ELEVEN, providers: [...WITH_OPENROUTER.providers, { ...ELEVEN, keys: [EL_KEY] }] });
    page({ ...WITH_ELEVEN, providers: [...WITH_OPENROUTER.providers, { ...ELEVEN, keys: [EL_KEY], models: 2 }] }, 10);
    const line = screen.getByTestId('key-31');
    await user.click(within(line).getByRole('button', { name: 'Edit' }));
    await user.type(within(line).getByLabelText('New key'), 'sk_newnewnewNEW1');
    await user.click(within(line).getByRole('button', { name: 'Save' }));
    expect(sent[0]).toMatchObject({
      url: '/api/admin/providers/keys/31',
      method: 'PUT',
      body: { label: 'Studio', secret: 'sk_newnewnewNEW1' },
    });
  });
});

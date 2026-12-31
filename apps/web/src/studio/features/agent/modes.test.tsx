// The agent modes (Task 17): Lite, Pro and Ultra each set one model and one effort; "Agent selects" is Pro; a "custom"
// kept under the old browser key is ignored; a pick lasts after a reload; ticked models keep a chat on Custom.

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { claudeLabel, isFeatured, isNewModel, offeredModel } from './claudeModels';
import { ChatPane, MODE_KEY, PRESETS, PRO, chooseCustom, chooseMode, modeOf, presetChoice } from './Pickers';
import { userPrefs } from '../../userPrefs';

const LIST = [
  'claude/claude-opus-5-5',
  'claude/claude-opus-5-6',
  'claude/claude-sonnet-5-5',
  'claude/haiku',
  'claude/claude-haiku-4-5',
  'claude/claude-opus-4-7',
];
const LEVELS = ['low', 'medium', 'high', 'xhigh', 'max'];
const DEFAULTS: Record<string, string> = {
  'claude/claude-opus-5-5': 'medium',
  'claude/claude-opus-5-6': 'medium',
  'claude/claude-sonnet-5-5': 'high',
};

/** What the server keeps for the user (model, effort per model), shared by every "browser" made from it. */
type Server = { model: string | null; effort: Record<string, string> };

/** A chat as the mode button sees it, its model and effort kept on `server`. */
function chatOn(server: Server, list = LIST, pins: string[] = []) {
  const chat = {
    models: {
      list,
      current: server.model && list.includes(server.model) ? server.model : 'claude/claude-opus-5-5',
      prices: {},
      byTokens: [],
      efforts: {},
      shown: claudeLabel,
    },
    chatWorkflows: pins,
    effortsOf: (name: string | null) => ({ levels: name ? LEVELS : [], default: (name && DEFAULTS[name]) || null }),
    effortOf(name: string | null) {
      if (!name) return '';
      return server.effort[name] || DEFAULTS[name] || 'medium';
    },
    setModel: vi.fn((name: string) => {
      chat.models = { ...chat.models, current: name };
      server.model = name;
    }),
    setEffort: vi.fn((level: string) => {
      server.effort[chat.models.current] = level;
    }),
    setPins: vi.fn((ids: string[]) => {
      chat.chatWorkflows = ids;
    }),
    priceText: () => 'Charged by tokens',
  };
  return chat;
}
const fresh = (): Server => ({ model: null, effort: {} });
/** The text of each checked row of the open Chat tab. */
const checked = () =>
  screen
    .getAllByRole('menuitemradio')
    .filter((r) => r.getAttribute('aria-checked') === 'true')
    .map((r) => r.textContent);
const preset = (id: string) => PRESETS.find((p) => p.id === id)!;

/** The user's agent choices as the server answered them: no mode chosen yet. */
const serverPrefs = (mode: 'lite' | 'pro' | 'ultra' | 'custom' | null = null) =>
  userPrefs.saved({ retry_once: false, model: null, effort: {}, permission: 'always', explain: {}, mode });

beforeEach(() => {
  localStorage.clear();
  serverPrefs();
});
afterEach(() => vi.restoreAllMocks());

describe('the agent modes', () => {
  it('are Lite, Pro and Ultra in this order, each with one model and one effort', () => {
    expect(PRESETS.map((p) => [p.label, p.model, p.effort, p.about])).toEqual([
      ['Lite', 'sonnet-5-5', 'medium', 'Quick, low-cost help for simple videos'],
      ['Pro', 'opus-5-5', 'medium', 'Strong planning for everyday films'],
      ['Ultra', 'opus-5-6', 'high', 'Deepest planning for complex films'],
    ]);
  });

  it.each([
    ['lite', 'claude/claude-sonnet-5-5', 'medium'],
    ['pro', 'claude/claude-opus-5-5', 'medium'],
    ['ultra', 'claude/claude-opus-5-6', 'high'],
  ])('%s sets its model and its effort, and the button then says it', (id, model, effort) => {
    const server = fresh();
    const chat = chatOn(server);
    expect(chooseMode(chat, preset(id))).toBe(true);
    expect(chat.setModel).toHaveBeenCalledWith(model);
    expect(chat.setEffort).toHaveBeenCalledWith(effort);
    expect(server).toEqual({ model, effort: { [model]: effort } });
    expect(modeOf(chat)).toBe(id);
  });

  it('a mode whose model is not offered is not there, and nothing stands in for it', () => {
    const list = LIST.filter((n) => n !== 'claude/claude-opus-5-6');
    expect(presetChoice(preset('ultra'), list)).toBeNull();
    const chat = chatOn(fresh(), list);
    expect(chooseMode(chat, preset('ultra'))).toBe(false);
    expect(chat.setModel).not.toHaveBeenCalled();
  });

  it('everyone starts on Pro: no model and no effort kept', () => {
    expect(modeOf(chatOn(fresh()))).toBe('pro');
  });

  it('Sonnet 5.5 at its own default (high) is not Lite: Lite sends medium', () => {
    const server: Server = { model: 'claude/claude-sonnet-5-5', effort: {} };
    expect(modeOf(chatOn(server))).toBe('custom');
  });

  it('a "custom" kept under the old browser key is ignored and removed', () => {
    localStorage.setItem('scene-agent-mode', 'custom');
    expect(modeOf(chatOn(fresh()))).toBe('pro');
    expect(localStorage.getItem('scene-agent-mode')).toBeNull();
    expect(MODE_KEY).not.toBe('scene-agent-mode');
  });

  it('a pick lasts after a reload, and another browser of the same user shows the same mode', () => {
    const server = fresh();
    chooseMode(chatOn(server), preset('ultra'));
    // a reload: a new chat object over the same server choice and the same browser storage
    expect(modeOf(chatOn(server))).toBe('ultra');
    // another browser: nothing kept there
    localStorage.clear();
    expect(modeOf(chatOn(server))).toBe('ultra');
    chooseMode(chatOn(server), preset('lite'));
    expect(modeOf(chatOn(server))).toBe('lite');
  });

  it('Custom chosen in the menu stays Custom after a reload, until a mode is chosen', () => {
    const server = fresh();
    chooseCustom();
    expect(localStorage.getItem(MODE_KEY)).toBe('custom');
    expect(modeOf(chatOn(server))).toBe('custom');
    chooseMode(chatOn(server), PRO);
    expect(modeOf(chatOn(server))).toBe('pro');
  });

  it('Custom is kept on the server: another browser says Custom even on Pro’s own model and effort', () => {
    const server: Server = { model: 'claude/claude-opus-5-5', effort: { 'claude/claude-opus-5-5': 'medium' } };
    expect(modeOf(chatOn(server))).toBe('pro');
    const put = vi.spyOn(userPrefs, 'setAgent');
    chooseCustom();
    expect(put).toHaveBeenCalledWith({ mode: 'custom' });
    expect(userPrefs.agent().mode).toBe('custom');
    // another browser: nothing kept in it, the server's answer alone
    localStorage.clear();
    serverPrefs('custom');
    expect(modeOf(chatOn(server))).toBe('custom');
    // a mode chosen there is sent too, and every browser then says it
    chooseMode(chatOn(server), PRO);
    expect(put).toHaveBeenLastCalledWith({ mode: 'pro' });
    expect(userPrefs.agent().mode).toBe('pro');
    expect(modeOf(chatOn(server))).toBe('pro');
  });

  it('the server’s mode wins over this browser’s copy', () => {
    const server: Server = { model: 'claude/claude-opus-5-5', effort: {} };
    localStorage.setItem(MODE_KEY, 'custom');
    serverPrefs('pro');
    expect(modeOf(chatOn(server))).toBe('pro');
  });

  it('with the server loaded and no mode on it, this browser’s "custom" is ignored: Pro’s model and effort say Pro', () => {
    // e.g. after the go-live reset cleared every mode, or a save of the mode that never reached the server
    localStorage.setItem(MODE_KEY, 'custom');
    serverPrefs(null);
    expect(modeOf(chatOn({ model: 'claude/claude-opus-5-5', effort: { 'claude/claude-opus-5-5': 'medium' } }))).toBe(
      'pro',
    );
  });

  it('with the server out of reach, this browser’s copy is used', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new TypeError('offline'))),
    );
    try {
      await userPrefs.load();
      expect(userPrefs.agentFromServer()).toBe(false);
      localStorage.setItem(MODE_KEY, 'custom');
      expect(modeOf(chatOn({ model: 'claude/claude-opus-5-5', effort: {} }))).toBe('custom');
      localStorage.removeItem(MODE_KEY);
      expect(modeOf(chatOn({ model: 'claude/claude-opus-5-5', effort: {} }))).toBe('pro');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('Custom shows at once when picked, before the server answers', () => {
    serverPrefs(null);
    vi.spyOn(userPrefs, 'agentFromServer').mockReturnValue(true);
    const server: Server = { model: 'claude/claude-opus-5-5', effort: { 'claude/claude-opus-5-5': 'medium' } };
    chooseCustom();
    expect(modeOf(chatOn(server))).toBe('custom');
  });

  it('an old browser’s "custom" is ignored even when the server has no mode', () => {
    localStorage.setItem('scene-agent-mode', 'custom');
    serverPrefs(null);
    expect(modeOf(chatOn({ model: 'claude/claude-opus-5-5', effort: {} }))).toBe('pro');
  });

  it('a preset kept on the server whose model was changed since is worked out from the model and effort', () => {
    serverPrefs('lite');
    expect(modeOf(chatOn({ model: 'claude/claude-opus-5-6', effort: { 'claude/claude-opus-5-6': 'high' } }))).toBe(
      'ultra',
    );
  });

  it('ticked models say Custom whatever mode the server keeps', () => {
    serverPrefs('pro');
    expect(modeOf(chatOn(fresh(), LIST, ['image/flux']))).toBe('custom');
  });

  it('a chat with ticked image / video / audio models keeps its ticks and says Custom, on Pro’s chat model', () => {
    const chat = chatOn(fresh(), LIST, ['video/wan']);
    expect(chat.models.current).toBe('claude/claude-opus-5-5');
    expect(modeOf(chat)).toBe('custom');
    expect(chat.setPins).not.toHaveBeenCalled();
    expect(chat.chatWorkflows).toEqual(['video/wan']);
  });

  it('choosing a mode clears the ticks', () => {
    const chat = chatOn(fresh(), LIST, ['video/wan', 'image/flux']);
    chooseMode(chat, preset('lite'));
    expect(chat.setPins).toHaveBeenCalledWith([]);
    expect(chat.chatWorkflows).toEqual([]);
    expect(modeOf(chat)).toBe('lite');
  });
});

describe('the Chat tab', () => {
  it('"Agent selects" is Pro (Opus 5.5 at medium), not the first mode in the list', async () => {
    expect(PRESETS[0].id).toBe('lite');
    const server: Server = { model: 'claude/claude-sonnet-5-5', effort: { 'claude/claude-sonnet-5-5': 'medium' } };
    const chat = chatOn(server);
    const close = vi.fn();
    render(<ChatPane chat={chat} close={close} />);
    // Task 20: the row says what it means, from Pro (not typed in): its accessible name is no longer "Agent selects" alone
    const auto = screen.getByRole('menuitemradio', { name: /^Agent selects/ });
    expect(auto).toHaveAttribute('aria-checked', 'false');
    expect(auto.title).toMatch(/^Opus 5\.5 at Medium/i);
    expect(auto).toHaveTextContent(/Agent selects\s*Opus 5\.5 · Medium$/);
    await userEvent.click(auto);
    expect(chat.setModel).toHaveBeenCalledWith('claude/claude-opus-5-5');
    expect(chat.setEffort).toHaveBeenCalledWith('medium');
    expect(close).toHaveBeenCalled();
  });

  it('"Agent selects" sets Opus 5.5 at Medium, and then the Opus 5.5 row is the one checked, not "Agent selects"', async () => {
    const server: Server = { model: 'claude/claude-sonnet-5-5', effort: {} };
    const chat = chatOn(server);
    const { unmount } = render(<ChatPane chat={chat} close={() => {}} />);
    await userEvent.click(screen.getByRole('menuitemradio', { name: /^Agent selects/ }));
    expect(server).toEqual({ model: 'claude/claude-opus-5-5', effort: { 'claude/claude-opus-5-5': 'medium' } });
    unmount();
    render(<ChatPane chat={chat} close={() => {}} />);
    expect(checked()).toEqual(['Opus5.5· Medium']);
    expect(screen.getByRole('menuitemradio', { name: /^Agent selects/ })).toHaveAttribute('aria-checked', 'false');
  });

  // exactly one row is checked (and highlighted), and it is the model in use with its effort
  for (const [what, model, effort, text] of [
    ['Opus 5.5 at Medium', 'claude/claude-opus-5-5', 'medium', 'Opus5.5· Medium'],
    ['Opus 5.5 at High', 'claude/claude-opus-5-5', 'high', 'Opus5.5· High'],
    ['Opus 5.6', 'claude/claude-opus-5-6', 'medium', 'Opus5.6· MediumNEW'],
    ['an "All models" one (Opus 4.7)', 'claude/claude-opus-4-7', 'low', 'Opus4.7· Low'],
  ]) {
    it(`${what}: exactly one row is checked and highlighted, the model in use`, () => {
      render(<ChatPane chat={chatOn({ model, effort: { [model]: effort } })} close={() => {}} />);
      expect(checked()).toEqual([text]);
      const rows = document.querySelectorAll('[data-current]');
      expect(rows).toHaveLength(1);
      expect(rows[0].className).toMatch(/current/);
      expect(rows[0]).toHaveTextContent(text);
    });
  }

  it('the chosen row’s effort follows a change in its card at once', async () => {
    const chat = chatOn({ model: 'claude/claude-opus-5-5', effort: {} });
    // inside the menu's box, so → opens the row's card (with its effort buttons) under it
    render(
      <div className="model-pop">
        <ChatPane chat={chat} close={() => {}} />
      </div>,
    );
    expect(checked()).toEqual(['Opus5.5· Medium']);
    screen.getByRole('menuitemradio', { name: /^Opus\s*5\.5/ }).focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(chat.setEffort).toHaveBeenLastCalledWith('high');
    expect(checked()).toEqual(['Opus5.5· High']);
    await userEvent.click(screen.getByRole('radio', { name: 'Low' }));
    expect(checked()).toEqual(['Opus5.5· Low']);
  });

  it('Featured holds Opus 5.6 (NEW), Opus 5.5 and Sonnet 5.5; no Fable row', () => {
    render(<ChatPane chat={chatOn(fresh(), [...LIST].filter(offeredModel))} close={() => {}} />);
    const rows = screen.getAllByRole('menuitemradio').map((r) => r.textContent);
    // Task 20: "Agent selects" says what it means, and the model in use (Opus 5.5) shows its effort
    expect(rows.slice(0, 4)).toEqual([
      'Agent selectsOpus 5.5 · Medium',
      'Opus5.5· Medium',
      'Opus5.6NEW',
      'Sonnet5.5NEW',
    ]);
    expect(rows.join(' ')).not.toMatch(/Fable|Mythos/);
  });

  it("a ChatGPT model's card has its own words, its context and its effort buttons", async () => {
    const gpt = 'chatgpt/gpt-6.3-astra';
    const chat = chatOn(fresh(), [...[...LIST].filter(offeredModel), gpt]);
    const models = { ...chat.models, details: { [gpt]: { about: 'Our most capable model.', context: '272K' } } };
    // inside the menu's box, so the › opens the row's card under it
    render(
      <div className="model-pop">
        <ChatPane chat={{ ...chat, models }} close={() => {}} />
      </div>,
    );
    await userEvent.click(screen.getByRole('button', { name: `Effort for ${gpt}` }));
    expect(screen.getByText('Our most capable model.')).toBeTruthy();
    expect(screen.getByText('272K')).toBeTruthy();
    expect(screen.getByRole('radio', { name: 'High' })).toBeTruthy();
  });

  it('one list by maker: a Claude section, then OpenAI for ChatGPT models; no Featured or All models', () => {
    const { container } = render(
      <ChatPane chat={chatOn(fresh(), [...[...LIST].filter(offeredModel), 'chatgpt/gpt-6.3-astra'])} close={() => {}} />,
    );
    const sections = [...container.querySelectorAll('[class*="pick-section"]')].map((el) => el.textContent);
    expect(sections).toEqual(['Claude', 'OpenAI']);
    expect(screen.getAllByRole('menuitemradio').at(-1)?.textContent).toContain('gpt-6.3-astra');
  });
});

describe('model names', () => {
  it('Opus 5.6 has a name, one line of text and NEW; it is Featured', () => {
    expect(claudeLabel('claude/claude-opus-5-6')).toBe('Opus 5.6');
    expect(isNewModel('claude/claude-opus-5-6')).toBe(true);
    expect(['claude/claude-opus-5-6', 'claude/claude-opus-5-5', 'claude/claude-sonnet-5-5'].every(isFeatured)).toBe(
      true,
    );
    expect(isFeatured('claude/claude-opus-4-7')).toBe(false);
  });

  it('old records naming an alias or Fable keep a proper name, but Fable is never offered', () => {
    expect(claudeLabel('claude/opus')).toBe('Opus 5.5');
    expect(claudeLabel('claude/sonnet')).toBe('Sonnet 5.5');
    expect(claudeLabel('claude/claude-fable-5-2')).toBe('Fable 5.2');
    expect(claudeLabel('claude/fable')).toBe('Fable 5.2');
    expect(['claude/claude-fable-5-2', 'claude/fable', 'claude/claude-mythos-1'].some(offeredModel)).toBe(false);
    expect(LIST.every(offeredModel)).toBe(true);
    expect(isFeatured('claude/claude-fable-5-2')).toBe(false);
    expect(isNewModel('claude/claude-fable-5-2')).toBe(false);
  });
});

// What an old browser still keeps is sent to the server once, but never the agent's model and effort (Task 17: everyone
// was moved to Pro once; an old browser must not bring an old choice back).

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentPreferences } from '@scene/shared/api/agent';
import type { StudioPreferences } from '@scene/shared/api/preferences';
import { fromThisBrowser } from './userPrefs';

const AGENT: AgentPreferences = { retry_once: false, model: null, effort: {}, permission: 'always', explain: {} };
const STUDIO: StudioPreferences = { workflows: {}, kind: null, project: null, skills: [], seen: [] };

beforeEach(() => localStorage.clear());

describe('fromThisBrowser', () => {
  it('never sends the model or effort an old browser kept, and forgets them here', () => {
    localStorage.setItem('scene.agent.model', 'claude/claude-fable-5-2');
    localStorage.setItem('scene.agent.model.v', '2');
    localStorage.setItem('scene.agent.effort.claude/claude-fable-5-2', 'max');
    localStorage.setItem('scene.agent.permission', 'all');
    const { toAgent, moved } = fromThisBrowser({ agent: AGENT, studio: STUDIO });
    expect(toAgent).toEqual({ permission: 'all' });
    expect(toAgent).not.toHaveProperty('model');
    expect(toAgent).not.toHaveProperty('effort');
    expect(moved).toEqual(
      expect.arrayContaining([
        'scene.agent.model',
        'scene.agent.model.v',
        'scene.agent.effort.claude/claude-fable-5-2',
        'scene.agent.permission',
      ]),
    );
  });
});

describe('userPrefs.setAgent', () => {
  it('sends the changes made in one go as one request, so none undoes another on the server', async () => {
    vi.resetModules();
    const put = vi.fn(async (json: Partial<AgentPreferences>) => ({ ...AGENT, ...json }) as AgentPreferences);
    vi.doMock('@scene/shared/api/agent', () => ({ agentPreferences: vi.fn(), setAgentPreferences: put }));
    const { userPrefs } = await import('./userPrefs');
    userPrefs.setAgent({ model: 'claude/claude-opus-5-5' });
    userPrefs.setAgent({ effort: { 'claude/claude-opus-5-5': 'medium' } });
    userPrefs.setAgent({ mode: 'pro' });
    expect(userPrefs.agent().mode).toBe('pro'); // at once here
    expect(put).not.toHaveBeenCalled();
    await Promise.resolve();
    expect(put).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledWith({
      model: 'claude/claude-opus-5-5',
      effort: { 'claude/claude-opus-5-5': 'medium' },
      mode: 'pro',
    });
    userPrefs.setAgent({ mode: 'custom' }); // a later change is a request of its own
    await Promise.resolve();
    expect(put).toHaveBeenLastCalledWith({ mode: 'custom' });
    vi.doUnmock('@scene/shared/api/agent');
  });
});

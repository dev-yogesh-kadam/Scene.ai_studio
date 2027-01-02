// Task 63: Create's Re-run puts what the person typed back in the prompt box (never Claude's final prompt, which would
// be written and charged again); an item with no typed words (an agent's) keeps its final prompt, sent as itself.
import { describe, expect, it } from 'vitest';
import { newForm, type Workflow } from '../../features/jobs/jobForm';
import { withSaved } from './CreatePage';

const wf: Workflow = {
  id: 'image/@x',
  title: 'X',
  description: '',
  controls: [{ id: 'p', label: 'Prompt', role: 'prompt', default: '' }],
  options: [],
  refs: [],
  slots: {},
  size: null,
  resolutions: [],
  chain: false,
  seeded: true,
  confirm: [],
  hints: [],
} as unknown as Workflow;

describe('Re-run', () => {
  it('loads what the person typed, not the final prompt', () => {
    const form = withSaved(newForm(wf), {
      prompt: 'Studio photograph of a red fox.',
      final_prompt: 'Studio photograph of a red fox.',
      user_prompt: 'a fox',
      values: { p: 'Studio photograph of a red fox.' },
    });
    expect(form.values.p).toBe('a fox');
    expect(form.finalPrompt).toBeUndefined();
  });

  it("keeps an agent's final prompt, marked to go as itself", () => {
    const form = withSaved(newForm(wf), { prompt: 'A fox.', values: { p: 'A fox.' } });
    expect(form.values.p).toBe('A fox.');
    expect(form.finalPrompt).toBe('A fox.');
  });
});

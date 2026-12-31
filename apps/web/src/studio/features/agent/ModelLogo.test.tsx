import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ModelLogo } from './ModelLogo';

// GPT models get OpenAI's knot, not a lettered tile; Claude keeps its own
describe('ModelLogo', () => {
  it.each(['chatgpt', 'gpt-6.3-astra', 'chatgpt/gpt-6-sol', 'OpenAI GPT Image'])('draws the GPT mark for %s', (name) => {
    const { container } = render(<ModelLogo name={name} />);
    expect(container.querySelector('svg path')?.getAttribute('d')).toMatch(/^M22\.2819 9\.8211/);
    expect(container.textContent).toBe('');
  });

  it('keeps the Claude mark for Claude models', () => {
    const { container } = render(<ModelLogo name="claude" />);
    expect(container.querySelector('svg path')?.getAttribute('fill')).toBe('#d97757');
  });
});

// Task 59: the console's run view says how each cut a call planned ends (built-in card, HyperFrames project, ...).
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CutRoutes, cutRouteLine } from './RunDrawer';

describe('cut routes in a run', () => {
  it('says the title and the ending of each cut in one line', () => {
    expect(cutRouteLine({ name: 'Final cut', title: '', ending: 'built-in card' })).toBe('Cut · ending: built-in card');
    expect(cutRouteLine({ name: 'Final cut', title: 'built-in card', ending: 'HyperFrames project' })).toBe(
      'Cut · title: built-in card · ending: HyperFrames project',
    );
    expect(cutRouteLine({ name: 'Final cut', title: '', ending: '' })).toBe('Cut · ending: none');
  });

  it('shows a pill a cut, and nothing for a call with none', () => {
    const { container } = render(<CutRoutes routes={[]} />);
    expect(container.textContent).toBe('');
    render(<CutRoutes routes={[{ name: 'EMBER', title: '', ending: 'built-in card' }]} />);
    expect(screen.getByTestId('cut-route').textContent).toBe('Cut · ending: built-in card');
  });
});

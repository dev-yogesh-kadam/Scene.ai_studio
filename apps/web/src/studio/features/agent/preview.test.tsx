// Ready-made motion items the agent offers in a reply ([[preview:<name>]], Task 21 Part 8): a small still and its title,
// only for a name the studio checked (agent.chips_in); any other is not drawn.

import { render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';
import { Markdown } from './Markdown';

test('a checked preview shows its still and title; an unchecked one shows nothing', () => {
  const { container } = render(
    <Markdown
      text={'Two ready-made charts:\n[[preview:bar-chart-race]] [[preview:made-up]]'}
      chips={{ 'preview:bar-chart-race': { name: 'Bar Chart Race', kind: 'preview' } }}
      onPick={() => {}}
    />,
  );
  const pictures = container.querySelectorAll('img');
  expect(pictures).toHaveLength(1);
  expect(pictures[0].getAttribute('src')).toBe('/api/motion/library/bar-chart-race/still');
  expect(screen.getByText('Bar Chart Race')).toBeTruthy();
  expect(container.textContent).not.toContain('made-up');
});

// Task 58A: the Details of the "Read … tokens" line: rounds, tool calls, what was sent back, and the tokens of each.
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { TurnTally } from './TurnDetails';

describe('TurnTally', () => {
  it('shows the tally, and the rounds under Details', async () => {
    render(
      <TurnTally
        tally={[
          {
            type: 'activity',
            icon: 'info',
            text: 'Read 64,000 tokens (60,000 from the cache) and wrote 900',
            details: {
              rounds: 2,
              tool_calls: 1,
              sent_back: ['Saving the work so far'],
              cache_read: 60000,
              other_input: 4000,
              written: 0,
              output: 900,
              seconds: 12,
              rows: [
                {
                  n: 1,
                  for: 'message',
                  tools: ['state_read'],
                  input: 3000,
                  cache_read: 30000,
                  output: 100,
                  seconds: 5,
                },
                {
                  n: 2,
                  for: 'results of state_read',
                  tools: [],
                  input: 1000,
                  cache_read: 30000,
                  output: 800,
                  seconds: 7,
                },
              ],
            },
          },
        ]}
      />,
    );
    expect(screen.getByText(/Read 64,000 tokens/)).toBeTruthy();
    expect(screen.queryByTestId('turn-details')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Details' }));
    expect(screen.getByTestId('turn-details').textContent).toContain('2 rounds · 1 tool call');
    expect(screen.getByText('Sent back: Saving the work so far')).toBeTruthy();
    expect(screen.getByText('results of state_read')).toBeTruthy();
  });

  it('has no Details without rounds', () => {
    render(<TurnTally tally={[{ type: 'activity', icon: 'info', text: 'Read 10 tokens and wrote 2' }]} />);
    expect(screen.queryByRole('button', { name: 'Details' })).toBeNull();
  });
});

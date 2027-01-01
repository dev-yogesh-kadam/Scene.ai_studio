// Task 54: the content filter's stand-in asks first: the offer is said under the failed job, and only a click starts
// a new job on it (with the price the card showed).

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const api = vi.fn();
vi.mock('../../../common/api', () => ({ api: (...a: unknown[]) => api(...a) }));
const { StandInOffer } = await import('./StandIn');

const offer = {
  model: 'kling_4_0',
  workflow: 'video/@kling_4_0',
  title: 'Kling 4.0',
  refused: 'Seedance 2.5',
  credits: 80,
};

describe('the stand-in offer', () => {
  it('asks, and makes nothing until the click; the click sends the price it showed', async () => {
    api.mockResolvedValue({ id: 'n1', credits: 80 });
    const made = vi.fn();
    render(<StandInOffer job={{ id: 'abc12345', status: 'failed', provider: { stand_in: offer } }} onMade={made} />);
    expect(screen.getByTestId('stand-in-offer').textContent).toContain(
      'Seedance 2.5 refused this. Make it with Kling 4.0',
    );
    expect(api).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Make it with Kling 4.0' }));
    await waitFor(() => expect(made).toHaveBeenCalled());
    expect(api).toHaveBeenCalledTimes(1);
    expect(api.mock.calls[0][0]).toBe('/api/jobs/abc12345/stand-in');
    expect((api.mock.calls[0][1] as { json: { max_credits: number } }).json.max_credits).toBe(80);
    expect(screen.getByText('It is in the queue.')).toBeTruthy();
  });

  it('shows nothing for a job that did not fail or has no offer', () => {
    const { container } = render(
      <>
        <StandInOffer job={{ id: 'a', status: 'running', provider: { stand_in: offer } }} />
        <StandInOffer job={{ id: 'b', status: 'failed', provider: {} }} />
      </>,
    );
    expect(container.textContent).toBe('');
  });
});

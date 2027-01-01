// Task 54: a step whose model cannot run now says so on its card, with the two ways on: wait for it, or make it with
// the nearest usable model (its price and time), only on a click; in a film, shots of two models may not match.

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Down } from './StepSettings';
import type { Step } from './types';

const step = (down: Step['down']): Step => ({ name: 'Shot 1', kind: 'video', down }) as Step;
const NEAR = { id: 'video/@pika', title: 'Pika H3 Flex', credits: 120, time: 'about 2 min', paid: false };

describe('a model that cannot run now', () => {
  it('says so, offers the nearest with its price and time, and changes nothing by itself', () => {
    const change = vi.fn();
    render(<Down step={step({ said: 'FastH3 is not answering.', nearest: NEAR })} film={false} can change={change} />);
    expect(screen.getByTestId('model-down').textContent).toContain('FastH3 is not answering.');
    expect(screen.getByTestId('model-down').textContent).toContain('Wait for it, or make it with Pika H3 Flex');
    expect(screen.getByTestId('model-down').textContent).toContain('about 2 min');
    expect(screen.getByTestId('model-down').textContent).not.toContain('may not match');
    expect(change).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Make it with Pika H3 Flex' }));
    expect(change).toHaveBeenCalledWith('workflow', 'video/@pika');
  });

  it('in a film says the shots may not match; with nothing near, it waits', () => {
    const { unmount } = render(
      <Down step={step({ said: 'FastH3 is not answering.', nearest: NEAR })} film can change={() => {}} />,
    );
    expect(screen.getByTestId('model-down').textContent).toContain('Shots made with two models may not match.');
    unmount();
    render(<Down step={step({ said: 'FastH3 is not answering.', nearest: null })} film can change={() => {}} />);
    expect(screen.getByTestId('model-down').textContent).toContain('Wait for it: no other model here');
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('a read-only conversation shows it without the button', () => {
    render(
      <Down
        step={step({ said: 'FastH3 is not answering.', nearest: NEAR })}
        film={false}
        can={false}
        change={() => {}}
      />,
    );
    expect(screen.queryByRole('button')).toBeNull();
  });
});

// Task 41 review: the composer's start frame is in the settings it prices, as the job is charged for it.

import { describe, expect, it } from 'vitest';
import { withStartFrame } from './jobForm';

describe('withStartFrame', () => {
  it('names the start frame in its slot, beside the other references, without changing the settings given', () => {
    const settings = { workflow: 'video/x', refs: { ref_1: { asset_id: 4 } } };
    expect(withStartFrame(settings, 'first', 'Shot 3')).toEqual({
      workflow: 'video/x',
      refs: { ref_1: { asset_id: 4 }, first: { name: 'Shot 3' } },
    });
    expect(settings.refs).toEqual({ ref_1: { asset_id: 4 } });
    expect(withStartFrame(settings, null, 'Shot 3')).toBe(settings); // a model with no first-frame slot
  });
});

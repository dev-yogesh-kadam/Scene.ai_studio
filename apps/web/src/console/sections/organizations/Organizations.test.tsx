// An organization's page after Add or take credits (30 Dec, Task 44): its Credit log is read again, not only its
// balance (CreditLog's query is ['console', 'credits', org, filters, offset]).

import { QueryClient } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';
import { afterCredits } from './Organizations';

describe('afterCredits', () => {
  it("marks the organization's page, the list and its credit log stale, and nothing else", () => {
    const client = new QueryClient();
    const keys = [
      ['console', 'organization', 'ORGabcdefghijklm'],
      ['console', 'organizations', 'balance', ''],
      ['console', 'credits', 'ORGabcdefghijklm', 'period=all', '0'],
      ['console', 'credits', '', 'period=all', '0'],
      ['console', 'users', ''],
    ];
    for (const key of keys) client.setQueryData(key, { kept: true });
    afterCredits(client, 'ORGabcdefghijklm');
    const stale = keys.map((key) => client.getQueryState(key)?.isInvalidated);
    expect(stale).toEqual([true, true, true, true, false]);
  });
});

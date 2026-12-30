// Task 35 (fix 18): the organization's pages by role, and who sees "Leave organization" in the switcher. The server's
// orgs.PAGES refuses the same pages (test_org_pages.py).

import { describe, expect, it } from 'vitest';
import { actingRole, mayLeave, seesPage, type Org } from './orgs';

const org = (over: Partial<Org>): Org => ({
  ref: 'ORGx',
  name: 'Rox',
  role: 'member',
  public_links: true,
  people: 3,
  ...over,
});

describe('the organization pages by role', () => {
  it('follows fix 18: Owner and Studio admin all; Manager team and plan; Creator and Viewer plan only', () => {
    const pages = ['settings', 'team', 'analytics', 'plan'] as const;
    const sees = (role: Org['role']) => pages.filter((p) => seesPage(role, p));
    expect(sees('owner')).toEqual(pages);
    expect(sees('manager')).toEqual(['team', 'plan']);
    expect(sees('admin')).toEqual(['team', 'plan']); // an old stored Admin is a Manager
    expect(sees('member')).toEqual(['plan']);
    expect(sees('viewer')).toEqual(['plan']);
    // a Studio admin acts as the Owner, in it as a Creator or not in it at all
    expect(actingRole(org({ role: 'member' }), true)).toBe('owner');
    expect(actingRole(org({ role: 'owner', as_admin: true }), false)).toBe('owner');
    expect(actingRole(org({ role: 'viewer' }), false)).toBe('viewer');
  });

  it('shows Leave to anyone in it but its Owner, a Studio admin member too, never where an admin only visits', () => {
    expect(mayLeave(org({ role: 'member' }))).toBe(true);
    expect(mayLeave(org({ role: 'viewer' }))).toBe(true);
    expect(mayLeave(org({ role: 'manager' }))).toBe(true);
    expect(mayLeave(org({ role: 'owner' }))).toBe(false);
    expect(mayLeave(org({ role: 'owner', as_admin: true }))).toBe(false); // opened from All organizations
    expect(mayLeave(null)).toBe(false);
  });
});

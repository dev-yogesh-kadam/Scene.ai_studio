// Task 33 part 1: "Your projects" on the Screening Room for someone with no project to see yet: one quiet line and New
// project; a Viewer (Task 32's role, read from the organization's stored role) is told how a project comes instead.
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import type { Org } from '../../orgs';
import { NoProjects } from './Screening';

const org = (role: string): Org =>
  ({ ref: 'ORGaaaaaaaaaaaaa', name: 'Rox', role, public_links: false, people: 3, started: true }) as Org;

describe('Your projects with none to see', () => {
  it('says so quietly, with New project', () => {
    render(
      <MemoryRouter>
        <NoProjects org={org('member')} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('heading', { name: 'Your projects' })).toBeTruthy();
    expect(screen.getByText(/^No projects yet\./)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'New project' })).toBeTruthy();
  });
  it('tells a Viewer how a project comes, with no button', () => {
    render(
      <MemoryRouter>
        <NoProjects org={org('viewer')} />
      </MemoryRouter>,
    );
    expect(screen.getByText("No projects yet. You'll see a project here when someone adds you to it.")).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New project' })).toBeNull();
  });
});

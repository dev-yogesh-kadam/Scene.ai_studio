// Task 29 Fix 14: the chat's step says which skill was used and why, its name first; a click on the name shows what the
// skill does; the skills it loaded show under it; the menu finds a skill by its original and its newer title.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { AgentChat } from './chat';
import { WorkRows } from './Fold';
import { groupsOf, type Skill } from './SkillMenu';
import type { Activity } from './types';

const SKILLS: Skill[] = [
  {
    id: 'story-to-screen',
    title: 'Script to Video',
    desc: 'Script, idea or brief → video',
    aka: ['Story to Screen', 'script-to-video'],
  },
  {
    id: 'shot-planner',
    title: 'Craft Director',
    desc: 'Story into scenes, beats and shots',
    aka: ['Shot Planner', 'director'],
  },
  { id: 'product-ad', title: 'An ad, a promo or a product video', desc: 'Ads' },
];

const row = (text: string, icon = 'skill'): Activity => ({ type: 'activity', icon, text, state: 'done' });

function draw(entries: Activity[]) {
  const client = new QueryClient();
  client.setQueryData(['skills', 'list'], SKILLS);
  return render(
    <QueryClientProvider client={client}>
      <WorkRows chat={{} as AgentChat} entries={entries} states={{}} />
    </QueryClientProvider>,
  );
}

describe('the skill step', () => {
  it('names the skill first, with why; a click shows what it does; what it loaded is under it', () => {
    const { container } = draw([
      row('Script to Video · chosen by Studio, the default for making a video'),
      row('Loaded the skill “Craft Director”'),
      row('Looked in NeuralCore', 'book'),
    ]);
    const name = screen.getByRole('button', { name: 'Script to Video' });
    expect(name.closest('div')).toHaveTextContent('Script to Video · chosen by Studio, the default for making a video');
    expect(screen.queryByText('Script, idea or brief → video')).toBeNull();
    fireEvent.click(name);
    expect(name).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Script, idea or brief → video')).toBeInTheDocument();
    const loaded = screen.getByRole('button', { name: 'Craft Director' }).closest('div')!;
    expect(loaded).toHaveTextContent('Craft Director · loaded by Script to Video');
    expect(loaded.className).toMatch(/skill-sub/);
    expect(container).toHaveTextContent('Looked in NeuralCore');
  });

  it('says each reason, and "No skill used"; a private skill of someone else is only named so', () => {
    const { container } = draw([
      row('Script to Video · you picked it'),
      row('Script to Video · carried on from before in this conversation'),
      row('No skill used'),
      row('a private skill · you picked it'),
      row('“Reel” · you picked it'),
    ]);
    expect(screen.getAllByRole('button', { name: 'Script to Video' })).toHaveLength(2);
    expect(container).toHaveTextContent('No skill used');
    expect(container).toHaveTextContent('a private skill · you picked it');
    expect(container).toHaveTextContent('Reel · you picked it'); // the owner's own, without its quote marks
    expect(screen.queryByRole('button', { name: 'a private skill' })).toBeNull();
  });

  it("keeps an old conversation's words as they were saved", () => {
    const { container } = draw([row('No skill picked: “Story to Screen”, the default for making a video')]);
    expect(container).toHaveTextContent('No skill picked: “Story to Screen”, the default for making a video');
  });
});

describe('the skill menu', () => {
  it('finds a skill by its original title, its newer title and its old id', () => {
    for (const typed of ['script to video', 'story to screen', 'script-to-video'])
      expect(groupsOf(SKILLS, typed)[0].skills.map((x) => x.id)[0]).toBe('story-to-screen');
    for (const typed of ['craft director', 'shot planner', 'director'])
      expect(groupsOf(SKILLS, typed)[0].skills.map((x) => x.id)).toContain('shot-planner');
  });
});

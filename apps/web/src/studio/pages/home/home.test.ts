import { describe, expect, it } from 'vitest';
import type { Job, ProjectRow } from '@scene/shared/types/api';
import { hueOf } from '../../features/projects/ProjectCover';
import { isViewer, showsFirstSteps } from '../../orgs';
import { continueCards, projectStates, whereOf, type PlanRow } from './continueCards';
import { KINDS, briefOf, firstName, greeting, kindOf, nameFrom } from './kinds';

const NOW = 1_800_000_000;

function row(over: Partial<ProjectRow>): ProjectRow {
  return {
    id: 1,
    ref: 'PRJaaaaaaaaaaaaa',
    name: 'The Birthday',
    canvas_name: 'Module 1',
    created: NOW - 1000,
    parent_id: null,
    parent_name: null,
    parent_ref: null,
    members: 0,
    modules: 0,
    items: 0,
    cover_id: null,
    cover_kind: null,
    updated: null,
    role: 'owner',
    ...over,
  };
}

const plan = (over: Partial<PlanRow>): PlanRow => ({
  id: 1,
  state: 'waiting',
  tab: 'k1x2',
  name: 'Three shots',
  created: NOW - 60,
  project_id: 1,
  steps: [{}, {}, { skipped: true }],
  ...over,
});

describe('what Home hands the Scene Director', () => {
  it('each kind is a studio skill, and Music video is left out (no skill makes one)', () => {
    expect(KINDS.map((k) => [k.label, k.skill])).toEqual([
      ['Film', 'story-to-screen'],
      ['Ad', 'ad-film'],
      ['Explainer', 'motion-graphics'],
      ['Logo reveal', 'motion-graphics'],
    ]);
    expect(kindOf('music')).toBeNull();
  });

  it('the brief is the prompt, and the kind picked with its skill named as a person names one', () => {
    expect(briefOf('  A lighthouse at dawn  ')).toBe('A lighthouse at dawn');
    const brief = briefOf('A lighthouse at dawn', kindOf('logo'));
    expect(brief).toBe('A lighthouse at dawn\n\nKind: Logo reveal. Use the /motion-graphics skill.');
    // the studio's /skill pattern (api/workspace.py SLASH): a /id standing on its own
    expect(brief.match(/(?:^|(?<=\s))\/([a-z0-9][a-z0-9-]*)(?=\s|$)/)?.[1]).toBe('motion-graphics');
    expect(briefOf('x'.repeat(5000), kindOf('film')).length).toBeLessThanOrEqual(4000);
  });

  it("the new project's name is the prompt's first words", () => {
    expect(nameFrom('a slow dolly in on a lighthouse at dawn, waves breaking')).toBe('A slow dolly in on a');
    expect(nameFrom('Night run.')).toBe('Night run');
    expect(nameFrom('/story-to-screen   sky lanterns over the valley')).toBe('Sky lanterns over the valley');
    expect(nameFrom('   ')).toBe('New film');
    expect(
      nameFrom('Supercalifragilisticexpialidocious-and-even-longer-words that keep going').length,
    ).toBeLessThanOrEqual(48);
  });

  it('the greeting follows the hour, and the first name is the first word', () => {
    expect([greeting(7), greeting(14), greeting(20), greeting(2)]).toEqual([
      'Good morning',
      'Good afternoon',
      'Good evening',
      'Good evening',
    ]);
    expect(firstName('Mira Kapoor')).toBe('Mira');
    expect(firstName('')).toBe('');
  });
});

describe('Continue', () => {
  it('a plan waiting for approval comes first, with its shots and a Review that opens its agent tab', () => {
    const rows = [row({ id: 1 }), row({ id: 2, ref: 'PRJbbbbbbbbbbbbb', name: 'Night Run', updated: NOW - 5 })];
    const { cards, moving } = continueCards(rows, [plan({})], [], 2, NOW);
    expect(cards.map((c) => [c.kind, c.where, c.state, c.action, c.to])).toEqual([
      [
        'review',
        'The Birthday › Module 1',
        '2 shots waiting for your approval',
        'Review',
        '/canvas/PRJaaaaaaaaaaaaa?agent=AGTk1x2',
      ],
      ['last', 'Night Run › Module 1', 'Last canvas · nothing made yet', 'Open', '/canvas/PRJbbbbbbbbbbbbb'],
    ]);
    expect(moving).toBe(1);
  });

  it('renders on their way, with how far they are; an old waiting plan and another organization are left out', () => {
    const module = row({
      id: 3,
      ref: 'MODcccccccccccc',
      name: 'Chase',
      parent_id: 2,
      parent_name: 'Night Run',
      parent_ref: 'PRJbbbbbbbbbbbbb',
    });
    const rows = [row({ id: 2, ref: 'PRJbbbbbbbbbbbbb', name: 'Night Run' }), module];
    const plans = [
      plan({ id: 5, state: 'running', project_id: 3, steps: [{ made: 9 }, {}, {}, {}] }),
      plan({ id: 4, project_id: 2, created: NOW - 8 * 86400 }), // waiting for a week and more
      plan({ id: 6, project_id: 99 }), // a place not in the organization shown
    ];
    const jobs = [{ id: 'j', status: 'running', project_id: 3, eta_seconds: 170 } as Job];
    const { cards } = continueCards(rows, plans, jobs, 0, NOW);
    expect(cards[0]).toMatchObject({
      kind: 'rendering',
      where: 'Night Run › Chase',
      state: 'Rendering 2 of 4 · about 3 min',
      progress: 0.25,
      to: '/canvas/PRJbbbbbbbbbbbbb/module/MODcccccccccccc',
    });
    expect(cards.map((c) => c.kind)).toEqual(['rendering']); // nothing was worked in yet: no last canvas
  });

  it('the canvas worked in last, and at most three cards', () => {
    const rows = [1, 2, 3, 4].map((id) => row({ id, ref: 'PRJ' + String(id).repeat(13), name: 'P' + id, items: 2 }));
    const plans = [1, 2, 3].map((id) => plan({ id, project_id: id }));
    const { cards } = continueCards(rows, plans, [], 4, NOW);
    expect(cards).toHaveLength(3);
    expect(continueCards(rows, [], [], 4, NOW).cards[0]).toMatchObject({
      kind: 'last',
      state: 'Last canvas · 2 items',
    });
    expect(whereOf(rows[0])).toBe('P1 › Module 1');
  });
});

describe('Your projects (the Screening Room)', () => {
  const birthday = row({ id: 1, name: 'The Birthday', updated: NOW - 50, modules: 1 });
  const module = row({
    id: 5,
    ref: 'MODeeeeeeeeeeee',
    name: 'Module 2',
    parent_id: 1,
    parent_name: 'The Birthday',
    parent_ref: 'PRJaaaaaaaaaaaaa',
  });
  const night = row({ id: 2, ref: 'PRJbbbbbbbbbbbbb', name: 'Night Run', updated: NOW - 20, items: 3 });
  const snow = row({ id: 3, ref: 'PRJccccccccccccc', name: 'Snow day', created: NOW - 10 });
  const old = row({ id: 4, ref: 'PRJdddddddddddd', name: 'Old', created: NOW - 9000 });
  const old2 = row({ id: 6, ref: 'PRJffffffffffff', name: 'Older', created: NOW - 9900 });

  it('newest first, four at most; a plan waiting in a module is "to approve", with how far the plans are made', () => {
    const plans = [
      plan({ id: 7, project_id: 5, steps: [{}, {}, {}] }), // waiting in the module
      plan({ id: 6, state: 'done', project_id: 1, steps: [{ made: 1 }, { made: 2 }, { made: 3 }] }),
    ];
    const shown = projectStates([birthday, module, night, snow, old, old2], plans, [], 0, 4, NOW);
    expect(shown.map((p) => p.project.name)).toEqual(['Snow day', 'Night Run', 'The Birthday', 'Old']);
    expect(shown[2].state).toEqual({
      kind: 'review',
      state: '3 shots to approve',
      progress: 0.5,
      to: '/canvas/PRJaaaaaaaaaaaaa/module/MODeeeeeeeeeeee?agent=AGTk1x2',
    });
    expect(shown[0].state).toEqual({
      kind: 'idle',
      state: 'Nothing made yet',
      progress: undefined,
      to: '/canvas/PRJccccccccccccc',
    });
  });

  it('rendering, with the time left; the place opened last; a project with modules opens on its page', () => {
    const jobs = [{ id: 'j', status: 'running', project_id: 2, eta_seconds: 170, step: 5, steps: 10 } as Job];
    const shown = projectStates([birthday, module, night], [], jobs, 5, 4, NOW);
    expect(shown.find((p) => p.project.id === 2)!.state).toEqual({
      kind: 'rendering',
      state: 'Rendering · about 3 min',
      progress: 0.5,
      to: '/canvas/PRJbbbbbbbbbbbbb',
    });
    expect(shown.find((p) => p.project.id === 1)!.state).toEqual({
      kind: 'last',
      state: 'Last opened',
      progress: undefined,
      to: '/project/PRJaaaaaaaaaaaaa',
    });
  });
});

describe('covers of empty projects', () => {
  it('a colour from the name: the same name always the same, different names apart', () => {
    expect(hueOf('Snow day')).toBe(hueOf('snow day '));
    expect(hueOf('Snow day')).not.toBe(hueOf('Night Run'));
    expect(hueOf('Snow day')).toBeGreaterThanOrEqual(0);
    expect(hueOf('Snow day')).toBeLessThan(360);
  });
});

// Task 33 part 1: the organization's yes or no, not the person's; a Viewer (Task 32) never gets the steps
describe('first steps', () => {
  it('show only while nobody has made anything in the organization', () => {
    expect(showsFirstSteps({ role: 'owner', started: false })).toBe(true);
    expect(showsFirstSteps({ role: 'member' })).toBe(true);
    expect(showsFirstSteps({ role: 'member', started: true })).toBe(false); // someone else made the first image
    expect(showsFirstSteps({ role: 'admin', started: true })).toBe(false);
  });
  it('never show to a Viewer, who makes nothing', () => {
    expect(isViewer({ role: 'viewer' })).toBe(true);
    expect(isViewer({ role: 'member' })).toBe(false);
    expect(showsFirstSteps({ role: 'viewer', started: false })).toBe(false);
  });
});

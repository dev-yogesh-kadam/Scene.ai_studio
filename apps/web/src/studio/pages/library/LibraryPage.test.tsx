// Task 48A: the Library keeps where its list was for Back. The place is written a moment after the view stops; a page
// left before that moment still writes it, so Back comes back to the newest place, not an older one.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen } from '@testing-library/react';
import { useEffect } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes, useNavigate, type NavigateFunction } from 'react-router';
import type { Back, Spot } from '../../features/media/VirtualGrid';

type GridProps = { restore?: () => Back | null; onSpot?: (spot: Spot | null) => void };
const grid: { props: GridProps | null } = { props: null };

// the grid itself needs a real layout: here it only hands over what the page gives it
vi.mock('../../features/media/VirtualGrid', () => ({
  VirtualGrid: (props: GridProps) => {
    grid.props = props;
    return <div role="feed" aria-label="Library" />;
  },
}));
const ITEMS = Array.from({ length: 40 }, (_, n) => ({ id: 100 + n, name: `Item ${n}`, kind: 'image' }));
vi.mock('../../features/media/useLibraryPages', () => ({
  useLibraryPages: () => ({
    items: ITEMS,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    fetchNextPage: () => {},
  }),
}));
vi.mock('../../orgs', async (original) => ({
  ...(await original<typeof import('../../orgs')>()),
  useCurrentOrg: () => ({ loading: false, current: null, isOlder: false, orgs: [] }),
  visitingRef: () => '',
}));
vi.mock('../../../common/api', async (original) => ({
  ...(await original<typeof import('../../../common/api')>()),
  api: async () => ({ projects: [] }),
}));

import LibraryPage from './LibraryPage';

const steer: { go: NavigateFunction | null } = { go: null };
function Steer() {
  const navigate = useNavigate();
  useEffect(() => {
    steer.go = navigate;
  });
  return null;
}
const go = (to: string | number) => void (typeof to === 'number' ? steer.go!(to) : steer.go!(to));

beforeEach(() => {
  sessionStorage.clear();
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  grid.props = null;
});

it('a page left within 150 ms of the last scroll: Back comes back to the newest place', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/library']}>
        <Steer />
        <Routes>
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/projects" element={<h1>Projects</h1>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(grid.props).not.toBeNull();

  // the view stops at one place (written after 150 ms), then moves on and the page is left 50 ms later
  act(() => grid.props!.onSpot!({ id: 108, index: 8, offset: -40 }));
  act(() => void vi.advanceTimersByTime(200));
  act(() => grid.props!.onSpot!({ id: 124, index: 24, offset: -90 }));
  act(() => void vi.advanceTimersByTime(50));
  act(() => go('/projects'));
  expect(screen.getByRole('heading', { name: 'Projects' })).toBeInTheDocument();
  grid.props = null;

  // what is kept for that place in the tab's history is the newest place
  const places = JSON.parse(sessionStorage.getItem('scene.library.places') ?? '{}') as Record<
    string,
    { spots?: Record<string, Spot | null> }
  >;
  expect(Object.values(places.default?.spots ?? {})).toEqual([{ id: 124, index: 24, offset: -90 }]);

  // Back: the grid is sent to the newest place
  act(() => go(-1));
  expect(grid.props).not.toBeNull();
  expect(grid.props!.restore!()?.spot).toEqual({ id: 124, index: 24, offset: -90 });
});

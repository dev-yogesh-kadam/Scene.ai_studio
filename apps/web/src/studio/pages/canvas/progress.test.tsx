// Task 46A Part 2: a job's progress lays nothing out again. The canvas (useCanvasLayout and the Board, as the page uses
// them) is drawn with two running jobs and two finished frames; a progress message moves one job from 42 % to 43 %.
// arrange() is not called, the page and the board are not drawn again, and only that job's frame is.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render } from '@testing-library/react';
import { Profiler, createElement, memo, type ComponentProps } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Item } from '../../../common/media/item';
import { JOBS } from '../../live';
import type { CanvasJob } from './arrange';
import { Board } from './Board';
import { Camera } from './camera';
import { useCanvasLayout } from './useCanvasLayout';

const counts = vi.hoisted(() => ({ arrange: 0, page: 0, frames: new Map<string, number>() }));
const drawn = (id: string) => () => counts.frames.set(id, (counts.frames.get(id) ?? 0) + 1);

vi.mock('./arrange', async (original) => {
  const real = await original<typeof import('./arrange')>();
  return {
    ...real,
    arrange: (input: Parameters<typeof real.arrange>[0]) => {
      counts.arrange++;
      return real.arrange(input);
    },
  };
});
// every frame drawn is counted: a Profiler around it says each time it (or anything in it) is drawn again
vi.mock('./JobFrame', async (original) => {
  const real = await original<typeof import('./JobFrame')>();
  const JobFrame = memo((props: ComponentProps<typeof real.JobFrame>) =>
    createElement(
      Profiler,
      { id: 'job:' + props.job.id, onRender: drawn('job:' + props.job.id) },
      createElement(real.JobFrame, props),
    ),
  );
  return { ...real, JobFrame };
});
vi.mock('./Frame', async (original) => {
  const real = await original<typeof import('./Frame')>();
  const Frame = memo((props: ComponentProps<typeof real.Frame>) =>
    createElement(
      Profiler,
      { id: String(props.item.id), onRender: drawn(String(props.item.id)) },
      createElement(real.Frame, props),
    ),
  );
  return { ...real, Frame };
});

const STARTED = Date.now() / 1000 - 5;
const item = (id: number): Item => ({
  id,
  name: `Item ${id}`,
  kind: 'image',
  workflow: 'image/flux',
  filename: `${id}.png`,
  created: id,
  context: { width: 1600, height: 900 },
});
const job = (id: string, step: number, extra: Partial<CanvasJob> = {}) =>
  ({
    id,
    name: id,
    workflow: 'image/flux',
    kind: 'image',
    status: 'running',
    created: 50,
    started: STARTED,
    finished: null,
    est_seconds: 60,
    eta_seconds: 60 - step,
    step,
    steps: 100,
    node: 'KSampler',
    clip: 1,
    clips: 1,
    position: null,
    cost: 0,
    project_id: 1,
    prompt: 'a prompt',
    workflow_title: 'Flux',
    items: [],
    settings: { prompt: 'a prompt', parent: 1 },
    ...extra,
  }) as CanvasJob;

vi.mock('@scene/shared/api/canvas', () => ({
  canvasItems: async () => ({ items: [item(2), item(1)] }),
  getBoard: async () => ({ data: { rows: [], count: 0, picks: {} }, rev: 1 }),
  placement: async () => ({ boards: [] }),
  putBoard: async () => ({ rev: 2 }),
}));
vi.mock('@scene/shared/api/studio', () => ({ kit: async () => ({ entries: [] }) }));

const noop = () => {};
const FREE = {};

const pageDrawn = () => void counts.page++;

function Canvas({ camera }: { camera: Camera }) {
  pageDrawn();
  const { arranged, items, byId } = useCanvasLayout(1, { readOnly: true, free: FREE, user: 1 });
  if (!arranged) return null;
  return (
    <Board
      camera={camera}
      arranged={arranged}
      items={items}
      byId={byId}
      selected={EMPTY}
      spotlight={SPOT}
      agentJobs={EMPTY_JOBS}
      onSelect={noop}
      tool="move"
      onLayout={noop}
      onPlaces={noop}
      ink={INK}
      brush={BRUSH}
      editing={null}
      onEdit={noop}
      onInk={noop}
      onTextAt={noop}
      onRename={noop}
      onPickTake={noop}
      onClickFrame={() => false}
      onOpen={noop}
      onAttach={noop}
      onShare={noop}
      onDragging={noop}
      onFiles={noop}
      onDropping={noop}
    />
  );
}
const EMPTY = new Set<string | number>();
const EMPTY_JOBS = new Set<string>();
const SPOT = { id: 0, n: 0 };
const INK = {};
const BRUSH = { color: '#fff', width: 4, eraser: false };

afterEach(() => vi.useRealTimers());

describe('a progress message', () => {
  it('calls arrange() zero times and draws only that job’s frame again', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(JOBS, [job('a', 42), job('b', 10)]);
    const camera = new Camera();
    camera.rect = () => new DOMRect(0, 0, 4000, 3000); // a big screen: every frame is in view
    const view = render(
      <QueryClientProvider client={client}>
        <Canvas camera={camera} />
      </QueryClientProvider>,
    );
    // the canvas is drawn: two frames, two jobs
    await vi.waitFor(() => expect(view.container.querySelectorAll('[title="a"], [title="b"]')).toHaveLength(2));
    await act(async () => {});
    const developed = () =>
      (view.container.querySelector('[title="a"] [style*="--developed"]') as HTMLElement).style.getPropertyValue(
        '--developed',
      );
    expect(developed()).toBe('0.420');
    expect(counts.frames.get('1')).toBeGreaterThan(0);
    expect(counts.frames.get('job:a')).toBeGreaterThan(0);

    const before = { arrange: counts.arrange, page: counts.page, frames: new Map(counts.frames) };
    // 42 % to 43 %, and the time left goes down: the live connection says every job again
    await act(async () => client.setQueryData(JOBS, [job('a', 43), job('b', 10)]));
    await vi.waitFor(() => expect(developed()).toBe('0.430'));
    await act(async () => {}); // anything else it would draw, drawn
    expect(counts.arrange - before.arrange).toBe(0);
    expect(counts.page - before.page).toBe(0); // the page (and so the board, the map, the camera) is not drawn again
    const again = [...counts.frames].filter(([id, n]) => n !== (before.frames.get(id) ?? 0)).map(([id]) => id);
    expect(again).toEqual(['job:a']);
    expect(counts.frames.get('job:a')! - before.frames.get('job:a')!).toBe(1);

    // a new job lays the canvas out once
    let was = counts.arrange;
    const c = (extra: Partial<CanvasJob>) => job('c', 0, { created: 60, started: null, position: 1, ...extra });
    await act(async () => client.setQueryData(JOBS, [job('a', 43), job('b', 10), c({ status: 'queued' })]));
    await vi.waitFor(() => expect(view.container.querySelector('[title="c"]')).not.toBeNull());
    await act(async () => {});
    expect(counts.arrange - was).toBe(1);
    expect(view.container.querySelector('[title="c"]')!.textContent).toContain('queued');

    // a job going from queued to running lays it out once (its status places it)
    was = counts.arrange;
    await act(async () =>
      client.setQueryData(JOBS, [
        job('a', 43),
        job('b', 10),
        c({ status: 'running', started: STARTED, position: null }),
      ]),
    );
    await vi.waitFor(() => expect(view.container.querySelector('[title="c"]')!.textContent).not.toContain('queued'));
    await act(async () => {});
    expect(counts.arrange - was).toBe(1);

    // what places a job changing (it finished) lays the canvas out again, once
    was = counts.arrange;
    await act(async () =>
      client.setQueryData(JOBS, [
        job('a', 100, { status: 'done', finished: 100_000_000 }),
        job('b', 10),
        c({ status: 'running', started: STARTED, position: null }),
      ]),
    );
    await vi.waitFor(() => expect(view.container.querySelector('[title="a"]')).toBeNull());
    expect(counts.arrange - was).toBe(1);
    view.unmount();
  });

  it('a frame whose job is gone from the live jobs draws nothing (not 0 % with the wrong clock)', async () => {
    const { JobFrame } = await import('./JobFrame');
    const { placingJob } = await import('./arrange');
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(JOBS, [job('b', 10)]);
    const spot = { x: 0, y: 0, h: 100 } as ComponentProps<typeof JobFrame>['spot'];
    const view = render(
      <QueryClientProvider client={client}>
        <JobFrame job={placingJob(job('gone', 42))} spot={spot} byAgent={false} />
        <JobFrame job={placingJob(job('b', 10))} spot={spot} byAgent={false} />
      </QueryClientProvider>,
    );
    expect(view.container.querySelector('[title="gone"]')).toBeNull();
    expect(view.container.querySelector('[title="b"]')).not.toBeNull();
    view.unmount();
  });
});

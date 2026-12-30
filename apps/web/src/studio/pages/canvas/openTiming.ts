// canvas_open (Task 45): the time from the canvas page being opened (its first render put on the page) to the first
// frame drawn with its frames arranged, sent once per page with the number of frames (monitor.ts: only for the
// measured pages).

import { useEffect, useLayoutEffect, useRef } from 'react';
import { timeToFrame } from '@scene/shared/monitor';

export function useOpenTiming(frames: number | null) {
  const opened = useRef<number | null>(null);
  const told = useRef(false);
  useLayoutEffect(() => {
    opened.current ??= performance.now(); // the page's first render, put on the page
  }, []);
  useEffect(() => {
    if (frames == null || told.current || opened.current == null) return;
    told.current = true;
    timeToFrame('canvas_open', opened.current, frames);
  }, [frames]);
}

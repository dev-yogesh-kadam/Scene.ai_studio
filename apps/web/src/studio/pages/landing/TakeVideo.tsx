// A real take on the landing: its first frame (the poster) at once, and its muted loop over it once the loop plays.
// The loop is put on the page only when `load` is on, and fetched only when it is to play (or to `buffer`, ready for
// what comes next): until then it asks for nothing (preload none). A browser that can't play it keeps the poster. A
// picture an admin put in a video's place stands still, and moves in slowly where it would have played.

import { useEffect, useRef, useState, type CSSProperties } from 'react';
import type { SiteItem } from '../../../common/siteMedia';
import { classesOf } from '../../../common/cx';
import css0 from './Take.module.css';
const css = classesOf(css0);

export function TakeVideo({
  item,
  load,
  play,
  buffer = false,
  focus,
  eager = false,
  className,
  videoRef,
  onPlaying,
  source,
}: {
  item: SiteItem;
  load: boolean;
  play: boolean;
  buffer?: boolean; // fetched ahead while it waits its turn
  focus?: string; // the part of the frame kept in view when it is cropped (object-position)
  eager?: boolean; // the poster is among the first things the page shows: asked for at once, first
  className?: string; // a class of the caller's own (already resolved)
  videoRef?: (node: HTMLVideoElement | null) => void;
  onPlaying?: () => void;
  source?: string; // another file of the same loop (a smaller one, for phones)
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const node = video.current;
    if (!node) return;
    if (play) {
      node.muted = true; // muted before play(): browsers let only a muted video start by itself
      node.play().catch(() => {});
    } else node.pause();
  }, [play, load]);
  const at: CSSProperties | undefined = focus ? { objectPosition: focus } : undefined;
  const moving = item.kind === 'video';
  return (
    <span
      className={
        css('la-tv' + (shown ? ' on' : '') + (!moving && play ? ' zoom' : '')) + (className ? ' ' + className : '')
      }
    >
      <img
        src={item.poster || item.src}
        width={item.width}
        height={item.height}
        alt=""
        decoding="async"
        loading={eager ? 'eager' : 'lazy'}
        fetchPriority={eager ? 'high' : 'auto'}
        style={at}
        data-poster=""
      />
      {moving && load && (
        <video
          ref={(node) => {
            video.current = node;
            videoRef?.(node);
          }}
          src={source || item.src}
          muted
          loop
          playsInline
          disablePictureInPicture
          preload={play || buffer ? 'auto' : 'none'}
          aria-hidden="true"
          tabIndex={-1}
          style={at}
          onPlaying={() => {
            setShown(true);
            onPlaying?.();
          }}
        />
      )}
    </span>
  );
}

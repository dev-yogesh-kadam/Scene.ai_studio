// The size of a video or a picture handed over in a reply ([[show:item:12]]): as wide as the file in its own shape, no
// black bars, inside one box. The shape comes from the file itself (videoWidth / naturalWidth), never from its name.

/** The box every card fits in. A 9:16 video is MEDIA_MAX.height tall, so the narrowest card is 180 px wide. */
export const MEDIA_MAX = { width: 360, height: 320 } as const;
/** The narrowest card: a shape thinner than 9:16 keeps this width, the file centred on the card's own colour. */
export const MEDIA_MIN_WIDTH = (MEDIA_MAX.height * 9) / 16;

export type MediaBox = {
  /** The card's width in px (never wider than the panel: the card is min(100%, width)). */
  width: number;
  /** Its picture's height in px at that width. */
  height: number;
  /** The picture's CSS aspect-ratio, "w / h". */
  ratio: string;
  /** The shape is the file's own (false: a quiet 16:9 place until it is known). */
  known: boolean;
  /** Thinner than 9:16: the file is centred in a 9:16 place, on the card's colour. */
  narrow: boolean;
};

const round = (n: number) => Math.round(n * 100) / 100;

/** The card's size for a file `w` x `h` px; an unknown or broken size gives the 16:9 place. */
export function mediaBox(w?: number | null, h?: number | null): MediaBox {
  if (!w || !h || !Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) {
    const width = MEDIA_MAX.width;
    return { width, height: round((width * 9) / 16), ratio: '16 / 9', known: false, narrow: false };
  }
  const shape = w / h;
  const width = Math.min(MEDIA_MAX.width, MEDIA_MAX.height * shape);
  if (width < MEDIA_MIN_WIDTH)
    return {
      width: MEDIA_MIN_WIDTH,
      height: MEDIA_MAX.height,
      ratio: `${MEDIA_MIN_WIDTH} / ${MEDIA_MAX.height}`,
      known: true,
      narrow: true,
    };
  return { width: round(width), height: round(width / shape), ratio: `${w} / ${h}`, known: true, narrow: false };
}

/** Each file's shape, kept while the page is open: a redraw or a tab change draws the card at its size at once. */
const shapes = new Map<string, { w: number; h: number }>();

export function knownShape(url: string) {
  return shapes.get(url) ?? null;
}

export function keepShape(url: string, w: number, h: number) {
  if (w > 0 && h > 0) shapes.set(url, { w, h });
}

/** The event a card sends (bubbling) after its shape changed its height, so the conversation can keep its place. */
export const MEDIA_SHAPE_EVENT = 'scene:media-shape';
export type MediaShapeDetail = { grew: number };

// A still of a made item, for a thumbnail: an image as it is, a video as its poster, a sound or a text (a transcript, a
// list of times) as a mark and its name. The poster is a small picture the server makes from the video, so a page of
// thumbnails doesn't start loading every video. A picture of the library has one too (960 wide, made once and kept): a
// canvas of full-size pictures, each several megabytes, would load slowly. The viewer shows the picture itself. With
// the item's size the thumbnail keeps its place before it loads (width and height), so nothing below it jumps.

import { Icon } from './Icon/Icon';
import { useRetryOnce } from './retryOnce';
import { classesOf } from '../cx';
import css0 from './Shared3.module.css';
import css1 from '../../studio/features/agent/Composer.module.css';
import css2 from '../../studio/features/agent/Markdown.module.css';
import css3 from '../../studio/features/agent/Results.module.css';
const css = classesOf(css0, css1, css2, css3);

const HAS_POSTER = /^\/api\/((admin\/)?library|kit)\/\d+\/file$/;

/** The address of a thumbnail: a library item's or a NeuralCore entry's poster instead of its file. */
export const thumbUrl = (url: string) => (HAS_POSTER.test(url) ? url.replace(/\/file$/, '/poster') : url);

/** A library item's file version, for its poster's address (?v=, Task 46B): its size and when it was made. A poster
 *  asked for with it is kept by the browser for 30 days without asking again; a new file has a new address. */
export const posterVersion = (item: { size?: number | null; created?: number }) =>
  item.created ? `${item.size ?? 0}-${item.created}` : '';

/** `version`: the file's version (posterVersion), added to a poster's address so the browser keeps it. */
type Props = { url: string; kind: string; name?: string; width?: number; height?: number; version?: string };

/** The thumbnail's address: the poster (of a video, or a library picture's smaller copy), with `version` when given. */
export function stillSrc(url: string, kind: string, version = '') {
  const src = kind === 'video' ? url.replace(/\/file$/, '/poster') : thumbUrl(url);
  return version && src !== url && src.endsWith('/poster') ? `${src}?v=${encodeURIComponent(version)}` : src;
}

export function Still({ url, kind, name = '', width, height, version }: Props) {
  if (kind === 'audio' || kind === 'text' || kind === 'model') {
    return <Mark kind={kind} name={name} />;
  }
  return <Picture src={stillSrc(url, kind, version)} name={name} width={width} height={height} />;
}

function Mark({ kind, name }: { kind: string; name: string }) {
  return (
    <div className={css('sound')}>
      <Icon name={kind === 'audio' ? 'audio' : kind === 'model' ? 'gem' : 'book'} />
      <span>{name}</span>
    </div>
  );
}

/** The poster or picture: one more try a second later when it isn't ready yet (503), then quietly its alt text. */
function Picture({ src, name, width, height }: { src: string; name: string; width?: number; height?: number }) {
  const shown = useRetryOnce(src);
  const size = width && height ? { width, height } : {};
  return (
    <img
      src={shown.src}
      alt={name}
      loading="lazy"
      decoding="async"
      draggable={false}
      onError={shown.onError}
      {...size}
    />
  );
}

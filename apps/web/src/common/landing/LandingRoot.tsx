// What makes the long landing page feel like one shot, for the landing itself and the sign-in pages over it: sections
// rise in as they come into view, the bar with the doors slides down once the first screen is passed, and the first
// screen's moving parts rest while it is out of sight. With the Motion setting on calm, or the system asking for less
// motion, everything simply stands in place.

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ComponentPropsWithoutRef,
  type CSSProperties,
  type ElementType,
  type ReactNode,
  type RefObject,
} from 'react';
import { stillNow } from './words';
import { classesOf } from '../cx';
import css0 from './Landing.module.css';
import css1 from './Landing3.module.css';
import css2 from './Landing4.module.css';
import css3 from './Landing8.module.css';
import css4 from './LandingRoot.module.css';
const css = classesOf(css0, css1, css2, css3, css4);

type Shared = { barOn: boolean; setBar: (on: boolean) => void; next: RefObject<HTMLElement | null>; moving: boolean };
const Page = createContext<Shared | null>(null);

function usePage() {
  const page = useContext(Page);
  if (!page) throw new Error('Landing parts go inside a LandingRoot');
  return page;
}

/** The whole page. `moving`: its sections rise in (not on the console's sign-in, which has none). */
export function LandingRoot({
  className,
  moving = true,
  children,
}: {
  className?: string;
  moving?: boolean;
  children: ReactNode;
}) {
  const [barOn, setBar] = useState(false);
  const next = useRef<HTMLElement>(null);
  const [still] = useState(stillNow);
  const animated = moving && !still;
  return (
    <Page.Provider value={{ barOn, setBar, next, moving: animated }}>
      <div className={css('la' + (className ? ' ' + className : '') + (animated ? ' la-anim' : ''))}>{children}</div>
    </Page.Provider>
  );
}

export const useLandingBar = () => usePage().barOn;
/** Where the part after the first screen is to be remembered, for the cue that scrolls on to it. */
export const useNextSection = () => usePage().next;

/** Something that rises in as it comes into view; `d` is its place in a row, which delays it a little. */
export function Rv<T extends ElementType = 'div'>({
  as,
  d = 0,
  className,
  style,
  ...rest
}: { as?: T; d?: number } & ComponentPropsWithoutRef<T>) {
  const Tag: ElementType = as || 'div';
  const { moving } = usePage();
  const node = useRef<Element>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!moving || !node.current) return;
    const watch = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setSeen(true);
          watch.disconnect();
        }
      },
      { rootMargin: '0px 0px -8% 0px', threshold: 0.12 },
    );
    watch.observe(node.current);
    return () => watch.disconnect();
  }, [moving]);
  const delayed = d ? ({ ...style, '--d': `${d * 70}ms` } as CSSProperties) : style;
  return (
    <Tag
      ref={node}
      className={css((className ? className + ' ' : '') + 'la-rv' + (seen ? ' in' : ''))}
      style={delayed}
      {...rest}
    />
  );
}

/** The first screen (the landing's hero, a sign-in page's monitor) watched as the page scrolls: the bar over the page
 *  once it has mostly gone by. Returns whether it is out of sight, for its moving parts to rest. */
export function useMonitorLife(monitor: RefObject<HTMLElement | null>, active = true) {
  const { setBar } = usePage();
  const [off, setOff] = useState(false);
  useEffect(() => {
    const node = monitor.current;
    if (!node || !active) return;
    const watch = new IntersectionObserver(
      ([e]) => {
        setOff(!e.isIntersecting);
        setBar(e.intersectionRatio < 0.25);
      },
      { threshold: [0, 0.25] },
    );
    watch.observe(node);
    return () => watch.disconnect();
  }, [monitor, active, setBar]);
  return off;
}

/** The cue that scrolls on to the first part under the sign-in form. */
export function Cue() {
  const { next } = usePage();
  const onward = () => next.current?.scrollIntoView({ behavior: stillNow() ? 'auto' : 'smooth' });
  return (
    <button type="button" className={css('la-cue la-mono')} onClick={onward}>
      Scroll
      <i />
    </button>
  );
}

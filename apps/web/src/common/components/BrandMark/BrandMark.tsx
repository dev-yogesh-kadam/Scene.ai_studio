// The studio's logo, in one place: the Viewfinder (two corners of a camera's viewfinder and the dot of the shot in
// focus, on its dark tile) and the name beside it ("Scene" and a blue ".ai"). To change the logo, change it here and
// in public/img (logo.svg: the tile, also the favicon and the public link's picture; icon-180.png: the phone's home
// screen; credit.svg and Icon.tsx's CreditMark: the mark on its own). The blue is the --logo-blue token.

import s from './BrandMark.module.css';

import { cx } from '../../cx';

/** The logo file. Its ?v= changes with the logo, so a browser that kept the old one fetches it again. */
export const LOGO = '/img/logo.svg?v=viewfinder';

/** The logo tile. Decorative (alt=""): the studio's name is always written beside it or in the page's title. */
export function BrandMark({ className }: { className?: string }) {
  return <img className={className} src={LOGO} alt="" />;
}

/** The studio's name as the logo writes it: "Scene" in the colour of the text around it, ".ai" in the logo's blue. */
export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cx(s.wordmark, className)}>
      Scene<span className={s.ai}>.ai</span>
    </span>
  );
}

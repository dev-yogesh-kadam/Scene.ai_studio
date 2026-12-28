// Links to a project's places that people send each other, and the address someone signing in comes back to.
// Both are checked here, apart from the pages, so the tests can try hostile values on them.

const REF = '[A-Za-z0-9]{13}'; // refs.py: a prefix and 13 letters or digits
/** The addresses a shared link can name: a project's canvas (or one of its modules), its page and its analytics. */
const PLACE = new RegExp(`^/(?:canvas/PRJ${REF}(?:/module/MOD${REF})?|project/PRJ${REF}|analytics/PRJ${REF})$`);
const AGENT_TAB = new RegExp(`^AGT${REF}$`);
/** One shared video's page: /v/ and the item's 12-character public id (watch.py). */
const VIDEO = /^\/v\/[0-9a-f]{12}$/;

/** The address inside the studio that someone signing in at `path` comes back to, or null for none: a project's
 *  place or a shared video's page only, never a full address, another site (//other.site), a backslash or an unknown
 *  route. The agent tab (?agent=AGT...) is kept on a place, nothing else of the query. */
export function returnAddress(path: string, search = ''): string | null {
  const clean = path.length > 1 ? path.replace(/\/+$/, '') : path;
  if (VIDEO.test(clean)) return clean;
  if (!PLACE.test(clean)) return null;
  const agent = new URLSearchParams(search).get('agent');
  return clean + (agent && AGENT_TAB.test(agent) ? '?agent=' + agent : '');
}

/** Whether an address is a shared video's page (/v/<public id>). */
export const isVideoPage = (path: string) => VIDEO.test(path.length > 1 ? path.replace(/\/+$/, '') : path);

/** The studio's public address when it is a proper http(s) one ("https://studio.example.com"), else ''. */
function publicBase(publicUrl: string | undefined) {
  try {
    const url = new URL(publicUrl || '');
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.origin : '';
  } catch {
    return '';
  }
}

/** The link to send for a place: the studio's public address (else the browser's own) and the place's path, with no
 *  query (an agent tab of the sender's means nothing to anyone else). */
export function shareLink(path: string, publicUrl?: string, origin = window.location.origin) {
  const bare = path.split(/[?#]/)[0] || '/';
  return (publicBase(publicUrl) || origin) + bare;
}

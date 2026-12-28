// An invite's link is /join#<token>. The part after # never reaches the server or the tunnel's logs. It is taken out of
// the address bar as the page starts, before anything could report the address, and kept only in this page's memory
// until the join page posts it (pages/join/JoinPage.tsx).

let token = '';
let joined: { added: { name: string; role: string; project_id: number }[]; skipped: string[] } | null = null;

/** Called once, before the router starts: takes the token out of /join#<token>. */
export function takeInviteToken() {
  if (window.location.pathname.replace(/\/+$/, '') !== '/join' || window.location.hash.length < 2) return;
  token = decodeURIComponent(window.location.hash.slice(1));
  history.replaceState(history.state, '', '/join');
}

export const inviteToken = () => token;

/** What joining did, for the page shown once signed in. The token is forgotten: it works once. */
export function setJoined(result: typeof joined) {
  joined = result;
  token = '';
}
export const lastJoined = () => joined;

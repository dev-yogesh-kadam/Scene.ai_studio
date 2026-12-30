// A sign-out the user chose (Task 40A review): every Studio tab of this browser is asked to save its canvas first
// (BroadcastChannel), and waited for a short while; only then are the copies kept in the browser deleted. When
// something is still not saved, the user is asked whether to sign out anyway.

import { SAVE_CHANNEL, settleBoards, type SaveMessage as Message } from './boards';

export { answerSaveRequests } from './boards';

/** How long a sign-out waits for tabs to say they heard it. */
const HEARD_WITHIN = 250;

/** This tab's savers and every other tab's try once now; resolves within `ms`. True when anything is still unsaved
 *  (here, in a tab that said so, or in a tab that heard but didn't finish in time). */
export function saveEverywhere(
  local: () => Promise<boolean> = () => settleBoards(2500),
  ms = 3000,
  name = SAVE_CHANNEL,
): Promise<boolean> {
  return new Promise((resolve) => {
    const id = Math.random().toString(36).slice(2);
    const waiting = new Set<string>();
    let remoteUnsaved = false;
    let localDone = false;
    let localUnsaved = false;
    let heardWindowOver = false;
    let channel: BroadcastChannel | null = null;
    let over = false;
    const finish = () => {
      if (over) return;
      over = true;
      clearTimeout(timer);
      clearTimeout(heard);
      channel?.close();
      resolve(localUnsaved || remoteUnsaved || waiting.size > 0 || !localDone);
    };
    const check = () => {
      if (localDone && heardWindowOver && !waiting.size) finish();
    };
    const timer = setTimeout(finish, ms);
    const heard = setTimeout(() => {
      heardWindowOver = true;
      check();
    }, HEARD_WITHIN);
    try {
      channel = new BroadcastChannel(name);
      channel.onmessage = (e: MessageEvent) => {
        const m = e.data as Message | null;
        if (!m || m.id !== id || !m.from) return;
        if (m.type === 'heard') waiting.add(m.from);
        if (m.type === 'done') {
          waiting.delete(m.from);
          if (m.unsaved) remoteUnsaved = true;
          check();
        }
      };
      channel.postMessage({ type: 'save', id } satisfies Message);
    } catch {
      channel = null; // no other tabs can be asked: this one only
    }
    void local().then(
      (unsaved) => {
        localDone = true;
        localUnsaved = unsaved;
        check();
      },
      () => {
        localDone = true;
        localUnsaved = true;
        check();
      },
    );
  });
}

/** Whether a chosen sign-out may go on: everything saved everywhere, or the user said "Sign out" anyway. */
export async function readyToSignOut(
  askAnyway: () => Promise<boolean>,
  everywhere: () => Promise<boolean> = () => saveEverywhere(),
) {
  if (!(await everywhere())) return true;
  return askAnyway();
}

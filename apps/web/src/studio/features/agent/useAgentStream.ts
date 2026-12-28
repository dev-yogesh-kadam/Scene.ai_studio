// A message to the agent, answered as it works: one JSON object a line (NDJSON). The message goes into the log at once
// with the agent's work under it as it happens; the box empties and waits. Stop brings the message back to be changed.
// The message is a turn the studio runs by itself (turns.ts): a refresh or a dropped connection only stops the watching.

import { limitStopOf } from '../credits/credits';
import { hasOldTurns } from './oldCredits';
import { useCallback } from 'react';
import { getTurn, planMessage } from '@scene/shared/api/agent';
import { ApiError } from '@scene/shared/api/client';
import { userPrefs } from '../../userPrefs';
import { approve } from './actions';
import { reapply } from './cardChanges';
import type { AgentChat } from './chat';
import { GO } from './shots';
import { carryOnFrom, follow, forget, newTurnId, pendingOf, remember, settle, type Ending, type Origin } from './turns';
import type { AccountOut, Typed } from './types';

/** `typed`: a message that did not come from the box (a change asked for under a plan); the box is then left alone. */
export async function sendMessage(chat: AgentChat, typed?: Typed) {
  const fromBox = !typed;
  const message = typed ?? chat.box?.read();
  if (!message) return;
  const { text, shown: instruction, ids: attached, parts } = message;
  if (!text || chat.busy || chat.generating()) return;
  // Nothing attached: the canvas selection goes along, and the server reads it only when the words point at it.
  const ids =
    attached.length || !fromBox
      ? attached
      : chat.env
          .selection()
          .map((item) => item.id)
          .slice(0, 8);
  // "approve", "go ahead" typed under a plan that waits for approval is the Approve button: the agent can only propose.
  const waiting = chat.runs[chat.runs.length - 1];
  if (fromBox && waiting && waiting.state === 'proposed' && !chat.working && GO.test(text)) {
    if (waiting.total > chat.credits) return; // the button is off too: the cost is shown under the plan
    chat.box?.clear();
    return approve(chat, waiting);
  }
  chat.busy = true;
  const boxed = fromBox ? chat.box?.snapshot() : null;
  const auto = !!typed?.auto; // the studio carries a run on by itself: not a message the user wrote
  // The turn's id is made here: the studio runs it whether or not this page stays, and a page that comes back finds it.
  const turn = newTurnId();
  if (fromBox) remember(chat, turn, boxed); // until the studio has it: a refresh in that moment puts it back
  let pending = pendingOf(chat, turn, { instruction, parts, auto });
  chat.pending = pending;
  for (const r of chat.runs) if (r.ui) r.ui.more = false; // a new message folds every earlier long reply
  if (fromBox) chat.box?.clear();
  chat.changed(true);
  let origin: Origin | null = fromBox ? { boxed } : typed?.from ? { boxed: null, from: typed.from } : null;
  let end: Ending;
  try {
    end = await follow(chat, pending, (onLine) =>
      planMessage(
        {
          instruction: text,
          project_id: chat.env.project() || null,
          selection: ids,
          model: userPrefs.agent().model,
          effort: chat.effortOf(chat.models.current) || null,
          ...(chat.accountPick != null ? { account: chat.accountPick } : {}),
          ...(chat.takeover ? { takeover: true } : {}),
          direction: chat.direction,
          ...(chat.env.session ? { run: chat.env.session } : {}),
          tab: chat.env.tabName(),
          explain: chat.explain,
          workflows: chat.chatWorkflows,
          history: chat.recalled(),
          // a turn saved before Task 8 is in this conversation: the model is told its amounts were 10 times larger
          ...(hasOldTurns(chat.runs) ? { old_credits: true } : {}),
          // the turn, and what the page shows of the message: a page that comes back shows it the same
          turn,
          shown: instruction,
          parts,
          auto,
          ...(typed?.from ? { changes: typed.from.at } : {}),
        },
        pending.signal,
        onLine,
        () => (pending.confirmed = true),
      ),
    );
  } catch (e) {
    const running = e instanceof ApiError && e.status === 409 ? (e.body as { turn?: string } | null)?.turn : null;
    if (running) {
      // Another message of this conversation is still being answered (another window sent it): this one goes back
      // to the box, and that one is shown and watched here.
      if (fromBox) chat.box?.restore(boxed);
      else if (typed?.from) Object.assign(typed.from, { state: 'proposed', revised: null });
      forget(chat, turn);
      chat.say((e as Error).message);
      const other = await getTurn(running).catch(() => null);
      const row = other?.turn;
      pending = pendingOf(
        chat,
        running,
        { instruction: row?.instruction ?? '', parts: row?.parts ?? [], auto: !!row?.auto },
        (row?.started ?? 0) * 1000 || Date.now(),
      );
      pending.confirmed = true;
      chat.pending = pending;
      chat.changed(true);
      origin = null; // the box keeps this window's own message: Stop or a failure there gives nothing back
      end = await follow(chat, pending).catch((failed) => ({
        kind: 'error' as const,
        message: (failed as Error).message,
        out: null,
      }));
    } else {
      // Refused before it started (the studio stopped, a limit, too few credits): said as the reply. An account that
      // ran out and nothing took over goes back in the box, to send again or on the key offered.
      const out = ((e as ApiError).body as { out?: AccountOut } | null)?.out ?? null;
      end = { kind: 'error', message: (e as Error).message, out, limit: limitStopOf(e) };
    }
  }
  const { run, first } = await settle(chat, pending, end, origin);
  // the settings chosen by hand on the plan it changes go on the new one (cardChanges.ts), before anything approves it
  if (run && run.state === 'proposed' && typed?.keep?.length) reapply(chat, run, typed.keep);
  carryOnFrom(chat, run, first);
}

/** Send, or stop what is being answered. */
export function useAgentStream(chat: AgentChat) {
  const send = useCallback(() => void chat.send(), [chat]);
  const stop = useCallback(() => chat.pending?.stop(), [chat]); // the studio stops the turn (turns.ts)
  return { send, stop };
}

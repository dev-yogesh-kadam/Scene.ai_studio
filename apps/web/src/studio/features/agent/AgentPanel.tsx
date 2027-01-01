// One conversation in the panel: the log, the dock above the message box (the newest plan waiting for approval, the
// questions of the newest turn, or the steps not made), and the box. Esc stops a reply or turns
// down the plan that waits.

import { Suspense, forwardRef, lazy, useEffect, useImperativeHandle, useRef } from 'react';
import { cx } from '../../../common/cx';
import type { Item } from '../../../common/media/item';
import { Composer, type ComposerHandle } from './Composer';
import { Conversation } from './Conversation';
import { askOpen } from './Message';
import { ApprovalCard, docked } from './PlanView';
import { RedoCard, redoOpen } from './RedoCard';
import { AskCard } from './Review';
import type { ConversationProps } from './useConversation';
import { useConversation } from './useConversation';
import s from './Conversation.module.css';

// Task 51: the brief card loads after the panel, never in the studio's first load
const BriefCard = lazy(() => import('./BriefCard').then((found) => ({ default: found.BriefCard })));

export type PanelHandle = {
  attach: (item: Item) => void;
  focus: () => void;
  setText: (text: string) => void;
  save: () => Promise<void>; // the conversation kept on the studio now (a fork copies the kept one)
};

type Props = ConversationProps & {
  hidden: boolean;
  selectionNow: Item[];
  pick: ((onPick: (items: Item[]) => void) => void) | null;
};

export const AgentPanel = forwardRef<PanelHandle, Props>(function AgentPanel(
  { hidden, selectionNow, pick, ...props },
  ref,
) {
  const chat = useConversation(props);
  const composer = useRef<ComposerHandle>(null);
  const dock = useRef<HTMLDivElement>(null);
  useImperativeHandle(
    ref,
    () => ({
      attach: (item) => composer.current?.attach(item),
      focus: () => composer.current?.focus(),
      setText: (text) => composer.current?.setText(text),
      save: async () => void (await chat.save()),
    }),
    [chat],
  );
  const newest = chat.runs[chat.runs.length - 1];
  const run = chat.pending ? null : docked(chat);
  const ask = !run && askOpen(chat, newest) ? newest : null;
  const redo = !run && !ask && redoOpen(chat, newest) ? newest : null;
  const key = run ? String(run.at) : ask ? 'ask:' + ask.at : redo ? 'redo:' + redo.at : '';
  // A plan's note, or a card, takes the focus when it first shows.
  useEffect(() => {
    if (!key || !dock.current) return;
    const wanted = (n: Element) => (key.includes(':') ? n.getAttribute('role') === 'group' : n.tagName === 'INPUT');
    ([...dock.current.getElementsByTagName('*')].find(wanted) as HTMLElement | undefined)?.focus({
      preventScroll: true,
    });
  }, [key]);
  return (
    <div
      className={cx(s['agent-panel'], hidden && 'hidden')}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return;
        if (chat.pending) chat.pending.stop();
        else {
          const waiting = docked(chat);
          if (waiting && !chat.working) chat.patch(waiting, { state: 'dismissed' }, true);
        }
      }}
    >
      <Suspense fallback={null}>
        <BriefCard key={props.project} project={props.project} />
      </Suspense>
      <Conversation chat={chat} onStarter={(text) => composer.current?.setText(text)} />
      <div ref={dock} className={cx(s['agent-dock'], !key && 'hidden', key && s.asking)} data-dock>
        {run ? (
          <ApprovalCard chat={chat} run={run} />
        ) : ask ? (
          <AskCard key={ask.at} chat={chat} run={ask} />
        ) : redo ? (
          <RedoCard key={redo.at} chat={chat} run={redo} />
        ) : null}
      </div>
      <Composer
        ref={composer}
        chat={chat}
        hidden={!!run || ((!!ask || !!redo) && !chat.generating())}
        selection={selectionNow}
        pick={pick}
      />
    </div>
  );
});

// The log of a conversation: its turns, the one being answered, or for a new conversation a welcome with a few ways to
// start. It goes to its end when something new arrives; opening a fold or changing a setting leaves it where it is.

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Icon } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import type { AgentChat } from './chat';
import { LiveTurn } from './LiveTurn';
import { MEDIA_SHAPE_EVENT, type MediaShapeDetail } from './mediaSize';
import { Message } from './Message';
import s from './Conversation.module.css';

const STARTERS = [
  'A 6 second shot of a fox crossing a snowy road at dawn',
  'A product shot of a perfume bottle turning on black glass',
  'Continue the selected shot for 5 more seconds',
  'Plan a 3 shot ad for a coffee shop, portrait for Reels',
];

export function Conversation({ chat, onStarter }: { chat: AgentChat; onStarter: (text: string) => void }) {
  const log = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const [far, setFar] = useState(false); // scrolled up: a button to the newest message
  const seen = useRef(chat.follow);
  const answering = useRef<AgentChat | null>(chat.pending ? chat : null); // the chat whose turn was being answered
  useLayoutEffect(() => {
    const node = log.current;
    if (!node) return;
    const follow = seen.current !== chat.follow;
    seen.current = chat.follow;
    // The turn just ended (its reply, shown as it was written, is now in its place): someone who scrolled up to read it
    // stays where they are; the button to the newest is there.
    const ended = answering.current === chat && !chat.pending && !atEnd.current;
    answering.current = chat.pending ? chat : null;
    if ((follow && !ended) || (chat.pending && atEnd.current)) node.scrollTop = node.scrollHeight;
  });
  // A video or a picture in a reply took its own shape (its height changed): someone at the end stays at the end;
  // someone who scrolled up keeps their place (the browser's scroll anchoring does it, or here where there is none).
  useEffect(() => {
    const node = log.current;
    if (!node) return;
    const anchors = typeof CSS !== 'undefined' && !!CSS.supports?.('overflow-anchor', 'auto');
    const shaped = (e: Event) => {
      if (atEnd.current) node.scrollTop = node.scrollHeight;
      else if (!anchors && e.target instanceof Element) {
        const grew = (e as CustomEvent<MediaShapeDetail>).detail?.grew || 0;
        if (e.target.getBoundingClientRect().top < node.getBoundingClientRect().top) node.scrollTop += grew;
      }
    };
    node.addEventListener(MEDIA_SHAPE_EVENT, shaped);
    return () => node.removeEventListener(MEDIA_SHAPE_EVENT, shaped);
  }, []);
  const empty = !chat.runs.length && !chat.pending;
  // A conversation that could not be read is never shown as a new one: it says so, with Try again.
  const unread = empty && (chat.loading || !!chat.loadProblem);
  return (
    <div className={s['agent-log-wrap']}>
      <div
        ref={log}
        className={s['agent-log']}
        onScroll={(e) => {
          const n = e.currentTarget;
          const left = n.scrollHeight - n.scrollTop - n.clientHeight;
          atEnd.current = left < 48;
          setFar(left >= 160);
        }}
      >
        {unread ? (
          chat.loadProblem ? (
            <div className={s['agent-welcome']} role="alert">
              <h2>This conversation didn’t load</h2>
              <p className="muted">{chat.loadProblem}</p>
              <div className={s['agent-starters']}>
                <button type="button" className={s['agent-starter']} onClick={() => chat.retryLoad?.()}>
                  Try again
                </button>
              </div>
            </div>
          ) : null
        ) : empty ? (
          <div className={s['agent-welcome']}>
            <h2>What are we making?</h2>
            <p className="muted">
              Describe a shot, press + to attach a file, or start from one of these. Nothing runs until you approve.
            </p>
            <div className={s['agent-starters']}>
              {STARTERS.map((text) => (
                <button key={text} type="button" className={s['agent-starter']} onClick={() => onStarter(text)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <>
            {chat.runs.map((run) => (
              <Message key={run.at} chat={chat} run={run} />
            ))}
            {chat.pending && <LiveTurn chat={chat} pending={chat.pending} />}
          </>
        )}
      </div>
      <button
        type="button"
        className={cx(s['agent-to-end'], !far && 'hidden')}
        title="Go to the newest"
        aria-label="Go to the newest message"
        onClick={() => log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'smooth' })}
      >
        <Icon name="down" />
      </button>
    </div>
  );
}

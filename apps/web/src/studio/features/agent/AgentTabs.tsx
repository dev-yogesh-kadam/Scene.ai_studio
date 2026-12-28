// The agent's tabs: several conversations in one project, each kept on its own. A strip of tabs over the panel (rename
// one with a double-click, close it with ×, + for a new one), a history menu with every conversation, how long ago it
// was used and what it spent, and full screen: the conversation over the whole canvas.

import { forwardRef, useCallback, useEffect, useId, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { othersConversations, type OtherPerson } from '@scene/shared/api/agent';
import { ask, tell } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { creditsText, shownCredits } from '../../../common/format';
import { popover, s as pop } from '../../../common/components/Popover';
import { cx } from '../../../common/cx';
import type { Item } from '../../../common/media/item';
import { useSession } from '../../session';
import { AgentPanel, type PanelHandle } from './AgentPanel';
import { ReadOnlyPanel } from './ReadOnlyPanel';
import { SpendCard } from './Message';
import type { FocusHow } from './chat';
import { useAgentIndex, type TabRow } from './useAgentIndex';
import s from './AgentTabs.module.css';

function age(time: number) {
  const sec = Math.max(0, (Date.now() - (time || 0)) / 1000);
  if (sec < 60) return 'just now';
  if (sec < 3600) return `${Math.round(sec / 60)} min ago`;
  if (sec < 86400) return `${Math.round(sec / 3600)} h ago`;
  const days = Math.round(sec / 86400);
  return days === 1 ? 'yesterday' : `${days} days ago`;
}

export type AgentHandle = {
  attach: (item: Item) => void;
  focus: () => void;
  setFull: (on: boolean) => void;
  setText: (text: string) => void; // the message box holds this text, to be sent when the user sends it
};

type Props = {
  project: number;
  selection: Item[];
  pick: (onPick: (items: Item[]) => void) => void;
  onUploaded: () => void;
  onJobs: (ids: string[]) => void;
  onFocus: (id: number, how?: FocusHow) => void;
  locate: (id: number) => { shot: string; take: number } | null;
  onFull: (on: boolean) => void;
  focus: number; // changes when the panel asks the conversation to take the focus
};

/** Someone else's conversation, open to read only. */
// who: the person's name (an admin is also given emails; everyone else reads names only)
type Watched = { owner: number; who: string; tab: string; name: string; project: number };
const whoOf = (p: OtherPerson) => p.name || p.email || 'A colleague';

function Spend({ t }: { t: Pick<TabRow, 'spent'> }) {
  const [over, setOver] = useState<HTMLElement | null>(null);
  const spent = t.spent?.total || 0;
  const show = (e: { currentTarget: HTMLElement }) => setOver(e.currentTarget);
  return (
    <span
      className={s['agent-spend']}
      tabIndex={0}
      aria-label={`${creditsText(spent)} spent`}
      onPointerEnter={show}
      onFocus={show}
      onPointerLeave={() => setOver(null)}
      onBlur={() => setOver(null)}
    >
      {shownCredits(spent)}
      <i className={s.coin} aria-hidden="true" />
      {over && <SpendCard anchor={over} spent={t.spent || { total: 0 }} />}
    </span>
  );
}

export const AgentTabs = forwardRef<AgentHandle, Props>(function AgentTabs(props, ref) {
  const { project, selection, pick, onUploaded, onJobs, onFocus, locate, onFull, focus } = props;
  const tabs = useAgentIndex(project);
  const { index } = tabs;
  const { user } = useSession();
  // The other people in a shared project and their conversations in it, to read only; one of them may be open.
  const [othersOf, setOthers] = useState<{ project: number; people: OtherPerson[] }>({ project: 0, people: [] });
  const others = othersOf.project === project ? othersOf.people : [];
  const [watched, setWatching] = useState<Watched | null>(null);
  const watching = watched?.project === project ? watched : null; // another project: none open
  const loadOthers = useCallback(() => {
    if (!project) return;
    othersConversations(project)
      .then((r) => setOthers({ project, people: r.people || [] }))
      .catch(() => setOthers({ project, people: [] }));
  }, [project]);
  useEffect(() => loadOthers(), [loadOthers]);
  const showOwn = (id: string) => {
    setWatching(null);
    tabs.show(id);
  };
  const [full, setFull] = useState(false);
  const [naming, setNaming] = useState<string | null>(null);
  const panels = useRef(new Map<string, PanelHandle>());
  const jobsOf = useRef(new Map<string, string[]>());
  const history = useRef<HTMLButtonElement>(null);
  const pendingText = useRef(''); // words for the message box that came before any tab was there (the Guide's Try this)
  const active = () => (index.active && !watching ? panels.current.get(index.active) : undefined);
  const full2 = (on: boolean) => {
    setFull(on);
    onFull(on);
  };
  useImperativeHandle(ref, () => ({
    attach: (item) => active()?.attach(item),
    focus: () => active()?.focus(),
    setText: (text) => {
      const shown = active();
      if (shown) shown.setText(text);
      else pendingText.current = text; // the tabs are still loading: put in the box when the shown tab is there
    },
    setFull: (on) => {
      if (on !== full) full2(on);
    },
  }));
  // A tab shown, or the panel opened on the agent: its message box has the cursor.
  useEffect(() => {
    if (index.active) panels.current.get(index.active)?.focus();
  }, [index.active, focus]);
  const row = useMemo(() => new Map(index.tabs.map((t) => [t.id, t])), [index.tabs]);
  const openTabs = index.open.map((id) => row.get(id)).filter((t): t is TabRow => !!t);
  const tabId = useId() + 'tab-';

  /** Someone else's conversation copied into a new tab of the user's own, shown: theirs stays as it is. */
  const forkOther = (owner: number, tab: string, name: string) => {
    void (async () => {
      try {
        await tabs.fork(tab, { owner, name });
        setWatching(null);
      } catch (e) {
        void tell('Could not fork this conversation', (e as Error).message || 'The studio did not answer.');
      }
    })();
  };

  const openHistory = () => {
    if (!history.current) return;
    loadOthers(); // who else is working here, as of now (the menu shows it when it comes)
    const rows = [...index.tabs].sort((a, b) => (b.updated || 0) - (a.updated || 0));
    popover(
      history.current,
      (close) => (
        <>
          <button
            type="button"
            className={pop['pop-item']}
            onClick={() => {
              close();
              setWatching(null);
              tabs.addTab();
            }}
          >
            <Icon name="plus" />
            <b>New conversation</b>
          </button>
          <div className={pop['menu-sep']} />
          <div className={pop['pop-title']}>History</div>
          {rows.map((t) => (
            <div key={t.id} className={cx(s['agent-history-row'], t.id === index.active && s.on)}>
              <button
                type="button"
                className={s['agent-history-open']}
                onClick={() => {
                  close();
                  showOwn(t.id);
                }}
              >
                <b>{t.name}</b>
                <span className="muted small">{age(t.updated) + (index.open.includes(t.id) ? '' : ' · closed')}</span>
              </button>
              <span className={s['agent-history-tools']}>
                <button
                  type="button"
                  className="icon-btn small"
                  title="Fork: a copy of this conversation to go on in. The original stays as it is."
                  aria-label={`Fork ${t.name}`}
                  onClick={() => {
                    close();
                    setWatching(null);
                    void (async () => {
                      try {
                        await panels.current.get(t.id)?.save(); // its newest turn kept first: the fork copies the kept one
                        await tabs.fork(t.id);
                      } catch (e) {
                        void tell(
                          'Could not fork this conversation',
                          (e as Error).message || 'The studio did not answer.',
                        );
                      }
                    })();
                  }}
                >
                  <Icon name="branch" />
                </button>
                <button
                  type="button"
                  className="icon-btn small"
                  title="Rename"
                  aria-label={`Rename ${t.name}`}
                  onClick={() => {
                    close();
                    showOwn(t.id);
                    setNaming(t.id);
                  }}
                >
                  <Icon name="pencil" />
                </button>
                <button
                  type="button"
                  className="icon-btn small"
                  title="Delete this conversation"
                  aria-label={`Delete ${t.name}`}
                  onClick={() => {
                    void ask({
                      title: `Delete "${t.name}"?`,
                      danger: true,
                      confirm: 'Delete conversation',
                      message:
                        'Its messages and plans are removed. What it made stays on the canvas and in the library.',
                    }).then((sure) => {
                      if (!sure) return;
                      close();
                      panels.current.delete(t.id);
                      jobsOf.current.delete(t.id);
                      tabs.remove(t.id);
                    });
                  }}
                >
                  <Icon name="trash" />
                </button>
              </span>
              <span className={s['agent-owner']} title={user.email}>
                {user.email}
              </span>
              <Spend t={t} />
            </div>
          ))}
          {others.map((person) => (
            <div key={person.user_id}>
              <div className={pop['menu-sep']} />
              <div className={pop['pop-title']} title={person.email || whoOf(person)}>
                {whoOf(person)} · read only
              </div>
              {person.tabs.map((t) => (
                <div
                  key={t.id}
                  className={cx(
                    s['agent-history-row'],
                    watching?.owner === person.user_id && watching.tab === t.id && s.on,
                  )}
                >
                  <button
                    type="button"
                    className={s['agent-history-open']}
                    onClick={() => {
                      close();
                      setWatching({ owner: person.user_id, who: whoOf(person), tab: t.id, name: t.name, project });
                    }}
                  >
                    <b>{t.name}</b>
                    <span className="muted small">
                      {t.running && !t.turns
                        ? 'Answering its first message now'
                        : `${age(t.updated)} · ${t.turns} message${t.turns === 1 ? '' : 's'}${t.running ? ' · answering now' : ''}`}
                    </span>
                  </button>
                  <span className={s['agent-history-tools']}>
                    <button
                      type="button"
                      className="icon-btn small"
                      title="Fork: a copy of this conversation in a tab of your own, to go on in. Theirs stays as it is."
                      aria-label={`Fork ${t.name} of ${whoOf(person)}`}
                      onClick={() => {
                        close();
                        forkOther(person.user_id, t.id, t.name);
                      }}
                    >
                      <Icon name="branch" />
                    </button>
                  </span>
                  <span className={s['agent-owner']} title={person.email || whoOf(person)}>
                    {whoOf(person)}
                  </span>
                  <Spend t={{ spent: t.spent as TabRow['spent'] }} />
                </div>
              ))}
            </div>
          ))}
        </>
      ),
      pop['pop-history'],
    );
  };

  return (
    <div className={cx(s['agent-tabs'], full && s.full)}>
      <div className={s['agent-tabs-bar']}>
        <button
          ref={history}
          type="button"
          className={s['agent-history-btn']}
          aria-haspopup="menu"
          title="All conversations"
          aria-label="All conversations"
          onClick={openHistory}
        >
          <Icon name="chat" />
          <Icon name="menu" />
        </button>
        {/* The tabs' list: it owns the tab names (aria-owns), not the close buttons beside them, which stay buttons. */}
        <div
          className={s['tab-owner']}
          role="tablist"
          aria-label="Agent conversations"
          aria-owns={[...openTabs.map((t) => tabId + t.id), ...(watching ? [tabId + 'watch'] : [])].join(' ')}
        />
        <div className={s['agent-tab-list']}>
          {openTabs.map((t) => (
            <div
              key={t.id}
              ref={
                t.id === index.active
                  ? (node) => node?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
                  : undefined
              }
              className={cx(s['agent-tab'], t.id === index.active && !watching && s.on)}
              role="presentation"
              title={t.name + ' · double-click to rename'}
              onClick={() => (watching || t.id !== index.active) && showOwn(t.id)}
              onDoubleClick={() => setNaming(t.id)}
            >
              {/* the tab is its name; its close button sits beside it, not in it */}
              <span
                id={tabId + t.id}
                className={s['agent-tab-name']}
                role="tab"
                aria-selected={t.id === index.active && !watching}
                tabIndex={t.id === index.active ? 0 : -1}
                onKeyDown={(e) => {
                  if (e.key === 'F2') setNaming(t.id);
                  if (e.key === 'Enter' || e.key === ' ') showOwn(t.id);
                }}
              >
                {naming === t.id ? (
                  <NameBox
                    t={t}
                    onDone={(name) => {
                      setNaming(null);
                      if (name) tabs.change(t.id, { name });
                    }}
                  />
                ) : (
                  t.name
                )}
              </span>
              {/* the only open tab has no close: closing it would only make a new one */}
              {openTabs.length > 1 && (
                <button
                  type="button"
                  className={s['agent-tab-close']}
                  title="Close (it stays in the history)"
                  aria-label={`Close ${t.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    tabs.close(t.id);
                  }}
                >
                  <Icon name="close" />
                </button>
              )}
            </div>
          ))}
          {watching && (
            <div
              ref={(node) => node?.scrollIntoView({ block: 'nearest', inline: 'nearest' })}
              className={cx(s['agent-tab'], s.watch, s.on)}
              role="presentation"
              title={`${watching.name} · ${watching.who} · read only`}
            >
              <span id={tabId + 'watch'} className={s['agent-tab-name']} role="tab" aria-selected tabIndex={0}>
                {watching.name} · {watching.who}
              </span>
              <button
                type="button"
                className={s['agent-tab-close']}
                title="Close"
                aria-label={`Close ${watching.name} of ${watching.who}`}
                onClick={(e) => {
                  e.stopPropagation();
                  setWatching(null);
                }}
              >
                <Icon name="close" />
              </button>
            </div>
          )}
        </div>
        <button
          type="button"
          className={cx('icon-btn', s['agent-tab-add'])}
          title="New conversation"
          aria-label="New conversation"
          onClick={() => {
            setWatching(null);
            tabs.addTab();
          }}
        >
          <Icon name="plus" />
        </button>
        <span className={s['agent-tabs-gap']} />
        <button
          type="button"
          className={cx('icon-btn', s['agent-full-btn'])}
          title={full ? 'Exit full screen' : 'Full screen'}
          aria-label={full ? 'Exit full screen' : 'Full screen'}
          aria-pressed={full}
          onClick={() => {
            full2(!full);
            active()?.focus();
          }}
        >
          <Icon name={full ? 'shrink' : 'expand'} />
        </button>
      </div>
      <div className={s['agent-tabs-body']}>
        {tabs.problem && !tabs.loaded && (
          <div className={s['agent-tabs-problem']} role="alert">
            <p>Your conversations didn’t load: {tabs.problem}</p>
            <button type="button" className="btn" onClick={tabs.retry}>
              Try again
            </button>
          </div>
        )}
        {tabs.seen
          .filter((id) => row.has(id))
          .map((id) => (
            <AgentPanel
              key={id}
              ref={(panel) => {
                if (panel) {
                  panels.current.set(id, panel);
                  if (pendingText.current && id === index.active) {
                    panel.setText(pendingText.current);
                    pendingText.current = '';
                  }
                } else panels.current.delete(id);
              }}
              hidden={id !== index.active || !!watching}
              session={id}
              project={project}
              tabName={() => row.get(id)?.name ?? ''}
              selection={() => selection}
              selectionNow={id === index.active ? selection : []}
              pick={pick}
              onUploaded={onUploaded}
              onFocus={onFocus}
              locate={locate}
              onJobs={(ids) => {
                jobsOf.current.set(id, ids);
                onJobs([...new Set([...jobsOf.current.values()].flat())]);
              }}
              onSaved={(saved) => tabs.saved(id, saved)}
            />
          ))}
        {watching && (
          <ReadOnlyPanel
            key={`${watching.owner}:${watching.tab}`}
            owner={watching.owner}
            who={watching.who}
            tab={watching.tab}
            project={project}
            hidden={false}
            onFocus={onFocus}
            onFork={() => forkOther(watching.owner, watching.tab, watching.name)}
          />
        )}
      </div>
    </div>
  );
});

/** Rename in place: Enter or leaving it keeps the new name, Escape keeps the old one. */
function NameBox({ t, onDone }: { t: TabRow; onDone: (name: string | null) => void }) {
  const ended = useRef(false);
  const end = (name: string | null) => {
    if (ended.current) return;
    ended.current = true;
    onDone(name);
  };
  return (
    <input
      type="text"
      className={s['agent-tab-name-edit']}
      defaultValue={t.name}
      maxLength={40}
      aria-label="Name of the conversation"
      ref={(input) => input?.select()}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === 'Enter') end(e.currentTarget.value.trim());
        if (e.key === 'Escape') end(null);
      }}
      onBlur={(e) => end(e.currentTarget.value.trim())}
      onClick={(e) => e.stopPropagation()}
    />
  );
}

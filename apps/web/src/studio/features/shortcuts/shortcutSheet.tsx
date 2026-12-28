// The keyboard sheet: every key the studio answers, on the canvas and in the agent's chat, in groups, two columns wide.
// Opened by "?" or Ctrl/⌘ + K on the canvas, and from Shortcuts in the menu under the logo. Only keys that work are
// listed: a key added to the canvas (CanvasPage's onKey) or the chat goes here too.

import { useState } from 'react';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { Segmented } from '../../../common/components/Segmented';
import s from './shortcutSheet.module.css';

const MOD = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';

type Group = { title: string; keys: [string, string[]][] }; // what it does, then each key pressed together

export const CANVAS: Group[] = [
  {
    title: 'General',
    keys: [
      ['Upload', ['U']],
      ['Library', ['R']],
      ['Download selection', ['D']],
      ['Keyboard shortcuts', [MOD, 'K']],
    ],
  },
  {
    title: 'Edit',
    keys: [
      ['Open the selected frame', ['Enter']],
      ['Select all', [MOD, 'A']],
      ['Let go of the selection', ['Esc']],
      ['Move the selected frames', ['←', '↑', '→', '↓']],
      ['Move a free frame by 1', ['Shift', '←']],
      ['Drop a frame freely, even on a shot', ['Alt']],
      ['Delete (asks first for library items)', ['Delete']],
      ['Copy the selected texts and drawings', [MOD, 'D']],
      ['Undo', [MOD, 'Z']],
      ['Redo', [MOD, 'Shift', 'Z']],
      ['Redo', [MOD, 'Y']],
      ['Edit the selected text', ['Enter']],
      ['Draw a straight line', ['Shift']],
    ],
  },
  {
    title: 'View',
    keys: [
      ['Move', ['V']],
      ['Pan', ['H']],
      ['Brush', ['B']],
      ['Text', ['T']],
      ['Pan while held', ['Space']],
      ['Show or hide the panel', [MOD, '\\']],
      ['Zoom in', [MOD, '=']],
      ['Zoom out', [MOD, '-']],
      ['Zoom to fit', ['Shift', '1']],
      ['Zoom to selection', ['Shift', '2']],
      ['Zoom to 100%', ['Shift', '0']],
    ],
  },
];

export const CHAT: Group[] = [
  {
    title: 'Message',
    keys: [
      ['Send', ['Enter']],
      ['New line', ['Shift', 'Enter']],
      ['Pick a skill', ['/']],
    ],
  },
  {
    title: 'Skill list',
    keys: [
      ['Move through the list', ['↑', '↓']],
      ['Pick', ['Enter']],
      ['Close it', ['Esc']],
    ],
  },
  {
    title: "The agent's question",
    keys: [
      ['Choose an answer', ['1…9']],
      ['Send the answer', ['Enter']],
      ['Skip it', ['Esc']],
    ],
  },
  {
    title: 'Panel',
    keys: [['Show or hide the panel', [MOD, 'J']]],
  },
];

const TABS = [
  { id: 'canvas', label: 'Canvas' },
  { id: 'chat', label: 'Chat' },
] as const;

/** The sheet, on the tab asked for. */
export function shortcutSheet(tab: 'canvas' | 'chat' = 'canvas') {
  return openDialog<void>((close) => <Sheet first={tab} onClose={() => close()} />, {
    label: 'Keyboard shortcuts',
    size: 'l',
  });
}

function Sheet({ first, onClose }: { first: 'canvas' | 'chat'; onClose: () => void }) {
  const [tab, setTab] = useState<'canvas' | 'chat'>(first);
  const groups = tab === 'canvas' ? CANVAS : CHAT;
  return (
    <>
      <DialogHead title="Keyboard shortcuts" onClose={onClose} />
      <div className={s.bar}>
        <Segmented choices={TABS} current={tab} onPick={setTab} />
        <p className={s.note}>
          {tab === 'canvas'
            ? 'These work while you are on the canvas and not typing.'
            : 'These work while you are typing to the agent.'}
        </p>
      </div>
      <div className={s.groups}>
        {groups.map((g) => (
          <section key={g.title} aria-label={g.title}>
            <h3>{g.title}</h3>
            <dl>
              {g.keys.map(([what, keys]) => (
                <div key={what}>
                  <dt>{what}</dt>
                  <dd>
                    {keys.map((k, i) => (
                      <kbd key={i}>{k}</kbd>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </>
  );
}

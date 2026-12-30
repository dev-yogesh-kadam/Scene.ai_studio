// The studio's line icons (24px grid, drawn in the text colour), as data: each is a list of [element, attributes].

import type { IconPart } from './icons';

export const ICONS_B = {
  bulb: [
    [
      'path',
      {
        d: 'M9 18h6M10 21h4',
      },
    ],
    [
      'path',
      {
        d: 'M12 3a6 6 0 0 0-3.6 10.8c.6.5 1.1 1.3 1.1 2.2h5c0-.9.5-1.7 1.1-2.2A6 6 0 0 0 12 3z',
      },
    ],
  ],
  wrench: [
    [
      'path',
      {
        d: 'M15 4.5a4.5 4.5 0 0 0-4.3 5.8L4.6 16.4a1.9 1.9 0 0 0 2.7 2.7l6.1-6.1A4.5 4.5 0 0 0 19.5 9l-2.6 2.6-2.4-.6-.6-2.4L16.5 6A4.5 4.5 0 0 0 15 4.5z',
      },
    ],
  ],
  book: [
    [
      'path',
      {
        d: 'M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z',
      },
    ],
    [
      'path',
      {
        d: 'M4 20.5A2.5 2.5 0 0 1 6.5 18H20v3H6.5',
      },
    ],
  ],
  eye: [
    [
      'path',
      {
        d: 'M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z',
      },
    ],
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '3',
      },
    ],
  ],
  'eye-off': [
    [
      'path',
      {
        d: 'M10.6 5.6A9.7 9.7 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 0 1-2.6 3.4M6.6 6.6C4 8.3 2.5 12 2.5 12S6 18.5 12 18.5a9.4 9.4 0 0 0 5.4-1.6',
      },
    ],
    [
      'path',
      {
        d: 'M9.9 9.9a3 3 0 0 0 4.2 4.2M3 3l18 18',
      },
    ],
  ],
  people: [
    [
      'circle',
      {
        cx: '9',
        cy: '8',
        r: '3.2',
      },
    ],
    [
      'path',
      {
        d: 'M3 19.5c.6-3.4 3-5.3 6-5.3s5.4 1.9 6 5.3',
      },
    ],
    [
      'path',
      {
        d: 'M15.5 5.2a3 3 0 0 1 0 5.6M17.5 14.6c2 .7 3.2 2.4 3.6 4.9',
      },
    ],
  ],
  skill: [
    [
      'path',
      {
        d: 'M4.5 4.5h15v15h-15z',
      },
    ],
    [
      'path',
      {
        d: 'M9 15l6-6',
      },
    ],
  ],
  search: [
    [
      'circle',
      {
        cx: '11',
        cy: '11',
        r: '6.5',
      },
    ],
    [
      'path',
      {
        d: 'M20 20l-4.3-4.3',
      },
    ],
  ],
  skip: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '8.5',
      },
    ],
    [
      'path',
      {
        d: 'M8 12h8',
      },
    ],
  ],
  retry: [
    [
      'path',
      {
        d: 'M4 12a8 8 0 1 0 2.4-5.7',
      },
    ],
    [
      'path',
      {
        d: 'M4 4v4h4',
      },
    ],
  ],
  queue: [
    [
      'path',
      {
        d: 'M4 7h16M4 12h16M4 17h10',
      },
    ],
  ],
  branch: [
    [
      'circle',
      {
        cx: '6',
        cy: '6',
        r: '2',
      },
    ],
    [
      'circle',
      {
        cx: '6',
        cy: '18',
        r: '2',
      },
    ],
    [
      'circle',
      {
        cx: '18',
        cy: '9',
        r: '2',
      },
    ],
    [
      'path',
      {
        d: 'M6 8v8M18 11c0 3-3 4-6 4H6',
      },
    ],
  ],
  thumbup: [
    [
      'path',
      {
        d: 'M7 11v9H4v-9zM7 11l4-7a2 2 0 0 1 2.5 2.4L12.8 10H18a2 2 0 0 1 2 2.3l-1.2 6a2 2 0 0 1-2 1.7H7',
      },
    ],
  ],
  thumbdown: [
    [
      'path',
      {
        d: 'M7 13V4H4v9zM7 13l4 7a2 2 0 0 0 2.5-2.4L12.8 14H18a2 2 0 0 0 2-2.3l-1.2-6a2 2 0 0 0-2-1.7H7',
      },
    ],
  ],
  info: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '8.5',
      },
    ],
    [
      'path',
      {
        d: 'M12 11v5M12 8h.01',
      },
    ],
  ],
  film: [
    [
      'path',
      {
        d: 'M4 4h16v16H4z',
      },
    ],
    [
      'path',
      {
        d: 'M8 4v16M16 4v16M4 8h4M4 12h4M4 16h4M16 8h4M16 12h4M16 16h4',
      },
    ],
  ],
  down: [
    [
      'path',
      {
        d: 'M6 9l6 6 6-6',
      },
    ],
  ],
  right: [
    [
      'path',
      {
        d: 'M9 6l6 6-6 6',
      },
    ],
  ],
  target: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '7.5',
      },
    ],
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '2.5',
      },
    ],
    [
      'path',
      {
        d: 'M12 2v3M12 19v3M2 12h3M19 12h3',
      },
    ],
  ],
  copy: [
    [
      'path',
      {
        d: 'M8.5 8.5h11v11h-11z',
      },
    ],
    [
      'path',
      {
        d: 'M5.5 15.5h-1v-11h11v1',
      },
    ],
  ],
  attachment: [
    [
      'path',
      {
        d: 'M8 12.5l6.5-6.5a3 3 0 0 1 4.2 4.2l-8 8a5 5 0 0 1-7-7l7.5-7.5',
      },
    ],
  ],
  upload: [
    [
      'path',
      {
        d: 'M12 15V4M7.5 8.5 12 4l4.5 4.5',
      },
    ],
    [
      'path',
      {
        d: 'M4.5 14.5v4a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-4',
      },
    ],
  ],
  menu: [
    [
      'path',
      {
        d: 'M8 10l4 4 4-4',
      },
    ],
  ],
  download: [
    [
      'path',
      {
        d: 'M12 4v11M7.5 10.5 12 15l4.5-4.5',
      },
    ],
    [
      'path',
      {
        d: 'M5 19.5h14',
      },
    ],
  ],
  more: [
    [
      'circle',
      {
        cx: '6',
        cy: '12',
        r: '1.6',
        fill: 'currentColor',
        stroke: 'none',
      },
    ],
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '1.6',
        fill: 'currentColor',
        stroke: 'none',
      },
    ],
    [
      'circle',
      {
        cx: '18',
        cy: '12',
        r: '1.6',
        fill: 'currentColor',
        stroke: 'none',
      },
    ],
  ],
  keyboard: [
    ['path', { d: 'M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z' }],
    ['path', { d: 'M7 9h.01M11 9h.01M15 9h.01M7 13h.01M17 9h.01M11 13h.01M15 13h.01M8 16h8' }],
  ],
  layers: [['path', { d: 'M12 3 3 8l9 5 9-5-9-5zM3 13l9 5 9-5' }]],
  map: [['path', { d: 'M3.5 6.5 9 4.5l6 2 5.5-2v13L15 19.5l-6-2-5.5 2zM9 4.5v13M15 6.5v13' }]],
  addperson: [
    ['circle', { cx: '10', cy: '8', r: '3.2' }],
    ['path', { d: 'M4 19.5c.6-3.4 3-5.3 6-5.3s5.4 1.9 6 5.3M18.5 8v6M15.5 11h6' }],
  ],
  // Report a bug: a beetle, its body split down the middle, three legs a side and two feelers
  bug: [
    ['path', { d: 'M8 12a4 4 0 0 1 8 0v3a4 4 0 0 1-8 0z' }],
    ['path', { d: 'M9.8 8.3a2.2 2.2 0 0 1 4.4 0M10.2 6.4 8.8 4.8M13.8 6.4l1.4-1.6M12 12v7' }],
    ['path', { d: 'M8 13.5H4.5M16 13.5h3.5M8.5 10.2 5.6 8.6M15.5 10.2l2.9-1.6M8.6 17 5.6 18.8M15.4 17l3 1.8' }],
  ],
  // The canvas's Move tool: the arrow pointer, tipped up and to the left
  pointer: [['path', { d: 'M6 3.5v15.4l4.2-4 2.7 5.8 2.8-1.3-2.7-5.7 5.8-.5z' }]],
  // Share: a box with an arrow leaving it upward
  share: [
    [
      'path',
      {
        d: 'M12 3.5v11M8 7.5l4-4 4 4M7.5 11H6a1.5 1.5 0 0 0-1.5 1.5v6A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5v-6A1.5 1.5 0 0 0 18 11h-1.5',
      },
    ],
  ],
  // The player's sound: a speaker with its waves, and with a cross when muted
  volume: [['path', { d: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11' }]],
  mute: [['path', { d: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM16 9.5l5 5M21 9.5l-5 5' }]],
  // The pages (the sidebar, or its menu where there is none): a window with a column down its left side
  sidebar: [
    ['path', { d: 'M5.5 4.5h13a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2zM9.5 4.5v15' }],
  ],
  // Close and remove: a cross (in place of a typed ×)
  close: [['path', { d: 'M6.5 6.5l11 11M17.5 6.5l-11 11' }]],
  // Arrows with a shaft, for moving things and for going back or on (in place of typed ← → ↓; ↑ is arrowup)
  arrowleft: [['path', { d: 'M19 12H5M11 6l-6 6 6 6' }]],
  arrowright: [['path', { d: 'M5 12h14M13 6l6 6-6 6' }]],
  arrowdown: [['path', { d: 'M12 5v14M6 13l6 6 6-6' }]],
  // Switch between things (an organization): two arrows, one each way
  switch: [['path', { d: 'M4.5 8.5h14M15 5l3.5 3.5L15 12M19.5 15.5h-14M9 12l-3.5 3.5L9 19' }]],
  // Opens somewhere else (in place of a typed ↗)
  open: [['path', { d: 'M8 16 16 8M9.5 8H16v6.5' }]],
  // A padlock: a paid model the organization can't use until it buys credits (Task 34)
  lock: [['path', { d: 'M7 11h10a1.5 1.5 0 0 1 1.5 1.5v6A1.5 1.5 0 0 1 17 20H7a1.5 1.5 0 0 1-1.5-1.5v-6A1.5 1.5 0 0 1 7 11zM8.5 11V8a3.5 3.5 0 0 1 7 0v3' }]],
} satisfies Record<string, IconPart[]>;

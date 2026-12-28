// A model's mark in the model picker: its maker's logo, drawn small and simple, found from the model's name
// ("MiniMax H3" → MiniMax's bars, "Seedream 5.5" → ByteDance's). A model with no known maker gets a lettered tile in a
// colour of its own; a tool that is no one's model (Transcribe Audio) gets its kind's icon. The makers' colours stay as
// typed: they are their logos (Task 26, B4), the same in both themes, like a picture.

import type { ReactElement } from 'react';
import { Icon, type IconName } from '../../../common/components/Icon/Icon';
import s from './Composer.module.css';

type Mark = (id: string) => ReactElement;

/** Bars of a waveform, each [x, height], centred on the tile. */
function bars(id: string, list: [number, number][], fills: string[], width = 2.6) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden>
      {fills.length === 2 && (
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor={fills[0]} />
            <stop offset="1" stopColor={fills[1]} />
          </linearGradient>
        </defs>
      )}
      {list.map(([x, h], i) => (
        <rect
          key={i}
          x={x - width / 2}
          y={12 - h / 2}
          width={width}
          height={h}
          rx={width / 2}
          fill={fills.length === 2 ? `url(#${id})` : fills[i % fills.length]}
        />
      ))}
    </svg>
  );
}

const MARKS: [RegExp, Mark][] = [
  [/claude|opus|sonnet|haiku|fable/i, () => <Claude />],
  [/pika/i, () => <Letter ch="P" bg="linear-gradient(135deg,#ff5fa2,#ffb03b)" />],
  [
    /minimax|hailuo|\bh3\b|fasth3/i,
    (id) =>
      bars(
        id,
        [
          [4, 7],
          [8, 14],
          [12, 19],
          [16, 11],
          [20, 6],
        ],
        ['#e8336d', '#f9703e'],
      ),
  ],
  [
    /seed(ance|ream|vr)|bytedance|doubao/i,
    (id) =>
      bars(
        id,
        [
          [5, 10],
          [10, 17],
          [15, 13],
          [20, 8],
        ],
        ['#3c6cf0', '#1fb8d6', '#3c8cff', '#7ad7e6'],
        3.4,
      ),
  ],
  [
    /eleven/i,
    () => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <rect x="7" y="4" width="3.2" height="16" rx="1" fill="currentColor" />
        <rect x="13.8" y="4" width="3.2" height="16" rx="1" fill="currentColor" />
      </svg>
    ),
  ],
  [
    /veo|gemini|imagen|nano ?banana|google|lyria/i,
    (id) => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#4f8df7" />
            <stop offset="1" stopColor="#a26bf5" />
          </linearGradient>
        </defs>
        <path d="M12 2c.6 5.4 4.6 9.4 10 10-5.4.6-9.4 4.6-10 10-.6-5.4-4.6-9.4-10-10 5.4-.6 9.4-4.6 10-10Z" fill={`url(#${id})`} />
      </svg>
    ),
  ],
  [
    /grok|xai/i,
    () => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <path d="M5 4.5 19.5 19.5M19 4.5 13.4 10.3M10.6 13.7 5 19.5" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" fill="none" />
      </svg>
    ),
  ],
  [
    /flux|black ?forest/i,
    () => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <path d="M12 4 21 19.5H3Z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
        <path d="M12 11 16 18H8Z" fill="currentColor" />
      </svg>
    ),
  ],
  [
    /hunyuan|tencent/i,
    () => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <circle cx="9.5" cy="12" r="6.2" fill="#2f7cf6" />
        <circle cx="14.5" cy="12" r="6.2" fill="#5fc4f8" fillOpacity="0.85" />
      </svg>
    ),
  ],
  [
    /qwen|tongyi|z-?image/i,
    () => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <path d="M12 2.8 20 7.4v9.2L12 21.2 4 16.6V7.4Z" fill="#6d5cf0" />
        <path d="M12 7.6 16 9.9v4.2L12 16.4 8 14.1V9.9Z" fill="#fff" fillOpacity="0.9" />
      </svg>
    ),
  ],
  [/sdxl|stable ?diffusion|stability/i, () => <Letter ch="S" bg="linear-gradient(135deg,#8b5cf6,#d946ef)" />],
  [/ideogram/i, () => <Letter ch="I" bg="#1f1f23" ring />],
  [/krea/i, () => <Letter ch="K" bg="#111" ring />],
  [/kling/i, () => <Letter ch="K" bg="linear-gradient(135deg,#22c55e,#0ea5e9)" />],
  [/\bwan\b/i, () => <Letter ch="W" bg="linear-gradient(135deg,#6366f1,#a855f7)" />],
  [/ltx|lightricks/i, () => <Letter ch="L" bg="#0f172a" ring />],
  [/relay ?vsr/i, () => <Letter ch="R" bg="linear-gradient(135deg,#0ea5e9,#14b8a6)" />],
];

function Claude() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden>
      <path
        d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4"
        fill="none"
        stroke="#d97757"
        strokeWidth="2.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

function Letter({ ch, bg, ring }: { ch: string; bg: string; ring?: boolean }) {
  return (
    <span className={s['logo-letter']} style={{ background: bg, boxShadow: ring ? 'inset 0 0 0 1px var(--media-line)' : undefined }}>
      {ch}
    </span>
  );
}

/** A tile colour of its own for a model no mark knows: the same name always gets the same colour. */
const SPARE = ['#e11d48', '#ea580c', '#ca8a04', '#16a34a', '#0891b2', '#2563eb', '#7c3aed', '#c026d3'];
function spareColour(name: string) {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return SPARE[h % SPARE.length];
}

/** Names that are tools, not someone's model: they keep their kind's icon. */
const TOOL = /transcribe|separate|split|lip ?sync|mix|trim|concat|cut/i;

export function ModelLogo({ name, fallback }: { name: string; fallback?: IconName }) {
  const id = 'lg-' + name.replace(/[^a-z0-9]+/gi, '-');
  const found = MARKS.find(([re]) => re.test(name));
  let mark: ReactElement;
  if (found) mark = found[1](id);
  else if (fallback && TOOL.test(name)) mark = <Icon name={fallback} />;
  else {
    const ch = (name.match(/[a-z0-9]/i)?.[0] || '?').toUpperCase();
    mark = <Letter ch={ch} bg={spareColour(name)} />;
  }
  return <span className={s['logo']}>{mark}</span>;
}

/** "Seedream 5.5" → ["Seedream", "5.5"]; a name with no version at its end stays whole. */
export function splitVersion(title: string): [string, string] {
  const m = /^(.*\S)\s+(v?\d+(?:\.\d+)*)$/i.exec(title.trim());
  return m ? [m[1], m[2]] : [title, ''];
}

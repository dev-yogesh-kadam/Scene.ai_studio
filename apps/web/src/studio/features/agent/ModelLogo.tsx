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
  [
    /chatgpt|openai|\bgpt-?\d/i,
    () => (
      <svg viewBox="0 0 24 24" aria-hidden>
        <path
          fill="currentColor"
          d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"
        />
      </svg>
    ),
  ],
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
        fill="#d97757"
        d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"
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

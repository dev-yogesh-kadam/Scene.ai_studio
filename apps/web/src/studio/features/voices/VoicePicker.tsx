// The voice of a voiceover, picked by name from the provider's list (/api/voices, providers/router.voices): a search
// box, the voices with their language and kind, and a play button on each that plays the provider's own sample file
// (ElevenLabs' preview: it makes nothing, so it costs nothing). The chosen voice is kept as its id. When there is no
// list (no provider has one yet), the id is typed as before.

import { useEffect, useRef, useState } from 'react';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import s from './VoicePicker.module.css';

export type Voice = { id: string; name: string; language: string; gender: string; engine: string; preview_url: string };
type Listed = { voices: Voice[]; words: string };

/** The voices that match a search: by name, language or kind ("hindi", "female", "Meera"), as typed. */
export function matching(voices: Voice[], q: string): Voice[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return voices;
  return voices.filter((v) => {
    const text = `${v.name} ${v.language} ${LANGUAGES[v.language] ?? ''} ${v.gender}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

const LANGUAGES: Record<string, string> = {
  en: 'English',
  hi: 'Hindi',
  mr: 'Marathi',
  ta: 'Tamil',
  te: 'Telugu',
  bn: 'Bengali',
  gu: 'Gujarati',
  kn: 'Kannada',
  ml: 'Malayalam',
  pa: 'Punjabi',
  es: 'Spanish',
  fr: 'French',
  de: 'German',
  ja: 'Japanese',
};

/** "Hindi · female", for a voice's second line. */
export function voiceFacts(v: Voice): string {
  const lang = LANGUAGES[v.language.split('-')[0]] ?? v.language;
  return [lang, v.gender].filter(Boolean).join(' · ');
}

export function VoicePicker({ value, onValue }: { value: string; onValue: (id: string) => void }) {
  const [listed, setListed] = useState<Listed | null>(null);
  const [problem, setProblem] = useState('');
  const [q, setQ] = useState('');
  const [playing, setPlaying] = useState('');
  const player = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    let live = true;
    api<Listed>('/api/voices').then(
      (got) => live && setListed(got),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
      player.current?.pause();
    };
  }, []);
  const play = (v: Voice) => {
    player.current?.pause();
    if (playing === v.id) {
      setPlaying('');
      return;
    }
    const sound = new Audio(v.preview_url);
    player.current = sound;
    sound.onended = () => setPlaying('');
    setPlaying(v.id);
    sound.play().catch(() => setPlaying(''));
  };
  const voices = listed?.voices ?? [];
  if (!listed || !voices.length) {
    // no list (yet): the id typed, with why there is no list
    return (
      <div>
        <input type="text" aria-label="Voice" value={value} onChange={(e) => onValue(e.target.value)} />
        <div className="hint">{problem || listed?.words || 'Reading the voices…'}</div>
      </div>
    );
  }
  const chosen = voices.find((v) => v.id === value);
  const shown = matching(voices, q).slice(0, 60);
  return (
    <div className={s.picker} data-testid="voice-picker">
      <input
        type="text"
        aria-label="Search voices"
        placeholder="Search by name, language or kind (Hindi, female …)"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      <div className="hint">
        {chosen
          ? `Chosen: ${chosen.name}`
          : value
            ? `Chosen: ${value}`
            : 'No voice chosen: the module’s last one is used'}
      </div>
      <ul className={s.list} role="listbox" aria-label="Voices">
        {shown.map((v) => (
          <li
            key={v.id}
            role="option"
            aria-selected={v.id === value}
            className={v.id === value ? s.chosen : ''}
            onClick={() => onValue(v.id)}
          >
            <button
              type="button"
              className={'btn small quiet ' + s.play}
              aria-label={(playing === v.id ? 'Stop ' : 'Play ') + v.name}
              disabled={!v.preview_url}
              onClick={(e) => {
                e.stopPropagation();
                play(v);
              }}
            >
              <Icon name={playing === v.id ? 'pause' : 'play'} />
            </button>
            <span className={s.name}>
              {v.name}
              <span className="muted small">{voiceFacts(v)}</span>
            </span>
          </li>
        ))}
        {shown.length ? null : <li className="muted small">No voice matches “{q}”.</li>}
      </ul>
    </div>
  );
}

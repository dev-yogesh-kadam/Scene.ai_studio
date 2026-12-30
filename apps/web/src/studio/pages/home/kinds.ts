// What Home hands the Scene Director (Task 25): the prompt as typed, the kind of film picked (each the studio skill it
// means, docs/skill-names.md), and the new project's name. The kind is only what the person clicks, never guessed from
// the words. Music video is left out: no studio skill makes one.

export type Kind = { id: string; label: string; skill: string };

export const KINDS: Kind[] = [
  { id: 'film', label: 'Film', skill: 'story-to-screen' },
  { id: 'ad', label: 'Ad', skill: 'ad-film' },
  { id: 'explainer', label: 'Explainer', skill: 'motion-graphics' },
  { id: 'logo', label: 'Logo reveal', skill: 'motion-graphics' },
];

export const kindOf = (id: string | null | undefined) => KINDS.find((k) => k.id === id) ?? null;

/** The Director takes a brief of up to 4,000 characters (api/director.py); the kind's line is added to the prompt. */
export const PROMPT_MAX = 3800;

/** The message the Director is given, as if typed in its panel: the prompt, then the kind with its skill named the way
 *  a person names one in a message (/story-to-screen), so the instruction the Director writes from the owner's words
 *  can carry it to the module's agent. */
export function briefOf(prompt: string, kind?: Kind | null) {
  const text = prompt.trim().slice(0, PROMPT_MAX);
  return kind ? `${text}\n\nKind: ${kind.label}. Use the /${kind.skill} skill.` : text;
}

/** The new project's name: the prompt's first words (a /skill typed in it left out), at most 48 characters. */
export function nameFrom(prompt: string) {
  const words = prompt
    .replace(/(^|\s)\/[a-z0-9][a-z0-9-]*(?=\s|$)/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .split(' ')
    .slice(0, 6)
    .join(' ')
    .replace(/[\s.,;:!?…—–-]+$/, '');
  const name = words.length > 48 ? words.slice(0, 47).trimEnd() + '…' : words;
  return name ? name[0].toUpperCase() + name.slice(1) : 'New film';
}

/** "Good morning", "Good afternoon" or "Good evening", by the hour on this computer. */
export function greeting(hour = new Date().getHours()) {
  return hour >= 5 && hour < 12 ? 'Good morning' : hour >= 12 && hour < 17 ? 'Good afternoon' : 'Good evening';
}

/** The first word of a person's name ('' for none). */
export const firstName = (name: string | null | undefined) => (name || '').trim().split(/\s+/)[0] || '';

/** The prompt First Steps starts with, ready to send. */
export const READY_PROMPT =
  'A slow dolly in on a lighthouse at dawn, waves breaking on the rocks below, mist drifting past the lamp';

// What the model picker shows of each Claude model: its family and version ("Opus" "5.5"), one line on what it is
// for, its context, and whether it is Featured or NEW. The studio names a model by its full id
// ("claude/claude-opus-5-5"), so an update of Claude Code can't change what a name means. Old chats, traces and credit
// records may still name an alias ("claude/opus") or a Fable model: they keep showing a proper name, but no Fable or
// Mythos model is offered to choose (offeredModel).

/** What the aliases stood for when the studio used them: old records named this way keep a proper name. */
const ALIAS: Record<string, string> = {
  opus: 'opus-5-5',
  sonnet: 'sonnet-5-5',
  haiku: 'haiku-5-5',
  fable: 'fable-5-2',
};

const ABOUT: [RegExp, string][] = [
  [/^opus-5-6$/, "Anthropic's newest Opus: deepest planning"],
  [/^opus-5-5$/, 'For complex work and everyday tasks'],
  [/^sonnet-5-5$/, 'Most efficient for simpler tasks'],
  [/^haiku/, 'Fastest for quick answers'],
  [/^sonnet/, 'Efficient for routine tasks'],
  [/^opus/, 'Best for everyday, complex tasks'],
];

/** Shown under "Featured" in the Chat tab; the rest go under "All models". */
const FEATURED = ['opus-5-6', 'opus-5-5', 'sonnet-5-5'];
const NEW = ['opus-5-6', 'sonnet-5-5'];

export type ClaudeInfo = { family: string; version: string; about: string; context: string; key: string };

/** "claude/claude-opus-4-7" → "opus-4-7"; "claude/opus" → "opus-5-5"; anything else as it is. */
function keyOf(name: string) {
  const own = name.split('/').pop() || name;
  const bare = own.replace(/^claude-/, '').toLowerCase();
  return ALIAS[bare] || bare;
}

export function claudeInfo(name: string): ClaudeInfo | null {
  const key = keyOf(name);
  const m = /^(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d+))?/.exec(key);
  if (!m) return null;
  const family = m[1][0].toUpperCase() + m[1].slice(1);
  const version = m[3] ? `${m[2]}.${m[3]}` : m[2];
  return {
    family,
    version,
    key,
    about: ABOUT.find(([re]) => re.test(key))?.[1] || '',
    context: /^haiku-4/.test(key) ? '200K' : '1M',
  };
}

/** "Opus 5.5", or the name itself for a model that is not Claude's. */
export function claudeLabel(name: string) {
  const info = claudeInfo(name);
  return info ? `${info.family} ${info.version}` : name;
}

export const isFeatured = (name: string) => FEATURED.includes(keyOf(name));
export const isNewModel = (name: string) => NEW.includes(keyOf(name));

/** A model a person may choose: never a Fable or Mythos model, even from a server that still lists one. */
export const offeredModel = (name: string) => !/^(fable|mythos)/.test(keyOf(name));

// The choices under the message box: the mode button (ModelPicker: Lite, Pro, Ultra, or Custom with the agent's own model
// and effort on the Chat tab, and the image / video / audio models this chat is pinned to on the others), and whether a plan runs at once or
// waits (PermissionPicker).

import { Fragment, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { Icon, type IconName } from '../../../common/components/Icon/Icon';
import { popover, s as pop } from '../../../common/components/Popover';
import { cx } from '../../../common/cx';
import { loadCatalog } from '../jobs/jobForm';
import { openLocked } from '../jobs/LockedModel';
import { EFFORT_NAMES, PERMISSIONS, type AgentChat } from './chat';
import { claudeInfo, claudeLabel, isFeatured, isNewModel } from './claudeModels';
import { ModelLogo, splitVersion } from './ModelLogo';
import s from './Composer.module.css';
import {
  PIN_KINDS,
  choosePin,
  clearKind,
  kindOfPin,
  livePins,
  onePerKind,
  pinTabs,
  type PinEntry,
  type PinTab,
} from './pins';
import { useUserPrefs, userPrefs } from '../../userPrefs';
import { Segmented } from '../../../common/components/Segmented';

/** Each effort level as a short word, on the buttons of a model's card. */
const EFFORT_SHORT: Record<string, string> = { low: 'Low', medium: 'Medium', high: 'High', xhigh: 'XHigh', max: 'Max' };

/** The menu's agent modes, in this order: one model and one effort set in one pick, the agent choosing every image /
 * video / audio model. Each mode has exactly one model: when it isn't offered, the mode isn't shown (no stand-in). */
type Preset = { id: 'lite' | 'pro' | 'ultra'; label: string; about: string; model: string; effort: string };
export const PRESETS: Preset[] = [
  { id: 'lite', label: 'Lite', about: 'Quick, low-cost help for simple videos', model: 'sonnet-5-5', effort: 'medium' },
  { id: 'pro', label: 'Pro', about: 'Strong planning for everyday films', model: 'opus-5-5', effort: 'medium' },
  { id: 'ultra', label: 'Ultra', about: 'Deepest planning for complex films', model: 'opus-5-6', effort: 'high' },
];
/** The studio's default mode, also "Agent selects" on the Chat tab: taken by its id, never by its place in the list. */
export const PRO = PRESETS.find((p) => p.id === 'pro')!;
type Mode = Preset['id'] | 'custom';
/** The mode chosen is kept on the server with the user's other agent choices (userPrefs "mode"), so it is the same in
 * every browser. Once the server's choices are loaded its mode alone counts (none = worked out from the model and
 * effort); this browser's copy is used only while the server can't be reached. Named anew on 26 Dec 2026 (Task 17): a
 * "custom" kept under the old name is ignored and removed, so everyone starts on Pro. */
export const MODE_KEY = 'scene-agent-mode-v2';
const OLD_MODE_KEY = 'scene-agent-mode';
const MODE_NAMES: Record<Mode, string> = { lite: 'Lite', pro: 'Pro', ultra: 'Ultra', custom: 'Custom' };

/** The model and effort a preset means here: its one model when offered, else nothing. */
export function presetChoice(p: Preset, list: string[]) {
  const name = list.find((n) => claudeInfo(n)?.key === p.model);
  return name ? { name, effort: p.effort } : null;
}

function storedMode(): string {
  let here = '';
  try {
    localStorage.removeItem(OLD_MODE_KEY);
    here = localStorage.getItem(MODE_KEY) || '';
  } catch {
    // no storage: the server's alone
  }
  const server = userPrefs.agent().mode || '';
  return userPrefs.agentFromServer() ? server : server || here;
}
function storeMode(mode: Mode) {
  userPrefs.setAgent({ mode });
  try {
    localStorage.setItem(MODE_KEY, mode);
  } catch {
    // no storage: the mode is worked out from the models each time
  }
}

/** What the mode needs of a chat. */
type ModeChat = Pick<AgentChat, 'models' | 'chatWorkflows' | 'effortOf'>;

/** The mode the chat is in: Custom when Custom was chosen (on the server, so in every browser, even with a preset's own
 * model and effort), else a preset while its model, effort and "agent selects" still hold, else Custom. A chat with
 * ticked image / video / audio models is Custom (its ticks are kept; it runs on the chat model chosen). */
export function modeOf(chat: ModeChat): Mode {
  if (storedMode() === 'custom' || chat.chatWorkflows.length) return 'custom';
  const current = chat.models.current || '';
  const found = PRESETS.find((p) => {
    const c = presetChoice(p, chat.models.list);
    return c && c.name === current && chat.effortOf(current) === c.effort;
  });
  return found?.id || 'custom';
}

/** Choosing a mode: its model and effort, and the agent choosing every other model again (the ticks are cleared). */
export function chooseMode(
  chat: Pick<AgentChat, 'models' | 'chatWorkflows' | 'setModel' | 'setEffort' | 'setPins'>,
  p: Preset,
) {
  const c = presetChoice(p, chat.models.list);
  if (!c) return false;
  chat.setModel(c.name);
  chat.setEffort(c.effort);
  if (chat.chatWorkflows.length) chat.setPins([]);
  storeMode(p.id);
  return true;
}
/** Custom chosen in the menu: kept on the server (and in this browser) until a mode is chosen. */
export const chooseCustom = () => storeMode('custom');

/** Arrow keys move between the menu's rows (and from the search field into them). */
function moveFocus(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return false;
  const root = e.currentTarget;
  const rows = [...root.querySelectorAll<HTMLElement>('[data-row]')].filter((r) => r.offsetParent !== null);
  if (!rows.length) return false;
  const at = rows.indexOf(document.activeElement as HTMLElement);
  const next =
    e.key === 'ArrowDown' ? rows[Math.min(rows.length - 1, at + 1)] : at <= 0 ? null : rows[Math.max(0, at - 1)];
  e.preventDefault();
  if (next) next.focus();
  else root.querySelector<HTMLInputElement>('input[type=search]')?.focus();
  return true;
}

function SearchBox({ value, set, label }: { value: string; set: (v: string) => void; label: string }) {
  return (
    <label className={s['pick-search']}>
      <Icon name="search" />
      <input
        type="search"
        autoFocus
        placeholder={`Search ${label} models`}
        aria-label={`Search ${label} models`}
        value={value}
        onChange={(e) => set(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return;
          e.preventDefault();
          e.currentTarget.closest(`.${s['model-pop']}`)?.querySelector<HTMLElement>('[data-row]')?.click();
        }}
      />
    </label>
  );
}

function Footer({ enter, effort, tabs }: { enter: string; effort?: boolean; tabs?: boolean }) {
  return (
    <div className={s['pick-foot']} aria-hidden>
      <span>
        <kbd>↑↓</kbd> move
      </span>
      <span>
        <kbd>↵</kbd> {enter}
      </span>
      {effort && (
        <span>
          <kbd>→</kbd> effort
        </span>
      )}
      {tabs && (
        <span>
          <kbd>⇥</kbd> tabs
        </span>
      )}
    </div>
  );
}

type Card = { name: string; top: number; side: boolean };

/** On opening, the highlighted row (data-current) is scrolled into the menu's view when it is below (or above) it. Only
 * the menu's own scrolling boxes move, never the page behind it, and the focus stays where it is (the search field). */
function useRevealCurrent() {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const row = ref.current?.querySelector<HTMLElement>('[data-current]');
    if (row) revealInMenu(row);
  }, []);
  return ref;
}
export function revealInMenu(row: HTMLElement, margin = 8) {
  const menu = row.closest<HTMLElement>('[role=menu]');
  for (let box = row.parentElement; box; box = box.parentElement) {
    const y = getComputedStyle(box).overflowY;
    if ((y === 'auto' || y === 'scroll') && box.scrollHeight > box.clientHeight + 1) {
      const at = row.getBoundingClientRect();
      const frame = box.getBoundingClientRect();
      // clear of what stays at the box's bottom (the "Let the agent choose every model" button), as its scroll-padding says
      const below = margin + (parseFloat(getComputedStyle(box).scrollPaddingBottom) || 0);
      if (at.bottom > frame.bottom - below) box.scrollTop += at.bottom - frame.bottom + below;
      else if (at.top < frame.top + margin) box.scrollTop -= frame.top + margin - at.top;
    }
    if (box === menu) break;
  }
}

/** Where a row's card goes: beside the menu on its left when there is room, else under the row. */
function cardAt(name: string, row: HTMLElement): Card | null {
  const box = row.closest(`.${s['model-pop']}`) as HTMLElement | null;
  if (!box) return null;
  const at = row.getBoundingClientRect();
  const frame = box.getBoundingClientRect();
  return { name, top: at.top - frame.top, side: frame.left > 280 };
}

/** A card beside the menu: the row's name, what it is for, a few facts, and (a Claude model) its effort buttons. */
function InfoCard({
  card,
  tile,
  title,
  about,
  facts,
  children,
}: {
  card: Card;
  tile: ReactNode;
  title: ReactNode;
  about: string;
  facts: [string, string][];
  children?: ReactNode;
}) {
  const node = useRef<HTMLDivElement>(null);
  // level with its row, but never off the bottom (or top) of the window
  useLayoutEffect(() => {
    const el = node.current;
    if (!el || !card.side) return;
    el.style.top = card.top + 'px';
    const r = el.getBoundingClientRect();
    const over = r.bottom - (window.innerHeight - 8);
    if (over > 0) el.style.top = card.top - Math.min(over, r.top - 8) + 'px';
  }, [card]);
  return (
    <div ref={node} className={cx(s['model-card'], card.side && s.side)} role="group">
      <div className={s['card-head']}>
        {tile}
        <b>{title}</b>
      </div>
      {about && <p className={s['card-about']}>{about}</p>}
      {facts.map(([k, v]) => (
        <div key={k} className={s['card-fact']}>
          <span>{k}</span>
          <b>{v}</b>
        </div>
      ))}
      {children}
    </div>
  );
}

/** What the Chat tab needs of a chat: an agent's, or Scene Director's own choice (Director.tsx). */
export type ChatModels = Pick<AgentChat, 'models' | 'effortsOf' | 'effortOf' | 'setModel' | 'setEffort' | 'priceText'>;

/** The Chat tab: "Agent selects" (Pro: Opus 5.5 at medium effort, said under its name), then every model in one list,
 * by its maker (Claude, OpenAI). The row of the model in use is highlighted with its tick and its effort ("· Medium"), and scrolled into view on
 * opening. Hovering a row (or the › on it) shows its card with its effort levels; → and ← change the effort of the
 * focused row. */
export function ChatPane({ chat, close, search = '' }: { chat: ChatModels; close: () => void; search?: string }) {
  const { models } = chat;
  // the choice as made in this menu: a chat object handed to a popover is not drawn again when the chat changes
  const [current, setCurrent] = useState(models.current);
  const [efforts, setEfforts] = useState<Record<string, string>>({});
  const [card, setCard] = useState<Card | null>(null);
  const effortFor = (name: string) => efforts[name] ?? chat.effortOf(name);
  const choose = (name: string, level?: string) => {
    if (name !== current) chat.setModel(name);
    if (level) {
      chat.setEffort(level);
      setEfforts((was) => ({ ...was, [name]: level }));
    }
    setCurrent(name);
  };
  // "Agent selects" means Pro (by its id: Lite is first in the list). It sets Pro's model and effort, but the highlight and
  // the tick always go to the row of the model in use, whichever way it was chosen: one row, never a hidden choice.
  const auto = presetChoice(PRO, models.list);
  const effortWord = (name: string) => {
    const level = effortFor(name);
    return level ? EFFORT_SHORT[level] || level : '';
  };
  const list = useRevealCurrent();
  const words = search.trim().toLowerCase();
  const shown = models.list.filter(
    (n) => !words || `${claudeLabel(n)} ${claudeInfo(n)?.about || ''} ${n}`.toLowerCase().includes(words),
  );
  // one list, by maker: Claude's models (the featured ones first), then ChatGPT's under OpenAI
  const makers: [string, string[]][] = [
    ['Claude', shown.filter((n) => !n.startsWith('chatgpt/')).sort((a, b) => Number(isFeatured(b)) - Number(isFeatured(a)))],
    ['OpenAI', shown.filter((n) => n.startsWith('chatgpt/'))],
  ];
  const step = (name: string, by: number) => {
    const { levels } = chat.effortsOf(name);
    if (!levels.length) return;
    const at = levels.indexOf(effortFor(name));
    choose(name, levels[Math.max(0, Math.min(levels.length - 1, (at < 0 ? 0 : at) + by))]);
  };
  const cardOf = (name: string) => {
    const info = claudeInfo(name);
    const own = models.details?.[name]; // a ChatGPT model's words and context window
    const { levels } = chat.effortsOf(name);
    const now = effortFor(name);
    return (
      <InfoCard
        card={card!}
        tile={<ModelLogo name={name.startsWith('chatgpt/') ? 'chatgpt' : 'claude'} />}
        title={
          info ? (
            <>
              {info.family} <span className={s['pick-ver']}>{info.version}</span>
            </>
          ) : (
            models.shown(name)
          )
        }
        about={info?.about || own?.about || ''}
        facts={info ? [['Context', info.context]] : own?.context ? [['Context', own.context]] : []}
      >
        {levels.length > 0 && (
          <>
            <div className={s['card-label']}>Effort</div>
            <Segmented
              className={s['effort-seg']}
              radio={`Effort for ${claudeLabel(name)}`}
              choices={levels.map((level) => ({
                id: level,
                label: EFFORT_SHORT[level] || level,
                hint: EFFORT_NAMES[level] || level,
              }))}
              current={now}
              onPick={(level) => choose(name, level)}
            />
          </>
        )}
      </InfoCard>
    );
  };
  const row = (name: string) => {
    const info = claudeInfo(name);
    const on = name === current;
    const level = on ? effortWord(name) : '';
    const hasLevels = chat.effortsOf(name).levels.length > 0;
    const show = (el: HTMLElement) => setCard((was) => (was?.name === name && !was.side ? was : cardAt(name, el)));
    return (
      <div key={name}>
        <div className={cx(s['chat-row'], on && s.current)} data-current={on || undefined}>
          <button
            type="button"
            data-row
            className={cx(pop['pop-item'], s['pick-row'])}
            role="menuitemradio"
            aria-checked={on}
            title={`${info ? claudeLabel(name) : models.shown(name)} · ${chat.priceText(name)}`}
            onMouseEnter={(e) => {
              const c = cardAt(name, e.currentTarget.parentElement as HTMLElement);
              if (c?.side) setCard(c);
            }}
            onFocus={(e) => {
              const c = cardAt(name, e.currentTarget.parentElement as HTMLElement);
              if (c?.side) setCard(c);
            }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                e.preventDefault();
                e.stopPropagation();
                show(e.currentTarget.parentElement as HTMLElement);
                step(name, e.key === 'ArrowRight' ? 1 : -1);
              }
            }}
            onClick={() => {
              chat.setModel(name);
              close();
            }}
          >
            <span className={s['pick-tile']} aria-hidden>
              <ModelLogo name={name.startsWith('chatgpt/') ? 'chatgpt' : 'claude'} />
            </span>
            <span className={s['pick-name']}>
              <b>{info ? info.family : models.shown(name)}</b>
              {info && <span className={s['pick-ver']}>{info.version}</span>}
              {level && <span className={s['pick-effort']}>· {level}</span>}
              {isNewModel(name) && <span className={cx(s['pin-badge'], s['badge-new'])}>NEW</span>}
            </span>
            {on && <Icon name="check" />}
          </button>
          {hasLevels && (
            <button
              type="button"
              tabIndex={-1}
              className={cx('icon-btn', s['chat-more'])}
              aria-label={`Effort for ${claudeLabel(name)}`}
              aria-expanded={card?.name === name}
              onClick={(e) =>
                card?.name === name && !card.side ? setCard(null) : show(e.currentTarget.parentElement as HTMLElement)
              }
            >
              <Icon name="right" />
            </button>
          )}
        </div>
        {card?.name === name && !card.side && cardOf(name)}
      </div>
    );
  };
  return (
    <div ref={list} className={s['pin-list']} onScroll={() => setCard(null)}>
      {auto && !words && (
        <button
          type="button"
          data-row
          className={cx(pop['pop-item'], s['pick-row'], s['pick-auto'])}
          role="menuitemradio"
          aria-checked={false}
          title={`${claudeLabel(auto.name)} at ${EFFORT_NAMES[auto.effort] || auto.effort} effort, the studio's default`}
          onMouseEnter={() => setCard(null)}
          onClick={() => {
            choose(auto.name, auto.effort);
            close();
          }}
        >
          <span className={s['pick-tile']} aria-hidden>
            <Icon name="gem" />
          </span>
          <span className={s['pick-name']}>
            <b>Agent selects</b>
            <span className={s['pick-effort']}>
              {claudeLabel(auto.name)} · {EFFORT_SHORT[auto.effort] || auto.effort}
            </span>
          </span>
        </button>
      )}
      {makers.map(
        ([maker, names]) =>
          names.length > 0 && (
            <Fragment key={maker}>
              <div className={s['pick-section']}>{maker}</div>
              {names.map(row)}
            </Fragment>
          ),
      )}
      {!shown.length && <p className={s['pin-empty']}>No model matches “{search}”.</p>}
      {card?.side && cardOf(card.name)}
    </div>
  );
}

/** The Chat tab on its own, with its search field and key hints (Scene Director's model button). */
export function ChatMenu({ chat, close }: { chat: ChatModels; close: () => void }) {
  const [search, setSearch] = useState('');
  return (
    <div className={s['pick-body']} onKeyDown={(e) => void moveFocus(e)}>
      <SearchBox value={search} set={setSearch} label="chat" />
      <ChatPane chat={chat} close={close} search={search} />
      <Footer enter="select" effort />
    </div>
  );
}

/** An Image / Video / Audio tab: "Agent selects" first, then ComfyUI's, Featured and all models: one choice (radio
 * rows, Task 33). Choosing another replaces the one chosen; choosing it again goes back to "Agent selects". Choosing
 * keeps the menu open; the chat keeps the pins (chat.setPins). `pins` is one per kind already (onePerKind). */
function KindPane({
  tab,
  pins,
  keep,
  close,
  search,
}: {
  tab: PinTab;
  pins: string[];
  keep: (next: string[]) => void;
  close: () => void;
  search: string;
}) {
  const [card, setCard] = useState<Card | null>(null);
  const words = search.trim().toLowerCase();
  const chosen = pins.filter((p) => kindOfPin(p) === tab.kind);
  const models = tab.models.filter((m) => !words || `${m.title} ${m.about}`.toLowerCase().includes(words));
  const comfy = models.filter((m) => m.comfyui && !m.locked);
  const others = models.filter((m) => !m.comfyui && !m.locked);
  const locked = models.filter((m) => m.locked); // Task 34: last, gray, a lock; choosing one opens its pop-up
  const featured = others.filter((m) => m.featured);
  const rest = others.filter((m) => !m.featured);
  const icon = (PIN_KINDS.find((k) => k.id === tab.kind)?.icon || 'gem') as IconName;
  const byValue = new Map(tab.models.map((m) => [m.value, m]));
  const list = useRevealCurrent();
  const row = (e: PinEntry) => {
    const on = !e.locked && pins.includes(e.value);
    return (
      <button
        key={e.value}
        type="button"
        data-row
        data-locked={e.locked || undefined}
        className={cx(pop['pop-item'], s['pick-row'], on && s.picked, e.locked && s['pick-locked'])}
        role="menuitemradio"
        aria-checked={on}
        title={e.locked ? 'Needs purchased credits' : undefined}
        data-current={on || undefined}
        onMouseEnter={(ev) => {
          const c = cardAt(e.value, ev.currentTarget);
          setCard(c?.side ? c : null);
        }}
        onFocus={(ev) => {
          const c = cardAt(e.value, ev.currentTarget);
          setCard(c?.side ? c : null);
        }}
        onClick={() => {
          if (!e.locked) return keep(choosePin(pins, e.value)); // one a tab (Task 33)
          close(); // the menu goes; the pop-up says why it can't be chosen (Task 34)
          void openLocked(e.title, tab.purchase);
        }}
      >
        <span className={s['pick-tile']} aria-hidden>
          <ModelLogo name={e.title} fallback={icon} />
        </span>
        <span className={s['pick-name']}>
          <b>{splitVersion(e.title)[0]}</b>
          {splitVersion(e.title)[1] && <span className={s['pick-ver']}>{splitVersion(e.title)[1]}</span>}
          {e.isNew && <span className={cx(s['pin-badge'], s['badge-new'])}>NEW</span>}
        </span>
        {e.locked ? <Icon name="lock" className={s['pick-lock']} /> : on && <Icon name="check" />}
      </button>
    );
  };
  const shownCard = card && byValue.get(card.name);
  return (
    <>
      <div ref={list} className={s['pin-list']} onScroll={() => setCard(null)}>
        {!words && (
          <button
            type="button"
            data-row
            className={cx(pop['pop-item'], s['pick-row'], s['pick-auto'], !chosen.length && s.picked)}
            role="menuitemradio"
            aria-checked={!chosen.length}
            title={`The agent picks the ${tab.label.toLowerCase()} model for each step`}
            onMouseEnter={() => setCard(null)}
            onClick={() => keep(clearKind(pins, tab.kind))}
          >
            <span className={s['pick-tile']} aria-hidden>
              <Icon name="gem" />
            </span>
            <span className={s['pick-name']}>
              <b>Agent selects</b>
            </span>
            {!chosen.length && <Icon name="check" />}
          </button>
        )}
        {comfy.length > 0 && <div className={s['pick-section']}>ComfyUI</div>}
        {comfy.map(row)}
        {featured.length > 0 && <div className={s['pick-section']}>Featured</div>}
        {featured.map(row)}
        {rest.length > 0 && <div className={s['pick-section']}>All models</div>}
        {rest.map(row)}
        {locked.length > 0 && (
          <div className={s['pick-section']} data-testid="pick-locked">
            {comfy.length + others.length ? 'Need purchased credits' : tab.need || 'These need purchased credits.'}
          </div>
        )}
        {locked.map(row)}
        {!models.length && (
          <p className={s['pin-empty']}>
            {words
              ? `No model matches “${search}”.`
              : `No ${tab.label.toLowerCase()} model yet. They show here once ComfyUI on Zoro is connected.`}
          </p>
        )}
        {shownCard && card && (
          <InfoCard
            card={card}
            tile={<ModelLogo name={shownCard.title} fallback={icon} />}
            title={
              <>
                {splitVersion(shownCard.title)[0]}{' '}
                <span className={s['pick-ver']}>{splitVersion(shownCard.title)[1]}</span>
              </>
            }
            about={shownCard.about}
            facts={
              [
                shownCard.resolution && ['Max resolution', shownCard.resolution],
                shownCard.lengths && ['Length', shownCard.lengths],
                shownCard.sound && ['Audio', 'Native audio'],
                shownCard.comfyui && ['Runs on', 'ComfyUI'],
              ].filter(Boolean) as [string, string][]
            }
          />
        )}
      </div>
      {pins.length > 0 && (
        <button
          type="button"
          className={cx(pop['pop-item'], s['pin-clear'])}
          onClick={() => {
            keep([]);
            close();
          }}
        >
          <Icon name="skip" />
          <span>
            <b>Let the agent choose every model</b>
          </span>
        </button>
      )}
    </>
  );
}

/** The Custom section: a Chat tab for the agent's own model and effort, then a tab for each kind it makes, each with a
 * search field. Tab moves between the tabs. */
function ModelMenu({
  chat,
  tabs,
  close,
  onPins,
}: {
  chat: AgentChat;
  tabs: PinTab[];
  close: () => void;
  onPins: (next: string[]) => void;
}) {
  // a chat from before Task 33 may hold several of one kind: the last chosen of each is shown, and the saved chat is
  // left as it is until the person changes something here
  const [pins, setPinsHere] = useState(() => onePerKind(chat.chatWorkflows));
  const [kind, setKind] = useState('chat');
  const [search, setSearch] = useState('');
  const keep = (next: string[]) => {
    setPinsHere(next);
    chat.setPins(next);
    onPins(next);
  };
  const tab = tabs.find((t) => t.kind === kind);
  const all = [{ kind: 'chat', label: 'Chat', icon: 'chat' }, ...tabs];
  const go = (next: string) => {
    setKind(next);
    setSearch('');
  };
  return (
    <div
      className={s['pick-body']}
      onKeyDown={(e) => {
        if (moveFocus(e)) return;
        if (e.key === 'Tab' && all.length > 1) {
          e.preventDefault();
          const at = all.findIndex((t) => t.kind === (tab?.kind || 'chat'));
          go(all[(at + (e.shiftKey ? all.length - 1 : 1)) % all.length].kind);
          e.currentTarget.querySelector<HTMLInputElement>('input[type=search]')?.focus();
        }
      }}
    >
      <div className={s['pick-tabs']} role="tablist" aria-label="Kind">
        {all.map((t) => {
          const picked = pins.find((p) => kindOfPin(p) === t.kind);
          const pickedName = picked
            ? tabs.find((k) => k.kind === t.kind)?.models.find((m) => m.value === picked)?.title
            : '';
          const on = t.kind === (tab?.kind || 'chat');
          return (
            <button
              key={t.kind}
              type="button"
              role="tab"
              tabIndex={-1}
              aria-selected={on}
              aria-label={picked ? `${t.label}, ${pickedName || 'a model'} chosen` : undefined}
              title={picked ? `${pickedName || 'A model'} chosen` : undefined}
              className={cx(s['pick-tab'], on && s.on)}
              onClick={() => go(t.kind)}
            >
              <Icon name={t.icon as IconName} />
              {t.label}
              {picked && <span className={s['pin-dot']} aria-hidden data-testid="pin-dot" />}
            </button>
          );
        })}
      </div>
      <SearchBox value={search} set={setSearch} label={(tab?.label || 'Chat').toLowerCase()} />
      {tab ? (
        <KindPane key={tab.kind} tab={tab} pins={pins} keep={keep} close={close} search={search} />
      ) : (
        <ChatPane chat={chat} close={close} search={search} />
      )}
      <Footer enter="select" effort={!tab} tabs={all.length > 1} />
    </div>
  );
}

/** The menu of the mode button: the agent modes, Custom opening the model tabs under it. */
function ModeMenu({ chat, tabs, close }: { chat: AgentChat; tabs: PinTab[]; close: () => void }) {
  const [mode, setMode] = useState<Mode>(() => modeOf(chat));
  const [open, setOpen] = useState(mode === 'custom');
  const pick = (p: Preset) => {
    if (chooseMode(chat, p)) close();
  };
  const radio = (id: Mode) => <i className={cx(s['pin-radio'], mode === id && s.on)} aria-hidden />;
  return (
    <div className={s['mode-scroll']}>
      <div className={s['pick-section']}>Agent modes</div>
      {PRESETS.filter((p) => presetChoice(p, chat.models.list)).map((p) => (
        <button
          key={p.id}
          type="button"
          className={cx(pop['pop-item'], s['mode-row'])}
          role="menuitemradio"
          aria-checked={mode === p.id}
          onClick={() => pick(p)}
        >
          {radio(p.id)}
          <span className={s['pin-text']}>
            <b>{p.label}</b>
            <span className={s['pin-about']}>{p.about}</span>
          </span>
        </button>
      ))}
      <div className={cx(s['mode-custom'], open && s.open)}>
        <button
          type="button"
          className={cx(pop['pop-item'], s['mode-row'])}
          role="menuitemradio"
          aria-checked={mode === 'custom'}
          aria-expanded={open}
          onClick={() => {
            chooseCustom();
            setMode('custom');
            setOpen((was) => !was);
          }}
        >
          {radio('custom')}
          <span className={s['pin-text']}>
            <b>Custom</b>
            <span className={s['pin-about']}>Select chat, image, video and audio models for your use case.</span>
          </span>
          <Icon name="down" className={cx(s['mode-chev'], open && s.open)} />
        </button>
        {open && (
          <ModelMenu
            chat={chat}
            tabs={tabs}
            close={close}
            onPins={() => {
              chooseCustom();
              setMode('custom');
            }}
          />
        )}
      </div>
      <AccountSection chat={chat} close={close} />
    </div>
  );
}

/** The Claude accounts this chat may run on, shown only to a person with more than one. Switching carries the whole
 * conversation to the new account: its next message can use more tokens. */
function AccountSection({ chat, close }: { chat: AgentChat; close: () => void }) {
  if (chat.accounts.length < 2) return null;
  const shown = chat.accountShown;
  return (
    <div data-testid="agent-accounts">
      <div className={s['pick-section']}>Account for this chat</div>
      {chat.accounts.map((a) => (
        <button
          key={a.id}
          type="button"
          className={cx(pop['pop-item'], s['mode-row'])}
          role="menuitemradio"
          aria-checked={shown?.id === a.id}
          onClick={() => {
            chat.pickAccount(a.id);
            close();
          }}
        >
          <i className={cx(s['pin-radio'], shown?.id === a.id && s.on)} aria-hidden />
          <span className={s['pin-text']}>
            <b>{a.label}</b>
            <span className={s['pin-about']}>
              {a.kind === 'subscription' ? 'Your Claude subscription' : 'Anthropic API key'}
            </span>
          </span>
        </button>
      ))}
      {chat.accountPick != null ? (
        <p className={s['pin-about']} style={{ padding: '4px 10px 8px' }} data-testid="agent-account-note">
          Your next message goes to {shown?.label}. It carries the whole conversation, so it can use more tokens.
        </p>
      ) : null}
    </div>
  );
}

/** The mode button under the message box: Lite, Pro, Ultra or Custom; its menu sets the agent's models. */
export function ModelPicker({ chat }: { chat: AgentChat }) {
  const button = useRef<HTMLButtonElement>(null);
  const { models } = chat;
  const effort = chat.effortOf(models.current);
  // the kinds chosen for this chat (one model each, Task 33), named on the button's label in place of a count
  const pinnedKinds = PIN_KINDS.filter((k) => chat.chatWorkflows.some((p) => kindOfPin(p) === k.id)).map((k) =>
    k.label.toLowerCase(),
  );
  useUserPrefs(); // drawn again when the mode kept on the server changes (Custom chosen in the menu)
  const mode = modeOf(chat);
  const session = chat.env.session;
  useEffect(() => {
    void chat.loadAccount(); // the chat's Claude account, for the line under the button
  }, [chat, session]);
  useEffect(() => {
    // "Choose another model", under a message whose account ran out, opens this menu
    chat.setModelOpener(() => button.current?.click());
    return () => chat.setModelOpener(null);
  }, [chat]);
  const account = chat.accounts.length > 1 ? chat.accountShown : null;
  const open = async () => {
    let tabs: PinTab[] = [];
    try {
      const list = await loadCatalog(chat.env.project() || null);
      tabs = pinTabs(list.workflows, list.models); // Task 34: with the locked models' words
    } catch {
      // no catalog: the Chat tab alone
    }
    // a pin to a model no longer offered (a retired workflow) is dropped: that kind goes back to "Agent selects"
    const live = livePins(chat.chatWorkflows, tabs);
    if (live.length !== chat.chatWorkflows.length) chat.setPins(live);
    if (!button.current) return;
    // centred over the message box, not pinned to the button at the right edge of the agent panel
    popover(
      button.current,
      (close) => <ModeMenu chat={chat} tabs={tabs} close={close} />,
      cx(s['pin-pop'], s['model-pop']),
      { around: button.current.closest<HTMLElement>(`.${s['agent-composer']}`) },
    );
  };
  const label =
    `${MODE_NAMES[mode]} mode: ${models.shown(models.current || '')}` +
    (effort ? `, effort ${EFFORT_NAMES[effort] || effort}` : '') +
    (pinnedKinds.length
      ? `, ${pinnedKinds.join(' and ')} model chosen for this chat`
      : ', the agent chooses the rest') +
    (account ? `, on ${account.label}` : '');
  return (
    <button
      ref={button}
      type="button"
      className={cx(s['agent-model-btn'], !models.list.length && 'hidden')}
      aria-haspopup="menu"
      title={label}
      aria-label={label}
      onClick={() => void open()}
    >
      <span className={s['agent-model-name']}>
        {MODE_NAMES[mode]}
        {account ? (
          <span className={s['agent-model-account']} data-testid="agent-account-line">
            Claude · {account.label}
          </span>
        ) : null}
      </span>
      {pinnedKinds.length > 0 && <span className={s['pin-dot']} aria-hidden data-testid="pin-dot" />}
      <Icon name="down" />
    </button>
  );
}

export function PermissionPicker({ chat }: { chat: AgentChat }) {
  const button = useRef<HTMLButtonElement>(null);
  const now = chat.permission();
  const open = () => {
    if (!button.current) return;
    popover(
      button.current,
      (close) => (
        <>
          <div className={pop['pop-title']}>Generation permission</div>
          {PERMISSIONS.map((p) => (
            <button
              key={p.id}
              type="button"
              className={pop['pop-item']}
              role="menuitemradio"
              aria-checked={p.id === now.id}
              onClick={() => {
                chat.setPermission(p.id);
                close();
              }}
            >
              <Icon name={p.icon} />
              <span>
                <b>{p.label}</b>
                <span className="muted small">{p.about}</span>
              </span>
              {p.id === now.id ? <Icon name="check" /> : <span />}
            </button>
          ))}
        </>
      ),
      pop['pop-perm'],
    );
  };
  return (
    <button
      ref={button}
      type="button"
      className="icon-btn medium"
      aria-haspopup="menu"
      title={'Generation permission: ' + now.label}
      aria-label={'Generation permission: ' + now.label}
      onClick={open}
    >
      <Icon name={now.icon} />
    </button>
  );
}

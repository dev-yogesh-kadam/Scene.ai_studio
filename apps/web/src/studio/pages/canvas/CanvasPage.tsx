// The Canvas page: every finished item as a frame on an endless board, each row a shot, and the panel on the right
// that makes new work (Quick actions, the Agent, NeuralCore). The canvas shows one project, the one
// its address names; its name is shown and opens the project's page. Keys (keys.tsx, the sheet "?" opens): V the arrow
// (Move, what the canvas opens on), H the hand (Pan), Space held pans until it is let go, 1 fits everything, 0 is 100%,
// Enter opens the selected frame, Delete deletes it (asking first), D downloads, Escape lets go, the arrow keys move the
// selected frames (in a shot along it and into the next; free frames, texts and strokes by 8 units, with Shift by 1),
// Ctrl or ⌘ + J the panel; B the brush, T a text, Ctrl or ⌘ + D a copy of the selected texts and strokes, Ctrl or ⌘ +
// Z undo, with Shift (or Ctrl + Y) redo. Frames moved freely, texts and strokes are kept beside the layout
// (useCanvasMarks); undo is this window's own changes to them (history.ts), never a library item.

import { useCanvasPayer } from '../../features/credits/credits';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchAhead } from '../../../common/media/wholeItem';
import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from 'react';
import { useNavigate } from 'react-router';
import { OlderNotice, openQuick } from '../../orgDialogs';
import { useCurrentOrg, visitingRef } from '../../orgs';
import { listProjects } from '@scene/shared/api/projects';
import { cx } from '../../../common/cx';
import { tabTitle } from '../../../common/format';
import type { Item } from '../../../common/media/item';
import { QuickActions } from '../../features/quick-actions/QuickActions';
import { KitPanel } from '../../features/kit/KitPanel';
import type { AgentHandle } from '../../features/agent/AgentTabs';
import type { FocusHow } from '../../features/agent/chat';
import { GONE, openLarge } from '../../../common/media/openLarge';
import { whereItIs } from './whereItIs';
import { Panel, usePanel } from '../../features/panel/Panel';
import { guideAsk } from '../guide/examples';
import { placePath, usePlaceId } from '../../place';
import { shareLink } from '../../links';
import { sayPage } from '../../live';
import { agentModule } from '../../routes';
import { nudge } from './arrange';
import { useOpenTiming } from './openTiming';
import { Board } from './Board';
import { Camera } from './camera';
import { rowName, shotNumber, type Key } from './geometry';
import type { Places } from './Board';
import { freeKey, stackFree, topZ, withFree, type Free } from './marks';
import { BrushBar } from './InkLayer';
import {
  COLORS,
  WIDTHS,
  inkId,
  inkKey,
  isInk,
  moved,
  newId,
  readInks,
  fitInk,
  inkBox,
  type InkMark,
  type TextMark,
} from './ink';
import { marksRevKey, useCanvasMarks, useForgetGone } from './useCanvasMarks';
import { TINY, boardMoved, setHoverGate, stopAll, stopHovered } from './hover';
import { useUserPrefs } from '../../userPrefs';
import { Lost, Minimap } from './Overlay';
import { Selection } from './Selection';
import { Shelf } from './Shelf';
import { ToolNote, Tools, TopActions, ZoomBar } from './Toolbar';
import { openBugReport } from '../../features/bug-report/openBugReport';
import { openVersions } from './openVersions';
import { openVideoShare } from '../../features/share/openVideoShare';
import { useUser } from '../../session';
import { prefs } from '../../../common/prefs';
import { useCanvasActions, useNote } from './useCanvasActions';
import { canvasKeys, canvasRevKey, useCanvasLayout } from './useCanvasLayout';
import type { ReliableSaver } from './reliableSave';
import { SaveState } from './SaveState';
import { removeItems } from './keys';
import { dimmedBy, setStates, type Filter, type State } from '../../../common/media/approval';
import { openCompare } from '../../../common/media/openCompare';
import { shortcutSheet } from '../../features/shortcuts/shortcutSheet';
import { CanvasTip } from './Tip';
import { inDialogOrMenu, pressable, toolKey, type Tool } from './tools';
import s from './Board.module.css';

// The agent is a file of its own (routes.tsx asks for it with the canvas's); what is put in its message before it is
// there waits for it.
const AgentTabs = lazy(() => agentModule().then((found) => ({ default: found.AgentTabs })));

/** The items looked up by id, and the newest library id of each numbered shot (worked out the first time it is asked,
 *  once for these items). */
function lookupOf(items: Item[], byId: Map<number, Item>) {
  let newest: Map<number, number> | null = null;
  /** The newest library id of the numbered shot a free key's item is a take of (0: not a numbered take). */
  const newestOfShot = (key: string) => {
    const n = /^\d+$/.test(key) ? shotNumber(byId.get(Number(key))?.settings) : null;
    if (!n) return 0;
    if (!newest) {
      newest = new Map();
      for (const item of items) {
        const shot = shotNumber(item.settings);
        if (shot) newest.set(shot, Math.max(newest.get(shot) ?? -Infinity, item.id));
      }
    }
    return newest.get(n)!;
  };
  let order: Map<number, number> | null = null;
  /** The selected items, in the library's order (as a pass over every item gave them): looked up by id. */
  const chosen = (selected: Set<Key>) => {
    const list: Item[] = [];
    for (const key of selected) {
      const item = typeof key === 'number' ? byId.get(key) : undefined;
      if (item) list.push(item);
    }
    if (list.length < 2) return list;
    if (!order) {
      order = new Map();
      for (const id of byId.keys()) order.set(id, order.size);
    }
    return list.sort((a, b) => order!.get(a.id)! - order!.get(b.id)!);
  };
  return { byId, newestOfShot, chosen };
}

/** How long a frame stays selected before its whole item is asked for ahead (a pass of clicks asks for nothing). */
const AHEAD_MS = 400;

const moveInk = moved;

/** A new text where Text was clicked, in the studio's own font, white on a dark canvas and black on a light one. */
function freshText(x: number, y: number): TextMark {
  const theme = document.documentElement.dataset.theme;
  const dark = theme === 'dark' || (!theme && matchMedia('(prefers-color-scheme: dark)').matches);
  return {
    type: 'text',
    x: Math.round(x),
    y: Math.round(y - 24),
    w: 0,
    text: '',
    size: 40,
    font: 'archivo',
    color: dark ? '#ffffff' : '#000000',
    z: 0,
    at: Date.now() / 1000,
  };
}

/** A menu or a small dialog of its own is open over the canvas (other than the Library): Esc is its. */
const popover = () =>
  [...document.querySelectorAll('[role="menu"], [role="dialog"]:not([aria-label="Library"])')].some(
    (el) => el.getClientRects().length > 0,
  );

const typing = (target: EventTarget | null) =>
  target instanceof Element && !!target.closest('input, textarea, select, dialog, [contenteditable]');

export default function CanvasPage() {
  const project = usePlaceId();
  const me = useUser();
  const viewing = !!me.viewing; // an admin's read-only view: nothing can be sent
  const publicUrl = me.public_url;
  const client = useQueryClient();
  const [camera] = useState(() => new Camera());
  const root = useRef<HTMLDivElement>(null);
  const agent = useRef<AgentHandle | null>(null);
  const waiting = useRef<Item[]>([]); // for the agent's message, until the agent is there
  const waitingText = useRef(''); // the words for the agent's message box, until the agent is there
  const agentHandle = useCallback((handle: AgentHandle | null) => {
    agent.current = handle;
    if (!handle || (!waiting.current.length && !waitingText.current)) return;
    for (const item of waiting.current) handle.attach(item);
    if (waitingText.current) handle.setText(waitingText.current);
    waiting.current = [];
    waitingText.current = '';
    handle.focus();
  }, []);
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: () => listProjects(visitingRef()).then((found) => found.projects),
  });
  const here = projects.data?.find((p) => p.id === project) ?? null;
  // the project a module is in (its people are the project's)
  const top = here?.parent_id ? (projects.data?.find((p) => p.id === here.parent_id) ?? null) : here;
  // A viewer's canvas is to look at: pan, zoom, play and download; nothing is made, moved or saved there. Their role is
  // the projects list's, which the live connection keeps current, so a change of role is followed at once.
  const viewOnly = top?.role === 'viewer';
  // Nothing is made in an older project (no organization) or outside a project: Quick actions and the Agent say where
  // work goes instead (the server refuses it there too: sharing.OLDER, NO_PROJECT)
  const elsewhere = !project || !!top?.older;
  // the top bar's balance is the one of the organization that pays here (the project decides; '' an older project)
  useCanvasPayer(top ? (top.org?.ref ?? '') : undefined);
  const [dragging, setDragging] = useState(false);
  // changes kept in this browser and put back as the canvas opened (canvasCopy.ts): said once, for both boards
  const sayRef = useRef<(text: string, error?: boolean) => void>(() => {});
  const putBackSaid = useCallback(() => sayRef.current('Your last canvas changes were put back.'), []);
  const saved = useCanvasMarks(project, {
    readOnly: viewOnly || viewing,
    hold: dragging,
    user: me.id,
    onPutBack: putBackSaid,
  });
  const { arranged, items, byId, entries, change, error, saver } = useCanvasLayout(project, {
    readOnly: viewOnly || viewing,
    hold: dragging,
    free: saved.marks?.free ?? null,
    user: me.id,
    onPutBack: putBackSaid,
  });
  const { update, step, quietly } = saved;
  useOpenTiming(arranged ? arranged.spots.size : null); // canvas_open (Task 45): opened to its first frames drawn
  const ink = useMemo(() => readInks(saved.marks?.items ?? {}), [saved.marks]);
  // what is on the canvas: a free place of something that is gone goes too
  const on = useMemo(() => {
    if (!arranged) return null;
    const stacks = new Set<string>();
    for (const spot of arranged.spots.values()) if (spot.stack && !spot.spread) stacks.add(spot.stack.key);
    return { items: items.map((i) => i.id), files: entries.map((e) => e.id), stacks };
  }, [arranged, items, entries]);
  useForgetGone(project, on, saved.marks, quietly); // not undone: it follows what happened elsewhere
  const lookup = useMemo(() => lookupOf(items, byId), [items, byId]);
  const listed = useRef(lookup);
  useLayoutEffect(() => {
    listed.current = lookup;
  });
  /** Frames moved freely (a place each, the last moved on top) or put back (null). A numbered shot's take freed now
   *  notes the newest id of its shot: a take with a higher id is a later one, drawn beside it (free.ts). */
  const place = useCallback(
    (places: Places, inks: Record<string, InkMark> = {}, joined: string[] = []) => {
      // Frames dropped into a shot lose their free place, and that is not undone: undo never leaves a frame both in a
      // shot and free (the shot it joined is the layout's, which undo doesn't change).
      if (joined.length)
        quietly((marks) =>
          withFree(marks, Object.fromEntries(joined.filter((key) => key in marks.free).map((key) => [key, null]))),
        );
      return update((marks) => {
        const items = { ...marks.items, ...inks };
        let z = topZ(marks);
        const at = Date.now() / 1000;
        const patch: Record<string, Free | null> = {};
        for (const [key, spot] of Object.entries(places)) {
          if (!spot) {
            patch[key] = null;
            continue;
          }
          const was = marks.free[key];
          const after = was ? was.after : listed.current.newestOfShot(key);
          patch[key] = { x: spot.x, y: spot.y, z: z++, at: was?.at ?? at, ...(after ? { after } : {}) };
        }
        return withFree({ ...marks, items }, patch);
      });
    },
    [update, quietly],
  );
  /** Texts and strokes added (each new one on top), changed or taken away (null): one step to undo. */
  const inkEdit = useCallback(
    (patch: Record<string, InkMark | null>) =>
      update((marks) => {
        const items = { ...marks.items };
        let z = Math.max(0, ...Object.values(readInks(marks.items)).map((m) => m.z)) + 1;
        for (const [id, mark] of Object.entries(patch)) {
          if (!mark) delete items[id];
          else items[id] = fitInk(id in items ? mark : { ...mark, z: z++ });
        }
        return { ...marks, items };
      }, true), // saved at once: a stroke or a text is not lost to a tab closed right after
    [update],
  );
  const [mapOn, setMapOn] = useState(() => prefs.get('scene.canvas.map', '1') === '1');
  const toggleMap = useCallback(() => {
    setMapOn((was) => {
      prefs.set('scene.canvas.map', was ? '0' : '1');
      return !was;
    });
  }, []);
  const [selected, setSelected] = useState<Set<Key>>(() => new Set()); // items' ids, and 'kit:<id>' for NeuralCore files
  const [spotlight, setSpotlight] = useState({ id: 0, n: 0 });
  const [agentJobs, setAgentJobs] = useState<Set<string>>(() => new Set());
  const [full, setFull] = useState(false);
  const [resizing, setResizing] = useState(false);
  const [dropping, setDropping] = useState(false);
  const [library, setLibrary] = useState(false);
  // the Library's tab and search words: kept while the page is open, so it opens again as it was left
  const [shelf, setShelf] = useState({ kind: '', q: '' });
  /** The Library closes (a press on the canvas, or Esc). The focus inside it goes to the Library button after Esc, or
   *  away after a press, so V, H, B and T work at once. */
  const closeLibrary = useCallback((toButton: boolean) => {
    const panel = document.querySelector('[role="dialog"][aria-label="Library"]');
    const focused = document.activeElement;
    setLibrary(false);
    if (!panel || !(focused instanceof HTMLElement) || !panel.contains(focused)) return;
    const button = document.querySelector<HTMLElement>(
      '[role="toolbar"][aria-label="Canvas tools"] [aria-label="Library"]',
    );
    if (toButton && button) button.focus();
    else focused.blur();
  }, []);
  const [picking, setPicking] = useState<{ give: (item: Item) => void } | null>(null);
  // The tool: Move (the arrow) when the canvas opens, Pan (the hand) by H; Space held is Pan until it is let go, then
  // the tool before it is back. Let go in the middle of a drag, the drag ends first (on the button's release).
  const [tool, setTool] = useState<Tool>('move');
  const [spaceHeld, setSpaceHeld] = useState(false);
  const space = useRef({ held: false, release: false, buttons: false, dragging: false });
  const holdSpace = useCallback((held: boolean) => {
    space.current.held = held;
    space.current.release = false;
    setSpaceHeld(held);
  }, []);
  const shownTool: Tool = spaceHeld ? 'pan' : tool;
  // Hover play (Frame.tsx, hover.ts): on unless turned off in Settings; never while a frame is dragged, the board moves,
  // Brush, Text or Pan is on, a frame is asked for, a dialog (the viewer) is open, or the frames are tiny on screen.
  const hoverPlay = useUserPrefs().studio.hover_play !== false;
  // The brush: its colour and thickness (kept while the page is open), and the eraser.
  const [brush, setBrush] = useState({ color: COLORS[0], width: WIDTHS[1], eraser: false });
  // The text being typed: an existing one (by id), or a new one not kept until it has words.
  const [editing, setEditing] = useState<{ id: string; fresh?: TextMark } | null>(null);
  const textAt = useCallback((x: number, y: number) => {
    setEditing({ id: newId(), fresh: freshText(x, y) });
    setTool('move'); // one text placed: the arrow again
  }, []);
  const edit = useCallback((id: string | null) => setEditing(id ? { id } : null), []);
  const { note, say } = useNote();
  // Task 57: the states. The filter dims the frames not in the state chosen and moves nothing; it is this visit's.
  const [filter, setFilter] = useState<Filter>('all');
  const dimmed = useMemo(() => dimmedBy(filter, items), [filter, items]);
  const role = viewOnly || viewing ? 'viewer' : (top?.role ?? '');
  const changedStates = useCallback(
    () => void client.invalidateQueries({ queryKey: canvasKeys.items(project) }),
    [client, project],
  );
  const setState = useCallback(
    (list: Item[], state: State) => void setStates(list, state, { say }).then((n) => n && changedStates()),
    [say, changedStates],
  );
  const compare = useCallback(
    (pair: [Item, Item]) => openCompare(pair, { role, onChanged: changedStates }),
    [role, changedStates],
  );
  const shareItem = useCallback((item: Item) => openVideoShare(item, publicUrl), [publicUrl]);
  useEffect(() => {
    sayRef.current = say;
  }, [say]);
  useEffect(() => {
    if (saved.problem) say(saved.problem, true);
  }, [saved.problem, say]);
  // An earlier version put back (Task 40B): the boards' new versions, as the live message would tell them, so this page
  // loads them at once (and puts any change of its own not saved yet on top, as for anyone's save).
  const restored = useCallback(
    (revs: Record<string, number>) => {
      for (const [kind, rev] of Object.entries(revs)) {
        const key = kind === 'canvas' ? canvasRevKey(project) : marksRevKey(project);
        if ((client.getQueryData<number>(key) ?? 0) < rev) client.setQueryData(key, rev);
      }
      say('An earlier version of the canvas was put back.');
    },
    [client, project, say],
  );
  const picker = useRef<HTMLInputElement>(null); // the upload tool's file picker (the U key opens it)
  const room = useCallback(() => root.current?.clientWidth || 9999, []);
  const panel = usePanel(room);
  // "Try this" in the Guide: /canvas?try=<an example's key> opens the Agent tab with that example's words in its box
  // (guideAsk: only the Guide's own texts, never words from the link). Nothing is sent until the user sends it; the key
  // leaves the address at once, so a reload or a shared link doesn't put it back.
  useEffect(() => {
    if (!/[?&](try|ask)=/.test(location.search)) return;
    const { text, rest } = guideAsk(location.search);
    history.replaceState(history.state, '', location.pathname + rest);
    if (!text) return;
    panel.show(true, 'agent');
    if (agent.current) {
      agent.current.setText(text);
      agent.current.focus();
    } else waitingText.current = text;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, as the page opens
  }, []);
  const {
    downloader,
    rerun,
    reuseSeed,
    pickTake,
    open: view,
    download,
    keep,
    upload,
  } = useCanvasActions({
    project,
    items,
    arranged,
    change,
    select: setSelected,
    say,
  });
  /** The viewer opens: what was playing on the canvas stops, pinned too (it plays in the viewer; never two sounds). */
  const open = useCallback(
    (item: Item) => {
      stopAll();
      view(item);
    },
    [view],
  );

  // the address names this project and module, to keep or send; the browser tab, its name. Read from a fresh list:
  // a module made a moment ago is not in the one kept from before.
  const fresh = !!projects.data && !projects.isFetching;
  useEffect(() => {
    if (!fresh) return;
    if (here) {
      const path = placePath('/canvas', here);
      if (path !== location.pathname) {
        history.replaceState(history.state, '', path + location.search);
        sayPage(); // the studio counts this tab in the project (who's here)
      }
    }
    tabTitle(here?.name ?? 'Canvas');
  }, [here, fresh]);

  const chosen = useMemo(() => lookup.chosen(selected), [lookup, selected]);
  const one = chosen.length === 1 ? chosen[0] : null;
  // a frame selected for a moment: its whole item (prompt, options) is asked for ahead, so the viewer, Re-run and Reuse
  // seed have it at once (the canvas's list is light, wholeItem.ts)
  useEffect(() => {
    if (!one || !one.light) return;
    const timer = setTimeout(() => fetchAhead(client, one), AHEAD_MS);
    return () => clearTimeout(timer);
  }, [one, client]);
  // the selected texts and strokes
  const chosenInk = useMemo(
    () => [...selected].filter((key): key is string => isInk(key) && !!ink[inkId(key)]).map(inkId),
    [selected, ink],
  );
  // every selected frame that is drawn, items and NeuralCore files: what the bar sits under and the arrows move
  const shownKeys = useMemo(
    () => (arranged ? [...selected].filter((key) => arranged.spots.has(key)) : []),
    [arranged, selected],
  );
  /** "Put back in its place": the selected free frames go back to their place in their shot or on their board. */
  const putBack = useCallback(
    (keys: Key[]) => {
      if (!arranged) return;
      const places: Places = {};
      for (const key of keys) {
        const spot = arranged.spots.get(key);
        places[freeKey(key)] = null;
        if (spot?.stack && !spot.spread) places[stackFree(spot.stack)] = null;
      }
      place(places);
    },
    [arranged, place],
  );
  // the map shows the frames only: a thousand strokes would be a thousand boxes there
  const frameMarks = useMemo(
    () =>
      arranged ? [...arranged.spots.entries()].map(([key, spot]) => ({ key, x: spot.x, y: spot.y, h: spot.h })) : [],
    [arranged],
  );
  const marks = useMemo(
    () =>
      arranged
        ? [
            ...[...arranged.spots.entries()].map(([key, spot]) => ({ key, x: spot.x, y: spot.y, h: spot.h })),
            // texts and strokes too: Fit and the camera's edges take them in
            ...Object.entries(ink).map(([id, mark]) => {
              const box = inkBox(mark);
              return { key: inkKey(id) as Key, x: box.x, y: box.y, h: box.h, w: box.w };
            }),
          ]
        : [],
    [arranged, ink],
  );

  // The camera: what is on the canvas, and how much the panel covers. The page fits everything when it opens, and again
  // when the panel opens, closes, changes tab or width.
  const fitted = useRef(false);
  useLayoutEffect(() => {
    camera.update(marks, panel.open && !full && !viewOnly ? panel.width + 12 : 0);
  }, [camera, marks, panel.open, panel.width, full, viewOnly]);
  useLayoutEffect(() => {
    if (!arranged || fitted.current) return;
    fitted.current = true;
    camera.fit();
  }, [arranged, camera]);
  useLayoutEffect(() => {
    if (fitted.current) camera.fit();
  }, [camera, panel.open, panel.tab]);

  const showPanel = panel.show;
  useEffect(() => {
    if (!panel.open || panel.tab !== 'agent') agent.current?.setFull(false); // full screen is the agent's
  }, [panel.open, panel.tab]);

  const stopPicking = useCallback(() => {
    setPicking(null);
    say('');
  }, [say]);
  /** "From canvas" in a panel's + menu: what is selected, or, with nothing selected, the next frame clicked. */
  const pick = useCallback(
    (onPick: (list: Item[]) => void) => {
      const list = lookup.chosen(selected);
      if (list.length) return onPick(list);
      setPicking({ give: (item) => onPick([item]) });
      setTool('move'); // a frame is asked for with a click: the arrow
      holdSpace(false);
      say('Click a frame to use it', false, true);
    },
    [lookup, selected, say, holdSpace],
  );
  const addToChat = useCallback(
    (list: Item[]) => {
      if (!(panel.open && panel.tab === 'agent')) showPanel(true, 'agent');
      if (!agent.current) return void waiting.current.push(...list);
      for (const item of list) agent.current.attach(item);
      agent.current.focus();
    },
    [panel.open, panel.tab, showPanel],
  );

  // Glide to one item and select it, with a ring that shows which one it is. Made a moment ago, it may not be drawn yet:
  // the canvas's items are fetched again first.
  const placed = useRef(arranged);
  useLayoutEffect(() => {
    placed.current = arranged;
  });
  // Not on the canvas (Task 29 Fix 4): a name in a reply opens it large; Show on canvas says where it is instead, with
  // what can be done: go to the module it is in, or open it large.
  const navigate = useNavigate();
  const focusItem = useCallback(
    async (id: number, how?: FocusHow) => {
      if (!placed.current?.spots.get(id)) {
        await client.refetchQueries({ queryKey: canvasKeys.items(project) }).catch(() => {});
        await new Promise((done) => requestAnimationFrame(done)); // drawn with what came
      }
      const spot = placed.current?.spots.get(id);
      if (!spot) {
        if (how?.orOpen) return void openLarge(id, { onFail: (why) => say(why, true) });
        const where = await whereItIs(id, project);
        if (where.gone) return say(GONE, true);
        if (where.module)
          return where.path
            ? say(`That one is in ${where.module}.`, true, false, {
                label: 'Go there',
                run: () => void navigate(where.path!),
              })
            : say(`That one is in ${where.module}, which you can't open.`, true);
        // kept with a conversation of this module (the server says so: its run), or only not drawn here
        const here = where.kept
          ? 'That one is kept with the conversation, not on this canvas.'
          : 'That one is not on this canvas.';
        return say(here, true, false, {
          label: 'Open large',
          run: () => void openLarge(id, { onFail: (why) => say(why, true) }),
        });
      }
      camera.focus(spot);
      setSelected(new Set([id]));
      setSpotlight((was) => ({ id, n: was.n + 1 }));
    },
    [camera, client, navigate, project, say],
  );
  // Task 53: a line on Scene Director's "What needs attention" opens here: ?panel= shows a tab of the panel, ?open= a
  // result (its check note), ?entry= a NeuralCore entry's shots made with its old picture. They leave the address at once.
  const [usedOf] = useState(() => Number(new URLSearchParams(location.search).get('entry')) || 0);
  useEffect(() => {
    const query = new URLSearchParams(location.search);
    const tab = query.get('panel');
    const item = Number(query.get('open')) || 0;
    const entry = Number(query.get('entry')) || 0;
    if (!tab && !item && !entry) return;
    ['panel', 'open', 'entry'].forEach((key) => query.delete(key));
    history.replaceState(history.state, '', location.pathname + (query.size ? '?' + query : ''));
    if (tab === 'agent' || tab === 'kit') panel.show(true, tab);
    if (item) void focusItem(item, { orOpen: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, as the page opens
  }, []);
  const locate = useCallback(
    (id: number) => {
      const rows = arranged?.layout.rows ?? [];
      const row = rows.find((r) => r.keys.includes(id));
      if (!row) return null;
      return { shot: rowName(rows, row), take: arranged?.spots.get(id)?.takeNo || row.keys.indexOf(id) + 1 };
    },
    [arranged],
  );

  const hoverState = useRef({ hoverPlay, dragging, tool: shownTool, picking: false });
  useLayoutEffect(() => {
    hoverState.current = { hoverPlay, dragging, tool: shownTool, picking: !!picking };
  });
  useEffect(() => {
    setHoverGate(() => {
      const h = hoverState.current;
      return (
        h.hoverPlay &&
        !h.dragging &&
        h.tool === 'move' &&
        !h.picking &&
        camera.cam.k >= TINY &&
        !document.querySelector('dialog[open], [role="alertdialog"]')
      );
    });
    return () => setHoverGate(() => false);
  }, [camera]);
  useEffect(() => {
    // the board moving (a pan, a zoom, a glide) stops what is hovered; a camera told only of new marks didn't move
    let was = { ...camera.cam };
    return camera.subscribe(() => {
      const now = camera.cam;
      if (now.x === was.x && now.y === was.y && now.k === was.k) return;
      was = { ...now };
      boardMoved();
    });
  }, [camera]);
  useEffect(() => {
    if (!hoverPlay || dragging || shownTool !== 'move' || picking) stopHovered(); // one of them began: it stops at once
  }, [hoverPlay, dragging, shownTool, picking]);
  const wasDragging = useRef(false);
  useEffect(() => {
    // a drop moves frames under a still pointer: nothing starts there until the pointer itself moves
    if (wasDragging.current && !dragging) boardMoved();
    wasDragging.current = dragging;
  }, [dragging]);

  // Keys over the whole page.
  const keys = useRef({
    chosen,
    one,
    picking,
    arranged,
    panel,
    items,
    viewOnly,
    shownKeys,
    chosenInk,
    ink,
    selected,
    library,
  });
  useLayoutEffect(() => {
    keys.current = {
      chosen,
      one,
      picking,
      arranged,
      panel,
      items,
      viewOnly,
      shownKeys,
      chosenInk,
      ink,
      selected,
      library,
    };
    space.current.dragging = dragging;
  });
  // Whether a button of the pointer is down (a drag going on), and Space let go while the window was not looking
  // (Alt+Tab): no keyup comes then, so the tool before it is back at once.
  // Whether what has the focus showed it (:focus-visible) when it got it: reached from the keyboard, not by a click.
  // Read when the focus comes, not when Space is pressed: Chrome shows the focus of a clicked button too once a key is
  // pressed on it, so at the key it would always say yes.
  const focusSeen = useRef<{ el: Element | null; visible: boolean }>({ el: null, visible: false });
  useEffect(() => {
    const now = document.activeElement;
    focusSeen.current = { el: now, visible: !!now?.matches(':focus-visible') };
    const focus = (e: FocusEvent) => {
      const el = e.target instanceof Element ? e.target : null;
      focusSeen.current = { el, visible: !!el?.matches(':focus-visible') };
    };
    const press = (e: PointerEvent) => {
      // a click on what has the focus: clicked now, whatever brought the focus there
      if (focusSeen.current.el && e.target instanceof Node && focusSeen.current.el.contains(e.target))
        focusSeen.current.visible = false;
    };
    window.addEventListener('focusin', focus, true);
    window.addEventListener('pointerdown', press, true);
    return () => {
      window.removeEventListener('focusin', focus, true);
      window.removeEventListener('pointerdown', press, true);
    };
  }, []);
  useEffect(() => {
    const buttons = (e: PointerEvent) => {
      space.current.buttons = e.buttons !== 0;
      if (!space.current.buttons && space.current.release) holdSpace(false); // Space let go during the drag
    };
    const none = () => {
      space.current.buttons = false;
      if (space.current.release) holdSpace(false);
    };
    const away = () => {
      space.current.buttons = false;
      if (space.current.held) holdSpace(false);
    };
    const hidden = () => document.visibilityState === 'hidden' && away();
    const events = ['pointerdown', 'pointermove', 'pointerup', 'pointercancel'] as const;
    for (const name of events) window.addEventListener(name, buttons, true);
    window.addEventListener('contextmenu', none, true);
    window.addEventListener('blur', away);
    document.addEventListener('visibilitychange', hidden);
    return () => {
      for (const name of events) window.removeEventListener(name, buttons, true);
      window.removeEventListener('contextmenu', none, true);
      window.removeEventListener('blur', away);
      document.removeEventListener('visibilitychange', hidden);
    };
  }, [holdSpace]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const k = keys.current;
      const mod = e.metaKey || e.ctrlKey;
      const key = e.key.toLowerCase();
      if (mod && (key === 'j' || key === '\\')) {
        e.preventDefault();
        return k.viewOnly ? undefined : k.panel.show(!k.panel.open);
      }
      // Esc closes the Library before it does anything else (in its search box, words are cleared first: Shelf.tsx;
      // a viewer or a dialog over it takes its own Esc; a text being typed on the canvas ends first)
      if (
        e.key === 'Escape' &&
        k.library &&
        !e.defaultPrevented &&
        !document.querySelector('dialog[open]') &&
        !popover()
      ) {
        e.preventDefault();
        return closeLibrary(true);
      }
      if (typing(e.target)) return;
      const toolAct = toolKey(e);
      if (toolAct) {
        if (inDialogOrMenu(e.target)) return;
        if (toolAct !== 'space') {
          if (k.viewOnly && (toolAct === 'brush' || toolAct === 'text')) return; // a viewer draws and writes nothing
          return e.repeat ? undefined : setTool(toolAct);
        }
        // Space on a control reached from the keyboard (a button, a player, a box to tick) presses it, as anywhere
        const control = pressable(e.target);
        const seen = focusSeen.current;
        if (control && (seen.el === e.target ? seen.visible : (e.target as Element).matches(':focus-visible'))) return;
        e.preventDefault(); // no scrolling, and no pressing a control clicked earlier
        if (control) (e.target as HTMLElement).blur();
        if (space.current.held || e.repeat) return;
        if (space.current.dragging || space.current.buttons) return; // in the middle of a drag: nothing
        return holdSpace(true);
      }
      if (mod && !e.altKey && (key === 'z' || key === 'y' || key === 'd')) {
        // undo and redo (this window's own changes to texts, strokes and moved frames); a copy of the selected texts
        // and strokes (the browser's bookmark gives way, for a viewer too, who can't copy)
        e.preventDefault();
        if (k.viewOnly) return;
        if (key === 'd') {
          if (e.repeat || !k.chosenInk.length) return;
          const copies: Record<string, InkMark> = {};
          for (const id of k.chosenInk) copies[newId()] = moved(k.ink[id], 24, 24);
          inkEdit(copies);
          return setSelected(new Set(Object.keys(copies).map(inkKey)));
        }
        return step(key === 'z' && !e.shiftKey);
      }
      if (mod && !e.altKey) {
        // the browser's own zoom, search and select-all give way to the canvas's here
        const act =
          key === 'k'
            ? () => void shortcutSheet()
            : key === '=' || key === '+'
              ? () => camera.zoomTo(camera.cam.k * 1.25)
              : key === '-'
                ? () => camera.zoomTo(camera.cam.k / 1.25)
                : key === 'a' && !e.shiftKey && k.arranged
                  ? () => setSelected(new Set(k.items.map((i) => i.id)))
                  : null;
        if (!act) return;
        e.preventDefault();
        return act();
      }
      if (e.shiftKey && (e.code === 'Digit1' || e.code === 'Digit2' || e.code === 'Digit0')) {
        e.preventDefault();
        if (e.code === 'Digit1') camera.fit(true);
        else if (e.code === 'Digit0') camera.zoomTo(1);
        else {
          const boxes = k.shownKeys.flatMap((key) => {
            const spot = k.arranged?.spots.get(key);
            return spot ? [{ x: spot.x, y: spot.y, h: spot.h }] : [];
          });
          if (boxes.length) camera.fit(true, boxes);
        }
        return;
      }
      if (e.altKey) return;
      // a viewer's keys only look: no upload, library, delete or move
      if (k.viewOnly && (['u', 'r', 'delete', 'backspace'].includes(key) || e.key.startsWith('Arrow'))) return;
      if (e.key === '1') camera.fit(true);
      else if (e.key === '0') camera.zoomTo(1);
      else if (key === 'u' && !e.repeat) picker.current?.click();
      else if (key === 'r' && !e.repeat) setLibrary((was) => !was);
      else if (e.key === 'Escape' && k.picking) stopPicking();
      else if (e.key === 'Escape' && k.selected.size) setSelected(new Set());
      else if (
        e.key === 'Enter' &&
        !k.viewOnly &&
        !k.one &&
        k.chosenInk.length === 1 &&
        k.ink[k.chosenInk[0]].type === 'text' &&
        !pressable(e.target)
      ) {
        e.preventDefault(); // the Enter is not typed into the text
        edit(k.chosenInk[0]);
      } else if (e.key === 'Enter' && k.one && !pressable(e.target))
        open(k.one); // a button's Enter presses it
      else if ((e.key === 'Delete' || e.key === 'Backspace') && (k.chosen.length || k.chosenInk.length)) {
        // texts and strokes go at once (undo brings them back); with frames, it asks first (they go to Recently deleted)
        const gone = () => {
          if (k.chosenInk.length) inkEdit(Object.fromEntries(k.chosenInk.map((id) => [id, null])));
        };
        if (k.chosen.length)
          void removeItems(k.chosen, project, client, say, { notes: k.chosenInk.length, then: gone });
        else gone();
      } else if (e.key === '?') void shortcutSheet();
      else if (key === 'd' && !e.repeat) download(k.chosen);
      else if (e.key.startsWith('Arrow') && (k.shownKeys.length || k.chosenInk.length) && k.arranged) {
        // free frames move by 8 units (with Shift by 1), a stack with them; frames in a shot as before
        const spots = k.arranged.spots;
        const loose = k.shownKeys.filter((key) => spots.get(key)!.free);
        const by = e.shiftKey ? 1 : 8;
        const [dx, dy] = { ArrowLeft: [-by, 0], ArrowRight: [by, 0], ArrowUp: [0, -by], ArrowDown: [0, by] }[
          e.key as 'ArrowUp'
        ] ?? [0, 0];
        const places: Places = {};
        for (const key of loose) {
          const spot = spots.get(key)!;
          if (spot.stack && !spot.spread) {
            const top = [...spots.values()].find((s) => s.stack?.key === spot.stack!.key && !s.depth) ?? spot;
            places[stackFree(spot.stack)] = { x: top.x + dx, y: top.y + dy };
          } else places[freeKey(key)] = { x: spot.x + dx, y: spot.y + dy };
        }
        const inRows = k.shownKeys.filter((key): key is number => typeof key === 'number' && !spots.get(key)!.free);
        const moved = inRows.length ? nudge(k.arranged.layout, inRows, e.key as 'ArrowUp') : null;
        const inks = Object.fromEntries(k.chosenInk.map((id) => [id, moveInk(k.ink[id], dx, dy)]));
        if (!moved && !loose.length && !k.chosenInk.length) return;
        e.preventDefault();
        if (loose.length || k.chosenInk.length) place(places, inks);
        if (moved) change(moved);
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code !== 'Space' && e.key !== ' ') return;
      if (!space.current.held) return;
      e.preventDefault();
      if (space.current.buttons)
        space.current.release = true; // a drag going on: it ends first, on the release
      else holdSpace(false);
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [
    camera,
    stopPicking,
    open,
    download,
    change,
    place,
    inkEdit,
    step,
    edit,
    project,
    client,
    say,
    holdSpace,
    closeLibrary,
  ]);

  const hint = error
    ? error.message
    : marks.length
      ? ''
      : 'Use the panel on the right to make a shot. Everything you make lands here.';
  const style = { '--panel-w': panel.width + 'px' } as CSSProperties;
  return (
    <div
      ref={root}
      className={s.canvas}
      style={style}
      data-panel={(panel.open && !viewOnly) || undefined}
      data-full={full || undefined}
      data-resizing={resizing || undefined}
      data-dropping={dropping || undefined}
      data-picking={picking ? '' : undefined}
    >
      {arranged ? (
        <Board
          camera={camera}
          arranged={arranged}
          items={items}
          byId={byId}
          selected={selected}
          spotlight={spotlight}
          agentJobs={agentJobs}
          onSelect={setSelected}
          readOnly={viewOnly}
          dimmed={dimmed}
          tool={shownTool}
          onLayout={change}
          onPress={() => {
            // a left press (or a finger) anywhere on the canvas closes the Library; Space held (a pan) does not
            if (keys.current.library && !space.current.held) closeLibrary(false);
          }}
          onPlaces={place}
          ink={ink}
          brush={brush}
          editing={editing}
          onEdit={edit}
          onInk={inkEdit}
          onTextAt={textAt}
          onRename={(row, name) =>
            !viewOnly &&
            change({
              ...arranged.layout,
              rows: arranged.layout.rows.map((r) => (r.id === row.id ? { ...r, name } : r)),
            })
          }
          onPickTake={pickTake}
          onClickFrame={(item) => {
            if (!picking) return false;
            stopPicking();
            picking.give(item);
            return true;
          }}
          onOpen={open}
          onAttach={(item) => addToChat([item])}
          onShare={shareItem}
          onDragging={setDragging}
          onFiles={(files) => !viewOnly && void upload(files)}
          onDropping={(over) => setDropping(over && !viewOnly)}
          overlay={
            <Selection
              camera={camera}
              chosen={chosen}
              keys={shownKeys}
              spots={arranged.spots}
              project={project}
              hidden={dragging}
              readOnly={viewOnly}
              onOpen={open}
              onRerun={rerun}
              onReuseSeed={reuseSeed}
              onDownload={download}
              onKeep={(item) => void keep(item)}
              onShare={shareItem}
              onPutBack={viewOnly || viewing ? undefined : () => putBack(shownKeys)}
              role={role}
              onState={setState}
              onCompare={compare}
            />
          }
        />
      ) : (
        <div className={s['canvas-stage']} />
      )}
      <Tools
        readOnly={viewOnly}
        tool={shownTool}
        onTool={setTool}
        picker={picker}
        libraryOpen={library}
        onFiles={(files) => void upload(files)}
        onLibrary={() => setLibrary(!library)}
        onReport={viewing ? undefined : () => openBugReport(project)}
        onVersions={viewOnly || viewing || !project ? undefined : () => openVersions(project, restored)}
        filter={filter}
        onFilter={project ? setFilter : undefined}
      />
      {shownTool === 'brush' && !viewOnly && (
        <BrushBar
          color={brush.color}
          width={brush.width}
          eraser={brush.eraser}
          onColor={(color) => setBrush({ ...brush, color, eraser: false })}
          onWidth={(width) => setBrush({ ...brush, width, eraser: false })}
          onEraser={(eraser) => setBrush({ ...brush, eraser })}
        />
      )}
      {library && (
        <Shelf
          project={project}
          kind={shelf.kind}
          q={shelf.q}
          onKind={(kind) => setShelf((was) => ({ ...was, kind }))}
          onQ={(q) => setShelf((was) => ({ ...was, q }))}
          onClose={() => setLibrary(false)}
          onOpen={open}
          onMoved={(item) => setSelected(new Set([item.id]))}
          note={say}
        />
      )}
      <SaveState layout={saver as ReliableSaver<unknown> | null} marks={saved.saver as ReliableSaver<unknown> | null} />
      <ToolNote
        text={note.text}
        error={note.error}
        onCancel={picking ? stopPicking : undefined}
        action={picking ? undefined : note.action}
      />
      <TopActions
        project={top}
        link={here ? shareLink(placePath('/canvas', here), publicUrl) : ''}
        panelOpen={panel.open}
        onPanel={viewOnly ? undefined : () => panel.show(!panel.open)}
        viewOnly={viewOnly}
      />
      <ZoomBar camera={camera} mapOn={mapOn} onMap={toggleMap} onFit={() => camera.fit(true)} />
      {mapOn && <Minimap camera={camera} marks={frameMarks} selected={selected} />}
      <CanvasTip />
      <p className={cx('muted', s['canvas-hint'], !hint && 'hidden')}>{hint}</p>
      <Lost camera={camera} any={marks.length > 0} onBack={() => camera.fit(true)} />
      {!viewOnly && (
        <Panel
          open={panel.open}
          tab={panel.tab}
          width={panel.width}
          onTab={(tab) => panel.show(true, tab)}
          onClose={() => panel.show(false)}
          onResize={panel.resize}
          onResized={(w) => {
            panel.keep(w);
            camera.fit();
          }}
          onResizing={setResizing}
          tabs={{
            quick: elsewhere ? (
              <MakeElsewhere project={top} />
            ) : (
              <QuickActions
                project={project}
                startFrom={one && one.kind !== 'audio' ? one : null}
                pick={pick}
                focus={panel.tab === 'quick' ? panel.focus : 0}
                onAgent={(text) => {
                  // the Agent tab, its box holding these words; nothing is sent until the user sends it
                  panel.show(true, 'agent');
                  if (agent.current) {
                    agent.current.setText(text);
                    agent.current.focus();
                  } else waitingText.current = text;
                }}
              />
            ),
            agent: elsewhere ? (
              <MakeElsewhere project={top} />
            ) : (
              <Suspense>
                <AgentTabs
                  ref={agentHandle}
                  project={project}
                  selection={chosen}
                  pick={pick}
                  onUploaded={() => void client.invalidateQueries({ queryKey: canvasKeys.items(project) })}
                  onJobs={(ids) => setAgentJobs(new Set(ids))}
                  onFocus={(id, how) => void focusItem(id, how)}
                  locate={locate}
                  onFull={setFull}
                  focus={panel.tab === 'agent' ? panel.focus : 0}
                />
              </Suspense>
            ),
            kit: (
              <KitPanel
                project={project}
                selected={one}
                active={panel.open && panel.tab === 'kit'}
                focus={panel.tab === 'kit' ? panel.focus : 0}
                openUsed={usedOf}
                onAsk={(text, shots) => {
                  // Task 52B: the line and the shots wait in the agent's box; nothing is sent by itself
                  panel.show(true, 'agent');
                  if (agent.current) agent.current.setText(text);
                  else waitingText.current = text;
                  addToChat(shots as Item[]);
                }}
              />
            ),
          }}
        />
      )}
      {/* downloads go through this link: one click for each file */}
      <a ref={downloader} hidden />
    </div>
  );
}

/** In place of Quick actions and the Agent where nothing is made: an older project (its owner can move it) or the
 *  canvas of work in no project (work goes into Quick creations, in the organization shown). */
function MakeElsewhere({ project }: { project: { id: number; name: string; role: string } | null }) {
  const navigate = useNavigate();
  const shown = useCurrentOrg();
  if (project) return <OlderNotice project={project} mayMove={project.role === 'owner'} />;
  return (
    <div className={s['canvas-hint']} role="note">
      <p>Work outside a project is made in Quick creations, in an organization.</p>
      {shown.current && !shown.isOlder ? (
        <button type="button" className="btn small" onClick={() => void openQuick(navigate, shown.current?.ref)}>
          Open Quick creations
        </button>
      ) : (
        <p className="muted">Pick an organization in your account menu to make something.</p>
      )}
    </div>
  );
}

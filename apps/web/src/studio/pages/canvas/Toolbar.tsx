// The bars over the canvas: who is in the project, Share and the panel's button (in the studio's bar across the top,
// before your account; the project and module's names are the bar's own, AppShell.tsx), the map, the zoom and Fit
// (bottom left), the tools on the left (Move and Pan, for everyone; then Brush and Text, not for a viewer; then upload
// and the library; apart at the bottom, Report bug), and the note that says what they did.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type MouseEvent as ReactMouseEvent,
  type RefObject,
} from 'react';
import { createPortal } from 'react-dom';
import type { ProjectRow } from '@scene/shared/types/api';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import { popover, s as pop } from '../../../common/components/Popover';
import { FILTERS, type Filter } from '../../../common/media/approval';
import { cx } from '../../../common/cx';
import { initials } from '../../../common/format';
import { TOPBAR_SLOT } from '../../layout/topbarSlot';
import { RequestBadge } from '../../features/share/RequestBadge';
import { useUser } from '../../session';
import type { Camera } from './camera';
import type { Tool } from './tools';
import { InkIcon } from './InkLayer';
import s from './Toolbar.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
import css1 from './Shared.module.css';
const css = classesOf(css0, css1);

const ACCEPT = 'image/*,video/*,audio/*,.heic,.heif,.avif,.docx,.pdf,.txt,.md,.srt,.json,.csv,.tsv,.svg,.glb';

/** The canvas's own buttons in the bar across the top, put at the front of the studio's top right (before your
 *  account): who is in the project, Share (the link to this canvas, and adding people) and the panel's button. */
export function TopActions({
  project,
  link,
  panelOpen,
  onPanel,
  viewOnly = false,
}: {
  project: ProjectRow | null; // the project at the top (not a module); null for all work
  link: string; // the address of the canvas that is open, to send (links.ts)
  panelOpen: boolean;
  onPanel?: () => void; // none on a viewer's canvas, which has no panel
  viewOnly?: boolean; // a viewer's canvas: says so
}) {
  // the shell's, there before the page in all but its very first paint (then found a frame later)
  const [slot, setSlot] = useState(() => document.getElementById(TOPBAR_SLOT));
  useEffect(() => {
    if (slot) return;
    const frame = requestAnimationFrame(() => setSlot(document.getElementById(TOPBAR_SLOT)));
    return () => cancelAnimationFrame(frame);
  }, [slot]);
  if (!slot) return null;
  return createPortal(
    <>
      {viewOnly && (
        <span
          className={s['view-only']}
          title="You're a viewer in this project: you can look, play and download"
          aria-label="View only"
        >
          <Icon name="eye" />
          <span className={s['view-word']}>View only</span>
        </span>
      )}
      {project && <People project={project} link={link} />}
      {onPanel && (
        <button
          type="button"
          className={cx(s['top-icon'], panelOpen && s.on)}
          title="Show or hide Quick action and the Agent (Ctrl or ⌘ + J)"
          aria-label="Panel"
          aria-pressed={panelOpen}
          onClick={onPanel}
        >
          <Icon name="chat" />
        </button>
      )}
      <i className={s['top-sep']} aria-hidden="true" />
    </>,
    slot,
  );
}

type Member = { user_id: number; name: string; email: string; role: string };
type Here = { user_id: number; name: string; role: string; module: number; module_name: string };
const MANAGES = ['owner', 'manager'];
const ROLE_WORD: Record<string, string> = { owner: 'Owner', manager: 'Manager', creator: 'Creator', viewer: 'Viewer' };
const FACES = 4;

/** Who has this project open now (who's here: the live connection's presence), as faces, and Share: the link to this
 *  canvas for anyone in the project, and adding people for its owner and managers. The faces open a panel: each
 *  person, their role (changed there by whoever may manage people) and the module they are in. */
function People({ project, link }: { project: ProjectRow; link: string }) {
  const user = useUser();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState('');
  const box = useRef<HTMLDivElement>(null);
  const key = ['members', project.id];
  const members = useQuery({
    queryKey: key,
    queryFn: () =>
      api<{ members: Member[]; role: string | null; requests?: number; may_people?: boolean }>(
        `/api/projects/${project.id}/members`,
      ),
    staleTime: 30_000,
  }).data;
  const here =
    useQuery<Here[]>({ queryKey: ['presence', project.id], queryFn: () => [], enabled: false, staleTime: Infinity })
      .data ?? [];
  const myRole = members?.role ?? project.role;
  const mayAdd = members?.may_people ?? MANAGES.includes(myRole); // the server says (Task 32: a Creator only in what they made)
  const me = here.find((p) => p.user_id === user.id) ?? {
    user_id: user.id,
    name: user.name,
    role: myRole,
    module: 0,
    module_name: '',
  };
  const people = [me, ...here.filter((p) => p.user_id !== user.id)];
  const faces = people.slice(0, FACES);

  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent && e.key !== 'Escape') return;
      if (e.type === 'pointerdown' && box.current?.contains(e.target as Node)) return;
      setOpen(false);
    };
    window.addEventListener('pointerdown', close);
    window.addEventListener('keydown', close);
    return () => {
      window.removeEventListener('pointerdown', close);
      window.removeEventListener('keydown', close);
    };
  }, [open]);

  const share = async () => {
    setOpen(false);
    const { shareDialog } = await import('../../features/share/shareDialog');
    if (
      await shareDialog({
        projectId: project.id,
        projectName: project.name,
        me: user.id,
        link: link || undefined,
        admin: user.role === 'admin',
        publicUrl: user.public_url,
      })
    )
      void client.invalidateQueries({ queryKey: key });
  };
  const changeRole = async (person: Here, role: string) => {
    setError('');
    try {
      await api(`/api/projects/${project.id}/members/${person.user_id}`, { method: 'PUT', json: { role } });
      void client.invalidateQueries({ queryKey: key });
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const mayChange = (p: Here) =>
    mayAdd && p.user_id !== user.id && p.role !== 'owner' && (myRole === 'owner' || p.role !== 'manager');

  return (
    <div ref={box} className={s.people}>
      {/* its name is its faces' initials and then what they mean, so it holds the words it shows (label in name) */}
      <button
        type="button"
        className={s.faces}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={
          people.length === 1 ? 'Only you have this project open' : `${people.length} people have this project open`
        }
        onClick={() => setOpen(!open)}
      >
        {faces.map((m) => (
          <span key={m.user_id} className={cx(s.face, m.user_id === user.id && s.self)}>
            {initials(m.name)}
          </span>
        ))}
        {people.length > FACES && <span className={cx(s.face, s.extra)}>{'+' + (people.length - FACES)}</span>}
        {people.length > 1 && (
          <span className={cx(s.face, s.extra, s['phone-count'])} aria-hidden="true">
            {'+' + (people.length - 1)}
          </span>
        )}
        <span className="sr-only">
          {people.length === 1 ? ': only you are here' : `: ${people.length} people are here`}
        </span>
      </button>
      <button
        type="button"
        className={s['share-btn']}
        title={mayAdd ? 'Copy the link to this canvas, or add people' : 'Copy the link to this canvas'}
        aria-haspopup="dialog"
        onClick={() => void share()}
      >
        <Icon name="addperson" />
        <span className={s['share-word']}>Share</span>
        <RequestBadge count={members?.requests} />
      </button>
      {open && (
        <div className={cx(pop.menu, s['people-pop'])} role="dialog" aria-label="Who is here">
          <div className={pop['pop-title']}>Here now</div>
          <div className={s['people-list']}>
            {people.map((m) => (
              <div key={m.user_id} className={s['people-row']}>
                <span className={cx(s.face, m.user_id === user.id && s.self)}>{initials(m.name)}</span>
                <span className={s['people-who']}>
                  <b>
                    {m.name}
                    {m.user_id === user.id && <span className="muted"> (you)</span>}
                  </b>
                  {m.module_name && <span className="muted small">{'In ' + m.module_name}</span>}
                </span>
                {mayChange(m) ? (
                  <select
                    className={s['people-select']}
                    aria-label={'Role of ' + m.name}
                    value={m.role}
                    onChange={(e) => void changeRole(m, e.target.value)}
                  >
                    <option value="viewer">Viewer</option>
                    <option value="creator">Creator</option>
                    {myRole === 'owner' && <option value="manager">Manager</option>}
                  </select>
                ) : (
                  <span className={s['people-role']}>{ROLE_WORD[m.role] ?? m.role}</span>
                )}
              </div>
            ))}
          </div>
          {error && (
            <p className="error small" role="alert">
              {error}
            </p>
          )}
          <div className={s['people-foot']}>
            <button type="button" className="btn small" onClick={() => void share()}>
              <Icon name={mayAdd ? 'addperson' : 'people'} />
              {mayAdd ? 'Add people' : 'See everyone'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** A button of the tools or the zoom pressed with the mouse does not take the focus (Space would press it again);
 *  Tab still reaches it, and Space or Enter presses it then. */
const noMouseFocus = (e: ReactMouseEvent) => {
  if (e.button === 0 && e.target instanceof Element && e.target.closest('button')) e.preventDefault();
};

/** At the bottom left of the canvas: the map's switch, the zoom (−, 100%, +) and Fit. */
export function ZoomBar({
  camera,
  mapOn,
  onMap,
  onFit,
}: {
  camera: Camera;
  mapOn: boolean;
  onMap: () => void;
  onFit: () => void;
}) {
  const zoom = useSyncExternalStore(camera.subscribe, camera.zoom);
  return (
    <div className={css(cx('float', s['canvas-zoombar']))} role="toolbar" aria-label="Zoom" onMouseDown={noMouseFocus}>
      <button
        type="button"
        className={cx(s['zoom-btn'], mapOn && s.on)}
        title={mapOn ? 'Hide the map' : 'Show the map'}
        aria-label="Map"
        aria-pressed={mapOn}
        onClick={onMap}
      >
        <Icon name="map" />
      </button>
      <i className={s['zoom-sep']} aria-hidden="true" />
      <button
        type="button"
        className={s['zoom-btn']}
        title="Zoom out (Ctrl + −, or Ctrl + mouse wheel)"
        aria-label="Zoom out"
        onClick={() => camera.zoomTo(camera.cam.k / 1.25)}
      >
        −
      </button>
      <button
        type="button"
        className={cx(s['zoom-btn'], s['zoom-level'])}
        title="Zoom to 100% (Shift + 0)"
        onClick={() => camera.zoomTo(1)}
      >
        {zoom + '%'}
      </button>
      <button
        type="button"
        className={s['zoom-btn']}
        title="Zoom in (Ctrl + =, or Ctrl + mouse wheel)"
        aria-label="Zoom in"
        onClick={() => camera.zoomTo(camera.cam.k * 1.25)}
      >
        +
      </button>
      <i className={s['zoom-sep']} aria-hidden="true" />
      <button type="button" className={cx(s['zoom-btn'], s['zoom-fit'])} title="Fit everything (Shift + 1)" onClick={onFit}>
        Fit
      </button>
    </div>
  );
}

export function Tools({
  readOnly = false,
  tool,
  onTool,
  picker,
  libraryOpen,
  onFiles,
  onLibrary,
  onReport,
  onVersions,
  filter = 'all',
  onFilter,
}: {
  readOnly?: boolean; // a viewer's canvas: no Brush, Text, upload or library (Move and Pan still)
  tool: Tool; // the tool in use (Pan while Space is held)
  onTool: (tool: Tool) => void;
  picker: RefObject<HTMLInputElement | null>; // the page's, so a key can open it too
  libraryOpen: boolean;
  onFiles: (files: File[]) => void;
  onLibrary: () => void;
  onReport?: () => void; // Report bug; none in an admin's read-only view of the studio
  filter?: Filter; // which state is shown at full strength (Task 57); the others are dimmed, nothing moves
  onFilter?: (filter: Filter) => void;
  onVersions?: () => void; // Earlier versions (Task 40B): a project's Owner, Manager or Creator only
}) {
  return (
    <div
      className={css(cx('float', s['canvas-tools']))}
      role="toolbar"
      aria-label="Canvas tools"
      aria-orientation="vertical"
      onMouseDown={noMouseFocus}
    >
      <button
        type="button"
        className={cx(s['tool-btn'], tool === 'move' && s.active)}
        aria-label="Move"
        aria-pressed={tool === 'move'}
        data-tip="Move (V)"
        onClick={() => onTool('move')}
      >
        <Icon name="pointer" />
      </button>
      <button
        type="button"
        className={cx(s['tool-btn'], tool === 'pan' && s.active)}
        aria-label="Pan"
        aria-pressed={tool === 'pan'}
        data-tip="Pan (H)"
        onClick={() => onTool('pan')}
      >
        <Icon name="hand" />
      </button>
      {!readOnly && (
        <>
          <i className={s['tool-sep']} aria-hidden="true" />
          <button
            type="button"
            className={cx(s['tool-btn'], tool === 'brush' && s.active)}
            aria-label="Brush"
            aria-pressed={tool === 'brush'}
            data-tip="Brush (B)"
            onClick={() => onTool('brush')}
          >
            <InkIcon name="brush" />
          </button>
          <button
            type="button"
            className={cx(s['tool-btn'], tool === 'text' && s.active)}
            aria-label="Text"
            aria-pressed={tool === 'text'}
            data-tip="Text (T)"
            onClick={() => onTool('text')}
          >
            <InkIcon name="text" />
          </button>
          <i className={s['tool-sep']} aria-hidden="true" />
          <button
            type="button"
            className={s['tool-btn']}
            aria-label="Upload an image, video or sound"
            data-tip="Upload image, video or audio (U)"
            onClick={() => picker.current?.click()}
          >
            <Icon name="upload" />
          </button>
          <button
            type="button"
            className={cx(s['tool-btn'], libraryOpen && s.on)}
            aria-label="Library"
            data-tip="Library (R)"
            onClick={onLibrary}
          >
            <Icon name="grid" />
          </button>
        </>
      )}
      {onFilter && (
        <>
          <i className={s['tool-sep']} aria-hidden="true" />
          <button
            type="button"
            className={cx(s['tool-btn'], filter !== 'all' && s.on)}
            aria-label={'Show: ' + (FILTERS.find(([f]) => f === filter)?.[1] ?? 'All')}
            aria-haspopup="menu"
            data-tip={'Show: ' + (FILTERS.find(([f]) => f === filter)?.[1] ?? 'All')}
            onClick={(e) =>
              popover(e.currentTarget, (close) =>
                FILTERS.map(([value, label], i) => (
                  <button
                    key={value}
                    type="button"
                    role="menuitemradio"
                    aria-checked={filter === value}
                    autoFocus={i === 0}
                    className={pop['pop-item']}
                    onClick={() => {
                      close();
                      onFilter(value);
                    }}
                  >
                    <Icon name={filter === value ? 'check' : 'eye'} />
                    <span className="grow">{label}</span>
                  </button>
                )),
              )
            }
          >
            <Icon name="sliders" />
          </button>
        </>
      )}
      {!readOnly && onVersions && (
        <button
          type="button"
          className={s['tool-btn']}
          aria-label="Earlier versions"
          data-tip="Earlier versions"
          onClick={onVersions}
        >
          <Icon name="clock" />
        </button>
      )}
      {onReport && (
        <>
          <i className={s['tool-sep']} aria-hidden="true" />
          <button
            type="button"
            className={s['tool-btn']}
            aria-label="Report bug"
            data-tip="Report bug"
            onClick={onReport}
          >
            <Icon name="bug" />
          </button>
        </>
      )}
      <input
        ref={picker}
        type="file"
        accept={ACCEPT}
        multiple
        hidden
        onChange={(e) => {
          onFiles([...(e.target.files ?? [])]);
          e.target.value = '';
        }}
      />
    </div>
  );
}

/** What a tool did, or asks: "Uploaded. It is on the canvas.", "Click a frame to use it" (with Cancel). */
export function ToolNote({
  text,
  error,
  onCancel,
  action,
}: {
  text: string;
  error: boolean;
  onCancel?: () => void; // a frame is being asked for
  action?: { label: string; run: () => void }; // a button of its own (Go to the module an item is in)
}) {
  return (
    <div
      className={css(cx('float', s['canvas-tool-note'], error && s.error, !text && 'hidden'))}
      role="status"
      aria-live="polite"
    >
      {onCancel ? (
        <>
          <span>{text}</span>
          <button className="btn small quiet" onClick={onCancel}>
            Cancel
          </button>
        </>
      ) : action && text ? (
        <>
          <span>{text}</span>
          <button className="btn small quiet" onClick={action.run}>
            {action.label}
          </button>
        </>
      ) : (
        text
      )}
    </div>
  );
}

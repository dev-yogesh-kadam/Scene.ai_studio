// The studio's own windows, in place of the browser's grey confirm() and alert() boxes (R4): built on <dialog>, so focus
// stays inside while it is open and Escape closes it. One layout for all of them (Task 26, F1): a title row with the
// close icon (DialogHead), the actions at the bottom right (.dialog-buttons), three widths (size), and a short
// animation in and a faster one out (closeSoftly).

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type SyntheticEvent } from 'react';
import { markBusy } from '../busy';
import { motion } from '../motion/tokens';
import { showOverlay } from './OverlayHost';
import { Icon } from './Icon/Icon';
import { classesOf } from '../cx';
import css0 from './Dialog.module.css';
import css1 from './Shared2.module.css';
import css2 from './Shared3.module.css';
const css = classesOf(css0, css1, css2);

/** The three widths of a window: s 420 (a question, a name), m 560 (a form, the default), l 760 (a list, a sheet). */
export type DialogSize = 's' | 'm' | 'l';
export const dialogSize = (size: DialogSize = 'm') => css('size-' + size);

/** Closes a window after a short fade, faster than it opened (--quick-out, against --smooth); the dialog's own close
 *  event follows, as with close(). With calm motion, or where the browser can't animate it (the unit tests' DOM), it
 *  closes at once. */
export function closeSoftly(node: HTMLDialogElement | null | undefined) {
  if (!node || !node.open || node.dataset.leaving !== undefined) return;
  if (document.documentElement.dataset.motion === 'calm' || typeof node.animate !== 'function') return node.close();
  node.dataset.leaving = '';
  node.inert = true; // no second press while it fades
  const out: KeyframeAnimationOptions = { ...motion('quick-out'), fill: 'forwards' };
  const fade = node.animate([{ opacity: 0, transform: 'scale(0.98)' }], out);
  try {
    node.animate([{ opacity: 0 }], { ...out, pseudoElement: '::backdrop' });
  } catch {
    // no animation of the backdrop here: it goes with the window
  }
  const gone = () => {
    delete node.dataset.leaving;
    node.inert = false;
    if (node.open) node.close();
    node.getAnimations().forEach((a) => a.cancel());
  };
  fade.finished.then(gone, gone);
}

/** Escape asks a window to close: it closes softly too, when the browser lets the request be held back. A window that
 *  holds Escape itself (a form that asks before throwing away what was typed, one busy saving) calls preventDefault()
 *  in its own "cancel" listener, before or after this one: then it stays, and that listener decides. */
export function cancelSoftly(e: SyntheticEvent<HTMLDialogElement>) {
  const ev = e.nativeEvent;
  if (!ev.cancelable || ev.defaultPrevented) return; // it can't be held, or a listener before this one holds it
  const node = e.currentTarget;
  const hold = ev.preventDefault.bind(ev);
  let heldByOther = false;
  ev.preventDefault = () => {
    heldByOther = true; // a listener after this one holds it
    hold();
  };
  hold();
  setTimeout(() => !heldByOther && closeSoftly(node)); // after every listener has had its say
}

/** The title row of a window: its title, and the close icon on the right. onClose: what closing means here (a value
 *  to give back); by default the window just closes, as Escape would. */
export function DialogHead({
  title,
  onClose,
  id,
  className,
}: {
  title: ReactNode;
  onClose?: () => void;
  id?: string;
  className?: string;
}) {
  return (
    <div className={css('dialog-head')}>
      <h2 id={id} className={className}>
        {title}
      </h2>
      <button
        type="button"
        className={css('dialog-close')}
        aria-label="Close"
        title="Close"
        onClick={(e) => (onClose ? onClose() : closeSoftly(e.currentTarget.closest('dialog')))}
      >
        <Icon name="close" />
      </button>
    </div>
  );
}

export type Question = {
  title: string;
  message?: ReactNode;
  confirm?: string;
  cancel?: string | null; // null: only the confirming button (a notice)
  danger?: boolean;
};

/** A question before something that can't be undone. Resolves true for the confirming button, false for Cancel,
 *  Escape or a click beside it: ask({ title, message, confirm: 'Delete', danger: true }). */
export function ask(question: Question): Promise<boolean> {
  return new Promise((resolve) => {
    const take = showOverlay(
      <AskDialog
        {...question}
        onDone={(answer) => {
          resolve(answer);
          take();
        }}
      />,
    );
  });
}

/** A window of its own, shown at once: `render(close)` draws what is in it, and close(value) closes it with that
 *  answer. Resolves with the answer, or null when it is closed by Escape or without one. */
export function openDialog<T>(
  render: (close: (value?: T | null) => void) => ReactNode,
  { className = '', label, size = 'm' }: { className?: string; label?: string; size?: DialogSize } = {},
): Promise<T | null> {
  return new Promise((resolve) => {
    const take = showOverlay(
      <OwnDialog
        render={render}
        className={dialogSize(size) + (className ? ' ' + className : '')}
        label={label}
        onDone={(answer: T | null) => {
          resolve(answer);
          take();
        }}
      />,
    );
  });
}

const CONTROLS =
  'input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), a[href], button:not([disabled])';

/** The control a window should open on: the first useful one (a checked radio stands for its group), not its close
 *  icon; a plain Close or Cancel only when there is nothing else yet. Null while it has none. */
function openingControl(node: HTMLElement): { control: HTMLElement; useful: boolean } | null {
  const all = [...node.querySelectorAll<HTMLElement>(CONTROLS)].filter(
    (el) => el.getAttribute('aria-label') !== 'Close',
  );
  const useful = all.find((el) => !/^(close|cancel)$/i.test((el.textContent || '').trim()));
  if (useful instanceof HTMLInputElement && useful.type === 'radio' && !useful.checked && useful.name) {
    const checked = node.querySelector<HTMLInputElement>(
      `input[type="radio"][name="${CSS.escape(useful.name)}"]:checked:not([disabled])`,
    );
    if (checked) return { control: checked, useful: true };
  }
  if (useful) return { control: useful, useful: true };
  return all[0] ? { control: all[0], useful: false } : null;
}

/** Puts the focus on a control in the window when it opens (Task 29, Fix 3 review), and again when a window whose
 *  content comes later (a lazily loaded one, one still loading) gets its first useful control; never once the person
 *  has moved the focus themselves, or when a control in it took the focus on its own (autoFocus). Ends the watch. */
function focusOnOpen(node: HTMLDialogElement) {
  // where showModal() put the focus (the first focusable: often the close icon) is the window's, not the person's
  let placed = node.contains(document.activeElement) ? (document.activeElement as HTMLElement) : null;
  const place = () => {
    const at = document.activeElement;
    if (at !== node && at !== placed && node.contains(at)) return stop(); // the person's, or autoFocus
    const found = openingControl(node);
    if (!found) return;
    if (found.control !== at) found.control.focus();
    placed = found.control;
    if (found.useful) stop();
  };
  const watch = new MutationObserver(place);
  const stop = () => watch.disconnect();
  watch.observe(node, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
  place();
  return stop;
}

function OwnDialog<T>({
  render,
  className,
  label,
  onDone,
}: {
  render: (close: (value?: T | null) => void) => ReactNode;
  className: string;
  label?: string;
  onDone: (answer: T | null) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const answer = useRef<T | null>(null);
  const [close] = useState(() => (value?: T | null) => {
    answer.current = value ?? null;
    closeSoftly(dialog.current);
  });
  const done = useRef(onDone);
  useLayoutEffect(() => {
    done.current = onDone;
  });
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    const unwatch = focusOnOpen(node);
    const free = markBusy();
    const closed = () => done.current(answer.current);
    node.addEventListener('close', closed);
    return () => {
      unwatch();
      free();
      node.removeEventListener('close', closed);
      if (node.open) node.close();
    };
  }, []);
  return (
    <dialog ref={dialog} className={className || undefined} aria-label={label} onCancel={cancelSoftly}>
      {render(close)}
    </dialog>
  );
}

/** A line of text asked for, in place of prompt(): resolves with what was typed (trimmed), or null when cancelled or
 *  left empty. askText({ title: 'Project name', value: 'Old name', confirm: 'Rename' }) */
export function askText({
  title,
  value = '',
  confirm = 'OK',
  placeholder = '',
  maxLength = 120,
}: {
  title: string;
  value?: string;
  confirm?: string;
  placeholder?: string;
  maxLength?: number;
}) {
  return openDialog<string>(
    (close) => (
      <form
        method="dialog"
        onSubmit={(e) => {
          e.preventDefault();
          const typed = String(new FormData(e.currentTarget).get('text') ?? '').trim();
          close(typed || null);
        }}
      >
        <DialogHead title={title} onClose={() => close()} />
        <input name="text" type="text" defaultValue={value} placeholder={placeholder} maxLength={maxLength} autoFocus />
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn" onClick={() => close()}>
            Cancel
          </button>
          <button type="submit" className="btn primary">
            {confirm}
          </button>
        </div>
      </form>
    ),
    { className: css('ask-dialog'), label: title, size: 's' },
  );
}

/** A notice with one button, in place of alert(). */
export function tell(title: string, message?: ReactNode) {
  return ask({ title, message, confirm: 'OK', cancel: null }).then(() => undefined);
}

function AskDialog({
  title,
  message,
  confirm = 'OK',
  cancel = 'Cancel',
  danger = false,
  onDone,
}: Question & { onDone: (answer: boolean) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const yes = useRef<HTMLButtonElement>(null);
  const no = useRef<HTMLButtonElement>(null);
  const answer = useRef(false);

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    (danger || !yes.current ? no.current : yes.current)?.focus(); // Enter on a dangerous question does nothing harmful
    const free = markBusy();
    const closed = () => onDone(answer.current);
    node.addEventListener('close', closed);
    return () => {
      free();
      node.removeEventListener('close', closed);
      if (node.open) node.close();
    };
  }, [danger, onDone]);

  return (
    <dialog
      ref={dialog}
      className={dialogSize('s') + ' ' + css('ask-dialog' + (danger ? ' danger' : ''))}
      aria-label={title}
      onCancel={cancelSoftly}
      onClick={(e) => {
        if (e.target === dialog.current) closeSoftly(dialog.current); // a click beside it
      }}
    >
      <DialogHead title={title} />
      {message ? <p className={css('ask-message')}>{message}</p> : null}
      <div className={css('dialog-buttons')}>
        {cancel !== null && (
          <button ref={no} className="btn" onClick={() => closeSoftly(dialog.current)}>
            {cancel}
          </button>
        )}
        <button
          ref={yes}
          className={'btn ' + (danger ? 'danger-solid' : 'primary')}
          onClick={() => {
            answer.current = true;
            closeSoftly(dialog.current);
          }}
        >
          {confirm}
        </button>
      </div>
    </dialog>
  );
}

/** A dialog of its own, shown while it is mounted. onClose fires on Escape, its close icon (DialogHead) or close(). */
export function Modal({
  children,
  onClose,
  className,
  label,
  size = 'm',
}: {
  children: ReactNode;
  onClose: () => void;
  className?: string;
  label?: string;
  size?: DialogSize;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  }, [onClose]);
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    const free = markBusy();
    const closed = () => close.current();
    node.addEventListener('close', closed);
    return () => {
      free();
      node.removeEventListener('close', closed);
      if (node.open) node.close();
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      className={dialogSize(size) + (className ? ' ' + className : '')}
      aria-label={label}
      onCancel={cancelSoftly}
    >
      {children}
    </dialog>
  );
}

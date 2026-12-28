import { describe, expect, it } from 'vitest';
import { inDialogOrMenu, pressable, toolKey } from './tools';

const key = (k: string, extra: Partial<KeyboardEvent> = {}) =>
  ({
    key: k,
    code: k === ' ' ? 'Space' : 'Key' + k.toUpperCase(),
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    repeat: false,
    isComposing: false,
    ...extra,
  }) as KeyboardEvent;

describe('toolKey', () => {
  it('V is Move, H is Pan, Space is pan while held, either case', () => {
    expect(toolKey(key('v'))).toBe('move');
    expect(toolKey(key('V'))).toBe('move');
    expect(toolKey(key('h'))).toBe('pan');
    expect(toolKey(key('H'))).toBe('pan');
    expect(toolKey(key(' '))).toBe('space');
    expect(toolKey(key('u'))).toBeNull();
  });

  it('B is Brush and T is Text, either case, and on another script by the key where they are', () => {
    expect(toolKey(key('b'))).toBe('brush');
    expect(toolKey(key('B'))).toBe('brush');
    expect(toolKey(key('t'))).toBe('text');
    expect(toolKey(key('T'))).toBe('text');
    expect(toolKey(key('и', { code: 'KeyB' }))).toBe('brush'); // Russian
    expect(toolKey(key('е', { code: 'KeyT' }))).toBe('text');
    expect(toolKey(key('b', { ctrlKey: true }))).toBeNull();
    expect(toolKey(key('t', { repeat: true }))).toBeNull();
  });

  it('never with Ctrl, ⌘ or Alt (Ctrl+V pastes), never while a word is composed', () => {
    for (const k of ['v', 'h', ' ']) {
      expect(toolKey(key(k, { ctrlKey: true }))).toBeNull();
      expect(toolKey(key(k, { metaKey: true }))).toBeNull();
      expect(toolKey(key(k, { altKey: true }))).toBeNull();
      expect(toolKey(key(k, { isComposing: true }))).toBeNull();
    }
  });

  it('V and H repeating do nothing; Space repeating is still Space (the page must not scroll)', () => {
    expect(toolKey(key('v', { repeat: true }))).toBeNull();
    expect(toolKey(key('h', { repeat: true }))).toBeNull();
    expect(toolKey(key(' ', { repeat: true }))).toBe('space');
  });

  it('knows Space by its code on other keyboard layouts', () => {
    expect(toolKey(key('Spacebar', { code: 'Space' }))).toBe('space');
  });

  it('on a keyboard of another script, the keys where V and H are; a Latin letter goes by the letter', () => {
    expect(toolKey(key('м', { code: 'KeyV' }))).toBe('move'); // Russian
    expect(toolKey(key('р', { code: 'KeyH' }))).toBe('pan');
    expect(toolKey(key('ω', { code: 'KeyV' }))).toBe('move'); // Greek
    expect(toolKey(key('z', { code: 'KeyV' }))).toBeNull(); // a Latin layout where that key is another letter
    expect(toolKey(key('v', { code: 'KeyZ' }))).toBe('move');
    expect(toolKey(key('м', { code: 'KeyV', ctrlKey: true }))).toBeNull();
    expect(toolKey(key('м', { code: 'KeyV', repeat: true }))).toBeNull();
  });
});

describe('where the keys are left alone', () => {
  it('in a dialog or a menu', () => {
    document.body.innerHTML = `
      <div role="dialog"><button id="a">A</button></div>
      <div role="menu"><span id="b">B</span></div>
      <dialog open><span id="c">C</span></dialog>
      <div id="d">D</div>`;
    for (const id of ['a', 'b', 'c']) expect(inDialogOrMenu(document.getElementById(id))).toBe(true);
    expect(inDialogOrMenu(document.getElementById('d'))).toBe(false);
    expect(inDialogOrMenu(null)).toBe(false);
  });

  it('a hidden menu elsewhere in the page does not count', () => {
    document.body.innerHTML = `<div role="menu" class="hidden" style="display:none"></div><div id="d">D</div>`;
    expect(inDialogOrMenu(document.getElementById('d'))).toBe(false);
  });

  it('Space belongs to controls it presses (buttons, players with controls, boxes to tick), not links or the page', () => {
    document.body.innerHTML = `
      <button id="a">A</button><video id="b" controls></video><input id="c" type="checkbox" />
      <div id="e" role="tab" tabindex="0"></div><summary id="f">F</summary>
      <a id="g" href="#x">G</a><video id="h"></video><div id="i" tabindex="0"></div><div id="j"></div>`;
    for (const id of ['a', 'b', 'c', 'e', 'f']) expect(pressable(document.getElementById(id))).toBe(true);
    for (const id of ['g', 'h', 'i', 'j']) expect(pressable(document.getElementById(id))).toBe(false);
    expect(pressable(document.body)).toBe(false);
  });
});

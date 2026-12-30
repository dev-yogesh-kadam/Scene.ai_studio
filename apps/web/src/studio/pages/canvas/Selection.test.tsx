// Task 57: the selection bar's More menu offers the states the person's project role allows, for one frame or
// several (the page's half of the role table; the server's is test_approval.py), and Compare for two pictures or two
// videos.

import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { OverlayHost } from '../../../common/components/OverlayHost';
import type { Item } from '../../../common/media/item';
import { Camera } from './camera';
import { Selection } from './Selection';

const frame = (id: number, extra: Partial<Item> = {}): Item => ({
  id,
  name: `Take ${id}`,
  kind: 'video',
  workflow: 'upload/file',
  filename: `${id}.mp4`,
  created: id,
  ...extra,
});

function menu(role: string, chosen: Item[], readOnly = false) {
  const onState = vi.fn();
  const onCompare = vi.fn();
  const spots = new Map(chosen.map((c, i) => [c.id, { x: i * 400, y: 0, h: 200 }]));
  const view = render(
    <>
      <Selection
        camera={new Camera()}
        chosen={chosen}
        keys={chosen.map((c) => c.id)}
        spots={spots}
        project={7}
        hidden={false}
        readOnly={readOnly}
        role={role}
        onOpen={() => {}}
        onRerun={() => {}}
        onReuseSeed={() => {}}
        onDownload={() => {}}
        onKeep={() => {}}
        onShare={() => {}}
        onState={onState}
        onCompare={onCompare}
      />
      <OverlayHost />
    </>,
  );
  const more = screen.queryByRole('button', { name: 'More' });
  if (more) fireEvent.click(more);
  // no More button: nothing to offer (a menu of an earlier test may still be on the page)
  const rows = more ? screen.queryAllByRole('menuitem').map((b) => b.textContent?.replace(/\d+$/, '') ?? '') : [];
  return { rows, onState, onCompare, view };
}

describe('the More menu of the selection', () => {
  it('a Creator: Ready for review on a draft, nothing on approved work', () => {
    expect(menu('creator', [frame(1)]).rows).toEqual(['Add to NeuralCore', 'Ready for review']);
  });
  it('a Creator on approved work: no state to set', () => {
    expect(menu('creator', [frame(1, { approval: 'approved' })]).rows).toEqual(['Add to NeuralCore']);
  });
  it('a Manager, an Owner (and a Studio admin, an owner there): every state, and unlock', () => {
    for (const role of ['manager', 'owner']) {
      const { rows, view } = menu(role, [frame(1, { approval: 'approved' })]);
      expect(rows).toEqual(['Add to NeuralCore', 'Set to Draft', 'Ready for review', 'Request changes…']);
      view.unmount();
    }
  });
  it('a Viewer (a guest too): nothing to set', () => {
    expect(menu('viewer', [frame(1)], true).rows).toEqual([]);
  });
  it('several frames at once, and Compare for two of a kind', () => {
    const { rows, onState, onCompare } = menu('manager', [frame(1), frame(2)]);
    expect(rows).toEqual(['Compare', 'Ready for review', 'Request changes…', 'Approve']);
    fireEvent.click(within(document.body).getByRole('menuitem', { name: /Approve/ }));
    expect(onState).toHaveBeenCalledWith(
      [expect.objectContaining({ id: 1 }), expect.objectContaining({ id: 2 })],
      'approved',
    );
    expect(onCompare).not.toHaveBeenCalled();
  });
  it('no Compare for a picture and a video', () => {
    expect(menu('manager', [frame(1), frame(2, { kind: 'image' })]).rows).not.toContain('Compare');
  });
});

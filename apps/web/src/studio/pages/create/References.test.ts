import { describe, expect, it } from 'vitest';
import { newForm, type Workflow } from '../../features/jobs/jobForm';
import { movedRef, withRefs } from './References';

const refs = Array.from({ length: 30 }, (_, i) => ({
  id: `ref_${i + 1}`,
  label: `REFERENCE ${i + 1}`,
  kind: 'image' as const,
  optional: true,
  order: i + 1,
  tag: `image ${i + 1}`,
}));
const wf = {
  id: 'video/@seedance_2_6_flash',
  title: 'Seedance 2.6 Flash',
  description: '',
  controls: [{ id: 'p', label: 'Prompt', role: 'prompt', default: '' }],
  options: [],
  refs: [{ id: 'first', label: 'First frame', kind: 'image' as const, optional: true }, ...refs],
  slots: { first_frame: 'first' },
  hints: [],
} as unknown as Workflow;

const files = (n: number) => Array.from({ length: n }, (_, i) => new File(['x'], `p${i + 1}.png`, { type: 'image/png' }));
const names = (form: ReturnType<typeof newForm>) => refs.map((r) => form.refs[r.id]?.name).filter(Boolean);

globalThis.URL.createObjectURL = () => 'blob:x';
globalThis.URL.revokeObjectURL = () => undefined;

describe('a list of reference pictures', () => {
  it('takes 14 pictures at once, numbered in the order picked', () => {
    const { form, left } = withRefs(newForm(wf), refs[0], files(14));
    expect(left).toBe(0);
    expect(names(form)).toEqual(files(14).map((f) => f.name));
    expect(form.refs.ref_14?.name).toBe('p14.png');
    expect(form.refs.first).toBeUndefined();
  });

  it('leaves out what is past the maximum and says how many', () => {
    const { form, left } = withRefs(newForm(wf), refs[0], files(32));
    expect(left).toBe(2);
    expect(names(form)).toHaveLength(30);
  });

  it('moves a picture one place earlier or later', () => {
    const { form } = withRefs(newForm(wf), refs[0], files(3));
    const moved = movedRef(form, refs[2], -1);
    expect(names(moved)).toEqual(['p1.png', 'p3.png', 'p2.png']);
    expect(names(movedRef(moved, refs[0], -1))).toEqual(['p1.png', 'p3.png', 'p2.png']); // the first stays first
  });
});

// How the Export window opens (the viewer's More menu and a card's menu, for a film made as a page or a motion
// project); the window itself (ExportDialog.tsx) is loaded when it is opened.
import { lazy, Suspense } from 'react';
import { openDialog } from '../components/Dialog';
import { Loading } from '../components/States';

const ExportDialog = lazy(() => import('./ExportDialog'));

/** Whether an item can be exported in other formats and sizes: a film the studio drew from a page (Task 21 Part 7). */
export const exportable = (item: { workflow?: string; kind?: string }) =>
  item.workflow === 'edit/html' && (item.kind === 'video' || item.kind === 'image');

export function openExport(id: number, name: string) {
  void openDialog<void>(
    (close) => (
      <Suspense fallback={<Loading>Opening…</Loading>}>
        <ExportDialog id={id} name={name} close={() => close()} />
      </Suspense>
    ),
    { label: 'Export' },
  );
}

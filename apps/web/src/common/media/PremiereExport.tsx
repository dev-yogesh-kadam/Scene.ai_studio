// How the Premiere window opens (from the viewer's More menu, a card's menu, the agent and the Director); the window
// itself (PremiereDialog.tsx) is loaded when it is opened.
import { lazy, Suspense } from 'react';
import { openDialog } from '../components/Dialog';
import { Loading } from '../components/States';

const PremiereDialog = lazy(() => import('./PremiereDialog'));

export function openPremiere(id: number, name: string) {
  void openDialog<void>(
    (close) => (
      <Suspense fallback={<Loading>Opening…</Loading>}>
        <PremiereDialog id={id} name={name} close={() => close()} />
      </Suspense>
    ),
    {
      label: 'Export for Adobe Premiere',
    },
  );
}

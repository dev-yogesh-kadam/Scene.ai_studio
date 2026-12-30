// The console's one query client and its provider, in a file of their own (Task 45): the shell draws without them, and
// they come with the first section (sectionList.section), the sign-in page and the overlays, so the console's first
// load does not carry the query library.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { OverlayHost } from '../common/components/OverlayHost';

// A section shows what is true now: asked each time it opens or is drawn again, and once only.
export const client = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: false } } });

export function QueryHost({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** What opens over the page (a section's windows ask the server too), with the same client. */
export default function Overlays() {
  return (
    <QueryHost>
      <OverlayHost />
    </QueryHost>
  );
}

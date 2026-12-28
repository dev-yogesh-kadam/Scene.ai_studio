// The Home page, where signing in lands (Task 25). Three faces: Welcome for someone in no organization (Welcome.tsx),
// First Steps in an organization until the person has made something there (FirstSteps.tsx), then the Screening
// Room, the everyday Home (Screening.tsx): a film across the top, the prompt that hands a whole film to the Scene
// Director, the person's projects, and the work an admin picked.
// A prompt typed on the landing page before signing up comes in the address and waits in the prompt box; so does a
// Guide example's "Try this" (/home?try=<key>: that example's words, loaded with the Guide's examples when asked; an
// unknown key or `ask=` gives nothing). `prompt=` is the one free-text way in: it fills the box and never sends.

import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useLocation } from 'react-router';
import { itemsPage } from '@scene/shared/api/items';
import type { ProjectRow } from '@scene/shared/types/api';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { promptOf } from '../../../common/landing/words';
import type { Item } from '../../../common/media/item';
import { inShown, useCurrentOrg } from '../../orgs';
import { useProjects } from '../library/LibraryPage';
import { FirstSteps } from './FirstSteps';
import { ScreeningRoom } from './Screening';
import { Welcome } from './Welcome';

const Loading = () => (
  <div aria-busy="true">
    <Skeleton count={3} shape="line" />
  </div>
);

export default function HomePage() {
  const location = useLocation();
  const [typed] = useState(() => promptOf(location.search));
  const [asked, setAsked] = useState('');
  useEffect(() => {
    if (!/[?&](try|ask)=/.test(location.search)) return;
    void import('../guide/examples').then(({ guideAsk }) => {
      const { text, rest } = guideAsk(location.search);
      history.replaceState(history.state, '', location.pathname + rest); // the key leaves the address at once
      if (text) setAsked(text);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, as the page opens
  }, []);
  const waiting = asked || typed;
  const fresh = asked ? 'asked' : 'typed'; // a Guide example that came in starts the prompt box again with its words
  const shown = useCurrentOrg();
  const rows = ((useProjects().data ?? []) as ProjectRow[]).filter((p) => inShown(p, shown));
  // made anything yet in the organization shown (their own items there): until then, First Steps
  const ref = shown.current?.ref ?? '';
  const made = useQuery({
    queryKey: ['library', 'home', 'made-in', ref],
    queryFn: () => itemsPage<Item>({ org: ref, limit: 1 }).then((a) => a.items.length > 0),
    enabled: !!ref && !shown.isOlder,
  });

  if (shown.loading) return <Loading />;
  if (shown.error) return <ErrorBanner error={shown.error} onRetry={shown.retry} />;
  if (shown.none) return <Welcome />;
  if (shown.isOlder || !shown.current) return <ScreeningRoom key={fresh} org={null} rows={rows} waiting={waiting} />;
  if (made.isError) return <ErrorBanner error={made.error} onRetry={() => void made.refetch()} />;
  if (made.isPending) return <Loading />;
  return made.data ? (
    <ScreeningRoom key={fresh} org={shown.current} rows={rows} waiting={waiting} />
  ) : (
    <FirstSteps key={fresh} org={shown.current} rows={rows} waiting={waiting} />
  );
}

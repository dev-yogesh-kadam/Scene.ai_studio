// Task 33 part 3: the agent offers to report a bug. When something of ours breaks in a chat, the studio keeps a drafted
// report with the turn or the plan (bug_offers.py) and the chat shows a card under it: "Something went wrong. Send a
// report to the Scene.ai team?" with Send report, See what is sent and Not now. Nothing is sent until the click: the
// draft is the server's, and Send report only names the card. See what is sent opens the usual form, filled in and
// editable, where pictures can be attached. A card that was sent says so after a refresh and in the person's other
// windows (the live connection's bug_offers loads the cards again). Only the person whose turn it was sees their cards.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api, ApiError } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import s from './offers.module.css';

export type BugOffer = {
  id: number;
  status: 'offered' | 'sent';
  turn: string;
  plan: number | null;
  source: 'turn' | 'plan' | 'said';
  number: string;
  title: string;
  type: string;
  description: string;
};

export const CARD_WORDS = 'Something went wrong. Send a report to the Scene.ai team?';
export const offersKey = (project: number, tab: string) => ['bug-offers', project, tab];

/** The person's cards in one agent tab (none for someone else's chat, read only). */
export function useBugOffers(project: number, tab: string | null, enabled: boolean) {
  return useQuery({
    queryKey: offersKey(project, tab || ''),
    queryFn: () =>
      api<{ offers: BugOffer[] }>(`/api/bug-offers?project=${project}&tab=${encodeURIComponent(tab || '')}`).then(
        (found) => found.offers,
      ),
    enabled: enabled && !!tab,
    staleTime: 30_000,
  });
}

/** The cards of one run (by its turn or its plan), and those of no run shown (at the end). */
export function offersFor(offers: BugOffer[], run: { turn?: string; plan?: number }) {
  return offers.filter((o) => (o.turn && o.turn === run.turn) || (o.plan != null && o.plan === run.plan));
}

export function BugOfferCard({ offer, project }: { offer: BugOffer; project: number }) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [sent, setSent] = useState(offer.status === 'sent' ? offer.number : '');
  const [gone, setGone] = useState(false);
  const reload = () => void client.invalidateQueries({ queryKey: ['bug-offers'] });
  const number = sent || (offer.status === 'sent' ? offer.number : '');
  if (gone) return null;
  if (number) {
    return (
      <div className={s.card} data-testid="bug-offer" data-state="sent" role="status">
        <Icon name="check" />
        <p>Sent. Report {number}, thank you.</p>
      </div>
    );
  }
  const send = async () => {
    if (busy) return; // a double click sends once (and the server sends a card once whatever comes)
    setBusy(true);
    setProblem('');
    try {
      const done = await api<{ number: string }>(`/api/bug-offers/${offer.id}/send`, { method: 'POST' });
      setSent(done.number);
      reload();
    } catch (e) {
      // the hourly limit, or the studio away: said here, and the draft is kept for later
      setProblem(e instanceof ApiError || e instanceof Error ? e.message : 'The report was not sent. Try again.');
    } finally {
      setBusy(false);
    }
  };
  const look = () => {
    void import('./BugReport').then(({ bugReportDialog }) =>
      bugReportDialog(project || undefined, {
        offer: offer.id,
        title: offer.title,
        type: offer.type,
        description: offer.description,
      }).then((done) => {
        if (done) {
          setSent(done.number);
          reload();
        }
      }),
    );
  };
  const later = async () => {
    setBusy(true);
    try {
      await api(`/api/bug-offers/${offer.id}/dismiss`, { method: 'POST' });
      setGone(true);
      reload();
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={s.card} data-testid="bug-offer" data-state={problem ? 'problem' : 'offered'}>
      <Icon name="bug" />
      <div className={s.body}>
        <p>{CARD_WORDS}</p>
        {problem && (
          <p className={s.problem} role="alert">
            {problem}
          </p>
        )}
        <div className={s.buttons}>
          <button type="button" className="btn small primary" disabled={busy} onClick={() => void send()}>
            {busy ? 'Sending…' : 'Send report'}
          </button>
          <button type="button" className="btn small" disabled={busy} onClick={look}>
            See what is sent
          </button>
          <button type="button" className="btn small ghost" disabled={busy} onClick={() => void later()}>
            Not now
          </button>
        </div>
      </div>
    </div>
  );
}

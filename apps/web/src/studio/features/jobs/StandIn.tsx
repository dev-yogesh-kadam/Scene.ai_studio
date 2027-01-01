// Task 54 (the user's answer: ask first): a job whose model's content filter refused it, with another model offered in
// its place. "Y refused this. Make it with X, N credits?" Nothing runs or is charged until the click, which starts a
// NEW job on X at X's price (POST /api/jobs/{id}/stand-in); its result says "Made with X, because Y refused it".
// Shown under the failed job on the Create page and in the agent's chat; not on the canvas (its page budget).

import { useState } from 'react';
import type { Job } from '@scene/shared/types/api';
import { api } from '../../../common/api';
import { shownCredits } from '../../../common/format';

export function StandInOffer({ job, onMade }: { job: Pick<Job, 'id' | 'status' | 'provider'>; onMade?: () => void }) {
  const offer = job.provider?.stand_in;
  const [state, setState] = useState<{ busy?: boolean; done?: boolean; error?: string }>({});
  if (job.status !== 'failed' || !offer) return null;
  if (job.provider?.stand_in_taken && !state.done) return <span>{`Made again with ${offer.title}.`}</span>;
  const price = offer.credits != null ? `, ${shownCredits(offer.credits)} credits` : '';
  const make = async () => {
    setState({ busy: true });
    try {
      await api(`/api/jobs/${job.id}/stand-in`, {
        method: 'POST',
        json: {
          submission: `stand-in-${job.id}`,
          ...(offer.credits != null ? { max_credits: offer.credits } : {}),
        },
      });
      setState({ done: true });
      onMade?.();
    } catch (e) {
      setState({ error: (e as Error).message });
    }
  };
  return (
    <div role="group" aria-label="Another model" data-testid="stand-in-offer">
      <span>{`${offer.refused} refused this. Make it with ${offer.title}${price}?`} </span>
      {state.done ? (
        <span>It is in the queue.</span>
      ) : (
        <button type="button" className="btn small" disabled={state.busy} onClick={() => void make()}>
          Make it with {offer.title}
        </button>
      )}
      {state.error && <span role="alert"> {state.error}</span>}
    </div>
  );
}

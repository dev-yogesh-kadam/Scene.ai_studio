// A request to invite (Task 33, part 4), told to the organization's Owner and the Managers who add people to that
// project: a quiet notice in the corner of every page, never a window over it. Open Add people opens the
// organization's Add people with the email, the role and the project filled in; Dismiss hides it. The request also
// waits on the organization's settings page (InviteAsks.tsx) until it is answered or declined.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { INVITE_ASK_NOTICE } from '../../live';
import { useSession } from '../../session';
import s from './InviteAskNotice.module.css';

export type InviteAsk = {
  text: string;
  org?: string;
  ref: string;
  email: string;
  role?: string;
  org_role?: 'member' | 'viewer';
  project_id: number;
  roles?: ('manager' | 'member' | 'viewer')[];
  days?: number;
};

export function InviteAskNotice() {
  const client = useQueryClient();
  const { user } = useSession();
  const asked = useQuery<InviteAsk | null>({
    queryKey: INVITE_ASK_NOTICE,
    queryFn: () => null,
    enabled: false,
    staleTime: Infinity,
  }).data;
  if (!asked) return null;
  const dismiss = () => client.setQueryData(INVITE_ASK_NOTICE, null);
  const open = async () => {
    dismiss();
    const { addPeopleDialog } = await import('./AddPeople');
    await addPeopleDialog({
      orgRef: asked.ref,
      orgName: asked.org ?? '',
      roles: asked.roles ?? [],
      days: asked.days ?? 7,
      publicUrl: user.public_url,
      prefill: {
        email: asked.email,
        role: asked.org_role ?? 'member',
        projectId: asked.project_id,
        projectRole: asked.role ?? 'creator',
      },
    });
    void client.invalidateQueries({ queryKey: ['org'] });
  };
  return (
    <div className={s.notice} role="status" aria-label="Request to invite" data-testid="invite-ask-notice">
      <b>Request to invite</b>
      <span>{asked.text}</span>
      <span className={s.buttons}>
        <button type="button" className="btn small primary" onClick={() => void open()}>
          Open Add people
        </button>
        <button type="button" className="btn small quiet" onClick={dismiss}>
          Dismiss
        </button>
      </span>
    </div>
  );
}

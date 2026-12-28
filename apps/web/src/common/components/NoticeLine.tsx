// One line of news after a change on a settings page: green when it worked, red when it didn't, empty for none. Kept
// here, not in a page, so a page that shows it doesn't pull another page's code with it.

export type Notice = { ok: boolean; text: string } | null;

export function NoticeLine({ notice }: { notice: Notice }) {
  return <p className={'notice' + (notice ? (notice.ok ? ' ok' : ' error') : '')}>{notice?.text ?? ''}</p>;
}

// A credit change's reason, in words. Old rows of a person's own credits (welcome, invite, admin grant before
// organizations, and their closing) keep their names in the list and the filter.
export const REASON: Record<string, string> = {
  welcome: 'Sign-up credits (old)',
  invite: 'Invite credits (old)',
  generation: 'Generation',
  agent: 'Agent message',
  refund: 'Refund',
  'admin grant': 'Changed by an admin',
  'old credits closed': 'Old credits closed',
};

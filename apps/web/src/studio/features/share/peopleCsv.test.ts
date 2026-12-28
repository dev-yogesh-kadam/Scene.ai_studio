import { describe, expect, it } from 'vitest';
import { CSV_TEMPLATE, readPeopleCsv } from './peopleCsv';

describe('a CSV of people to add', () => {
  it('reads the template', () => {
    expect(readPeopleCsv(CSV_TEMPLATE)).toEqual({
      people: [
        { email: 'sam@example.com', role: 'viewer' },
        { email: 'alex@example.com', role: 'creator' },
      ],
      problems: [],
    });
  });

  it('takes a missing role as the default, any case, quotes, Windows line ends and a BOM', () => {
    const found = readPeopleCsv('\uFEFFEmail,Role\r\n"Kim@Example.com",VIEWER\r\nlee@example.com\r\n\r\n', 'creator');
    expect(found.people).toEqual([
      { email: 'kim@example.com', role: 'viewer' },
      { email: 'lee@example.com', role: 'creator' },
    ]);
  });

  it('shows bad rows with the reason and adds nothing for them', () => {
    const found = readPeopleCsv(
      'email,role\nnot-an-email,viewer\nsam@example.com,owner\nsam@example.com,viewer\nsam@example.com,creator\n',
    );
    expect(found.people).toEqual([{ email: 'sam@example.com', role: 'viewer' }]);
    expect(found.problems.map((p) => [p.line, p.problem])).toEqual([
      [2, 'Not an email address.'],
      [3, 'The role must be viewer, creator or manager.'],
      [5, 'This email is in the file twice.'],
    ]);
  });

  it('keeps to 50 people at a time', () => {
    const text = Array.from({ length: 55 }, (_, i) => `p${i}@example.com,viewer`).join('\n');
    const found = readPeopleCsv(text);
    expect(found.people).toHaveLength(50);
    expect(found.problems).toHaveLength(5);
  });
});

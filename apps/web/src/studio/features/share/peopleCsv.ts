// A list of people to add from a CSV file (columns email,role), read in the browser. Nothing is sent from here: each
// good row becomes one of the dialog's chips, and each bad row is shown with why.

export type CsvPerson = { email: string; role: string };
export type CsvProblem = { line: number; text: string; problem: string };

const EMAIL = /^[^\s,;<>()"'@]+@[^\s,;<>()"'@]+\.[^\s,;<>()"'@]+$/;
const ROLES = ['viewer', 'creator', 'manager'];
export const CSV_MOST = 50; // as many as the studio adds at a time
export const CSV_TEMPLATE = 'email,role\nsam@example.com,viewer\nalex@example.com,creator\n';

/** One line's cells, with "quoted, values" kept whole. */
function cells(line: string) {
  const found: string[] = [];
  let cell = '';
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted && ch === '"' && line[i + 1] === '"') {
      cell += '"';
      i++;
    } else if (ch === '"') quoted = !quoted;
    else if (ch === ',' && !quoted) {
      found.push(cell);
      cell = '';
    } else cell += ch;
  }
  found.push(cell);
  return found.map((c) => c.trim());
}

export function readPeopleCsv(text: string, defaultRole = 'creator') {
  const people: CsvPerson[] = [];
  const problems: CsvProblem[] = [];
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/);
  lines.forEach((raw, i) => {
    const line = i + 1;
    if (!raw.trim()) return;
    const [first = '', second = ''] = cells(raw);
    if (i === 0 && first.toLowerCase() === 'email') return; // the header
    const email = first.toLowerCase();
    const role = (second || defaultRole).toLowerCase();
    if (!EMAIL.test(email)) return problems.push({ line, text: raw.trim(), problem: 'Not an email address.' });
    if (!ROLES.includes(role))
      return problems.push({ line, text: raw.trim(), problem: 'The role must be viewer, creator or manager.' });
    if (people.some((p) => p.email === email))
      return problems.push({ line, text: raw.trim(), problem: 'This email is in the file twice.' });
    if (people.length >= CSV_MOST)
      return problems.push({ line, text: raw.trim(), problem: `At most ${CSV_MOST} people at a time.` });
    people.push({ email, role });
  });
  return { people, problems };
}

// What the start scripts (start.bat, start.sh) have to do again after a `git pull`: exits 0 when it is due, 1 when not.
//
//   node scripts/start.stale.mjs packages   the root's packages (npm workspaces) are not installed, or package-lock.json
//                                           or a workspace's package.json changed after the last `npm install`

import { statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');

/** When `path` was changed, 0 when it is not there. */
function changed(path) {
  return statSync(join(root, path), { throwIfNoEntry: false })?.mtimeMs ?? 0;
}

const checks = {
  // npm writes node_modules/.package-lock.json at the end of every install.
  packages: () => {
    const installed = changed('node_modules/.package-lock.json');
    const wanted = ['package.json', 'package-lock.json', 'apps/web/package.json',
      'packages/shared/package.json'].map(changed);
    return !installed || Math.max(...wanted) > installed;
  },
};

const check = checks[process.argv[2]];
if (!check) {
  console.error('Say what to check: ' + Object.keys(checks).join(' or '));
  process.exit(2);
}
process.exit(check() ? 0 : 1);

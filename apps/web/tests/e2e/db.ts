// A row no route can make, set up straight in the test studio's throwaway database (global-setup.ts keeps its address
// in E2E_DATABASE_URL): a video "a model made", with its prompt and model, where the tests can only upload files.
// Never the live database: the address is the one tests/support/studio.mjs made, and it is dropped after the run.

import { spawnSync } from 'node:child_process';
import { join } from 'node:path';
import { REPO } from '../support/studio.mjs';

const PYTHON =
  process.platform === 'win32' ? join(REPO, '.venv', 'Scripts', 'python.exe') : join(REPO, '.venv', 'bin', 'python');

const SCRIPT = `
import json, os, sys, psycopg
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    conn.execute("UPDATE generations SET workflow = %s, settings = %s::jsonb WHERE id = %s",
                 (sys.argv[1], sys.argv[2], int(sys.argv[3])))
`;

/** Make an uploaded item look as a model made it: its workflow, and settings with the prompt and the model's name. */
export function madeByModel(
  itemId: number,
  name: string,
  prompt: string,
  model: string,
  workflow = 'video/minimax_h3',
) {
  const url = process.env.E2E_DATABASE_URL;
  if (!url) throw new Error('E2E_DATABASE_URL is not set: run through Playwright (global-setup.ts).');
  const done = spawnSync(
    PYTHON,
    ['-c', SCRIPT, workflow, JSON.stringify({ prompt, workflow_title: model, name }), String(itemId)],
    { encoding: 'utf8', env: { ...process.env, E2E_DATABASE_URL: url } },
  );
  if (done.status !== 0) throw new Error(`Could not set up the item: ${done.stderr || done.stdout}`);
}

const RUN = `
import json, os, sys, psycopg
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    cursor = conn.execute(sys.argv[1], json.loads(sys.argv[2]))
    rows = cursor.fetchall() if cursor.description else []
    print(json.dumps([list(r) for r in rows], default=str))
`;

/** One statement on the test studio's throwaway database (%s for each value), for a row no route makes: an older
 *  project from before organizations. Returns its rows (for a RETURNING). */
export function runSql(statement: string, values: unknown[] = []): unknown[][] {
  const url = process.env.E2E_DATABASE_URL;
  if (!url) throw new Error('E2E_DATABASE_URL is not set: run through Playwright (global-setup.ts).');
  const done = spawnSync(PYTHON, ['-c', RUN, statement, JSON.stringify(values)], {
    encoding: 'utf8',
    env: { ...process.env, E2E_DATABASE_URL: url },
  });
  if (done.status !== 0) throw new Error(`Could not run the statement: ${done.stderr || done.stdout}`);
  return JSON.parse(done.stdout.trim() || '[]') as unknown[][];
}

/** The tests' fake model provider (backend/tests/fake_studio.py, kind test_models) switched off or on again, for a
 *  file that sets up a provider world of its own (its own fake ComfyUI / paid providers) and reads the model lists:
 *  its models are then the only ones offered. The studio reads the providers again within 5 s (workflows.FRESH): on
 *  again, it waits that long, so the next file (which may make a picture at once) finds the models back. */
export async function testModels(on: boolean) {
  runSql("UPDATE providers SET active = %s WHERE kind = 'test_models'", [on ? 1 : 0]);
  if (on) await new Promise((done) => setTimeout(done, 6_000));
}

/** Put a person in the organization of another, as a Member (since 0039 someone outside a project's organization is
 *  a guest there: a viewer at most). `ownerEmail`: someone in it (its first organization). */
export function joinOrgOf(ownerEmail: string, email: string) {
  runSql(
    'INSERT INTO organization_members (org_id, user_id, role, joined) ' +
      "SELECT m.org_id, p.id, 'member', now() FROM organization_members m JOIN users o ON o.id = m.user_id " +
      'JOIN users p ON p.email = %s WHERE o.email = %s ORDER BY m.joined LIMIT 1 ON CONFLICT DO NOTHING',
    [email, ownerEmail],
  );
}

/** Task 33: someone made the first result in an organization (organizations.started, as jobs.py sets it when a job
 *  records one): by its ref, or the first organization of the person with this email. */
export function startOrg(refOrEmail: string) {
  runSql(
    'UPDATE organizations SET started = now() WHERE started IS NULL AND (ref = %s OR id = ' +
      '(SELECT m.org_id FROM organization_members m JOIN users u ON u.id = m.user_id WHERE u.email = %s ' +
      'ORDER BY m.joined LIMIT 1))',
    [refOrEmail, refOrEmail],
  );
}

/** An older project (made before organizations: no organization) of this person. Returns {id, ref}. */
export function olderProject(ownerEmail: string, name: string) {
  const ref =
    'PRJ' +
    Array.from({ length: 13 }, () => 'abcdefghijkmnpqrstuvwxyz23456789'[Math.floor(Math.random() * 32)]).join('');
  const rows = runSql(
    "INSERT INTO projects (user_id, name, created, canvas_name, ref) SELECT id, %s, now(), 'Module 1', %s FROM users " +
      'WHERE email = %s RETURNING id',
    [name, ref, ownerEmail],
  );
  return { id: Number(rows[0][0]), ref };
}

const BOARD_SCRIPT = `
import json, os, sys, time, psycopg
item, board, shot, group = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    owner, project = conn.execute("SELECT user_id, project_id FROM generations WHERE id = %s", (item,)).fetchone()
    conn.execute("UPDATE generations SET settings = COALESCE(settings, '{}'::jsonb) || %s::jsonb WHERE id = %s",
                 (json.dumps({"board": board, **({"shot_number": shot} if shot else {})}), item))
    row = conn.execute("SELECT data FROM boards WHERE user_id = %s AND project_id = %s AND kind = 'placement'",
                       (owner, project)).fetchone()
    data = (row[0] if isinstance(row[0], dict) else json.loads(row[0])) if row else {"boards": []}
    found = next((b for b in data["boards"] if b["name"] == board), None)
    if found is None:
        found = {"name": board, "created": time.time(), "stacks": []}
        data["boards"].append(found)
    stack = next((s for s in found["stacks"] if group and s["group"] == group), None)
    if stack is None:
        stack = {"group": group or "shot:%d:%d" % (shot, item), "items": []}
        if shot:
            stack["shot_number"] = shot
        found["stacks"].append(stack)
    stack["items"] = [item] + stack["items"]   # the newest on top
    conn.execute("INSERT INTO boards (user_id, project_id, kind, data, updated) VALUES (%s, %s, 'placement', %s::jsonb, now()) "
                 "ON CONFLICT (user_id, project_id, kind) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                 (owner, project, json.dumps(data)))
`;

/** Put an uploaded item on a board of its canvas (Outputs), as a finished job of that shot would (placement.py). With
 *  `group`, on that board's stack of that name: a new version on top of the ones before. */
export function placeOnBoard(itemId: number, board: string, shot: number, group = '') {
  const url = process.env.E2E_DATABASE_URL;
  if (!url) throw new Error('E2E_DATABASE_URL is not set: run through Playwright (global-setup.ts).');
  const done = spawnSync(PYTHON, ['-c', BOARD_SCRIPT, String(itemId), board, String(shot), group], {
    encoding: 'utf8',
    env: { ...process.env, E2E_DATABASE_URL: url },
  });
  if (done.status !== 0) throw new Error(`Could not place the item: ${done.stderr || done.stdout}`);
}

const SHOT_SCRIPT = `
import json, os, sys, psycopg
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    conn.execute("UPDATE generations SET settings = COALESCE(settings, '{}'::jsonb) || %s::jsonb WHERE id = %s",
                 (json.dumps({"shot_number": int(sys.argv[2])}), int(sys.argv[1])))
`;

/** Make an uploaded item a take of a numbered story shot (its settings' shot_number). */
export function shotOf(itemId: number, shot: number) {
  const url = process.env.E2E_DATABASE_URL;
  if (!url) throw new Error('E2E_DATABASE_URL is not set: run through Playwright (global-setup.ts).');
  const done = spawnSync(PYTHON, ['-c', SHOT_SCRIPT, String(itemId), String(shot)], {
    encoding: 'utf8',
    env: { ...process.env, E2E_DATABASE_URL: url },
  });
  if (done.status !== 0) throw new Error(`Could not number the shot: ${done.stderr || done.stdout}`);
}

const CLONE_SCRIPT = `
import os, sys, psycopg
item, count = int(sys.argv[1]), int(sys.argv[2])
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    cols = [r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'generations' AND column_name <> 'id' "
        "AND is_generated = 'NEVER' AND (column_default IS NULL OR column_default NOT LIKE 'nextval%%')").fetchall()]
    names = ", ".join(cols)
    conn.execute("INSERT INTO generations (%s) SELECT %s FROM generations, generate_series(1, %%s) WHERE id = %%s" % (names, names),
                 (count, item))
`;

/** Many more frames on a canvas at once: `count` copies of an uploaded item (the same file), in its project. */
export function cloneItem(itemId: number, count: number) {
  const url = process.env.E2E_DATABASE_URL;
  if (!url) throw new Error('E2E_DATABASE_URL is not set: run through Playwright (global-setup.ts).');
  const done = spawnSync(PYTHON, ['-c', CLONE_SCRIPT, String(itemId), String(count)], {
    encoding: 'utf8',
    env: { ...process.env, E2E_DATABASE_URL: url },
  });
  if (done.status !== 0) throw new Error(`Could not copy the item: ${done.stderr || done.stdout}`);
}

const FORGET_SOUND = `
import os, sys, psycopg
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    conn.execute("UPDATE generations SET context = context - 'audio' WHERE id = %s", (int(sys.argv[1]),))
`;

/** Make an item look as one made before Studio kept whether a clip has sound (no context.audio). */
export function forgetSound(itemId: number) {
  const url = process.env.E2E_DATABASE_URL;
  if (!url) throw new Error('E2E_DATABASE_URL is not set: run through Playwright (global-setup.ts).');
  const done = spawnSync(PYTHON, ['-c', FORGET_SOUND, String(itemId)], {
    encoding: 'utf8',
    env: { ...process.env, E2E_DATABASE_URL: url },
  });
  if (done.status !== 0) throw new Error(`Could not change the item: ${done.stderr || done.stdout}`);
}

/** Put someone in a project's people list straight in the database, as people from outside its organization were
 *  added before Task 33 (part 4): since then a project's Add puts in only people of its organization; those added
 *  before keep their place (a guest: a Viewer at most). */
export function addGuest(projectId: number, email: string, role = 'viewer') {
  runSql(
    'INSERT INTO project_members (project_id, user_id, role, created) SELECT %s, id, %s, now() ' +
      'FROM users WHERE email = %s ON CONFLICT (project_id, user_id) DO UPDATE SET role = EXCLUDED.role',
    [projectId, role, email.toLowerCase()],
  );
}

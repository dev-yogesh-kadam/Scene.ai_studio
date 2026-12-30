// First Steps (Task 25, I3): Home in an organization until the person has made something there. Three steps (the
// current one marked), a ready prompt to start from, four examples with stills made on this studio (a click puts its
// prompt in the box), and the way to the Guide and to the team. Start hands the prompt to the Scene Director in a new
// project, as "Plan it" does on the everyday Home (startFilm.ts).

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router';
import type { ProjectRow } from '@scene/shared/types/api';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import { loadCatalog } from '../../features/jobs/jobForm';
import type { Org } from '../../orgs';
import { useSession } from '../../session';
import { Continue, useContinue } from './Continue';
import { usePlace } from '../../../common/siteMedia';
import { EXAMPLE_DEFAULTS, EXAMPLE_KINDS } from './homeMedia';
import { PROMPT_MAX, READY_PROMPT, firstName, kindOf, type Kind } from './kinds';
import { useStartFilm } from './startFilm';
import s from './HomePage.module.css';
import { useModelsRev } from '../../features/jobs/LockedModel';

const STEPS = [
  { title: 'Describe it', line: 'One line or a whole script' },
  { title: 'Approve the plan', line: 'Shots, models and price, before anything runs' },
  { title: 'Watch it land', line: 'Takes appear on your canvas, ready to cut' },
];

/** Whether the studio can plan and make a film yet: a model for the Director, and one that renders. */
function useHasModels() {
  const agent = useQuery({
    queryKey: ['director-agent-status'],
    queryFn: () => api<{ online: boolean; models?: string[] }>('/api/agent/status'),
    staleTime: 120000,
  });
  const modelsRev = useModelsRev(); // an organization's model choice changed: asked again (Task 34)
  const catalog = useQuery({ queryKey: ['home-catalog', modelsRev], queryFn: () => loadCatalog(), staleTime: 120000 });
  if (agent.isPending || catalog.isPending) return true; // not said until known
  const renders = (catalog.data?.workflows ?? []).some((w) => !w.error && !w.locked); // a locked one renders nothing (Task 34)
  return !!agent.data?.online && renders;
}

export function FirstSteps({ org, rows, waiting }: { org: Org; rows: ProjectRow[]; waiting: string }) {
  const { user } = useSession();
  const [prompt, setPrompt] = useState(waiting || READY_PROMPT);
  const [kind, setKind] = useState<Kind | null>(null);
  const film = useStartFilm(org.ref);
  const models = useHasModels();
  // the examples: what an admin uploaded for First Steps (Site media), else the bundled ones
  const examples = usePlace('first-steps', EXAMPLE_DEFAULTS).slice(0, 4);
  const { cards } = useContinue(rows);
  // the step they are at: a plan waiting for them is step 2, work on its way step 3
  const current = cards.some((c) => c.kind === 'rendering') ? 3 : cards.some((c) => c.kind === 'review') ? 2 : 1;
  const first = firstName(user.name);
  const ready = prompt === READY_PROMPT;
  return (
    <div className={s.first}>
      <p className={s.hello}>{first ? `Welcome to ${org.name}, ${first}` : `Welcome to ${org.name}`}</p>
      <h1 className={s.title1}>Make your first film in three steps</h1>
      <ol className={s.steps} aria-label="Three steps">
        {STEPS.map((step, i) => (
          <li key={step.title} className={s.step} aria-current={i + 1 === current ? 'step' : undefined}>
            <span className={s.number}>{i + 1}</span>
            <span>
              <b>{step.title}</b>
              <span>{step.line}</span>
            </span>
          </li>
        ))}
      </ol>
      <form
        className={s.ready}
        aria-label="Your first film"
        onSubmit={(e) => {
          e.preventDefault();
          void film.start(prompt, kind);
        }}
      >
        <textarea
          aria-label="Prompt"
          data-keep-typed=""
          data-keep-typed-example={READY_PROMPT}
          rows={2}
          maxLength={PROMPT_MAX}
          value={prompt}
          placeholder="Describe your film"
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <div className={s.readyRow}>
          {ready && <span className={s.try}>Try this one</span>}
          {kind && <span className={s.try}>{kind.label}</span>}
          <span className={s.note}>The Director plans it first: nothing is made until you approve.</span>
          <button className="btn primary" type="submit" disabled={film.busy || !prompt.trim()}>
            {film.busy ? 'Starting…' : 'Start'}
          </button>
        </div>
      </form>
      {!models && (
        <p className={s.quiet}>
          This studio has no models set up yet. An admin adds them in the console; your prompt waits here.
        </p>
      )}
      {film.error && (
        <p className="error notice" role="alert">
          {film.error}
        </p>
      )}
      <h2 className={s.examplesHead}>Or start from an example</h2>
      <div className={s.examples}>
        {examples.map((example) => (
          <button
            key={example.key}
            type="button"
            className={s.example}
            onClick={() => {
              setPrompt((example.sentence || example.title || '').slice(0, PROMPT_MAX));
              setKind(kindOf(EXAMPLE_KINDS[example.key]));
            }}
          >
            <img src={example.poster} alt="" loading="lazy" decoding="async" draggable={false} />
            <b>{example.title}</b>
            <span>{example.note}</span>
          </button>
        ))}
      </div>
      <div className={s.links}>
        <Link to="/guide">
          <Icon name="play" />
          Watch a 60-second tour
        </Link>
        {(org.role === 'owner' || org.role === 'manager' || org.role === 'admin') && (
          <Link to="/settings/organization#people">
            <Icon name="addperson" />
            Invite your team
          </Link>
        )}
      </div>
      {current > 1 && <Continue rows={rows} />}
    </div>
  );
}

// Task 53: what needs attention, at the top of Scene Director's panel, for the project's owner. The studio works it out
// from what is saved (api/director.py, attention.py): no model call, no credits, nothing started. It is asked when the
// panel opens, after a job ends and when a module's state changes, never on a timer. At most 7 lines, the most useful
// first, then Show all; Dismiss hides a line for this person until its facts change. Fetched with the panel, not on
// the studio's first load.

import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import { useBusyJobs } from '../../live';
import s from './Attention.module.css';

/** Where a line leads: its module and, when known, its agent tab, a result, a NeuralCore entry's old shots, a tab of the
 *  panel, or the Director's own card of the module. */
export type Go = { module: number; tab?: string; item?: number; entry?: number; panel?: string; director?: boolean };
export type Line = {
  key: string;
  kind: string;
  text: string;
  detail: string;
  module: number;
  module_name: string;
  go: Go;
  facts: string;
};
type Answer = { lines: Line[]; dismissed: number; shown: number };

const AGENT = 'AGT'; // a tab's id in links (useAgentIndex)

/** The canvas address's query for a line: the canvas opens on what the line is about (CanvasPage, useAgentIndex). */
export function goQuery(go: Go): string {
  const query = new URLSearchParams();
  if (go.tab) {
    query.set('agent', AGENT + go.tab);
    query.set('panel', 'agent');
  }
  if (go.item) query.set('open', String(go.item));
  if (go.entry) {
    query.set('entry', String(go.entry));
    query.set('panel', 'kit');
  }
  if (go.panel && !query.has('panel')) query.set('panel', go.panel);
  const text = query.toString();
  return text ? '?' + text : '';
}

export const attentionKey = (project: number) => ['attention', project] as const;

export default function Attention({
  project,
  version,
  onOpen,
  onDirector,
}: {
  project: number;
  version: string; // the modules' states in the Director's production: asked again when they change
  onOpen: (module: number, query: string) => void;
  onDirector: (module: number) => void;
}) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: attentionKey(project),
    queryFn: () => api<Answer>(`/api/director/${project}/attention`),
    enabled: !!project,
    refetchOnWindowFocus: false,
  });
  const { refetch } = query;
  // after a job ends (fewer jobs wait or run than before), and when a module's state changes: asked again
  const busy = useBusyJobs();
  const was = useRef(busy);
  const seen = useRef(version);
  useEffect(() => {
    if (busy < was.current || version !== seen.current) void refetch();
    was.current = busy;
    seen.current = version;
  }, [busy, version, refetch]);
  const [all, setAll] = useState(false);
  const [problem, setProblem] = useState('');
  const lines = query.data?.lines ?? [];
  const most = query.data?.shown ?? 7;
  const shown = all ? lines : lines.slice(0, most);

  const dismiss = async (line: Line) => {
    setProblem('');
    try {
      await api(`/api/director/${project}/attention/dismiss`, {
        method: 'POST',
        json: { key: line.key, facts: line.facts },
      });
      client.setQueryData<Answer>(attentionKey(project), (old) =>
        old ? { ...old, lines: old.lines.filter((l) => l.key !== line.key), dismissed: old.dismissed + 1 } : old,
      );
    } catch (e) {
      setProblem((e as Error).message);
    }
  };
  const go = (line: Line) => (line.go.director ? onDirector(line.module) : onOpen(line.module, goQuery(line.go)));

  return (
    <section className={s.attention} aria-label="What needs attention">
      <h4>What needs attention</h4>
      {query.isPending ? (
        <p className={s.quiet}>Looking…</p>
      ) : query.error ? (
        <p role="alert" className="error small">
          {query.error.message}
        </p>
      ) : !lines.length ? (
        <p className={s.quiet}>Nothing is waiting.</p>
      ) : (
        <ul>
          {shown.map((line) => (
            <li key={line.key} data-kind={line.kind}>
              <button type="button" className={s.line} onClick={() => go(line)}>
                <span>{line.text}</span>
                {line.detail && <small>{line.detail}</small>}
              </button>
              <button
                type="button"
                className="icon-btn"
                aria-label={`Dismiss: ${line.text}`}
                title="Dismiss"
                onClick={() => void dismiss(line)}
              >
                <Icon name="close" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {!all && lines.length > most && (
        <button type="button" className="btn small quiet" onClick={() => setAll(true)}>
          Show all · {lines.length}
        </button>
      )}
      {problem && (
        <p role="alert" className="error small">
          {problem}
        </p>
      )}
    </section>
  );
}

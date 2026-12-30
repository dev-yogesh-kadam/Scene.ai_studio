// Task 58A: the "Details" of the line "Read … tokens … and wrote …" at a turn's foot: its rounds (each call to the model),
// the tool calls, what the studio sent back (in plain words), cache reads, other input, output and time. Never a skill's
// text or a tool's result: the server sends only names and numbers (agent.round_details).
import { useState } from 'react';
import type { Activity, RoundDetails } from './types';
import f from './Fold.module.css';

const n = (v?: number) => (v || 0).toLocaleString('en-IN');

export function TurnTally({ tally }: { tally: Activity[] }) {
  const [open, setOpen] = useState(false);
  const details = tally.find((e) => e.details)?.details;
  return (
    <div className={f['work-foot']}>
      <span>{tally.map((e) => e.text).join(' · ')}</span>
      {details && (
        <button
          type="button"
          className={f['fold-text']}
          style={{
            marginLeft: 8,
            background: 'none',
            border: 0,
            padding: 0,
            cursor: 'pointer',
            textDecoration: 'underline',
          }}
          aria-expanded={open}
          onClick={() => setOpen((was) => !was)}
        >
          Details
        </button>
      )}
      {open && details && <Rounds details={details} />}
    </div>
  );
}

function Rounds({ details }: { details: RoundDetails }) {
  return (
    <div data-testid="turn-details" style={{ marginTop: 6 }}>
      <p style={{ margin: '4px 0' }}>
        {`${details.rounds} round${details.rounds === 1 ? '' : 's'} · ${details.tool_calls} tool call${
          details.tool_calls === 1 ? '' : 's'
        } · cache read ${n(details.cache_read)} · other input ${n(details.other_input)} · output ${n(details.output)} · ${
          details.seconds
        } s`}
      </p>
      {details.sent_back.length > 0 && (
        <p style={{ margin: '4px 0' }}>{`Sent back: ${details.sent_back.join('; ')}`}</p>
      )}
      <table style={{ fontSize: 'inherit', borderCollapse: 'collapse' }}>
        <thead>
          <tr>
            <th align="left">#</th>
            <th align="left">For</th>
            <th align="left">Tools</th>
            <th align="right">Cache read</th>
            <th align="right">Other input</th>
            <th align="right">Output</th>
            <th align="right">Time</th>
          </tr>
        </thead>
        <tbody>
          {details.rows.map((r) => (
            <tr key={r.n}>
              <td>{r.n}</td>
              <td>{r.for}</td>
              <td>{(r.tools || []).join(', ') || '—'}</td>
              <td align="right">{n(r.cache_read)}</td>
              <td align="right">{n(r.input)}</td>
              <td align="right">{n(r.output)}</td>
              <td align="right">{r.seconds != null ? `${r.seconds} s` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// What the console shows when a part of it stops with an error (Task 45: the router's own error page went with
// createBrowserRouter): a plain message and Reload, in place of the whole console or of the one section, so one broken
// section never takes the shell down with it. `quiet`: nothing is shown (search, the alert notes).

import { Component, type ReactNode } from 'react';
import css from './Failsafe.module.css';

type Props = { children: ReactNode; where: 'console' | 'section'; quiet?: boolean };

export class Failsafe extends Component<Props, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    if (this.props.quiet) return null;
    const section = this.props.where === 'section';
    return (
      <div role="alert" className={section ? `${css.screen} ${css.section}` : css.screen}>
        <h2>{section ? 'This section stopped with an error.' : 'The console stopped with an error.'}</h2>
        <p className={css.why}>{error.message}</p>
        <button className="btn small primary" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}

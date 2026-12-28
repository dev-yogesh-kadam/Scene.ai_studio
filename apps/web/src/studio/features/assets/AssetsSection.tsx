// The Assets section of a project's page: what the project is made from, apart from its modules. Its card shows how
// many assets there are by type, a cover from them, the latest ones and the modules they are used in; it opens the
// project's Assets page (never a module's canvas).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router';
import { Icon } from '../../../common/components/Icon/Icon';
import { ago } from '../../../common/format';
import { addAssetsMenu, Thumb } from './add';
import { assetFile, assetsKey, assetsOf, countWords, usedIn, type Assets } from './api';
import s from './Assets.module.css';

export const assetsPath = (projectRef: string) => `/project/${projectRef}/assets`;

/** The project's assets (the page's section, its side facts): one query for both. */
export function useProjectAssets(project: number) {
  return useQuery({ queryKey: assetsKey(project), queryFn: () => assetsOf(project), enabled: !!project });
}

export function AssetsSection({ project, projectRef }: { project: number; projectRef: string }) {
  const found = useProjectAssets(project);
  const client = useQueryClient();
  const navigate = useNavigate();
  const data: Assets | undefined = found.data;
  const reload = () => void client.invalidateQueries({ queryKey: ['assets', project] });
  const entries = data?.entries ?? [];
  const pictures = entries.filter((a) => a.kind === 'image' || a.kind === 'video').slice(0, 4);
  const latest = [...entries].sort((a, b) => b.created - a.created).slice(0, 2);
  const used = usedIn([...new Set(entries.flatMap((a) => a.used_in))], data?.modules ?? []);
  const open = () => void navigate(assetsPath(projectRef));
  return (
    <section className={s.section} aria-labelledby="assets-head">
      <div className={s.head}>
        <div className={s.grow}>
          <h2 id="assets-head">Assets</h2>
          <p className={s.lead}>Characters, places, props and sounds that every module can use.</p>
        </div>
        {data?.may_add && (
          <button
            className="btn small"
            aria-haspopup="menu"
            onClick={(e) => addAssetsMenu(e.currentTarget, project, data.modules, reload)}
          >
            <Icon name="plus" /> Add assets
          </button>
        )}
      </div>
      {/* the whole card opens Assets; its "Open Assets" link is the one stop for the keyboard */}
      <div className={s.card} onClick={open}>
        <div className={s.mosaic} aria-hidden="true">
          {[0, 1, 2, 3].map((i) => (
            <span
              key={i}
              className={s.tile}
              style={{ background: pictures[i] ? undefined : `var(--module-tint-${i + 1})` }}
            >
              {pictures[i] ? (
                <Thumb url={assetFile(pictures[i].id)} kind={pictures[i].kind} />
              ) : (
                i === 0 && !entries.length && <Icon name="layers" />
              )}
            </span>
          ))}
        </div>
        <div className={s.info}>
          <div className={s.top}>
            <span className={s.badge}>
              <Icon name="layers" />
            </span>
            <span className={s.grow}>
              <b>Project assets</b>
              <span className={s.muted + ' small'}>
                {!data
                  ? 'Loading…'
                  : entries.length
                    ? `${entries.length} ${entries.length === 1 ? 'asset' : 'assets'}${data.updated ? ' · updated ' + ago(data.updated) : ''}`
                    : 'No assets yet'}
              </span>
            </span>
          </div>
          {!!entries.length && (
            <div className={s.counts}>
              {countWords(data!.counts).map((c) => (
                <span key={c.tag} className={s.chip}>
                  <b>{c.n}</b> {c.words}
                </span>
              ))}
            </div>
          )}
          {latest.length ? (
            <div className={s.recent}>
              <span className={s.muted}>Latest</span>
              {latest.map((a) => (
                <div key={a.id}>
                  <span className={s.dot}>
                    <Thumb url={assetFile(a.id)} kind={a.kind} />
                  </span>
                  <b>{a.name}</b>
                  <span className={s.muted}>{`added · ${ago(a.created)}`}</span>
                </div>
              ))}
            </div>
          ) : (
            data && (
              <p className={s.muted + ' small'}>
                Add the characters, places, props, voices and scripts this project is made from. Every module can take
                them from here.
              </p>
            )
          )}
          <div className={s.foot}>
            <span className={s.muted + ' small ' + s.grow}>{used ? `Used in ${used}` : ''}</span>
            <Link className={s.open} to={assetsPath(projectRef)} onClick={(e) => e.stopPropagation()}>
              Open Assets <Icon name="arrowright" />
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}

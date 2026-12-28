// The Skills page: my skills first (the ones I uploaded, backend/scene/user_skills.py), then the studio's. A skill is
// used only when it is picked: /name in the agent box, or the skills button beside it.

import { useQuery } from '@tanstack/react-query';
import type { Skill } from '@scene/shared/types/api';
import { api } from '../../../common/api';
import { Icon } from '../../../common/components/Icon/Icon';
import s from './SkillsPage.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../../../common/components/Shared4.module.css';
import css3 from './SkillsPage2.module.css';
import { EmptyState, ErrorBanner, Skeleton } from '../../../common/components/States';
import { MySkillCard, useUpload, type MySkill } from './MySkills';
const css = classesOf(css0, css1, css2, css3);

// A studio skill comes as its name and description only: its text is the studio's own (GET /api/skills).
type StudioSkill = Skill & { mine?: false };
type Listed = StudioSkill | MySkill;

export default function SkillsPage() {
  const skills = useQuery({
    queryKey: ['skills'],
    queryFn: () => api<{ skills: Listed[] }>('/api/skills').then((answer) => answer.skills),
  });
  const upload = useUpload();
  const mine = (skills.data ?? []).filter((x): x is MySkill => x.mine === true);
  const studio = (skills.data ?? []).filter((x): x is StudioSkill => x.mine !== true);
  return (
    <>
      <div className={css('page-head')}>
        <h1>Skills</h1>
      </div>
      <p className={css('page-sub')}>
        Recipes the agent follows for a kind of work. A skill is used when you pick it: type <code>/name</code> in the
        agent box, or choose one with the skills button beside it. When you ask for a video and pick none, the agent
        uses the studio&apos;s video skill.
      </p>

      <section
        className={css('card')}
        aria-labelledby="my-skills"
        onDragOver={(e) => e.dataTransfer.types.includes('Files') && e.preventDefault()}
        onDrop={upload.dropped}
      >
        <div className={s['group-head']}>
          <h2 id="my-skills">My skills</h2>
          <button type="button" className="btn small primary" onClick={() => upload.choose()}>
            <Icon name="upload" /> Upload skill
          </button>
        </div>
        <p className="muted small">
          Only upload skills you wrote or trust. A skill tells the agent what to do in your projects.
        </p>
        {upload.input}
        <div className={s['skills-list']}>
          {skills.isPending ? (
            <Skeleton count={2} shape="line" />
          ) : skills.isError ? null : !mine.length ? (
            <EmptyState
              icon="upload"
              action={
                <a className="btn small" href="/api/skills/example" download>
                  Download example
                </a>
              }
            >
              Upload a skill to teach the agent your way of working. Only you can use it until an admin publishes it.
            </EmptyState>
          ) : (
            mine.map((skill) => <MySkillCard key={skill.row} skill={skill} onReplace={(x) => upload.choose(x)} />)
          )}
        </div>
      </section>

      <section className={css('card')} aria-labelledby="studio-skills">
        <div className={s['group-head']}>
          <h2 id="studio-skills">Studio skills</h2>
        </div>
        <div className={s['skills-list']}>
          {skills.isPending ? (
            <Skeleton count={5} shape="line" />
          ) : skills.isError ? (
            <ErrorBanner
              error={new Error('Could not load skills: ' + skills.error.message)}
              onRetry={() => void skills.refetch()}
            />
          ) : !studio.length ? (
            <EmptyState icon="book">No skills yet.</EmptyState>
          ) : (
            studio.map((skill) => (
              <details key={skill.id} className={s['skill-item']}>
                <summary>
                  <span className={s['skill-mark']} aria-hidden="true">
                    <Icon name="skill" />
                  </span>
                  <span className={s['skill-name']}>{skill.title}</span>
                  <code className={s['skill-id']}>{'/' + skill.id}</code>
                  <span className={css(s['skill-ver'] + ' slate-text')}>{'v' + skill.version}</span>
                </summary>
                {skill.desc && (
                  <div className={s['skill-body']}>
                    <p className="small">{skill.desc}</p>
                  </div>
                )}
              </details>
            ))
          )}
        </div>
      </section>
      {upload.dialog}
    </>
  );
}

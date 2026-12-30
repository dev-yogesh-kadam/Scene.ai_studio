// The Guide: how the studio works, from a first project to a finished video. Reached from the Guide button at the top
// right of every page but the canvas, and from the menu. One page; its contents list follows as you read.

import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { Icon } from '../../../common/components/Icon/Icon';
import { KIT } from '../../words';
import s from './GuidePage.module.css';
import { MOTION_EXAMPLES, tryPath, type Example } from './examples';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from '../../../common/components/Shared4.module.css';
import css4 from '../../../common/landing/Landing2.module.css';
import css5 from './GuidePage.module.css';
const css = classesOf(css0, css1, css2, css3, css4, css5);

type Block = ['p' | 'tip', string] | ['steps' | 'list', string[]] | ['examples', Example[]];

const SECTIONS: { id: string; title: string; body: Block[] }[] = [
  {
    id: 'start',
    title: 'Getting started',
    body: [
      [
        'p',
        'Scene.ai turns what you describe into pictures, videos, music and voice, and puts them together into finished videos. Work happens in projects: each project has its own canvas, agent conversations and its ' +
          KIT +
          '.',
      ],
      [
        'steps',
        [
          'Open Projects from the menu at the top left and make a project.',
          'Open its main canvas, or add a module for a separate part of the work, such as an episode.',
          'Ask the agent for what you want, or make something yourself from the panel beside the canvas.',
          'Ask the agent to put the shots in order and make the finished video.',
        ],
      ],
      [
        'tip',
        'Everything you make costs credits; your balance is at the top right. A job that fails or that you cancel gives its credits back.',
      ],
    ],
  },
  {
    id: 'projects',
    title: 'Projects and modules',
    body: [
      ['p', 'A project holds one piece of work. Its page shows its modules, what it has spent, and its details.'],
      [
        'p',
        "A module is a canvas of its own inside a project, with its own agent tabs: use one per episode, scene or version. Every module of a project shares the project's " +
          KIT +
          '.',
      ],
      [
        'list',
        [
          "Add module makes a new one; the project's own canvas is the main canvas.",
          'View analytics shows what the project spent and made, by day, by kind and by module.',
          'Duplicate project starts a copy with the same modules and ' + KIT + ', but none of what was made.',
          'Deleting a module takes everything made in it along; deleting a project takes its modules, everything made in them and its ' +
            KIT +
            '. Both go to Recently deleted on All projects, where you can restore them for 30 days, with their canvases, chats and people as they were.',
        ],
      ],
      [
        'p',
        "Share at the top right of a canvas copies its link. Send it anywhere: on Slack, WhatsApp or by email. Only people in the project can open it. Anyone else signs in (or creates an account) and sees Access required; the link never shows the project's name to them. There they can press Request access, with a short note.",
      ],
      [
        'p',
        "The project's owner and its managers see waiting requests as a count on Share and on the project's page, and approve them with a role (Viewer to start with) or decline them in Share. The studio sends no email, so a request is seen only inside the studio. Emails aren't verified: approve only people you were expecting.",
      ],
      [
        'p',
        'Several people can arrange one canvas at once: each move is kept, and the others see it in a moment. A viewer sees the canvas as View only: they can look around, play and download, but not make, upload or move anything. In Share, typing a name suggests people you already work with, and Upload CSV adds a list (columns email,role; Template gives an example).',
      ],
      [
        'p',
        'Share on a finished video (under its frame on the canvas, in the bar of a selected frame, in the agent\'s reply and in the viewer) copies the link to its own page. Only people in the project, and people you let in to watch that one video, can open it; anyone else sees Access required and can ask to watch it. Approve "This video only" (they see that video and nothing else of the project) or "The whole project as Viewer". The video\'s Share lists who may watch it, with Remove.',
      ],
      [
        'p',
        'A creator can also make a public link: anyone with it can watch, with no account, for 7, 30 or 90 days. It is shown once; New link ends the old one and Turn off ends it for everyone. "Show prompt and model" adds those two to its page, and nothing else of the project. Turn off "Allow download" to let people outside the project only watch (it doesn\'t stop screen recording).',
      ],
      [
        'p',
        'You make things in an organization. Make one from your account menu (New organization: only a name) and add your team from Organization settings: Add people takes emails and a role for each, and someone with no account yet gets a private invite link to copy and send. Your account menu shows the organization you are in as a card: press its switch button (or the sidebar’s first row) to list all of them, and pick one to go to its All projects. Projects, Library, Home and Create show the one picked, and a link to a project elsewhere switches to it. Home shows the three first steps until anyone in the organization has made something there (an upload doesn’t count); from then on it shows the film page for everyone in it, also for someone who joined today. The roles, from the top: the Owner sees every project of the organization, adds and removes anyone, sets limits, renames, hands over and deletes it. A Manager makes projects, manages the ones they made or are added to, and adds Creators and Viewers. A Creator makes projects and generates, sees only the projects they made or are added to, and adds people only to projects they made. A Viewer only looks: they see the projects they are added to, play and download, and make or spend nothing. A project opened to everyone in Share counts as adding everyone. Someone in a project but not in its organization is a guest: a Viewer at most. The Studio admin can open any organization and do everything its Owner can.',
      ],
      [
        'p',
        "Projects from before organizations are under Older projects, in the list of organizations. They open, play, download and share as before, but nothing new is made there until their owner moves them into an organization (Move to an organization, on the project's page). Someone who leaves an organization, or is removed, loses its projects at once; what they made stays.",
      ],
      [
        'p',
        'Studio admins have Studio accounts in the account menu: every account, what each person spent today and this month, and Studio invites. Studio sends no email, so an invite is a private link you copy and send yourself (by WhatsApp or email). It works once, for 7 days, even while sign-up is closed, and can put the person straight into a project with a role. Changes on that page need your own two-step sign-in.',
      ],
      [
        'p',
        "The faces at the top right of a canvas are the people who have the project open now. Click them to see who is in which module; the project's owner and managers can change a role there.",
      ],
    ],
  },
  {
    id: 'canvas',
    title: 'The canvas',
    body: [
      [
        'p',
        'The canvas shows everything made in a module as frames, one row per shot. The panel beside it makes the next thing: pick a frame and continue from it, upscale a video, or start a new shot.',
      ],
      [
        'list',
        [
          'Select a frame to see what it was made from and to use it as a reference.',
          'Quick actions make a picture, a video or a sound in a few clicks, or upscale a video.',
          'Drop a file onto the canvas to bring it in as a reference.',
          'The arrow (V) selects and moves frames; the hand (H) drags the whole board, and holding Space does the same until you let go.',
          'Drag any frame, from a shot or a board, onto the empty canvas and it stays where you drop it (hold Alt to drop it freely over a shot too); "Put back in its place" in its bar returns it.',
          'Brush (B) draws on the canvas with the colour and thickness you pick; hold Shift for a straight line, and the eraser takes away whole strokes.',
          'Rest the pointer on a video or a sound to play it (a video silently: its speaker button turns sound on for this visit); press play to keep it going. Settings can turn this off.',
          'Text (T) writes a note where you click, in any of the fonts, Hindi too; Ctrl+Z (⌘+Z on a Mac) undoes what you wrote, drew or moved, and Ctrl+Shift+Z or Ctrl+Y redoes it.',
        ],
      ],
    ],
  },
  {
    id: 'approval',
    title: 'Reviewing and approving',
    body: [
      [
        'p',
        'Every picture, video and sound in a project has a state: Draft (shown as nothing), Ready for review, Changes requested (with a short note) or Approved. Set it from the More menu under a selected frame (for several frames at once too) or in the viewer, which also shows who changed it, when, and the notes.',
      ],
      [
        'list',
        [
          'Creators set Draft and Ready for review. Managers and Owners set every state, approve their own work too, and unlock. Viewers and guests see the states and notes.',
          'A shot has one approved take. Approving another take asks first, then moves the approval; the earlier one goes back to Draft. The approved take stays on top when a new take comes, and its mark says how many newer takes there are.',
          'Approved means locked: it can’t be deleted, moved to another project or put in Recently deleted until a Manager or above sets another state. Playing, downloading, sharing and using it as a reference stay open. Deleting a whole project or module still works, and its question says how many approved items are in it.',
          'Show (in the canvas tools) picks All, Ready for review, Changes requested or Approved: the other frames fade, nothing moves. Everyone with the canvas open sees a change at once.',
          'Something restored from Recently deleted comes back as Draft, with its history.',
          'Compare: select two pictures or two videos and choose Compare in More. They zoom (+ and −, or the wheel) and pan together; videos play, pause and seek together (Space, ← and →) with sound from one side (S). Below, only what differs: model, prompt, seed, resolution and credits. Approve either from there.',
          'The thumbs up and down stay as they were: they say what you like, not what is final.',
        ],
      ],
    ],
  },
  {
    id: 'agent',
    title: 'The agent',
    body: [
      [
        'p',
        'The agent plans the work for you. Tell it what you want in plain words, attach frames from the canvas and say what each is for. It answers with a plan: each step, the model it uses and what it costs. Nothing runs until you approve it.',
      ],
      [
        'list',
        [
          'Approve runs the plan; you can change a step or ask again first.',
          "The mode button under the agent's box sets how it plans: Lite (Sonnet 5.5, quick and low-cost, for simple videos), Pro (Opus 5.5, for everyday films; everyone starts here) or Ultra (Opus 5.6 at high effort, for complex films). In these the agent picks the image, video and audio models. Custom lets you choose the chat model and one model in each of the Image, Video, Audio and Upscale tabs yourself: choosing another replaces it, and choosing it again (or Agent selects) lets the agent pick that kind again. One image and one video model together are fine. A tab with a model chosen shows a dot. Naming models in your message still works, also two to compare. Choosing a mode again clears the choices. Your choice stays, in every browser, until you change it.",
          'Under the pictures of each step are its settings: model, ratio, sound, resolution and length. Change any of them and the price follows; each menu can also use the setting for every video in the plan. What you choose there stays when you ask the agent for a change.',
          "Skills are recipes the agent follows for longer work, such as a whole short film. A skill is used only when you pick it: type / in the agent's box, or use the skills button. Studio's skills are Script to Video, Motion graphics, Ad film, Reel and social video, Image set, Editing videos and Scene Craft. Along the way the agent uses Studio's own craft skills (the chat shows their names, such as Craft Director); you don't pick those.",
          "Make your own skill on the Skills page: New skill (a name, when to use it, the steps), or Upload skill. Or ask the agent to “make this a skill”: it is yours at once, to edit on the Skills page. Only you can use it, as /my-name; until an admin approves it, its plans always wait for your Approve. A step may say “Use Script to Video” to follow a Studio skill there; a Studio skill's text can't be copied into yours. Ask to publish it to share it with everyone.",
          'The agent remembers the conversation in each tab; Compact shortens a long one so it stays quick.',
        ],
      ],
      [
        'tip',
        'Be specific about the look, the camera and the length. "A 5 second close-up of Anna laughing, warm evening light" works better than "Anna laughing".',
      ],
    ],
  },
  {
    id: 'kit',
    title: KIT,
    body: [
      [
        'p',
        'The ' +
          KIT +
          ' is what a project is made from: its characters, places, props, styles and voices. Keep a picture or a sound there once, give it a name, and use it in any module of the project.',
      ],
      [
        'list',
        [
          'Write @ and a name in a prompt, such as @Anna at @Bonfire Clearing, and the studio puts those references into the job.',
          'An entry marked always attached goes into every shot of the project, so a main character stays the same.',
          "The agent knows every entry by name and describes what it shows to models that can't see pictures.",
        ],
      ],
    ],
  },
  {
    id: 'create',
    title: 'Making things yourself',
    body: [
      [
        'p',
        'Create, and the panel beside the canvas, run one model at a time. Choose a model, write the prompt, fill the reference slots it asks for and pick the length, size and quality. The price is shown before you start.',
      ],
      [
        'list',
        [
          'For a long video, write one prompt per clip with a line of three dashes (---) between them: each clip starts on the last frame of the one before.',
          'Re-run in the library opens an item with the settings it was made with.',
          'Continue a video from its last frame to make the next shot match.',
        ],
      ],
    ],
  },
  {
    id: 'library',
    title: 'The library',
    body: [
      [
        'p',
        'The library holds everything you have made, in every project. Search by name or prompt, filter by kind or project, rate results with a thumbs up or down (the agent learns from them), and download or delete what you no longer need.',
      ],
      [
        'p',
        'Recently deleted: what you delete, in the Library or on a canvas, goes to Recently deleted in the Library for 30 days. Right after a delete, Undo brings it back. Later, open Recently deleted and press Restore: it comes back with the same name and links, onto its canvas. Delete now removes it for good. After 30 days it is deleted for good by itself. Deleted projects and modules are under Recently deleted on All projects; a module comes back once its project is there. Only the person who may delete something can restore it. Work a Studio admin removes for breaking the rules is never kept here.',
      ],
    ],
  },
  {
    id: 'motion',
    title: 'Motion graphics',
    body: [
      [
        'p',
        "Motion graphics are videos of animated text and shapes: logo reveals, promos, kinetic type, explainers, charts, title cards and lower thirds. They are drawn on the studio's own machine by HyperFrames, with no AI video model.",
      ],
      [
        'p',
        'Designed motion graphics (in Quick actions, or /motion-graphics in the agent): say what you want, and the agent designs it. It picks a look from your brand, a reference you give or the subject itself, renders stills, looks at them, fixes what is wrong, renders the film and checks it again before showing it. A short piece that says what it wants is made without stops; a longer brand film stops for you to choose the story and the look. Music is made only after you approve it, as it costs credits. The agent and its page writer cost what their models cost.',
      ],
      [
        'p',
        'Quick text video and the cards (title cards, lower thirds) are one plain style: words on a flat ground, written as scenes you can edit before the render, priced by the second. Use them for a quick plain card.',
      ],
      [
        'p',
        'Charts, maps, transitions, lower thirds, captions, counters, 3D pieces and moving backgrounds come from a library of ready-made pieces tested here, with your words and colours: they are quicker and cost less than a piece designed from nothing. Hindi and Marathi words keep their letters whole. Ask in your own words, in English or Hindi; Try this puts an example in the prompt box on Home, to change before you send it.',
      ],
      ['examples', MOTION_EXAMPLES],
      [
        'list',
        [
          'Captions: the agent transcribes the clip (Hindi and Hinglish; Marathi is not offered yet) and puts the words on it in the style you ask for, away from faces and from words already in the picture, with SRT and VTT files to download. A name heard wrong is fixed without transcribing again.',
          'Sound: music dips under a voice by itself; the voice can be made clearer (less rumble, more presence, a limiter); a single clip can be made as loud as YouTube or a podcast expects; long pauses in an interview can be cut, and its captions follow.',
          'Beats: a cut, or a piece that pulses, can follow the beat of your music.',
          'Looks: a clip can be graded (warmer, cooler, film, tape, halftone and more); the agent shows you two to four looks side by side first. It can also ramp the speed, or hide a face, a number plate or an email for a stretch of time (check a moving one yourself).',
          'Titles behind a person: the agent cuts the person out of the clip and puts the title between them and the background.',
          'Brand: the colours, logo, fonts and rules saved as Brand in NeuralCore go into every motion film of that module by themselves.',
          'Templates and many versions: a finished film can be kept as a template whose words, prices, pictures and colours can change; with a sheet (up to 50 rows) it makes one video a row, after a table of what will be made and two samples for you to approve.',
          'From a website: the agent takes the colours, words, screens and logo of a public web page and makes a promo from them.',
          '3D and transitions: your product’s 3D model (a .glb file) can spin on a turntable, two pictures can be joined with a shader transition, and a moving background can play under your words. A heavy film says how long it will take before it starts.',
        ],
      ],
    ],
  },
  {
    id: 'credits',
    title: 'Credits',
    body: [
      [
        'p',
        'Credits belong to organizations, never to a person: a new account has none. Everything paid is paid by the organization of the project it is made in, and the price names it ("24 credits from North Films"). 1 credit is ₹1, before GST. Each job costs credits for what you asked for: a set price for a picture, a price per second for video, sound and motion graphics; a longer clip of MiniMax H3 can cost more a second, as it takes far longer to make (H3 starts on Medium quality; High is one click away). A message to the agent costs what its model’s tokens cost. The price is always shown before anything runs.',
      ],
      [
        'list',
        [
          'The balance in the top bar is the organization’s. Click it to see what is left of your own limits today and this month, and when each starts again (midnight, and the 1st).',
          'Inside an organization you have a daily and a monthly limit, set by its Owner (one for Creators, one for Managers). The Owner has none; a Viewer spends nothing.',
          'When a limit stops you, press Ask for more (beside the message, or in the balance panel): how much, for today or this month, and a note. You ask the Owner. They see it in Organization settings, allow it for today (it ends at midnight) or this month (it ends on the 1st), change your limit for good, or decline. You see the answer at once. Studio sends no email: requests show only inside Studio. A higher limit adds no credits.',
          'An organization’s Owner can give a module its own credit limit (Set credit limit, on its card or its row in Analytics; several at once in Analytics), and the project one for everything in it and for each new module (Credit limits). It counts everybody’s use over all time and never resets; it stops everybody, the Owner too. It is not a balance. When it stops you, Ask for more asks the Owner for a new limit.',
          'Organization settings shows usage: today, this month and between two dates, by person, project and model. The Owner sees everyone’s, anyone else only their own. It counts as the limits do, so both show the same number.',
          'A failed or cancelled job gives its credits back, to the organization that paid, on the day it was charged.',
          'When the balance is empty, a member asks its owner; the owner asks the Studio admin to add credits.',
          'Plan and credits (in your account menu, the settings side menu and the balance panel) shows the organization’s balance, what was used today and this month (the Owner sees everyone’s, anyone else their own), what is left of your limits, and the credit plans: price before GST, one time, not a subscription. Nothing can be bought online yet; Contact sales is coming soon.',
          'An older project (from before organizations) makes nothing until it is moved into one.',
        ],
      ],
    ],
  },
  {
    id: 'help',
    title: 'When something goes wrong',
    body: [
      [
        'list',
        [
          "A job waiting a long time: the model's provider may be busy with other people's jobs; the queue at the top left shows where yours is.",
          'A job failed: its card says why in plain words, and its credits came back. Try a shorter clip or a lower quality.',
          'A banner at the top says the studio is under maintenance: new jobs start again when it is over.',
        ],
      ],
      [
        'p',
        'When something of ours breaks in an agent chat (a render that failed on our side, the agent stopping on an error, or you telling it something is not working), a card under it asks: Something went wrong. Send a report to the Scene.ai team? Send report sends the report the studio wrote (what you were doing, what happened, the model, the job ids and the time; never your prompts, your chat or your media). See what is sent opens it in the form, where you can change it and add pictures. Not now puts it away, and the same problem is not offered again in that project for a day. Nothing is sent until you click.',
      ],
      [
        'p',
        'Something still looks wrong? Tell us with Report bug: the bug button at the bottom of the canvas toolbar, or Report a bug in your account menu at the top right on any page. Give it a short title, pick what kind of bug it is, say what happened, and add screenshots or a short video if they help (up to 5 files, 90 MB in total; you can paste a screenshot straight in).',
      ],
      [
        'tip',
        'With the report we also send your name and email, the page you were on (never the rest of its address), your browser, how fast the studio answers you, how many items the canvas has and your failed jobs of the last hour (never their prompts). You get a number such as BUG-42: mention it if you write to us about the same thing.',
      ],
    ],
  },
];

function GuideExamples({ examples }: { examples: Example[] }) {
  const navigate = useNavigate();
  return (
    <div className={s['guide-examples']}>
      {examples.map((e) => (
        <figure key={e.key} className={s['guide-example']}>
          {e.img ? (
            <img src={'/img/guide/motion/' + e.img + '.jpg'} alt="" loading="lazy" width={480} height={270} />
          ) : (
            <div className={s['guide-example-icon']}>
              <Icon name={e.icon ?? 'film'} />
            </div>
          )}
          <figcaption>
            <b>{e.title}</b>
            <span className="muted">“{e.ask}”</span>
            <button
              type="button"
              className="btn small"
              title="Puts these words in the prompt box on Home: nothing is sent until you send it"
              onClick={() => void navigate(tryPath(e))}
            >
              Try this
            </button>
          </figcaption>
        </figure>
      ))}
    </div>
  );
}

function GuideBlock({ block: [kind, content] }: { block: Block }) {
  if (kind === 'p') return <p>{content as string}</p>;
  if (kind === 'examples') return <GuideExamples examples={content as Example[]} />;
  if (kind === 'tip') {
    return (
      <div className={s['guide-tip']}>
        <Icon name="bulb" />
        <span>{content as string}</span>
      </div>
    );
  }
  const items = (content as string[]).map((c) => <li key={c}>{c}</li>);
  return kind === 'steps' ? (
    <ol className={s['guide-steps']}>{items}</ol>
  ) : (
    <ul className={s['guide-list']}>{items}</ul>
  );
}

export default function GuidePage() {
  const article = useRef<HTMLElement>(null);
  const placed = useRef(new Map<string, HTMLElement>()); // each section, to scroll to it from the contents
  const [lit, setLit] = useState('');

  // The contents follow the reading: the section in view is marked.
  useEffect(() => {
    const seen = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) if (entry.isIntersecting) setLit(entry.target.id.slice('guide-'.length));
      },
      { rootMargin: '-20% 0px -70% 0px' },
    );
    if (article.current) for (const n of article.current.getElementsByClassName(s['guide-section'])) seen.observe(n);
    return () => seen.disconnect();
  }, []);

  return (
    <div className={s['guide-page']}>
      <nav className={s['guide-toc']} aria-label="Contents">
        <div className={css('nav-label')}>Contents</div>
        {SECTIONS.map((section) => (
          <a
            key={section.id}
            href={'#' + section.id}
            className={css(lit === section.id ? 'on' : '')}
            onClick={(e) => {
              e.preventDefault();
              placed.current.get(section.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }}
          >
            {section.title}
          </a>
        ))}
      </nav>
      <article ref={article} className={s['guide-body']}>
        <h1>Guide</h1>
        <p className={'muted ' + s['guide-lead']}>How Scene.ai works, from a first project to a finished video.</p>
        {SECTIONS.map((section) => (
          <section
            key={section.id}
            id={'guide-' + section.id}
            className={s['guide-section']}
            ref={(n) => {
              if (n) placed.current.set(section.id, n);
              else placed.current.delete(section.id);
            }}
          >
            <h2>{section.title}</h2>
            {section.body.map((block, i) => (
              <GuideBlock key={i} block={block} />
            ))}
          </section>
        ))}
      </article>
    </div>
  );
}

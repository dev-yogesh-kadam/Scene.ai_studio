# Documentation

Reference pages about how the studio works, kept for anyone joining later. Each `.html` file opens on its own in a
browser (double-click it); nothing else is needed.

| Page | What it shows | Online copy |
|---|---|---|
| [studio-refresh-review.html](studio-refresh-review.html) | The studio UI review of 26 December 2026: what makes it feel busy (with screenshots and file references), five colour schemes with a live preview, Inter for text, motion, four landing concepts and five Home concepts with real frames, the 51-item fix list and the 19 speed items, and the plan (Tasks 23–27 in `docs/tasks/2026-12-25`). | https://claude.ai/artifact/TZqteTssX3kXd8FEVSQ3pE |
| [skill-flow-map.html](skill-flow-map.html) | How the agent gets a skill for a message (the five checks in order), example messages and the skill each gets, the steps of a Script to Video run with the craft skill each step calls and what it writes (Craft Copyright Guard after the story, Craft Director's seconds, anchors with `from_shot`, Seedance without Chain), and the rules that keep a run on track. As of 24 December 2026. | https://claude.ai/artifact/2MkLgF1cX8BoVpQ4yQFFPT |

The online copy is a private claude.ai page: it opens only for the account it was published from and anyone it is
shared with.

## Older pages

This folder was left out of the repo in an earlier cleanup. The pages from before (the studio and craft skills maps of
3–4 November 2026) are in `C:\Scene\backups\Scene.ai-2026-11-10\documentation`; they describe the skills before their
renaming and are out of date.

## Keeping these up to date

When a skill is added, removed or changes what it calls, redraw the page. The code and skill files are the truth:
`backend/scene/skills.py`, `backend/scene/api/workspace.py`, `backend/scene/skills/*.md`.

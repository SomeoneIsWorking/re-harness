---
name: project-state
description: "A project's docs of purpose and work: goals (docs/project-goals.md: why it exists, success conditions, non-goals), state (docs/project-state.md: each intended capability as verified, partial, blocked or missing, one current focus, the comparison baseline), issues (docs/issues/: one problem per file: a bug, a balance or performance problem, a dead end), plans (docs/plans/: one feature that will be built per file), ideas (docs/ideas.md: maybes the agent raises itself) and caveats (docs/caveats.md: known limits pending reinvestigation). Use for project purpose, scope, status, done/missing, gaps, blockers, current focus, what is planned, before re-deriving a symptom, and in every commit that lands a fix or feature (its records move with it)."
---

# Project goals, state, issues, plans and ideas

Read the doc before answering from it. If one is missing, say so and create it when the project is
in scope; never infer it from the codemap, commit history or TODOs.

## Goals: `docs/project-goals.md`

Why the project exists. Each goal has a stable ID (`G001`), a user-visible outcome, observable
success conditions, and constraints and non-goals. It changes only when intent changes, never as
work advances.

## State: `docs/project-state.md`

What the project demonstrably does now.

- One table row per capability or user-visible outcome, with a stable ID (`S001`), its state, its
  factual dependencies and its goals. The table covers the whole intended set, absent items included.
- `verified`: observed in the product. `partial`: names the demonstrated subset and the gap.
  `blocked`: names its issue or missing dependency. `missing`: absent.
- A row is one line. Its evidence is a pointer (an issue, a commit, a warp command), never a
  measurement narrative.
- Exactly one current focus, or `none`.
- A project the user shelves has the line `Shelved: <date>, <why or by whom>` above the table. No agent or coordinator
  takes up its issues, plans or focus until the user says so, and then the line goes; `catalog.py agenda` lists it apart.
- `## Comparison baseline` names the original product or prior workflow, and each user-visible
  delta from it (widescreen, loading, controls, platforms, ...) is its own row.

Update it in the change that shows a capability, finds a gap, changes a blocker or moves the focus.
Keep IDs. When evidence is falsified, move the row back to the honest state.

## Issues: `docs/issues/NNNN-slug.md`

One problem per file: a bug, a balance or performance problem, an investigation or a dead end.
A feature to build is a plan, not an issue. Frontmatter: `id`, `title`, `status`
(`open|investigating|resolved|wontfix|dead-end`), `symptom`, `state_items`, `tags`, `created`,
`updated`.

- Search before investigating: `rg -i '<symptom words>' docs/issues` or `catalog.py search`.
- On resolve, write the root cause and the fix, not "fixed". Record ruled-out paths as dead ends.
- Fix a wrong note instead of adding another. Link affected `S` IDs; a capability change goes in
  the state table, not the issue.

## Plans: `docs/plans/NNNN-slug.md`

One feature or change the user has decided will be built, per file: the request in the user's own
words, then the design, its phases and progress. Frontmatter: `id`, `title`, `status`
(`planned|in-progress|done|dropped`), `created`. Plans share the issues' ID sequence so a reference
never changes meaning when an item moves between them. Set `done` in the change that shows its last
element working.

## Keeping them true

- A status lives in frontmatter, never only in prose: a fix described in the body of an `open` issue
  still reads as open to every later agent.
- The commit that lands a fix or a plan's element moves its records with it: the issue's `status`
  with its root cause and fix, or the plan's progress and, once every element is shown, `done`; and
  the state row to what the product now shows.
- Summaries, session task lists and memory are not records: progress is what the statuses and the
  state table say, and nothing else. Read them before reporting progress or starting work. Correct a
  record that disagrees with the product or the user; when the user says something is done or
  active, the records change to match before anything else.
- `catalog.py check` reports issues and plans without a valid status and missing goals or state
  docs (`--dir` takes the repo root or its `docs/issues`). `record_hook.py` refuses a commit that
  carries a record without frontmatter holding a valid `id`, `title` and `status`, and a `fix`/`feat`
  commit in a repo with records that carries no issue, plan or `project-state.md` change; it refuses
  a push whose commits touch an invalid record, and names the repo's older problems on every push. A
  repo whose old records predate this converts them in one commit, not piecemeal.

## Recording the user's words

- A problem the user reports goes to `docs/issues/`, a feature or design they describe to
  `docs/plans/`.
- The record states the problem or design once, reworded loosely in our own words, with its date
  and device; it is never the user's direct quote, and no verbatim copy is kept elsewhere.
- Feedback the user files (a remark, a wish, a note that something is not a bug) is an issue or a
  plan and gets worked, never parked in ideas. Something the user says we will do or need (a thing
  we can make, tools we need) is a plan even when it is not scheduled yet. A maybe the user floats (a
  thing not to start yet, a passing thought) is a plan with status `planned`. A maybe says nothing
  either way: the user uses it for plans and dreams alike; when the wording leaves open
  whether it is wanted, ask in one line.
- In-product reports (bug-report folders): `feedback_inbox.py list` shows only unrecorded ones;
  `feedback_inbox.py mark … --record <issue>` marks each once its record is pushed.

## Across projects: re-harness `docs/projects.md` and `docs/plans/`

Which project a thing belongs to: `catalog.py where WORDS` lists every repo whose README, changelog or docs have a line
with all the words. Run it first when the user names a feature, character or problem without its project.

What is open anywhere: `catalog.py agenda` lists every repo's open issues and its plans planned or in progress, read
fresh from the records (`--counts` for one line a project, `--project NAME` for one). Run it first when asked, outside
a project, about open issues or what to do next. Its output is never committed: re-harness is public, some projects
are not.

The roadmap: all projects' progress in small detail, one row each (records updated, state counts, open issues, planned plans, the
current focus) and the plans in progress, made from each repo's own records by
`catalog.py overview --write <re-harness>/docs/projects.md`. A repo's records stay the authority: regenerate it
before reading progress from it, and commit the refreshed file with the change that moved a project's state. Plans
that belong to no single repo (several projects, or a project not yet started) are re-harness `docs/plans/`; a
not-started project built on an existing one's code is a plan in that repo.

## Ideas: `docs/ideas.md`

Maybes the agent raises itself, one short entry each with the date. Nothing here is built and none
needs a deferral notice; an idea becomes a plan when the user asks for it, and leaves this file then.

## Caveats: `docs/caveats.md`

Known limits of what ships, pending reinvestigation: a shortcut or side effect accepted with a
fix, a choice made without the data to settle it, a behaviour that is right for most cases but
wrong for some. One short entry each, with the date, what the limit is, and what would lift it or
what to recheck. An entry leaves when it is lifted (its plan or fix names it) or rechecked and
kept; a caveat that becomes a defect the player sees is an issue.

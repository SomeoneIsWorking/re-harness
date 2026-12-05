---
id: 0003
title: Progress kept in the repo's records, enforced by hooks
status: in-progress
created: 2026-12-05
---

# Progress kept in the repo's records, enforced by hooks

## Request

The user, 2026-12-05, Fedora, after a z3d-mods fan-out queued work that was finished long ago (the
B crash, the Xbox glyphs) because their docs never said so: "Are you not keeping track of the
project progress? Is re-harness missing important progress related instructions?" Then: "Okay
please resolve the workflow issues first. The workflow itself is the most important then it is the
tooling (such as preferring building hooks instead of adhoc scripts)".

## Cause

- The project-state skill's records were never kept in z3d-mods: no `docs/project-goals.md` or
  `docs/project-state.md`, issues without a `status`, shipped plans still reading as open.
- Step 6 of "How to work a problem" said only to update the owner's doc, so a landed fix closed no
  issue, plan or state row; the skill fired on status questions, not on landing.
- Nothing checked: an issue or plan without a status, or a fix with no record, went in silently.
- Agents tracked progress in session task lists, which are not records and go stale.

## Design

1. Workflow (instructions and the project-state skill): recording a landed change means, in the
   same commit, the issue's status and cause, the plan's progress or its resolution, and the
   project-state row. Progress is read from those records only, never from session lists or prose.
2. Tooling: `catalog.py check` validates the records (frontmatter and status of issues and plans,
   the goals and state docs present). `record_hook.py` is a Claude Code hook on `git commit`: it
   refuses a commit that adds a record without a valid status or sets an invalid one, and reminds
   when a `fix`/`feat` commit records nothing or touches a legacy record. `install_skills.py`
   installs the hook into each agent home's settings and `check` reports it missing.

## Progress

- 2026-12-05: recorded.

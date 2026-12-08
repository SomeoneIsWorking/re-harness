---
id: 0005
title: Global plans and every project's progress in one place, in small detail
status: done
created: 2026-12-08
---

# Global plans and project progress

## Request

The user, 2026-12-08, Fedora (to the hotel-luigi session, after a deferred project idea had no home but that repo)
asked for global plans and the progress of every project to be stored, in brief.

## Design

- `docs/projects.md` here: one row per repo with `docs/project-state.md` under `~/repo` and `~/repo/shared`
  (records updated, state rows verified / partial / blocked / missing, open issues, planned plans, current focus),
  then the plans in progress, made by `catalog.py overview --write docs/projects.md` from each repo's own records, so
  it never says more than they do.
- Global plans (several projects, or a project not started) live in `docs/plans/` here; a not-started project built
  on one repo's code is a plan in that repo (hotel-luigi 0011, Sparks of Hope).
- The rule is in `project-state` (Across projects).

## Progress

- 2026-12-08: `catalog.py overview` and the first `docs/projects.md`. Known gap: a state table whose state words are
  not verified / partial / blocked / missing counts as 0 / 0 / 0 / 0, and a focus written as prose over several lines
  shows its first line only.

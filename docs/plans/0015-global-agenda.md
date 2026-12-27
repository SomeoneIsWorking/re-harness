---
id: 0015
title: One list of every project's open issues and plans, for the coordinator
status: done
created: 2026-12-27
---

# Global agenda

## Request

The user, 2026-12-27, Fedora: a session started in `~/repo` should be able to see every project's open issues in one
list, so that the coordinator knows what is on the agenda. `docs/projects.md` only counts them.

## Design

- `catalog.py agenda` prints, for every repo under `~/repo` however deep it lies, its open and investigating issues and
  its plans in progress or planned. The project touched last comes first, and so does the issue. `--counts` gives one
  line a project, `--project` one project's items.
- It reads the records each time and is never written to a file: a stored copy would go stale, and this repository is
  public while some of the projects are not.
- Submodules and linked worktrees are left out, as their records are those of the repo itself.
- A project deferred in its state doc (`Deferred: <date>, ...`) is left out of the list and named at its end, so that
  no coordinator takes it up (the user, 2026-12-27, first for Gears 1).
- `project-state` and `agent-team` name it as the first thing to run when asked what is open.

## Progress

- 2026-12-27: done.

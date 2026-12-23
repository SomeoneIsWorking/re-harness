---
id: 0010
title: One command updates an installed copy, and builds queue fairly
status: in-progress
created: 2026-12-22
---

# One command updates an installed copy, and builds queue fairly

## Request

Relayed by openSU's agent on 2026-12-22 (Fedora desktop) as something the user wants looked at with the build tooling:
bringing an installed copy up to date should be one command that also moves its pinned sources. openSU's own install
script skipped the step that fetches them, and the build stopped because gpu2d was older than its pin.

## Design

1. **A step runs what it needs.** In a project's own tool `install` runs build, build runs configure, and configure
   fetches the pins; each does nothing when it is current. No step passes on stale pins.
2. **One update command per project.** It takes the installed copy to `main` with that machine's recorded options, and
   restarts it only when idle. It is tracked in the project and replaces the agents' own scripts.
3. **Builds share a machine without waiting for nothing.** The user's rule of 2026-09-30: no queue keeps a build waiting
   while cores are idle; a cap on a build's jobs is fine. `tools/build_turn.py` starts a job as soon as its cores and
   memory are measured free, several at once, with projects alternating; each machine sets what stays free.
   One lock per machine, as in the Ally's `turn.py` and
   openSU's `heavy.lock`, breaks the rule.

A project on the shared store (plan 0007) gets the first for its libraries already: a build restores what its lock names.

## Steps

- [x] openSU has 1 and 2 in its own tools since its 812beec98 (`python -m tools.deploy.update`), as the first example
- [ ] That update run shown finishing on Fedora and the Ally
- [x] The queue as a shared tool, `tools/build_turn.py`
- [x] The Ally's `turn.py` hands its jobs to it, with a check that holds new ones while a game is in front
- [x] It spares the drive (2026-12-23, the Ally's drive overheated under a night's jobs and dropped out): `cool_c` keeps
  jobs from starting, `pause_c` stops running ones until it is cool, `smart` holds them on a SMART warning. Pausing
  shown on this PC with made-up temperatures, for plain, detached and container processes
- [x] It hands its job count to the command (2026-12-23: container builds in 4-job turns ran 15 and 16 compilers), and
  `--list` marks a job with clearly more processes at work than it declared. A build in a 2-job turn ran 2 compilers at
  most, on the host and in a container given the variable. CPU affinity was left out: jobs pinned to the same cores would
  wait while others are idle
- [ ] Every agent's heavy builds go through it on both machines
- [ ] Other projects with installed copies follow

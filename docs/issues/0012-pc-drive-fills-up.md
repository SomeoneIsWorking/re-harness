---
id: 0012
title: The PC's drive fills up with agents' leftovers
status: investigating
symptom: "the 464 GB home drive was 99% full on 2026-12-23"
state_items: []
tags: [disk, builds, scratch]
created: 2026-12-23
updated: 2026-12-23
---

# The PC's drive fills up with agents' leftovers

The user, 2026-12-23 (PC): the drive is too full; is the compile cache failing, or are things kept twice for nothing?

## Cause

Copies that no one removes, not the cache:

- Agents' job folders (`~/.claude/jobs/<id>/tmp`) held about 100 GB that morning: whole Wine prefixes, packages unpacked
  once per test, worktrees with their builds.
- `build/` holds worktrees, release trees and Wine prefixes of finished work.
- ccache is at its 40 GB limit and stays there. Objects it hands out share their space with it (`file_clone`): nearly
  all of openSU's and android-port's sampled ones do. Objects are small beside the rest.
- podman's images lie on another drive.

## Done

- `tools/disk_use.py` shows who holds what, in runs of 45 s that go on where the last one stopped.
- `build_turn.py` says so on every turn and in `--list` when less than 60 GB is free, with the asking agent's own
  biggest folders.
- `scratch_gc.py` skips a mount inside a scratch; it stopped there with a PermissionError before.

## Left

- Shown holding: a week in which 60 GB stay free without a cleaning day.
- ccache has a hit rate of 40% over its life and evicts at its limit; whether a larger or smaller one is better is open.

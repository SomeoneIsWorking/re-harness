---
id: 0008
title: clang-tidy checks only what a change affects
status: in-progress
created: 2026-12-22
---

# clang-tidy checks only what a change affects

## Request

The user, 2026-12-22 (desktop), names clang-tidy as another large bottleneck: every agent scans whole projects
for every change.

## Measured on 2026-12-22

In the last seven days of agent transcripts, commands that mention clang-tidy took about 6 hours in opensu
(155 commands), 32 minutes in x86port (52) and 11 minutes in fumarole (12). That is an upper bound for direct calls, since a
command may do more than tidy, and it leaves out scans started inside a repo's own verifier or ctest.

Twelve Lucent files, two at a time: 84 s of CPU cold, 1 s when nothing changed, with the findings of an uncached run.

## Design

1. `tools/tidy_cache.py` stands before the real clang-tidy on PATH, as ccache does for compilers, so every repo's
   own checker uses it unchanged. A result is keyed on the content of everything the check read; its `--help` has
   the exact inputs. Checkouts and worktrees of one repository share results.
2. The global instructions limit a check to the changed sources of the project at hand.

A header edit still repeats the check of every file that includes it.

## Steps

- [x] The cache, installed by `build_cache.py install` on the desktop
- [x] The rule in the global instructions
- [x] opensu's build image uses the cache (its c43d5e18c). Compile commands with a response file, which CMake writes
  for C++20 modules, were left out at first; they are read now
- [x] opensu's repeat lint of an unchanged tree: 74 files in 10 s (91 files took 649 s before the fix; loaded machine)
- [ ] Other checks that run in containers reach the cache
- [ ] The release tools of projects that release locally call `tidy_cache.py release`; psxport's covers the PSX titles
- [ ] `.clang-tidy` files that miss required checks (2026-12-22, `cpp_policy.py --audit-config`, forks left out): pc/xmen2
  and gameboy/ffa enable no analyzer; kirbh, rgba, wails-cast-remote and wine-android have no file. `release` adds the
  analyzer by itself, also there
- [ ] Repos whose checker names an absolute clang-tidy, or whose CMake cache holds one, use the one on PATH
- [ ] A week of `tidy_cache.py stats` and transcript times compared with the measurement above

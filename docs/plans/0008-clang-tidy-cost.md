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

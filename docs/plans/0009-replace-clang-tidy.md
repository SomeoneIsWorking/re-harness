---
id: 0009
title: A replacement for clang-tidy
status: dropped
created: 2026-12-22
---

# A replacement for clang-tidy

## Request

The user, 2026-12-22 (desktop), floats replacing clang-tidy altogether and is not sure about it. Plan 0008 is the
nearer step: it stops repeated checks.

## Measured on 2026-12-22

CPU for two Lucent files, one run each on a loaded machine:

| File | Compiler parse alone | clang-tidy without `clang-analyzer-*` | clang-tidy, all checks |
|---|---|---|---|
| `config.cpp` | 0.70 s | 1.88 s | 4.36 s |
| `json.cpp` | 0.74 s | 0.97 s | 6.11 s |

The Clang static analyzer is most of the cost. Every other check together costs little more than parsing the file,
which any replacement that understands C++ has to do too.

Of 1,675 distinct findings in all agent transcripts to that day, 43 came from the analyzer. Most of those were dead
stores, enum casts and floating-point loop counters; under half were null dereferences, uninitialized or moved-from
values, divisions by zero and the like.

## Decision

Asked on 2026-12-22, the user left the choice to the agent. clang-tidy stays. `tools/tidy_cache.py` leaves the
analyzer out of everyday checks. `tidy_cache.py release` turns it on by itself for a release built here, a step of the
`release` skill. Each repo's `.clang-tidy` still names the analyzer, so a hosted workflow that runs clang-tidy runs
it too.

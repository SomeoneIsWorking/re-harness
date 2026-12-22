---
id: 0009
title: A replacement for clang-tidy
status: planned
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

## Open points

- Whether the analyzer moves from every change to a rarer run. It is the part that follows paths to null
  dereferences and leaks, so first count what it has found that the other checks did not.

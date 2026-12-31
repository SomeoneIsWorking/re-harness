# Project state

## Comparison baseline

Before this repo, instructions, skills and tools were copied into each agent home and project and
drifted. Now one checkout is the authority and every agent home links to it.

## Current focus

Plan 0007: the shared C++ library store and build tool, at its pilot.

## Capability inventory

| ID | Capability or outcome | State | Factual dependency | Goals |
|---|---|---|---|---|
| S001 | Project-agnostic skills are packaged under the global scope | verified | — | G001, G002 |
| S002 | Port architecture guidance is usable without the dynarec stack | verified | S001 | G002 |
| S003 | Reverse-engineering skills are grouped independently of runtime-execution methodology | verified | S001 | G002 |
| S004 | Dynamic guest-execution skills replace the removed generated-source methodology | verified | S001 | G002 |
| S005 | Reusable CLIs have one implementation under `tools/`, linked from skill packages | verified | S001 | G003 |
| S006 | Codex, Claude, and generic agent homes converge instructions, skills, and tools through relative links | verified | S001–S005 | G001, G002, G003 |
| S007 | Project records state their own progress and a commit hook checks them | verified | S005, S006 | G003 |
| S008 | C++ projects build against one shared library store with declared, locked dependencies (`tools/cpp_build.py`) | partial: the pilot title runs as under CMake on Linux and, under Wine, Windows; it also runs on an Android tablet; no project moved (plan 0007) | S005 | G003 |
| S009 | clang-tidy repeats a file's check only when something it reads changed (`tools/tidy_cache.py`) | verified | S005 | G003 |
| S010 | Any project can find what a Vulkan game's frame costs on the graphics chip and compare two versions (`tools/frame_cost.py`) | partial: Linux, 64-bit and 32-bit, native and under Wine; timed on one Android tablet; copies, clears and barriers have their own times on request; one pass of a RenderDoc capture replays without its game, proven on made-up passes and on compute and render passes of I Am Fish; its times are for A against B, as a pass costs somewhat more in the running game | S005 | G003 |

## Evidence

- S001–S004: `skills/README.md` lists each package under its scope; `install_skills.py check`
  discovers every package by its `name:`.
- S005: skill packages hold relative links into `tools/` (`codemap.py`, `go_public.py`,
  `re_frontier.py`).
- S006: `uv run --no-project python tools/install_skills.py check` reports 0 problems.
- S009: plan 0008 has the measurement.
- S010: `docs/frame-cost.md`, Proof.
- S007: plan 0003; `instructions/claude-hooks.json` installed and checked by `install_skills.py`.

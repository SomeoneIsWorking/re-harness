---
name: dynarec-port
description: >-
  Dynarec/JIT port methodology: architecture, bring-up, oracle compare (first divergence),
  migration from generated-source recompilers. Use for whole-project architecture, starting a
  runtime-translated port, or comparing it against an emulator oracle.
---

# Console → PC dynamic-recompiler port

A dynamic recompiler translates reached guest instructions while the game runs and caches host
machine code. This skill connects the runtime, title policy, native overrides, and oracle.

## Focused skills

- **dynarec-runtime** — block lookup, decoding, lowering, code caching, and invalidation.
- **dynarec-overrides** — handwritten native behavior selected by guest address at runtime.

## Architecture boundary

The portable product contains a title-neutral CPU runtime, platform/runtime services, and
title-owned policy. The user's binary remains data. At runtime:

`guest PC → cache lookup → decode/lower missing block → emit host code → execute → return to dispatcher`

All execution paths share canonical CPU state, memory, exception, and service semantics.

## Execution policy

- Ports are native/dynarec hybrids. Hand-written native overrides own recovered behaviour; all other
  guest code runs through the port's own recompiler. No translation into C/C++, nothing translated in a
  build or a release, no executor that needs a complete list of the code. Static analysis produces only
  non-executable knowledge (symbols, types, identity, override metadata).
- Every port on a recompiler gets a preparation phase (the user, 2026-12-24, for all ports): at setup, on the player's device and
  from the player's own files, the same recompiler translates the code on a shipped list, with heavier optimisation for the hot part
  where that pays. The JIT runs everything that is not on the list, so a missing entry costs time and never correctness.
  - The list (play record) is one file per game version made from our own play: addresses reached, how hot each is, facts seen such as
    a call with one target. Code that is loaded over other code is named by image identity as well as address. It never holds code
    or bytes of the game. Sessions merge into it; our own builds record, players' copies record nothing for us and send nothing.
  - Whether the translated code is kept between starts is settled by numbers: where preparing the list takes seconds, it can run at
    every start behind the logos, and nothing is kept (Sparks of Hope: 5.4 s on the Ally against 180 MB on disk). Kept code is made
    again when the port, the game's files, the processor or a mod changes.
  - Play never waits for it: it goes on at low priority, or shows progress and can be skipped.
  - A platform builds it after a small test without the game shows what it gains there; an interpreter core has nothing to prepare.
  - First plan: x86port `docs/plans/0003-prepared-code.md`.
- A heavy spot is made faster by a native replacement first (the user's preference for most cases, 2026-12-24), proven against the
  guest's own code. Translator work is for waste that shows across many functions or titles, or has no single spot to replace.
  Whether a hot spot becomes native or goes on the prepared list is the agent's decision (the user, 2026-12-24): native where the
  function is understood and heavy enough to repay writing and proving it, prepared for the rest. A replaced function's entry
  stays on the list only if its original is still called.
- The interpreter is a bounded fallback, used only after the JIT reports a block cannot be compiled
  or fetched safely, recorded with reason, PC and counts. Interpreter-only mode is diagnostic, never
  the default or gameplay/performance evidence. Low-power 8/16-bit targets (NES, SNES, GBA, Amiga)
  classified so in their goals may ship an interpreter, qualified on gameplay on every host.
- Every dynarec product keeps a translation cache on the player's disk between runs, so that no start pays again for what an
  earlier one translated; a port is not slower than a static recompilation of the same game (the user, 2026-12-24). The same goes for
  shaders. What is kept is the blocks (or shader inputs) that were reached, translated in the background at the next start, or the
  host code itself, keyed to guest image, runtime version, host architecture and configuration. It is made on the player's device,
  can be deleted at any time and is never shipped. Example: switchport `docs/translation.md`.
- Invalidate on self-modifying and loaded code (guest writes, overlays, bank switches, DMA,
  address-space changes, cache control) before reuse.
- The runtime logs its work at run end (translated blocks, fallbacks by reason).
- WASM is a required frontier for migrated projects, running the same runtime in the browser, or
  recorded `blocked` with a migration action and acceptance criteria. ARM64 hosts: see `port-release`.

## Bring-up

- Identify the guest ISA, executable format, address-space rules and hardware services. If a
  `shared/` project owns that ISA or host backend, extend it there instead of a title-local engine.
  Choose an accurate, scriptable reference emulator as the oracle.
- Resolve the user's game file from an explicit argument, then `.env`, then a repo drop-in; validate
  the exact revision before mapping it.
- Start at the title entry point or a deterministic savestate. Compile a bounded block, execute it,
  and match its post-state against the oracle, then expand along reached control flow. An
  unsupported block fails with its guest PC or enters the bounded fallback.
- Bring-up is done when the runtime consumes the user's binary directly, one translated block
  matches the oracle, and ordinary cold blocks compile before execution.

## Migration from generated-source recompilers

Delete the static recomp first: the generator, generated corpora, static dispatch, and their tests and docs; the build may fail at the missing executor until the dynarec lands. Preserve independently useful behavioral evidence
and oracle scenarios, then expose one missing runtime-executor boundary. Wire CPU state, memory,
imports/syscalls, overrides, exits, and invalidation through that boundary. Resume from a real guest
entry point or deterministic savestate and expand coverage along reached control flow. The migration
is complete only after a fresh clone launches from the user's binary, ordinary cold blocks compile
before execution, and representative gameplay passes the oracle gate on each released host.

## Oracle compare

Drive the shipping runtime (real dispatcher, decoder, lowered blocks, cache, invalidation) and the
oracle from the same state:

- a bit-identical boot or savestate, pinned input, and a deterministic guest time source;
- compare CPU state, relevant memory, service events, audio and frames at the smallest practical
  boundary;
- audio is always compared, not only frames. Compare each sound voice's state (key on/off, pitch,
  envelope phase, volume) per field at aligned guest state, because removed loads mean raw sample
  streams never line up. A voice left keyed on, or one that never starts, is a divergence like any other;
- report the first divergent guest PC, boundary, region, expected and actual value.

Then classify the owner (decode/lowering, invalidation, CPU state transfer, memory map,
exception/timing, service emulation, native override), fix that owner, and re-run. Fix instruction
semantics in the shared decoder/lowering path, never at one guest address. Native overrides are for
deliberately owned behavior or a proven service boundary, not a substitute for missing CPU semantics.

## Faithful first, then enhance

Keep a faithful mode that compares with the oracle before adding widescreen, frame rate, rendering,
input or loading enhancements. Enhancements diverge on purpose and never weaken the faithful mode.

---
name: perf-units
description: Measure a program's cost in units host load does not move (instructions retired per thread and phase, deterministic GPU work counts per present, allocations), a game's graphics frame time per pass and shader, and its pacing from the presenter's own schedule, then compare two builds against their run-to-run spread. Use for any performance, weak-hardware or "is this faster" question, before removing expensive work, or when a change might scale CPU work with resolution.
---

# Load-independent cost units

Weak hardware is met by removing redundant, repeated or resolution-scaled work, never by generating host
load or by timing a run with a clock. Cost is counted in units that read the same on a busy host and a quiet one, so
two builds are compared on any machine, paced or unpaced.

## Proven tools over quick measurements

The user wants measurement done with high effort (2026-12-23): one reliable tool that measures speed and names the hot
spots. A quick measurement is allowed where it suffices, such as a large, obvious effect or a yes/no question. It does not
suffice to find hot spots, to compare builds whose difference is near the noise, or to decide what to optimise; an fps
counter or a single run never does.

- For those, measure with the tools listed here. What they cannot answer is a gap in the tool: extend the tool, prove the
  extension, then measure.
- A tool is proven before its numbers are used: a case with a known cost reads right, the same build compared with itself
  shows no change, and a slowdown put in on purpose is found and blamed on the right place.
- Every result states its uncertainty, the build, the scene and the machine, and can be repeated with one command.
- A hot spot is named by its share of the frame, on the CPU and the GPU apart, down to the function, pass or shader that
  can be changed. Which side limits the frame is settled before anything is optimised.

## The workflow: a small simulation, not game runs

Repeated game runs to judge optimisations choked the user's PC; the user set this order (2026-12-24).

1. **Detect** the performance issue: one recording of the slow scene names the hot spot.
2. **Simulate** it: a small test that runs only that scenario through the shipping code, without the game: the function
   or pass on recorded input, a replayed frame, a synthetic scene of the same size. It takes seconds and counts in the
   units below. It is right when it shows the same hot spot at about the same share as the recording.
3. **Optimise** against the simulation until its count is down and its output is unchanged.
4. **Move on** to the next issue. A fix proven in the simulation needs no game run of its own.

**The simulation comes before the change** (user, 2026-12-29, after asking for it many times, in several ports). An
optimisation is not started while the only way to see what it saves is to run the game; that tool is built first. It weighs
operations with as little dependence on the game and the hardware as is practical:

- Record the slow scene's work once, as data: the draw lists, commands or calls that go into the code being changed.
- Run the recording through the shipping code with and without the change, and count its operations: draws, binds,
  uploads, passes, instances.
- Weigh each kind of operation by its price in instructions, measured once in a bench or replay of the layer that carries it
  out. The sum ranks changes. It is an estimate, so its error is checked against one real pair of runs before it is relied on.
- A game run to count draws or compare fps of a change is the mistake this rule exists for. The game is started to
  make a recording, and to look at the picture of a finished change.

The game runs once more only when the batch is done, before a release: about a minute from a warp or saved state, on the
machine the numbers are for (the Ally, the phone) and not on the user's PC. Where no simulation can show a cost, say why
and take the same single short run. Game runs go through `build_turn.py --game`, which lets three run at a time on a
machine; a run that measures frame or graphics time takes `--alone`, for those minutes only.

A measurement takes 30 seconds at most (user, 2026-12-30). What would take minutes, or a boot of the game, is taken from a
recorded frame instead; a value the recording lacks is added to the recording. A new hook in the game says in its log, once,
that it works or why not, so that a run without it ends in seconds.

Runs that test gameplay logic are not measuring and may take as long as their question needs, but only those that must
run: what the code or a small test answers gets no run (user, 2026-12-24).

## Units

- **CPU: user-space instructions retired**, per product thread, split by the program's own phases (per
  logic frame: update, present, audio, the rest), and by named operation. Each thread reads only its
  own counter; threads that hand control to each other (fibers on threads) bank at each handoff.
- **Thread CPU time only as a labelled fallback** where no counter opens (`perf_event_paranoid` above 2,
  a VM without a PMU, macOS, Windows). Every line names its unit; CPU time moves with load and frequency,
  so its spread is wider.
- **GPU: deterministic work counts per present**, counted on the CPU as the work is recorded: draws,
  pipeline binds, render passes, texture copies, triangles, pixels covered at internal resolution, copy
  pixels, upload bytes. They follow from the input, the internal resolution and the canvas, never from
  the host. They say how much work there is, not how long the chip takes for it.
- **GPU time per pass and shader**, from the chip's own timestamps, for a game on Vulkan or DXVK: `frame_cost.py`
  (Graphics frame time, below). It depends on the chip and its clock, so only runs at like clocks are compared, with
  their spread.
- **Allocations**: count and bytes per frame, where a hot path is suspected.
- Report per-frame/per-present p50, p99 and max plus the exact run total, at run end, one line each.

## Implementations

- C++: Lucent `lucent::perf`: `ThreadWorkCounter`, `WorkClock`, `CountHistogram`, and
  `OperationMeter` for named operations
  (`OperationMeter::Scope scope(meter, meter.operation("chain.update"))`).
- .NET: [PerfUnits](https://github.com/SomeoneIsWorking/perf-units) (`WorkCounter`,
  `using (Meter.Scope("chain.update"))`, `Meter.Work` for caller-counted GPU work, the allocation
  census). Godot: [GodotPerfUnits](https://github.com/SomeoneIsWorking/perf-units-godot)'s
  `FrameMeter` adds Godot's frame phases and draw and object counts. Both are pinned as submodules
  under `lib/` (their READMEs).
- Godot engine code: the fork (`SomeoneIsWorking/godot`) built with `profiler=perf_units` counts the
  engine's own profiling zones per thread; `GODOT_PERF_ZONES=<warmup frames>` turns it on and it prints
  `[perf] engine <zone> ...` lines at exit (fork `tests/headless/README.md`).
- No meter in the program: `perf_run.py` (linked here) runs a command N times under `perf stat`
  (whole process, exact) or `--threads` (`perf record`, per thread name, each within one sample
  period), writes the lines and prints the spread.
- Hot functions: `perf_run.py --functions N` ranks the N functions by their share of user cycles, with thread
  and module, and states how much the list explains and how much lies in code without names (a game's own DLLs
  under Wine). `--pid PID --seconds S` measures a program that already runs. Proven on a program whose two
  functions do work 3:1. Kernel time is not in it.

- Graphics frame time of a game: `frame_cost.py` (linked here), the section below.

Per operation, a scope gives self (nested operations excluded) and inclusive per call, self per frame,
calls per frame, and in .NET managed bytes per call. Wrap operations, not tiny helpers: a scope costs a
few hundred instructions while on (two counter reads), one branch while off. Scopes nest on one thread;
an out-of-order close or a scope open at a frame boundary is an error.

A run is deterministic before it is measured: seed every random source the screen touches (the game's
and the engine's global one), and run .NET with `DOTNET_TieredCompilation=0`, since tiering compiles
on the wall clock and moves managed counts between runs.

## Graphics frame time

Use `frame_cost.py` to learn what limits a game's frame, which passes and shaders take the graphics chip's time, and
whether a change made them cheaper. It works on any Vulkan game on Linux without touching its code, 32-bit ones included (podman builds that part), and on D3D
games under Wine through DXVK or vkd3d. The processor's side stays with `perf_run.py --functions`.

```text
frame_cost.py run --out scratch/frame-cost/a1 --program Game.exe -- COMMAND...   one start; close the game to end it
frame_cost.py hotspots scratch/frame-cost/a1                                     the limit, then the costs by share
frame_cost.py compare --a A1 A2 --b B1 B2                                        B against A, with the uncertainty
```

- A comparison takes at least two starts of each variant, in the order A B B A, at the same spot. One start of each is
  refused: it cannot show how far two starts of the same files lie apart.
- Compare only starts in the same lasting power state. A chip may draw more for some minutes after a start; wait until
  that boost is over, on a handheld above all. Runs whose clocks or draws differ too much are refused;
  where the clock is not known, `compare` says so: hold it still yourself.
- Read only the batches at the spot (`--last N`); a run also holds the loading and the menus.
- A compute shader left out or replaced is compared within one start (`alternate=1`, then `switched`): quicker and
  sharper.
- It costs four starts of the game, each with its way to the spot and its wait. The layer's own cost was too small to
  measure on the test game; `untimed=1` measures it in another.
- A pass can look cheaper than it is, since overlapping work is counted where it ends. The whole frame's figure has no
  such error.

- On a phone's or tablet's chip, which draws in tiles, a pass's figure holds its loads and stores but not all of its vertex
  work, and a timestamp may slow the frame: measure that first (`untimed=1`). The layer builds for Android
  (`build --ndk`); not yet proven on a device.

One pass of a RenderDoc capture is measured without the game, which is the simulation step of the workflow above:

```text
frame_cost.py extract CAPTURE --list                                             the frame's passes, once per capture
frame_cost.py extract CAPTURE --pass "compute HASH" --out PASS                   a minute; needs room for the game's images on the card
frame_cost.py replay PASS --out RUN --replace HASH:FILE.spv                      seconds, under 2 GB: B against A
```

Settings, how it works, what a replay refuses, tile-based chips, its proof and Android: re-harness `docs/frame-cost.md`.

## Pacing

- Derive cadence from the presenter's own plan: each scheduled present is due the fields its pacer held
  it for; a simulated 60.00 Hz display shows the newest present due at each vblank, and the line counts
  the logic ticks each vblank advances. It reads the same unpaced and under load.
- One wall-clock real-time run on a quiet host checks only the player's pacing (present intervals,
  misses), once per pass.
- Smoothness is judged per frame, never by an average: a run reported as a smooth 60 fps felt
  stuttery to the player (2026-12-08). Report the
  distribution of individual present intervals: p50, p99, p99.9 and max, and the count of presents
  that took more than 1.5x and 2x the target interval, per minute. Median fps and per-second averages
  hide stutter and never stand alone, and nothing is called smooth while those counts are above zero
  in the measured stretch.
- Pacing is measured while playing, from the user's latest save: moving, turning the camera and
  using the game's actions, never standing still or on a menu, where stutter rarely shows.

## Comparing two builds

1. Same deterministic recipe on both: the same debug warp or route, held inputs, unpaced, the judgement
   resolution and sink, the cost channels on.
2. Repeat each side at least twice. The run-to-run spread, (max - min) / mean, is the noise floor; state
   it with every comparison. Deterministic GPU counts repeat exactly.
3. Compare the run-end lines with `perf_compare.py` (linked here, re-harness `tools/`); `op`,
   `engine` and `perf_run.py` lines compare the same way:
   ```text
   uv run --no-project python tools/perf_compare.py A1.log A2.log --vs B1.log B2.log [--field p99]
   uv run --no-project python tools/perf_compare.py A1.log A2.log       # one build's spread
   ```
   It parses `[perf] <name>: p50 … p99 … max … <unit>/<per>, total … <unit>` lines (`--tag` for another
   bracket), warns when the `… run-end:` headers differ (frames or presents metered, unit), and marks a
   line CHANGED only when its delta exceeds the larger side's spread. Exit 1 when any line changed.
4. A difference above the spread is the change; one inside it is not a result.
   A line with zero spread (calls, allocations, a deterministic operation) is CHANGED by any delta;
   a rebuild alone can move a managed one by a few KB or a few parts per million, so read its size.

## Rules

- Never ms budgets, wall-clock tests, frame-time thresholds or generated host load. `frame_cost.py` gives ms to rank and
  compare work, never as a limit for a test.
- New work is efficient when it first lands, not after the user reports lag: written the cheap way
  from the start, following the project's documented drawing and update patterns (batched draws,
  geometry built once, nothing redone per frame that hasn't changed, nothing processed off screen).
- Before showing a new screen, effect, boss or system, count its cost on the weakest target's screen
  against a peer, and fix any rise past the run-to-run spread first.
- Nothing on the CPU scales with internal resolution or sink: run the recipe at two resolutions; GPU
  pixel counts scale with the square, CPU phases must not. A CPU phase that grows is a defect to file.
- Measure the meter's own overhead (whole-process `perf stat -e instructions:u` with the channel on and
  off) and state it. Off, each hook is one cached branch.
- Reference users: psxport `runtime/psx/debug/gpu_perf.*` (`docs/presentation.md`, Cost and cadence)
  on Lucent; Nebula Reset, Devoid and Tazoru `tools/perf-check/` on GodotPerfUnits.

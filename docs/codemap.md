# Codemap

Dependency direction: `instructions/` names skills; skills link to `tools/`; `tools/install_skills.py`
links all three into agent homes. Nothing in `tools/` reads this repo's docs.

| Module | Owns |
|---|---|
| `instructions/AGENTS.md` | global agent rules: problem workflow, docs, communication, code, C++, tooling, git, files and builds, machines |
| `skills/global/` | codemap find and module maps, go-public history audit, load-independent cost units, project goals/state/issues, kill by PID, WebLua browser automation |
| `skills/ship/` | release, CI, packaging, signing, Android, Play Console, trailers |
| `skills/port/` | port structure and layers, first-run game-file setup, port release, dynamic scan and test program, replay interpolation |
| `skills/re/` | Ghidra headless decompile/xrefs/loaders, RE frontier, UE3 native passes |
| `skills/dynarec/` | dynarec port method, bring-up and oracle compare, JIT runtime, native overrides |
| `tools/codemap.py` | codemap find: definitions by name, value and comment across linked checkouts; duplicate groups |
| `tools/catalog.py` | issue catalog: add, search, resolve `docs/issues/` entries; `agenda` lists what is open in every repo; `check` validates issue and plan statuses and the goals and state docs |
| `tools/model_hook.py` | Claude Code PreToolUse hook on Agent and Workflow calls: refuses Haiku |
| `tools/restart_host.py` | restarts another machine over ssh after checking charger, battery, clock and player; its `hook` refuses Bash calls that restart or power off a machine any other way |
| `tools/foreground_hook.py` | Claude Code PreToolUse hook on Bash calls: refuses, outside subagents, a foreground call that would keep the session from answering (a timeout above two minutes, a build queue) |
| `tools/rm_hook.py` | Claude Code PreToolUse hook on Bash calls: refuses an `rm` or `find -delete` whose path is wrong when a variable is empty, or is a whole root, home or working directory, and a `sh -c` script that runs `rm` or, in a call that has `rm`, has a variable as a command, and zsh-only expansions such as `${V:#…}` and `${${…}}` (Claude Code would ask the user); its tests are in `tools/tests/` |
| `tools/build_cache.py` | ccache for every C and C++ compile: settings, CMake launcher default, uncached-tree check, commit hook; trees with full debug information, and lines only for them |
| `tools/build_turn.py` | Starts heavy commands as soon as cores and memory are free, several at once, projects alternating; pauses them while the drive is hot; memory goes by what running jobs use after their first minute; `--confirm` and `--list --json` serve a program that waits on several machines; `own_turn` lets a heavy tool queue itself |
| `tools/tidy_cache.py` | The `clang-tidy` on PATH: reuses a file's findings until something its check reads changes |
| `tools/cpp_build.py`, `tools/cppbuild/` | C++ builds without CMake: one library store, dependencies and their lock, project trees (`docs/cpp-build.md`) |
| `tools/record_hook.py` | Claude Code PreToolUse hook on `git commit`: refuses records without a valid status, reminds when a fix or feature records nothing |
| `tools/re_frontier.py` | RE frontier: ordered RE steps, hack debt, preserving in-place edits of `docs/re-frontier.md` |
| `tools/cpp_policy.py` | C++ ownership scan: global functions, extern, block statics, stray main, retired calls; config audit |
| `tools/libclang_ast.py` | libclang ctypes binding: parse a unit, first-party declarations, qualified watched references |
| `tools/unit_cache.py` | per-unit result cache keyed by command and every file the parse read |
| `tools/xex_split.py` | Xbox 360 decomp split: jeff over the pinned XEX with the decomp's names, every byte compared with the image |
| `tools/decomp_progress.py` | a decomp's Progress section: functions in C, named and noted, from a splat or jeff split |
| `tools/go_public.py` | history audit: assets, home paths, private references; filter-repo rules |
| `tools/godot_templates.py` | Godot release builds: stamp the fork's export templates into every Android, Linux and macOS preset |
| `tools/agent_session.py` | Claude Code background sessions: start one per project, list with versions, update and respawn, auto-update on a timer |
| `tools/session_activity.py` | Whether a Claude Code session is quiet (no tool call, background task or shell running); installs the hooks that track tool calls |
| `tools/perf_compare.py` | cost compare: two builds' run-end `[perf]` lines, per-line delta against each side's run-to-run spread |
| `tools/perf_run.py` | cost of any command: N runs under `perf stat` (or per thread by `perf record`), `[perf]` lines and their spread |
| `tools/frame_cost.py`, `tools/framecost/` | graphics cost of a Vulkan or DXVK game's frame: the timing layer (Linux, and Android by NDK), what limits the frame, passes and shaders by share, B against A with its uncertainty; one pass out of a RenderDoc capture (`capture/`) replayed without its game (`replay/`) (`docs/frame-cost.md`) |
| `tools/mac_job.py`, `tools/mac_jobs/` | jobs on the user's Mac for agents on Fedora: ARM64 checks and macOS packages, sandboxed (`docs/mac-jobs.md`) |
| `tools/disk_use.py` | who holds the drive's space, by agent and project; the low-space warning `build_turn.py` prints |
| `tools/scratch_gc.py` | scratch cleanup honouring `.scratch-keep` |
| `tools/cleanup-files` | remove an explicit list of in-tree files |
| `tools/adb_pair.py` | Android wireless debugging: pair and connect a phone to adb by QR code over mDNS |
| `tools/agent_account.py` | The agents' own account on a machine someone plays on, which cannot reach the speakers, pads or screen; the check that proves it; `agent-quiet-run` for install steps on the player's files |
| `tools/keep_awake.py` | Holding off another machine's sleep while agents work on it over ssh, through a watcher it installs there |
| `tools/steam_shortcut.py` | non-Steam shortcuts through a running Steam client's own API, locally or on `--host`, starting the client silently when none runs |
| `tools/hidden_run.py` | runs any program on a hidden screen with sound nobody hears, no pad to shake and no way to the user's session, in a queue turn of its own, and films it in real time; the same on a handheld's agents' account |
| `tools/film_sdl3.py`, `tools/film_sdl3.c` | films an SDL3 program from inside: virtual clock, exact 60 fps and sound at any host load, hidden and silent, keys, touches and window sizes from a script |
| `tools/film_slow.py`, `tools/film_slow.c` | films a program film_sdl3 cannot (SDL linked in, SDL_GPU or Vulkan, own threads): its clock runs several times slower, frames and sound go to a file, up to eight made-up controllers; not frame-exact |
| `tools/trailer_cut.py` | trailers from recorded shots: cuts on the music's beats, captions, one moment filmed two ways (wipe, panels), end card, landscape and portrait |
| `tools/play_api.py`, `tools/play_console.py` | Google Play publishing: API tracks and uploads, console web UI through WebLua |
| `tools/install_skills.py` | installer: instruction, skill and tool links into agent homes, retired-link removal, the Claude Code hooks from `instructions/claude-hooks.json` merged into settings |

## Where does new work go?

- Guidance used by any project goes in `skills/global/`.
- Port architecture that applies regardless of binary translation strategy goes in `skills/port/`.
- Ground-truth recovery from binaries/assets goes in `skills/re/`.
- Guidance whose invariant depends on runtime interpretation or dynamic translation goes in
  `skills/dynarec/`.
- A reusable executable used by more than one skill lives in `tools/`; skill packages link to it
  instead of copying it.

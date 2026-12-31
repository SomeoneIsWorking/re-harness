---
name: machines
description: "This machine and the user's other devices: game files, desktop shortcuts, and keeping every install of a product current. Use before heavy runs, before installing on another device, and when a project produces a runnable executable."
---

# Machines

- Device facts (names, hosts, disks, how each is reached, power and session quirks, install
  layout) live in the user's private user-records repo (`~/repo/shared/user-records/DEVICES.md`); this public
  skill holds only the rules. Read it before touching another device.
- Every project that produces a runnable executable gets a desktop shortcut from its maintainer
  tools: a `.desktop` entry in `~/.local/share/applications` and one on the Desktop, with the
  product's own icon, running the launcher on the newest build already made (it builds only when
  none exists). It is per-machine, never committed, and re-run when the launcher, name or icon
  changes.
- Games are started from openSU, not from Steam (the user, 2026-12-23): an installer adds no Steam entry. A game in a
  folder openSU scans (its `gameFolders`, such as `~/Games`) is found by itself and named from its menu entry, under an
  id made from the program's path: keep that path, and never add it by hand as well, which gives it a new id and loses
  its history. Only a game outside such a folder is registered, with `opensu games add <its .desktop file>`. openSU
  also shows Steam's non-Steam entries, so an old one goes only after the library shows the game without it.
- An agent changes the user's own openSU on the Mac itself, over its control channel (port 7311), rather than telling
  them which setting to pick (the user, 2026-12-29 on the Mac). openSU's `docs/guide/environment.md` lists the requests;
  the Mac's token is in `$TMPDIR/openSU/control-7311.token`, read into a header file and never printed. Look at
  `GET /state` first and leave a running game alone. Tests use a hidden openSU of their own.
- No rule puts a product on every device: it goes where the user asks, and every existing install is
  kept current. An install is the player build and its game files under the device's games
  folder, with a menu and Desktop entry; the user-records devices file gives each device's layout.
- What the user runs is what `main` holds: every install of a product outside its build tree
  (`~/.local`, any of the user's devices) is reinstalled through its own install step
  after every change it ships lands on `main`. A running copy is left for the user to restart, and
  the report says it needs one.
- A heavy build or run goes through the user-records repo's `anywhere.py`, which waits in the queue of each machine that can
  take it and runs it on the first that has room. A queue is `build_turn.py <project> <command>`: it starts a job as soon
  as its cores and memory are free beside what the running jobs really use (`--list` shows who runs and waits). Never hold one lock for a whole machine: no build waits while cores are idle.
  It hands the command its number of jobs as `CMAKE_BUILD_PARALLEL_LEVEL`, `CARGO_BUILD_JOBS` and `OMP_THREAD_LIMIT`
  (`nproc`). A build tool honours that number instead of naming every core, and passes it into any container it starts
  (`podman run --env CMAKE_BUILD_PARALLEL_LEVEL`). Plain `ninja` ignores it: use `cmake --build` or give `-j`.
  Where `machine.json` sets `cool_c` and `pause_c` (a handheld), no job starts on a warm drive and a hot one pauses the
  running jobs until it has cooled, so a job there must bear a pause of minutes.
- An ARM64 check of `avpe`, `xmen2`, `bl2`, `x86port`, `psxport`, `switchport` or a `psx-*` game, or a macOS app package, runs on the
  user's Mac through `mac_job.py submit` (`--help`; re-harness `docs/mac-jobs.md`).
- On a machine someone plays on, agents work through an account of their own that the system keeps from the speakers,
  the pads and the screen (`agent_account.py install`, proven by `agent_account.py check <host>`). Silence never rests on
  a flag in the product or on muting. The player's account is used only to install and to read the player's files, and an
  install step that must run something there goes through `agent-quiet-run`.
- A program with a picture or sound runs through `hidden_run.py run -- COMMAND` (re-harness `tools/`), on the user's PC and in the
  agents' account alike: a hidden screen, a silent output of its own, no pads, no session bus, and a queue turn it takes
  itself. `hidden_run.py film RUN OUT SECONDS` records picture and sound. A project's own Gamescope, null output or muting is
  replaced by it when its launcher is next touched. For frames that must be exact, `film_sdl3.py` and `film_slow.py` stay.
- A container a tool starts is removed when its run ends, killed runs included (`podman run --rm`
  or cleanup in the tool), and no `pasta` process is left once `podman ps -a` is empty: an
  orphaned one floods SELinux denials and desktop alerts on Fedora.

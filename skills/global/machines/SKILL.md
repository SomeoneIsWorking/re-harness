---
name: machines
description: "This machine and the second one (the Ally): where agents build and run, installing the player build on the Ally, game files, desktop and Steam shortcuts, reinstalling what the user runs. Use before heavy runs, before any install on the Ally, and when a project produces a runnable executable."
---

# Machines

- The Ally stays in Desktop mode and awake (the user, 2026-12-06): powerdevil never auto-suspends, and the user unit
  `no-sleep.service` holds a logind sleep/idle/lid inhibitor. Leave both in place; if it is ever back
  in game mode, `steamos-session-select plasma` returns it.
- Agent builds and runs happen on this machine, never on the Ally (the user, 2026-12-08, Fedora). Memory here decides how much to build or
  run at once; never touch another project's processes.
- Every project that produces a runnable executable gets a desktop shortcut from its maintainer
  tools: a `.desktop` entry in `~/.local/share/applications` and one on the Desktop, with the
  product's own icon, running the launcher on the newest build already made (it builds only when
  none exists). It is per-machine, never committed, and re-run when the launcher, name or icon
  changes.
- The same shortcut goes on the Ally, where the user plays: the player build and its
  game files (from `~/ROM/<System>/`) under `~/Games/<product>/`, a menu and Desktop entry, and a
  Steam shortcut for game mode through `tools/steam_shortcut.py --host ally add` and the running
  client, never by editing `shortcuts.vdf`.
- What the user runs is what `main` holds: a product installed outside its build tree (`~/.local`,
  the Ally) is reinstalled through its own install step after every change it ships lands on
  `main`. A running copy is left for the user to restart, and the report says it needs one.

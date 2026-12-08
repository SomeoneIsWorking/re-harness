---
name: machines
description: "This machine and the user's other devices (the Ally among them): game files, desktop and Steam shortcuts, and keeping every install of a product current. Use before heavy runs, before installing on another device, and when a project produces a runnable executable."
---

# Machines

- The Ally stays in Desktop mode and awake (the user, 2026-12-06): powerdevil never auto-suspends, and the user unit
  `no-sleep.service` holds a logind sleep/idle/lid inhibitor. Leave both in place; if it is ever back
  in game mode, `steamos-session-select plasma` returns it.
- Every project that produces a runnable executable gets a desktop shortcut from its maintainer
  tools: a `.desktop` entry in `~/.local/share/applications` and one on the Desktop, with the
  product's own icon, running the launcher on the newest build already made (it builds only when
  none exists). It is per-machine, never committed, and re-run when the launcher, name or icon
  changes.
- No rule puts a product on every device (the user, 2026-12-08, Fedora). On the Ally an install is the player build and its game files (from
  `~/ROM/<System>/`) under `~/Games/<product>/`, a menu and Desktop entry, and a Steam shortcut
  through `tools/steam_shortcut.py --host ally add` and the running client, never by editing
  `shortcuts.vdf`.
- What the user runs is what `main` holds: every install of a product outside its build tree
  (`~/.local`, the Ally, any of the user's devices) is reinstalled through its own install step
  after every change it ships lands on `main`. A running copy is left for the user to restart, and
  the report says it needs one.

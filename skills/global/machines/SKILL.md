---
name: machines
description: "This machine and the user's other devices (the Ally among them): game files, desktop shortcuts, and keeping every install of a product current. Use before heavy runs, before installing on another device, and when a project produces a runnable executable."
---

# Machines

- The Ally sleeps under KDE's own power settings; nothing holds it awake (the user, 2026-12-10,
  Fedora). If it is ever back in game mode, `steamos-session-select
  plasma` returns it to Desktop.
- Every project that produces a runnable executable gets a desktop shortcut from its maintainer
  tools: a `.desktop` entry in `~/.local/share/applications` and one on the Desktop, with the
  product's own icon, running the launcher on the newest build already made (it builds only when
  none exists). It is per-machine, never committed, and re-run when the launcher, name or icon
  changes.
- No rule puts a product on every device (the user, 2026-12-08, Fedora). On the Ally an install is the player build and its game files (from
  `~/ROM/<System>/`) under `~/Games/<product>/` and a menu and Desktop entry. No Steam shortcuts
  (the user, 2026-12-08, Fedora).
- What the user runs is what `main` holds: every install of a product outside its build tree
  (`~/.local`, the Ally, any of the user's devices) is reinstalled through its own install step
  after every change it ships lands on `main`. A running copy is left for the user to restart, and
  the report says it needs one.

---
name: machines
description: "[quote removed]"
---

# Machines

- Since 2026-12-05 the second machine, the Ally (`ssh ally`), is reserved for astrobot-linux game
  runs, in the user's words: "[quote removed]"

. Until the user lifts it, other agents run, build and
  install nothing there (Ally shortcuts included) and keep their runs on this machine.
- While the reservation above allows, the Ally (same Fedora and glibc) takes runs when this machine
  is loaded, whenever it answers (`ssh -o ConnectTimeout=5 ally true`). Builds stay here; binaries
  and their libraries are copied to `~/agents/<project>/` there, about 10 GB each. Game files live
  in `~/ROM/<System>/` there, laid out like `/mnt/Boy/ROM/<System>/` here: use them, add missing
  ones from here under the same name, and leave them. Runs there use hidden windows only, and may
  close the user's apps there to free RAM, never the desktop session.
- Every project that produces a runnable executable gets a desktop shortcut from its maintainer
  tools: a `.desktop` entry in `~/.local/share/applications` and one on the Desktop, with the
  product's own icon, running the launcher on the newest build already made (it builds only when
  none exists). It is per-machine, never committed, and re-run when the launcher, name or icon
  changes.
- While the reservation above allows, the same shortcut goes on the Ally: the player build and its
  game files (from `~/ROM/<System>/`) under `~/Games/<product>/`, a menu and Desktop entry, and a
  Steam shortcut for game mode through `tools/steam_shortcut.py --host ally add` and the running
  client, never by editing `shortcuts.vdf`.
- What the user runs is what `main` holds: a product installed outside its build tree (`~/.local`,
  the Ally) is reinstalled through its own install step after every change it ships lands on
  `main`. A running copy is left for the user to restart, and the report says it needs one.

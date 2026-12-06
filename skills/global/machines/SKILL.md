---
name: machines
description: "This machine and the second one (the Ally): the Ally reservation, Astro Bot priority, running and installing there, game files, desktop and Steam shortcuts, reinstalling what the user runs. Use before any run or install on the Ally, before heavy runs here, and when a project produces a runnable executable."
---

# Machines

- The Ally's reservation for astrobot-linux (2026-12-05) is lifted, in the user's words the same
  day: "Astro is no longer using Ally, you can take a few agents and work there".
- The Ally stays in Desktop mode and awake (the user, 2026-12-06: "Ally went to sleep probably,
  switch it to Desktop and make it not sleep"): powerdevil never auto-suspends, and the user unit
  `no-sleep.service` holds a logind sleep/idle/lid inhibitor. Leave both in place; if it is ever back
  in game mode, `steamos-session-select plasma` returns it.
- The Ally (same Fedora and glibc) takes runs and builds whenever it answers
  (`ssh -o ConnectTimeout=5 ally true`); its system is read-only, so tools go in podman or a
  distrobox in the home folder. The user, 2026-12-06: "Build on ally please, install whatever
  needed". There is one container there, `my-distrobox`, on the same Fedora release as this machine,
  shared by every agent; an agent that needs a package installs it there and never creates another
  container (the user, 2026-12-06: "There should be only one container on Ally / Settle on a
  container among agents / And delete the other"; "I said just one container, look, make one container among
  yourselves (you, zelda, paint) and work on it"). A second container is never built beside it, not even to swap in:
  it is changed in place. While it is being changed, agents do static work (reading, RE, writing code) and build
  once it is back (the user, 2026-12-06: "Keep doing static work on the games while container is being built"). Agents working there take no lock files; the projects
  on it agree their share by message (the user, 2026-12-06: "Look, you, painted-wall and psx are
  working on Ally right now, coordinate among yourselves, delete the stupid locks"). No job
  waits behind another: no per-project job caps or queues (the user, 2026-12-06: "I don't want you to
  queue your builds behind one another, that's why I asked you to remove the lock"); builds at most
  `-j6`; no waiting on or gating by free memory on the Ally: the OS manages it there (the user,
  2026-12-06: "You don't need to wait for memory imo", "Let the OS manage the memory", "I mean that is
  only for Ally because you are working on this machine so a crashed Ally can't stop you, it can only stop
  your runs or builds"). This machine runs the agent sessions themselves, so here memory still decides
  how much to build or run at once; never touch another
  project's processes; ask the others by message before a whole-machine step. A project's checkout and build trees live in `~/agents/<project>/` there. Game files live
  in `~/ROM/<System>/` there, laid out like `/mnt/Boy/ROM/<System>/` here: use them, add missing
  ones from here under the same name, and leave them. Runs there use hidden windows only, and may
  close the user's apps there to free RAM, never the desktop session.
- The Ally's disk is ours to clear (the user, 2026-12-06: "Anyway no one really uses Ally so you can
  delete stuff off of it and most games installed there are also installed here"). Delete games and
  data there that this machine also holds; ask before deleting one it does not. Another session's
  checkout and build trees in `~/agents/` stay theirs.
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

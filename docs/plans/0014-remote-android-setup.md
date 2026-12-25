---
id: 0014
title: Set a game up on Android from the computer
status: in-progress
created: 2026-12-25
---

# Set a game up on Android from the computer

Owner: the ffa agent for the shared part, then each port's agent.

**Request (user, 2026-12-25, for every port):** agents have to be able to set a game up on the phone from the computer, game
files included, with nobody touching its screen.

**Design:** a tool installs the APK and pushes the game file over adb into the app's own shared folder,
`/sdcard/Android/data/<package>/files/`, under one fixed name. An app that has no game yet looks there at its start, checks
the file with the setup screen's own rules, takes it over and deletes the pushed one, so its absence shows the computer that
it was taken. A refused file stays and the setup screen says why. No new permission; players see nothing of it. Large games
are moved or read in place rather than held twice.

**Steps**
1. Done 2026-12-25. ffa: prove it on a fresh install on the tablet.
2. Done 2026-12-25 (`shared/android-port`, `docs/remote-setup.md`; `shared/setup-ui` needed no change). The C++ header has run
   on a computer only: the first C++ port to take it up checks it on a device. Move the tool and the app's side into `shared/android-port` (and `shared/setup-ui` where the setup screen owns the
   rules); a port gives only its package, file names and check. Describe it in the `android` and `first-run-setup` skills.
3. Take it up with each port's next Android build: X-Men Legends II, Zelda 3D, Borderlands 2, LF2 and Benefactor where
   game files are needed.
   - FFA: done (0.1.0).
   - X-Men Legends II: done (45f2ff44, ships in v0.5.28). `take()` renamed its whole 2.2 GB game folder on the tablet; a
     wrong file was refused with its reason.
   - Zelda 3D: set up on the tablet with the tool, with dumps of 512 MB and 1 GB, a wrong file refused. It still wants one
     press after taking the file.

Later on 2026-12-25: Zelda 3D goes on with its own set-up without a press (its plan 0130), and Borderlands 2 was set up on a fresh
install on the tablet (2cc3563, 5.8 GB). LF2 and Benefactor are left, where they need game files.

**Done when** each of those ports was set up on a fresh install by its tool alone.

**Also check in each SDL port:** a resizable window without `SDL_HINT_ORIENTATIONS` lets SDL ask Android for any
orientation, over the manifest's landscape (seen in ffa on the phone). X-Men Legends II sets the hint.

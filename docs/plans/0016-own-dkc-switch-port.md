---
id: 0016
title: An own port of Donkey Kong Country Returns HD and Tropical Freeze
status: planned
created: 2026-12-27
---

# Own port of the two Switch Donkey Kong Country games

## Request

The user, 2026-12-27, Fedora: wants a port of their own in place of Country-Box, whether as a fork of it or not. A bare
recompile with a generic settings menu on Start+Select is not enough, and Country-Box's advanced settings are another
port's defaults, mostly the options an emulator has. The port's menus belong in the game: made from the game's own, or
reached from them, as when the game's Options opens the port's options.

An infinite lives cheat was asked after the same day; Country-Box has none.

## Known

- Country-Box (MIT) is forked at `SomeoneIsWorking/Country-Box`. Its runtime and `MP4_*` settings come from the Metroid
  Prime 4 recompilation it started from (its `docs/CREDITS.md`).
- `core/runtime/dkcr_options.c` and `dktf_options.c` add a PC OPTIONS entry to each game's own Options screen, off
  unless `CB_NATIVE_OPTIONS=1`. Not seen running here.
- It has test switches for invincibility only; the one for Returns HD may have no effect (`dkcr_tools.c`).
- Country-Box stays installed meanwhile (the user, the same day).

## Open

- Fork or fresh start: compare what the fork's runtime gives with what the shared framework would, before any code.
- Which settings suit these two games; the inherited list is not the starting point.

## Progress

- 2026-12-27: recorded, not started.

---
name: slant-stage
description: The Slant Stage title selector - a port or multi-game app's games side by side, split by slanted seams, each a still picture from the player's own files or its title screen running live; the selected one is wider and in colour, the others grey; picking slides the seams off and boots the picked game. Use when building or changing a title or game selector that chooses between the games (or editions) a product can run.
---

# Slant Stage

The title selector for any product that runs more than one game. The user named it (2026-11-17) and
changed it to still pictures (2026-11-24). On 2026-12-22 they let each game show what suits it: a still where it has a
painted title picture, its title screen running where that is a scene.

## The format

- Every game that is set up has a panel, side by side across the window, split by slanted seams.
  The selected panel is the wider one (about 64% of the width); the others share the rest.
- A panel shows the game's own art (its title illustration or wordmark), read from the player's own
  disc or files with the game's own codec and drawn the way its title screen draws it. No game art is
  committed. A game with neither art nor a scene is a plain tile.
- Art is drawn at a whole-pixel scale: full pictures share the smallest at which each covers a selected
  panel, wordmarks the largest at which each fits the window's height and the selected panel's clear width.
  A scene covers its panel at any scale. The selected panel is in colour, the others greyscale. Selection
  changes widths and colour, never a scale.
- Every panel appears at once, never one after another (Live title screens, below).
- A game whose files are missing has no panel, and the band names it.
- Left and right (pad, keys) or a click move the selection round the ring; the seams ease across.
- A, Start or a click on the selected panel picks it: the seams ease out past the window's sides, then
  the game boots. Returning from the game ends its session and shows the selector again on that game.
- A dark band along the bottom holds each game's title (bright for the selected one) and the hint line
  for the last device used. The options and setup screens open over it as they would anywhere else.
- One game in the library: no selector.

## Live title screens

For a game whose title screen is a scene and not a painting (Spyro, Crash); one with a painted picture keeps its still.

- The game itself runs from the player's files, behind its picture, by the shortest way to its title: unpaced,
  undrawn and silent, every logo and hold ended as a press ends it. No saved machine state.
- It is shown once the scene has settled (the logo landed, the camera stopped), without its "press start". Left alone it
  goes on into its own attract demo.
- The settled picture is kept in the player's user data, never in the repo or a package. The next time it stands in
  the panel from the first frame, and the scene takes over from it without a jump. The very first time, the
  scenes' pictures wait for each other and come together.
- Only the selected scene runs on and is heard, with no player input and a memory card of its own; the others wait where
  they were. A pick ends every scene and boots the game from the start.

## What the host must provide

1. **Art from the player's files.** Each game names where its art lives (recorded in its decomp) and
   decodes it there; the host draws the result. The decode runs once per selector start.
2. **The window stays the host's.** The selector draws with the menu's existing renderer, canvas, font
   and hint line, never a second implementation inside a game's overlay. The window and device outlive
   every game session.
3. **One played session.** A pick creates the game's session; a return destroys it. A panel's scene is a session
   that hands its presents to the selector and ends before the picked game boots.

## Proof

- Logs: `picker: on <title>` on each selection, `picker: picking <title>` on each pick; input tests
  wait on these lines.
- Frames at the player's resolution: every panel filled, after a move (widths and colour
  changed, scales not), partway through the pick's slide, the picked game booted, and the selector again
  after a return. Two runs give the same stills.
- With live scenes: a first opening with no kept pictures, a second one with every panel there on its first frame, and the
  change from kept picture to running scene without a jump.

## Reference implementation

`psxport`: `runtime/psx/host/picker_*`, `panel_art.*`, `runtime/psx/present/art_scene.*`, and each title's
`GameRuntime::panelArt` (psx-tomba `game/core/assets/title_art.cpp`, psx-spyro `game/core/wad_wordmark.cpp`). Live scenes: `picker_panels.*` and
`GameRuntime::panelScene`, `panelSceneShowing`, `panelSceneButtons`; psxport `docs/title-host.md` and plan 0253.
The design record is psxport `docs/plans/static-title-picker.md`. Zelda 3D (`3ds/z3d-mods`) does not use
this format: the user gave it a picker of its own on 2026-12-22, a 3D item from the player's files for each
game, the selected one turning in colour, the other still and grey. It applies to that app only.

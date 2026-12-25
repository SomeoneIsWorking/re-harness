---
name: first-run-setup
description: Add a no-terminal first-run picker for the player's own ROM, disc image or install using the shared setup-ui module. Use when a port, AppImage or APK needs game files, or to replace a message-box, zenity or argv-only path.
---

# First-run setup: asking a player for their game files

A packaged port must not require a terminal to find its game files. The screen that asks is
`shared/setup-ui`: RmlUi markup drawn inside the port's own SDL3 window, density-independent, with
a short-viewport layout for a handset. It is a consumed checkout, never vendored.

**`shared/setup-ui/README.md` is the authority.** Read its "Adopting this in a port" section before
writing code; this page exists so you know that module is there and what it decides for you.

## What the shared module owns, and what you keep

The module owns presentation, layout, staged-selection state, the requests the player makes, and the system's own
file and folder window. You own your title's identity and validation, where an accepted selection is
persisted, and the decision to start. Environment variables and argv remain maintainer overrides,
never player prerequisites.

Do not put title identity, ROM hashes, extension lists or wording about your game into the
shared module. Do not grow a second setup screen in your port because the shared
one is missing something — extend it there and land it before the consumer that needs it.

## Two decisions, before any code

1. **Named set, or one selection you judge?** A port needing specific nameable files (several disk
   images, a ROM plus a BIOS) lists them and may accept one ZIP. A port where any one of several
   differently named things means "the game" — a `.gb`, a `.zip` of it, an installer, a folder —
   uses a single `FileSpec` with an empty `name` and decides in its Validator. Most emulator/ROM
   ports are the second shape. Never identify a ROM by its extension in the config.
2. **`Placement::Stage` or `Placement::Adopt`?** Stage copies into private storage — right for a
   self-contained file the port wants its own copy of. Adopt hands over the player's location
   untouched — required when the selection is a directory or a file whose neighbours are part of
   the install, and right when your own resolver already extracts into user data.

## Choosing a file or a folder

A port asks through `View::choose` (one file, several files or a folder; README "Choosing a file or a folder"): it opens
the system's own window, also with a controller (the user, 2026-12-25), and where the system has none it shows a list on
the setup screen that a gamepad alone can work. A port has no chooser of its own beside it, and shows a reason of its own
with `Session::refuse(reason)`. An Android port keeps
its own picker, since an app may not list the player's folders there.
Test runs set `SDL_FILE_DIALOG_DRIVER=none`, or a window opens on the user's desktop.

## Read the game file in place

A desktop port reads its data from the player's own ROM or disc image where it is, and never extracts a second copy of it
to disk (the user, 2026-12-24). Setup keeps only what it makes itself (translated code, an index, changed files) and
removes its temporary files when it ends. A missing or moved file brings the setup screen back, asking where it is.
Self-contained small files may still be staged, as may files on platforms whose picker gives no lasting access.

## Tell the player which files are accepted

Every port lists the CRC32 of each game file it accepts, with the file's edition or region, so a player can
check a copy before trying it (the user, 2026-12-22). The list appears in the README and on the setup screen
and matches `recomplauncher.json`; all three come from the title's one identity table, never typed twice. Where
the port judges by content and takes several container formats, name what the CRC is of (the raw disk, the
unpacked ROM).

## Android: files handed over from the computer

Before an Android port shows this screen it looks for files an agent left over adb (`shared/android-port`,
`docs/remote-setup.md`; in C++ `android_port/handed_files.h`), checks them with the screen's own rules and takes them. A refusal
shows on this screen and goes back to the computer. A large game is renamed within the app's shared-storage folder and read
there, so it is held once.

## Worked examples, in this workspace

- **LF2** (`pc/lf2/runtime/ui/setup_screen.cpp`, `setup_screen_policy.cpp`, and
  `runtime/platform/game_picker.c`) — one judged location, adopted; installer/ZIP/executable/tree
  all resolve through the port's own resolver. The closest model for a single-ROM port.
- **Benefactor** (`benefactor/src/platform/setup_flow.cpp`) — three named disk images, staged, with
  desktop and Android SAF pickers.

Split policy (what you ask for, how you judge it) from the loop (SDL and RmlUi) as LF2 does.

## Check it

Look at a `setup-ui/tools/frame_png.py` capture (`ViewOptions::offscreen`) at 780x360 dp and at a
desktop window; the confirm button and footer must be on screen.

## Build wiring traps

- A title that already links RmlUi must add this module **after** RmlUi and SDL3; the build reuses
  an existing `RmlUi::RmlUi` target rather than configuring a second copy of the same tree.
- If the module fails to compile against the RmlUi your port pins, fix the module to use API every
  pinned version has. Bumping a consumer's RmlUi to adopt a setup screen is the wrong direction.
- Land the shared change and bump the consumer's pin before building the consumer; a local
  uncommitted shared tree passes here and fails for every build of the pin.

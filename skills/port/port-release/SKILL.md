---
name: port-release
description: Port-only release rules on top of `release` and `android` — real-title data kept out of CI and packages, runtime checks for JIT hosts, accepting the player's ROM/EXE in packaged builds, the shared native Android layer, ARM64 qualification. Use when shipping or doing Android work on a game port.
---

# Releasing a port

The general rules are in the `release` and `android` skills; this adds what a port needs.

## CI

- Jobs run runtime checks (JIT, executable memory, icache, ABI, invalidation, install) on the
  matching host. Linux uses Clang, macOS AppleClang, Windows a documented MSVC/clang-cl setup.
- Real-title conformance stays local. Game files and derived caches never enter CI, secrets,
  caches, commits or packages; release packages are asset-free.

## A player's start

A start that asks for nothing opens the window, wherever and by whatever it was launched. A hidden or tool run happens only
when the caller asks for it by name; it is never what the port falls back to when it does not recognise its package. What is
missing is told on the screen, with a non-zero exit code (the user, 2026-12-28; psxport plan 0313, not built yet).

## Game files in packaged builds

Packaged builds use `first-run-setup`; Lucent owns ZIP mechanics, the port owns identity. A ZIP must
contain exactly one identity match, and the previous valid selection is kept on failure.

## Android

- Platform mechanics live in `shared/android-port`: Activity/SAF adapters, persisted grants, private
  staging, contact/inset handoff, pinned Gradle/AGP/NDK/JDK, the native dependency prefix, SDL
  runtime staging, APK signing/inspection, emulator policy. Titles own package identity, install
  validation, native entry, JNI bridge, touch layout and art, orientation, performance evidence.
- Minimum API 21 unless a runtime dependency needs more; guard newer calls; prefixes per API and ABI.
- ARM64 means both Apple Silicon macOS and Android arm64-v8a, each with a real AArch64 backend
  qualified separately (executable memory, icache, ABI, signals, packaging, gameplay).

## RecompLauncher

RecompLauncher installs a port straight from its GitHub releases. Its guide is the owner of the format; read it
whole before writing the file: `docs/ADD-SUPPORT.md`, `docs/DEVELOPERS.md` and `docs/SETUP-INPUTS.md` in
`elripalda/RecompLauncher`, with the schema beside them. What a port needs:

- One tracked `recomplauncher.json` at the top of the repository, valid against the schema, which packaging puts in
  every release download: beside the program at the top of each zip, and at the AppDir root of the AppImage.
  RecompLauncher reads only the one in the download; Quiver Launcher reads the repository's, and finds it only at
  the top of the default branch (`GET api.quiverlauncher.com/api/v1/apps/<slug>/setup-file` shows what it has).
- `start` and the player's copy as a required input with a `check` (`ids`: the disc's serial, or `dumps` with
  verified values). An all-optional list of copies does not count as Easy Setup: a collection lists its games in
  `games`, each naming its own `inputs`, `args` and `saves`.
- `start.program` lists the AppImage's file name and, after it, `AppRun`. The launcher needs only the first; the
  site's own check of a release rejects a file without the second (2026-12-23).
- The Mac zip has folder entries (`Name.app/`), or the launcher's check does not find the app in it.
- Under the launcher everything the port writes goes to `RECOMPLAUNCHER_DATA`, and `saves` names it. `APPIMAGE` is
  never set there: the AppImage runs unpacked from its `AppRun`, so test it that way.
  A game with no saves in that folder starts from a copy of the player's existing ones, older save folders
  included, and leaves the originals alone.
- With `RECOMPLAUNCHER=1` the port never checks for updates or replaces itself.
- A port that starts other programs passes no `RECOMPLAUNCHER*` variable on to them.
- `RECOMPLAUNCHER_MODE=bigpicture` starts full screen, and `RECOMPLAUNCHER_PAD` picks the first button pictures.
- `settings` lists the port's main options from its settings file; ids and `saves` entries keep their order for good.
- File names say system and processor, and a zip holds only what the player runs.

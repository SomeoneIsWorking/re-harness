---
name: release
description: Ship any product — a game port or an original game — through hosted CI, release packages, GitHub Releases, the Pages entry, signing, and the saves and settings location. Use when setting up CI, packaging, publishing a release or Pages entry, or handling signing keys. Ports also follow `port-release`; Android work also follows `android`.
---

# Releasing a product

## CI

- Hosted workflows start only by hand (`workflow_dispatch`) or from a release tag (`push: tags`);
  none runs on a branch push, pull request or schedule, except the Pages site's deploy. Third-party
  copies that carry upstream workflows have Actions disabled on the repository instead.
- A release is built either by hosted CI, started that way, or locally by the project's release tool; `project-state.md` names which.
  Either way it covers every applicable shipping platform (Linux, Windows, macOS, Android), or
  `project-state.md` says why one is inapplicable, and it configures, builds, lints, tests and
  packages through the project's own tooling owners. A project that releases locally keeps no
  workflows.
- Where each platform builds:
  - Linux and Windows on our own Linux machines (Fedora, or the second machine when Fedora is
    loaded and the global instructions do not reserve it), never on hosted CI. Windows is cross-compiled with llvm-mingw (Clang for the MinGW
    target) and smoke-tested under Wine before it ships.
  - macOS on the Mac when it can be reached (a session there, or a queue its worker pulls), and on
    a hosted macOS runner only when it cannot.
- Workflows are deterministic and least-privileged: actions pinned by SHA, downloads checksummed,
  explicit timeouts and permissions, optional caches. No green placeholder jobs.

## Releases

- Every milestone publishes a GitHub Release with verified packages for every platform the product
  can run on: Windows `.exe`, macOS `.app` archive, Linux AppImage, Android `.apk`.
- The latest release follows `main`: the agent that lands a change a player would notice (a fix or a
  feature shown working) tags the next version in the same session, a patch for fixes and a minor
  for a milestone, and verifies the packages before reporting. A release behind `main`'s
  player-visible changes is a defect of the project (the user, 2026-12-10, via psxport: GitHub
  Releases are not being updated in any project, and it makes them sad; an outside player had
  downloaded psx-tekken-3 v0.1.1 from 11-15 and could not start it).
- A Linux AppImage meets the AppImage catalog's checks (appimage.github.io):
  - Built inside an Ubuntu 22.04 container, so it needs glibc 2.35 at most. SDL3 and other libraries
    22.04 lacks are built in the image from checksummed source tarballs. The packager reads every
    bundled ELF and refuses anything that needs a newer glibc.
  - Started with no arguments, it opens its window within 30 s. A missing game file means the
    first-run screen, never an exit or a terminal prompt.
  - The repository, the AppImage file name, the README title and the desktop entry's `Name=` all
    use the same product name. The entry passes `desktop-file-validate`, and an AppStream
    metainfo file ships with it.
  - It embeds update information (`gh-releases-zsync|OWNER|REPO|latest|<Name>-*-x86_64.AppImage.zsync`).
    The release publishes the `.zsync` next to the AppImage.
  - linuxdeploy runs with a pinned patchelf 0.19 or newer through `PATCHELF`. Older patchelf (the
    0.15 bundled with linuxdeploy, distribution packages) writes libraries that crash the loader.
  - The catalog finds the window with `xdotool` under `LANG=C.UTF-8`, and that search cannot match
    upstream SDL3's X11 `WM_NAME`, which it writes as `UTF8_STRING`. SDL comes from a
    `SomeoneIsWorking/SDL` fork branch carrying the ICCCM `WM_NAME` commit.
  - FreeType is on linuxdeploy's exclude list, so it is linked statically.
  - appimagetool writes the `.zsync` into its working directory, and only when `zsyncmake` is
    installed.
- WASM deploys only through `~/repo/pages/public/<slug>/`: import, run the Pages verifier, push,
  check the live URL. Every release refreshes its Pages entry (links, media, state snapshot).
- Saves and settings live in the OS user-data location (XDG, Application Support, app-data), never
  the checkout, AppImage mount, cwd or scratch; one shared resolver.
- Signing is agent-owned: find secrets with `gh secret list`, use them through CI, generate and
  upload missing keys (a test key for local builds, a stable shared key for published artifacts).
  Never print or commit key material; never rotate a published identity to pass a build.

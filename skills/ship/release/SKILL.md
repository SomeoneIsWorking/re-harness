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
- A C++ release built locally passes `tidy_cache.py release <repo> -p <build tree>` before its tag is made: clang-tidy
  with the static analyzer, which everyday checks leave out, over what changed since the last tag. The project's
  release tool calls it, so that no one has to remember it.
- Where each platform builds:
  - Linux and Windows on the user's own Linux machines (the user-records devices file names them), or on
    hosted runners when those machines are overloaded (next point). Windows is cross-compiled with
    llvm-mingw (Clang for the MinGW target) and tried under Wine only as "Trying a platform's package" says.
  - macOS on the user's Mac when it can be reached (a session there, or a queue its worker pulls), and on
    a hosted macOS runner only when it cannot.
- Hosted runners take a build when the user's machines are overloaded or the queue is long (the user, 2026-12-24).
  Standard runners are free without a minute limit for public repositories, 20 jobs at once over the whole account, 5 of
  them macOS; a private repository spends paid minutes, so its builds stay local.
  - Fit for it: release packages, a clean build for another platform, long checks that need no game. A small rebuild
    stays local, where the tree is warm.
  - The job starts by hand (`gh workflow run`), builds a pushed commit through the project's own build tool, and keeps
    ccache and dependencies in the Actions cache (10 GB per repository).
  - Android builds there on a Linux runner and comes back unsigned: the package is signed on this PC, where the keys
    stay, before it is installed, released or uploaded to Play.
  - Never there: game files, BIOS files, keys, signing, installed copies, and any run that needs the game. Logs and
    artifacts of a public repository are public.
- Nobody waits for CI (the user, 2026-12-28). Start the run, then go on with other work or end the turn. One background
  command may watch it and speak up once, when everything has ended; an agent never asks for the state again and again,
  sleeps on it in the foreground or reads logs of a run that passed. A failure is read once, from the failed step's log
  only, and fixed before the next start; the same commit is not started again in the hope that it passes.
  Work that does not depend on the result lands meanwhile, and what follows a build (publishing) is put in that background
  command when the user has agreed to it.
- Workflows are deterministic and least-privileged: actions pinned by SHA, downloads checksummed,
  explicit timeouts and permissions, optional caches. No green placeholder jobs.

## Releases

**Trying a platform's package** (the user, 2026-12-28): a platform's package is run (Windows under Wine, a Mac, a phone) for the
product's first release there, and after that only when something that platform alone uses changed since the last release: its
own code, its toolchain or library versions, packaging, file paths, window, input, sound or graphics start-up, or when players
report a problem there alone. The same holds for the release files on GitHub (the user, 2026-12-30): with nothing changed for a package type
or a platform, neither the built package nor the downloaded one is run or checked again, on any platform, Linux included,
and a player's report is reproduced in the build tree. Read `git log <last tag>..` over the product and its shared code to decide, and say in one line which it
was. When a Windows run is due, a hosted Windows runner may do it (building, starting, the first-run screen, self-tests); game
files never go there, so a run that needs them stays under Wine here. A change to the game, its menus, texts or pictures needs no such run: it is looked at once, on Linux. A release tool that
always does the run is changed to ask when that project next releases.

**A release starts for a player** (the user, 2026-12-31: never release something that does not work; fix forward). Before
publishing, the package of one platform that changed is started the way a player starts it and looked at in play: files chosen in the
product, no test variable or argument that names them, once without settings and once with those of the last release. Test
variables change what a player sees: Sparks 0.6.6 had one settings card fewer in every test, and stopped at the start for players.

- Every milestone publishes a GitHub Release with verified packages for every platform the product
  can run on: Windows `.exe`, macOS `.app` archive, Linux AppImage, Android `.apk`.
- A Windows program's manifest sets `activeCodePage` to UTF-8; without it a game cannot open its folder when
  the user's name has an accent. target-platform's `target_platform_utf8_manifest(<target>)` adds it (its
  README, UTF-8 file names), and `cpp-build` does by itself. For a product's first Windows release, the package itself (not
  a build tree) starts under Wine with the real game files, reaches play and draws it, as a user named
  `Łukasz` from a folder named with the same letter (`é` is in the Western code page and can pass with the
  fault present). A setup screen or an open window proves nothing about the game.
- A macOS app loads nothing from outside itself: packaging fails when `otool -L` on any file in it names a path other
  than `/usr/lib`, `/System` or the bundle (a Homebrew library is on the build Mac and not on the player's). It also
  fails when a file is built for a newer macOS (`vtool -show-build`, `minos`) than `LSMinimumSystemVersion` and the
  README state.
- Only programs and libraries lie in a macOS app's `Contents/MacOS` and `Contents/Frameworks`; everything else goes to
  `Contents/Resources`. codesign keeps any other file's signature in extended attributes, which unpacking without
  `ditto` loses, so the updated app does not verify (LF2 v0.7.0's update failed this way, for one text file). The
  build on the Mac runs self-update's `tools/mac_package.py ZIP` on the finished ZIP: it refuses such a file, unpacks
  with plain `unzip` and runs `codesign --verify --deep --strict`. `release_signing.py sign` refuses such a file too.
- An AppImage with the updater exports none of OpenSSL's or LibreSSL's names without a version: the system's libcurl
  runs into them and the program crashes at the first secure request (Zelda3D: Revamped, from its Azahar library).
  Hide them or give them a version of their own. `release_signing.py sign` refuses such a package, and self-update's
  `tools/linux_package.py FILE` tells at build time. Try one check against the real GitHub too: plain http hides this.
- The user gets no GitHub notice for a release of their own (the user, 2026-12-23), so a release is never created or
  published by the workflow's token (`github-actions[bot]`, which notifies every watcher). The agent creates it as the
  user, as a draft, before it pushes the tag: `gh release create <tag> --draft --title ... --notes-file ...`; the workflow only
  uploads its files to it and fails when there is none; the agent publishes with `gh release edit <tag> --draft=false`
  once every file is there. The repository stays watched, for its issues and pull requests.
- A product that updates itself (the shared `self-update` module, `~/repo/shared/self-update`) gets one more step
  between the upload to the draft and `--draft=false`, on this PC and never in the workflow:
  - The workflow's publish job attests the packages before it uploads them (`actions/attest-build-provenance`,
    pinned by SHA, with `id-token: write` and `attestations: write`).
  - The release check downloads the draft's packages, plays them where "Trying a platform's package" says so, then runs `tools/release_signing.py sign` from
    self-update. It refuses a package that GitHub does not attest as built by that workflow from the tag's commit,
    and writes `self-update.json` and `self-update.json.minisig`. Both go up to the draft before it is published; a
    published release without them updates nobody.
  - Packages built on this PC (the PS1 ports' Linux and Windows files) are vouched for by their build instead, chosen
    per file and never because an attestation failed: `release_signing.py build --tree REPO --output FILE -- COMMAND`
    runs the packaging command from clean checkouts and records the file; tag that commit; `sign --built-here
    PLATFORM=FILE` before anything is uploaded; upload to the draft; publish only when `compare` exits 0. A file
    downloaded from GitHub is never signed this way. Hosted and local files may be in one release.
  - Built on another of the user's Linux computers, a file comes here with `release_signing.py fetch COMPUTER FILE
    FOLDER`, which also takes the record its build left there; `sign --checkout REPO` then reads the tag in the
    repository here. A Mac, which this PC cannot reach, sends its package instead: `state FILE --ssh-key KEY` there signs
    the record with the Mac's key for build records, and `receive mac FILE` here takes the package when that signature
    fits `~/.config/port-signing/mac.builder`. The key signs nothing else, stays on the Mac and is in no
    authorized_keys. The record names folders of the Mac, so it is never published. Neither the signed list nor any public text says which computer it was.
  - A release tool that does all this: Benefactor's `tools/release.py` and `tools/release_build.py`. It commits the
    version, clones that commit with the shared code at its pins, builds in the clone (`--builder`, `--through` for
    another computer), plays exactly those files, and only then pushes and tags; a failure takes the commit back.
    Compile with `-fmacro-prefix-map=<source>/=`, or the program names the user's folder in its messages.
  - A package that comes after publishing (a Mac file) is signed with `sign --apart`: upload its own list and signature
    first and the package last, then `compare` again. The first list is never replaced. self-update's plan 0001 has the
    steps and what they do not protect against.
  - The updater looks for one exact file name, so a self-updating package's name never holds the version.
  - The working private key stays in `~/.config/port-signing/` on this PC, the spare one on the user's Mac. Neither is
    copied, put in GitHub's secrets or printed. Every product carries both public keys and accepts either.
  - After publishing, the previous release's own packages update themselves to the new one from the real page, on Linux
    and under Wine, only when the updater, signing or package names changed since the last release.
  - `tools/local_release.py` in self-update makes test keys and serves packages as GitHub would, to try an update
    before any release. Benefactor's `tools/release.py` (`sign`, `update_the_previous`) and `tools/update_check.py`
    (the update driven through the game's own menu) are the example to follow.
  - A check against the public release runs self-update's `tools/github_limit.py` first: GitHub answers 60 requests an
    hour from one network without an account, shared by every agent here, and the tool waits for more.
  - A build for a store (Google Play) carries no updater.
- For a macOS app that is not notarized, the README and release notes give the first start as System Settings >
  Privacy & Security > Open Anyway; right-click > Open no longer gets past the block since macOS 15.
- A Wine prefix is always made and used with `HOME` set to a folder of the test's own. With the real `HOME`, Wine
  links the prefix's Downloads, Documents, Desktop, Music, Pictures, Videos and Templates to the user's real folders, and a
  test's cleanup deletes the user's files. An existing prefix is checked with `find <prefix>/drive_c/users -type l`;
  replace any link there with a plain folder.
- The latest release follows `main`: the agent that lands a change a player would notice (a fix or a
  feature shown working) tags the next version in the same session, a patch for fixes and a minor
  for a milestone, starts one package once, and tells the user what to try. A release behind `main`'s
  player-visible changes is a defect of the project (2026-12-10: an outside player downloaded a
  month-old release and could not start it).
- Private repos publish no GitHub Releases and tag none: only public repos release. A private
  product reaches the user's devices as a local build installed over the existing copy (`machines`),
  and a store track (Play) is its own channel.
- A Linux AppImage meets the AppImage catalog's checks (appimage.github.io):
  - Builds share one build image per OS (the user's call, 2026-12-19): every Ubuntu 22.04 AppImage
    build uses the same image, every Fedora build another, never a per-project copy. A project
    pins it like any shared repo, and anything only one project needs goes into the shared image
    rather than a fork of it, so one build of it serves every project on that OS.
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

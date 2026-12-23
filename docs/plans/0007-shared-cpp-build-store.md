---
id: 0007
title: Shared C++ build tool and library store
status: in-progress
created: 2026-12-22
---

# Shared C++ build tool and library store

## Request

The user, 2026-12-22 (desktop), finds C++ builds slow and large because the same code is compiled again
for every project and nothing is shared. Skipping the shared cache has to be impossible. The user is
open to custom build tooling under which projects using the same libraries share them and a separate
build costs little more disk than its own binaries, and dislikes CMake.

Later the same day (desktop) the user added dependency management to the scope: naming, fetching and updating
a library should be as easy as it is in dotnet, which CMake does not offer.

The same day (desktop) the user said building in containers is not something they like: they came to it only because it
was a way to get build dependencies without sudo.

## Measured on 2026-12-22

207 CMake trees below `~/repo` hold 35 GB: 13 GB objects, 9 GB static libraries, 4 GB linked binaries,
9 GB other. ccache sat at its 8 GB limit with 56% of lookups missing. Android, Windows, openSU and
container builds named their compiler directly and skipped it.

## Design

1. **Every compile is cached.** `tools/build_cache.py` makes ccache the launcher for any compiler and
   refuses commits from a repo with an uncached tree. The shared Ubuntu build image does the same.
2. **One library store outside the repos.** Lucent, psxport, the other frameworks and third-party
   libraries are built once per source revision, toolchain, target and flags. The key is a hash of
   those inputs, an entry never changes after it is written, and unused entries are removed.
3. **A small build tool for the projects' own code.** A project describes its sources and the libraries
   it uses without CMake. The tool finds or builds the store entries, generates Ninja files and links.
   CMake runs only inside the store, for third-party libraries whose build needs it.
4. **No way around it.** A project cannot compile a store library into its own tree; the tool refuses it.

5. **Dependencies are declared, locked and restored by the tool.** What dotnet does with `PackageReference`,
   a lock file and `restore`:
   - `build.toml` names each direct dependency with its source (a git repository or a release archive) and
     version. A library's own `build.toml` names what it needs, so a project never lists those.
   - `build.lock` holds the exact revision or checksum of each dependency its `build.toml` names and is committed;
     the rest of the graph follows from the libraries' own locks. A build restores what is missing by itself and
     fails when a lock and its `build.toml` disagree.
   - Sources are fetched once into the store by revision and shared by every project, in place of submodules.
   - `add`, `remove`, `update` and `list` edit and show them; `list` prints who asked for each library.
   - One version of a library per build. Two different requests are refused with both requesters named, until
     the project itself picks one.
   - A local checkout can stand in for a dependency, as a project reference does, so a framework is edited live.
   - A library without a `build.toml` (SDL, RmlUi) gets a recipe kept once for every project.

6. **No container and no root for a build's dependencies.** The store provides what a build needs as plain files: a
   pinned Clang, and for Linux releases a pinned sysroot (the headers and libraries of Ubuntu 22.04, unpacked from its
   packages), as it does llvm-mingw for Windows and the NDK for Android. A release built against the sysroot keeps the
   glibc 2.35 floor that the container is there for now. The Clang is llvm-mingw's, already pinned for Windows, with
   libc++ built from the same LLVM's sources; the packages come from a dated snapshot of Ubuntu's archive (48 MB). Containers stay only where a project has not moved.

## Open points

- Whether the shared recipes (now `tools/cppbuild/recipes`) replace target-platform's `libraries.json`.
- The tool runs on Linux hosts only. Players build from source on Windows and macOS too, and releases build on a Mac,
  so a project keeps its CMake files, and two lists of sources, until the tool runs there.
- Precompiled headers are reused within one tree only, and ccache can return one that names a directory since removed.
  The store builds its CMake libraries without them (2026-12-22); projects' own CMake trees still use them.

## Pilot

One small PSX title, built for Linux, Windows and Android. It passes when:

- a second title on the same psxport revision and flags compiles no psxport, Lucent or third-party source;
- a second build tree of the title adds little more disk than its own binaries;
- an edit to the title's code compiles only the files it affects, and an edit to psxport reaches the title;
- the title runs as it did under CMake;
- a clone without submodules builds from `build.lock` alone, and moving one library is one command.

Build time and disk are measured on the CMake build first, for comparison. If the pilot fails one of
these, no other project moves.

## Steps

- [x] Compiles cached by default and checked at commit
- [x] Shared Ubuntu build image cached; psxport, lf2 and xmen2 pin it
- [x] A full AppImage build run through the cached image: Tekken 3 took 877 s with its libraries on two cores, and 33 s
  from a clean build tree afterwards (271 of 277 compiles from the cache)
- [x] `zelda3d-revamped`'s own build container cached (its 6365929; a clean rebuild went from 263 s to 7 s)
- [ ] The 85 older trees that skip the cache (2026-12-22) reconfigured or removed; `build_cache.py check` lists them
  - 29 are left: 25 below `psx/`, 2 in fumarole and 2 in remote-biometry. Each belongs to its repo's agent, which runs
    `build_cache.py adopt` when the tree is idle.
  - 14 of the adopted trees have only had their launcher set; their next build is the first to use it.
  - The containers of fumarole's linux-steamclient trees and of remote-biometry have no ccache and need it first.
- [x] Store key and layout, the build tool and its dependency commands (`docs/cpp-build.md`)
- [x] The pilot passed on all three platforms (results below)
- [x] The pilot's changes moved onto psxport 27388f23 and handed to its agent, 2026-12-22; both builds show the same fight
- [x] A product generates sources, as a title with its own menu needs
- [x] A project gets the tool from its own `uv.lock`, for fresh clones and hosted CI (`docs/cpp-build.md`, In a project):
  a fresh Tekken 3 clone at 7736b2c built in a clean container that had neither this repository nor psxport
- [x] The pilot's changes landed by psxport's agent: psxport 0f5a1b84, Tekken 3 7736b2c
- [x] psxport d7ea4039 and Tekken 3 ed09b1e pin the tool in their `uv.lock`; Tekken 3's agent builds on Linux use it
- [ ] psxport's other titles do too, and its launcher and release tools build with it
- [x] Linux builds against a pinned sysroot and Clang from the store, and a title's AppImage made without a container:
  Tekken 3 ed09b1e with `--platform linux-release`, 2026-12-22, packaged on Fedora with psxport's `appimage.py`
  - The first build took 484 s at -j2 (19 title files, 504 library compiles); newest glibc symbol 2.35; 6.8 MB
  - In a VS fight (`warp 1/4/7` with Start tapped through the intro) the AppImage and the Fedora build ran the same
    520,745,347 guest instructions, and two frames of the paused fight match in every pixel
  - Not yet run on another distribution
- [ ] psxport's Linux releases made this way in place of `appimage_container.py` (its agent)
- [x] ffmpeg, OpenSSL and SDL3_ttf for macOS in target-platform (9581b2a): LF2 builds, packages and passes its TLS test
  with them on a hosted Mac (macOS 13.3 and later), and its AppImage builds in the Ubuntu 22.04 image
- [x] Vulkan loader and liblzma for macOS in target-platform, for zelda3d-revamped's app; its hand-started `macos.yml`
  builds every macOS library on a hosted Mac and uses these two (the loader finds a device through MoltenVK)
- [ ] Remaining projects moved, their duplicate trees removed
  - target-platform has OpenSSL, xz, bzip2 and ffmpeg for Windows, built on request (zelda3d-revamped, lf2)
  - xmen2's `tools/windows_deps.py` and `dependency_archives.py` build their own SDL3, SDL3_image, FreeType, zlib,
    OpenSSL and ffmpeg; its Windows build should take them from target-platform (its agent)

## Pilot results

Tekken 3 with C-12 as the second title, psxport 2276475f, 2026-12-22, in clones below `scratch/store-pilot`. ccache
was off on both sides and `-j8` used. Other agents were building, so CPU time counts and wall time does not.

| Cold build | Compiles | CPU | Build tree |
|---|---|---|---|
| CMake, Tekken 3 Linux | 271 | 556 s | 55 MB |
| CMake, C-12 Linux | 281 | 576 s | 56 MB |
| CMake, Tekken 3 Windows | 271 | 957 s | 233 MB |
| Store empty, Tekken 3 Linux | 19 + 526 in libraries | 806 s | 14.2 MB, 13.1 MB of it the binary |
| Store filled, C-12 Linux | 29, no library | not measured | 14.8 MB |
| Store empty, Tekken 3 Windows | 19 + 526 in libraries | 1130 s | 62 MB, 57 MB of it the binary |

The CMake rows had their third-party libraries already built in psxport's own cache; the store built its own.
SDL, FreeType and the toolchains came ready from target-platform on both sides.

- Second title: no psxport, Lucent or third-party compile. Second tree of Tekken 3: 1.1 MB beside its binary.
- An edit to one title file compiles that file. An edit to one psxport file compiles it, relinks Tekken 3, and
  C-12's next build links the same result. A no-op build takes 0.8 s.
- A clone at another path without submodules restored its sources from `build.lock` and compiled no library, as the
  store already had the same content.
- Tekken 3 on Linux runs as the CMake build does: two presents and two frames of a warped fight are pixel-identical,
  and both runs retire the same 316,066,309 guest instructions. The Windows executable has not been run.
- psxport's CMake build and `cpp_build` make the product's catalog and build identity from the same template. After
  that change Tekken 3 from either build shows the same two fight frames.
- Under Wine a hidden window gets no surface, so the Windows executable is checked in a container with its own display
  (psxport `docs/windows.md`). Fedora's `wine-core` alone never finishes creating a profile: `wine-common` holds files
  its setup retries forever. With both, the CMake and the store executable show pixel-identical
  frames at present 100 and at the two frames of the warped fight. The CMake one was killed (status 137) after it had
  logged its exit; the cause is not known.
- Android builds through the store since android-port 826a2d2: Tekken 3 with 19 compiled files and 526 in libraries,
  then C-12 with 29 and no library, 19 MB per tree. The first library had no `SDL_main`, as nothing in a shared
  library's link asks for it; psxport's build.toml now does. Packaged as an APK, Tekken 3 ran on the BKY-W09
  tablet from its intro movie through character select into a stage 1 fight. psxport main did not compile for Android
  under CMake at the pilot's revision, so there is no CMake run to compare it with.
  target-platform pins android-port and names the revision in the prefix path since its afcf325; psxport has not
  moved to it yet. The store's keys also take the receipt android-port writes, which covers older pins.

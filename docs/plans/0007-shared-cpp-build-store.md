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

## Open points

- A framework being edited has no fixed revision: its dirty tree needs a working entry of its own.
- Titles that compile framework sources with their own defines need those defines moved into the key.
- Projects others build from a fresh clone, and hosted CI, need the tool provisioned by `bootstrap.py`.
- Precompiled headers are reused within one tree only. With `-Xclang -fno-pch-timestamp` a second tree
  hits as well (measured 2026-12-22); RmlUi and SDL are the libraries that use them.

## Pilot

One small PSX title, built for Linux, Windows and Android. It passes when:

- a second title on the same psxport revision and flags compiles no psxport, Lucent or third-party source;
- a second build tree of the title adds little more disk than its own binaries;
- an edit to the title's code compiles only the files it affects, and an edit to psxport reaches the title;
- the title runs as it did under CMake.

Build time and disk are measured on the CMake build first, for comparison. If the pilot fails one of
these, no other project moves.

## Steps

- [x] Compiles cached by default and checked at commit
- [x] Shared Ubuntu build image cached; psxport, lf2 and xmen2 pin it
- [ ] A full AppImage build run through the cached image
- [ ] `zelda3d-revamped`'s own build container cached
- [ ] The 85 older trees that skip the cache (2026-12-22) reconfigured or removed; `build_cache.py check` lists them
- [ ] Store key and layout, then the build tool, proven by the pilot
- [ ] Remaining projects moved, their duplicate trees removed

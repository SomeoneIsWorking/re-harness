---
id: 0011
title: Builds depend less on Python
status: in-progress
created: 2026-12-22
---

# Builds depend less on Python

## Request

The user, 2026-12-22 (desktop), floats making builds need less Python and moving that part to tooling of their own.
A maybe at first.

Later that day, looking at Tekken 3: its Python has no purpose the user can name, and it may not be needed at all. Asked whether to start with the part below that needs no
rewrite, the user left the decision to the agent, which starts it; the native executable waits for the order below.

## Where a build uses Python now

- `cpp_build` itself (plan 0007), and uv, which fetches Python and the tool.
- target-platform, which provisions compilers, sysroots and libraries.
- A project's `run.sh`, launcher, packaging and release tools.
- Generators a `build.toml` runs, such as those that embed menus and shaders.

## What Tekken 3's Python does

| Files | What for | Needed |
|---|---|---|
| `bootstrap.py`, `tools/run.py`, psxport's `launcher.py` | `./run.sh`: fetch psxport, check for packages, build, start the game | No: `cpp_build` fetches, checks and builds; starting the game is one more command |
| `tools/provision_executable.py` | Take the game's executable from the disc | No: the game reads the disc itself, as its AppImage and APK do without Python |
| `tools/ghidra_query.py`, three `tools/probe_*.py` | Reverse engineering and diagnosis | Not for building or playing |
| psxport's packaging and release tools | AppImage, Windows, macOS and Android packages | For releases only; could become part of the build tool |

So a title can lose all the Python between `./run.sh` and the game before anything is rewritten: `run.sh` calls the
build tool with a `run` command. Python then remains only as what the tool itself is written in.

## Design to weigh

One native executable takes over the first two and starts the third: a project then needs that file and nothing else
installed. Generators that embed files become a built-in of the build tool, since that is most of what they do.
Maintainer tools that no build runs can stay in Python.

It would not make builds faster: the time is in the compilers. What it gives is one download to start from, on every
host system, in place of uv, Python and a package.

## Order

The format of `build.toml` and the store is still changing under plan 0007. Rewriting the tool is cheapest once it also
runs on Windows and macOS hosts and more than one project family uses it.

## Steps

- [x] `cpp-build run` builds a product and starts it (`docs/cpp-build.md`)
- [x] Tekken 3's `run.sh` uses it on Linux; `provision_executable.py` is gone and the game reads the disc itself
  - psx-tekken-3 8659e6a, 2026-12-23. A fresh clone with no psxport beside it fetched and built in 148 s.
  - macOS still goes through Python, and so do the shortcuts and remote install that start `build/player`.
- [x] `build.toml` takes its sources from a file that CMake reads too (`docs/cpp-build.md`): psxport kept two lists, and a
  file missing from one broke its cpp-build link until bed4ef46
- [x] psxport's list and Tekken 3's are such files (psxport 1d1fc821), and Tekken 3's Windows program built by `cpp-build`
  plays a fight under Wine
- [ ] psxport's other titles get a `build.toml` with a source list and follow, each when its agent next works in it
- [ ] The build tool runs on Windows and macOS hosts, and the launcher's Python goes with the CMake files
- [ ] One native executable

## Open

- The language: C++ builds itself with its own tool but needs a first binary; Rust and Go cross-compile to all hosts.

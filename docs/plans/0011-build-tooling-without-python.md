---
id: 0011
title: Builds depend less on Python
status: planned
created: 2026-12-22
---

# Builds depend less on Python

## Request

The user, 2026-12-22 (desktop), floats making builds need less Python and moving that part to tooling of their own.
A maybe, so nothing is started.

## Where a build uses Python now

- `cpp_build` itself (plan 0007), and uv, which fetches Python and the tool.
- target-platform, which provisions compilers, sysroots and libraries.
- A project's `run.sh`, launcher, packaging and release tools.
- Generators a `build.toml` runs, such as those that embed menus and shaders.

## Design to weigh

One native executable takes over the first two and starts the third: a project then needs that file and nothing else
installed. Generators that embed files become a built-in of the build tool, since that is most of what they do.
Maintainer tools that no build runs can stay in Python.

It would not make builds faster: the time is in the compilers. What it gives is one download to start from, on every
host system, in place of uv, Python and a package.

## Order

The format of `build.toml` and the store is still changing under plan 0007. Rewriting the tool is cheapest once it also
runs on Windows and macOS hosts and more than one project family uses it.

## Open

- The language: C++ builds itself with its own tool but needs a first binary; Rust and Go cross-compile to all hosts.

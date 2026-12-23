# C++ builds: the shared library store

`tools/cpp_build.py` builds a project from its `build.toml`. Libraries are compiled once below the store
(`CPP_STORE_ROOT`, else `~/.cache/cpp-store`) and linked by every project; the project's own tree holds only its
objects and `bin/<product>`. `cpp_build.py --help` lists the commands. Plan: `docs/plans/0007-shared-cpp-build-store.md`.

| Module in `tools/cppbuild/` | Owns |
|---|---|
| `description.py` | the `build.toml` format, read for one platform |
| `dependencies.py` | `build.lock`, restoring sources, the graph of checkouts in a build |
| `manifest_edit.py` | `add` and `remove` in `[dependencies]` |
| `toolchain.py` | compiler, flags and target prefix of a platform and profile |
| `host.py` | the machine's own compiler, C library and flags, and refusing with the install command of what is missing |
| `identity.py` | content hashes, whether files are committed, tool versions |
| `store.py` | the store's directories, locks and collection |
| `libraries.py` | finding or building a library, and what using it adds |
| `product.py` | the project's own compile and link |
| `ninja.py` | `build.ninja` and `compile_commands.json`, running Ninja |
| `recipes/<dependency>/` | `build.toml` and `build.lock` of a dependency that has no `build.toml` of its own |

## build.toml

```toml
[dependencies]
lucent = { git = "https://github.com/SomeoneIsWorking/lucent.git", ref = "main" }
psxport = { git = "...", ref = "main", checkout = ["external/psxport"] }   # used live where it exists

[library.example]                 # what this checkout offers
inputs = ["include", "src"]       # everything its compiles read; part of its key
includes = ["include"]
sources = ["src/example.cpp"]
uses = ["lucent"]                 # public; private_uses is not passed on
[library.example.on.windows]      # added on one platform
link_libraries = ["-lws2_32"]

[product.game]
uses = ["example"]
includes = ["game"]
sources = ["game/main.cpp"]
```

The dataclasses in `description.py` list every field; an unknown one is refused. A library's `kind` is `native`
(default), `cmake` (a third-party build run inside the store) or `pinned` (from target-platform's prefix).
In paths and commands `{name}` is a dependency's checkout, `{out}` the generated directory,
`{option.name}` a value from `[options]` that the user of a dependency may set.

`"@<file>"` among `sources` stands for the paths in that file, one a line, `#` starting a comment. A project that also
builds with CMake keeps its list there, so both builds compile the same sources:

```cmake
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/sources.txt")
file(STRINGS sources.txt sources REGEX "^[^#]" ENCODING UTF-8)
list(TRANSFORM sources REPLACE "[ \t]*#.*$" "")
```

A library or a product runs a script that writes sources with a `generate` table: `command`, its `outputs` below
`{out}`, and its `inputs`, where a last part of `**` takes a whole folder. It lists the sources among them as
`{out}/<name>`; headers there are on the include path.

```toml
[[product.example.generate]]
command = ["python3", "{example}/tools/embed.py", "--dir", "menu", "--out", "{out}"]
outputs = ["menu.cpp", "menu.h"]
inputs = ["{example}/tools/embed.py", "menu/**"]
```

## In a project

A project gets the tool from its own locked Python environment, so a fresh clone and hosted CI need no other
checkout. `uv.lock` holds the revision; `uv lock --upgrade-package cpp-build` moves it.

```toml
[project]
dependencies = ["cpp-build"]
[tool.uv.sources]
cpp-build = { git = "https://github.com/SomeoneIsWorking/re-harness.git", subdirectory = "tools" }
```

`uv run --frozen cpp-build build` then builds it. The machine needs uv, git, Ninja, CMake and Clang with lld (or GCC);
a missing one is refused with the command that installs it. Work on the tool itself runs `tools/cpp_build.py`.

`CC` with `CXX`, `CFLAGS`, `CXXFLAGS` and `LDFLAGS` apply to Linux builds and are part of every key. The compiler and
C library are too, so a container may share the store with its host.

`cpp-build run` builds the project's product with the player profile in `build/run` and starts it in the project's
directory, with the variables of the product's `run_environment` set. `--built` starts the one already there, and
`--plan` prints the program, arguments, added environment and directory as JSON instead of starting it. A
project's `run.sh` is then `exec uv run --frozen cpp-build run -- "$@"`.

`--platform linux-release` builds with target-platform's pinned Clang against its Ubuntu 22.04 sysroot instead of this
machine's compiler and libraries: no container, no root, glibc 2.35 and newer.

A Windows program gets target-platform's UTF-8 manifest, so it can open a folder such as `C:\Users\Łukasz`; `--icon`
adds its icon.

## Rules it keeps

- **Key.** An entry's key covers the content of its inputs, its description and options, the compiler, target and
  flags, host package versions and the keys of the libraries it uses. Checkout locations are not in it, so two
  checkouts with the same content share an entry. Entries are read-only once published.
- **Inputs are complete.** After a compile, a file it read inside a checkout that no library lists is an error.
- **Uncommitted sources are not published.** They build incrementally in `work/`, one per checkout and
  configuration, and are linked from there; other projects using that checkout link the same result.
- **No private copies.** A project that lists a library's source, or a file outside itself, is refused.
- **One of each dependency.** Each `build.lock` pins its own `build.toml`'s dependencies. A checkout's own dependency
  replaces the one named by anything below it; two siblings that differ are refused until the project names it.
- **A lock that does not match is refused**, with the command that updates it.

A framework carries nothing of the product it is linked into: values that differ per product (its catalog, the
build's identity) go in a template the product compiles (`[[library.<name>.product]]`).

## Limits

- Linux hosts; Linux, Windows and Android arm64 targets.

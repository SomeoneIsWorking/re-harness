"""Finding or building the store's libraries, and what using one adds to a compile and a link."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from cppbuild import Refused, ninja
from cppbuild.description import CMake, Description, Native, Pinned
from cppbuild.identity import committed, digest, files_below, program_version

# Part of every key: raise it when the way entries are built changes.
FORMAT = 1


@dataclass
class Usage:
    """What a user of a library compiles and links with, its own public dependencies included."""

    includes: list[str] = field(default_factory=list)
    system_includes: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)

    def add(self, other: Usage) -> None:
        for name in ("includes", "system_includes", "defines"):
            own = getattr(self, name)
            own += [item for item in getattr(other, name) if item not in own]

    def flags(self) -> list[str]:
        return [*(f"-D{d}" for d in self.defines), *(f"-I{i}" for i in self.includes),
                *(argument for i in self.system_includes for argument in ("-isystem", i))]


@dataclass
class Built:
    name: str
    key: str
    usage: Usage
    # Archives and -l arguments, this library's before those it needs.
    link: list[str]
    link_options: list[str]
    # Whether everything in it came from committed sources, so what uses it may be published.
    settled: bool = True


def _merge(items, more) -> list:
    return [*items, *(item for item in more if item not in items)]


def _pkg_config(package: str, *arguments: str) -> str:
    done = subprocess.run(["pkg-config", *arguments, package], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Refused(f"pkg-config has no {package}; install its development package")
    return done.stdout.strip()


class Libraries:
    """The libraries of one build. Work directories in use stay locked until `close`."""

    def __init__(self, store, graph, toolchain, hashes, jobs: int):
        self._store = store
        self._graph = graph
        self._toolchain = toolchain
        self._hashes = hashes
        self._jobs = jobs
        self._built: dict[tuple[Path, str], Built | None] = {}
        self._held = ExitStack()
        # Source files of every library, which no project may compile itself.
        self.owned: dict[Path, str] = {}
        self.compiled: dict[str, int] = {}

    def close(self) -> None:
        self._held.close()

    def get(self, user: Description, name: str) -> Built:
        description, library = self._graph.library(user, name)
        identity = (description.root, name)
        if identity in self._built:
            if self._built[identity] is None:
                raise Refused(f"{description.file}: library {name} uses itself")
            return self._built[identity]
        self._built[identity] = None
        build = {Native: self._native, CMake: self._cmake, Pinned: self._pinned}[type(library)]
        self._built[identity] = built = build(description, name, library)
        return built

    def _uses(self, description, names) -> list[Built]:
        return [self.get(description, name) for name in names]

    def _pinned(self, description, name, library) -> Built:
        prefix = self._toolchain.prefix
        if prefix is None:
            raise Refused(f"{description.file}: library {name} needs a target_platform")
        usage = Usage(system_includes=[str(prefix / include) for include in library.includes])
        return Built(name, self._toolchain.identity, usage, self._link_items(library.libs, prefix),
                     [option.replace("{prefix}", str(prefix)) for option in library.link_options])

    @staticmethod
    def _link_items(items, prefix: Path) -> list[str]:
        """`-l` arguments as they are; anything else is a file of the prefix."""
        if missing := [item for item in items if not item.startswith("-") and not (prefix / item).exists()]:
            raise Refused(f"{prefix} has no {', '.join(missing)}")
        return [item if item.startswith("-") else str(prefix / item) for item in items]

    def _cmake(self, description, name, library) -> Built:
        source = description.existing(library.source).resolve()
        uses = self._uses(description, library.uses)
        inputs = {"source": source}
        if library.project:
            inputs["project"] = description.existing(library.project).resolve()
        options = [description.options_in(option) for option in library.options]
        key = digest([FORMAT, name, self._hashes.tree(inputs), options, self._toolchain.identity,
                      program_version("cmake"), [used.key for used in uses]])
        for file in files_below(source):
            self.owned[file] = name
        with self._store.lock(f"{name}-{key[:32]}"):
            entry = self._store.entry(name, key) or self._install(description, name, library, source, key)
        usage = Usage(system_includes=[str(entry / include) for include in library.includes],
                      defines=list(library.defines))
        link, link_options = self._link_items(library.libs, entry), []
        for used in uses:
            usage.add(used.usage)
            link, link_options = _merge(link, used.link), _merge(link_options, used.link_options)
        return Built(name, key, usage, link, link_options)

    def _install(self, description, name, library, source, key) -> Path:
        print(f"[{name}] building with CMake", flush=True)
        staging = self._store.staging(name)
        build, log = staging / "build", self._store.root / "work" / f".{name}.log"
        project = description.path(library.project) if library.project else source
        configure = ["cmake", "-S", project, "-B", build, "-G", "Ninja", *self._toolchain.cmake,
                     "-DBUILD_SHARED_LIBS=OFF", "-DCMAKE_INSTALL_LIBDIR=lib",
                     f"-DCMAKE_CXX_FLAGS={' '.join(self._prefix_maps({name: source}))}",
                     f"-DCMAKE_C_FLAGS={' '.join(self._prefix_maps({name: source}))}",
                     *(description.expand(option, source=source) for option in library.options)]
        with log.open("w") as out:
            for step in (configure, ["cmake", "--build", build, "--parallel", str(self._jobs)],
                         ["cmake", "--install", build, "--prefix", staging / "prefix"]):
                if subprocess.run(list(map(str, step)), stdout=out, stderr=subprocess.STDOUT, check=False).returncode:
                    out.flush()
                    raise Refused(f"{name} did not build; {log} ends:\n{log.read_text()[-4000:]}")
        self.compiled[name] = sum(1 for line in (build / ".ninja_log").read_text().splitlines()
                                  if line.split("\t")[3:4] and line.split("\t")[3].endswith((".o", ".obj")))
        entry = self._store.publish(name, key, staging / "prefix")
        shutil.rmtree(staging)
        log.unlink()
        return entry

    @staticmethod
    def _prefix_maps(places: dict[str, Path]) -> list[str]:
        """An entry is shared between checkouts, so nothing in it names where one lies."""
        return [f"-ffile-prefix-map={path}={label}" for label, path in places.items()]

    def _native(self, description, name, library) -> Built:
        public, private = self._uses(description, library.uses), self._uses(description, library.private_uses)
        packages = {package: [_pkg_config(package, "--modversion"), _pkg_config(package, "--cflags"),
                              _pkg_config(package, "--libs")] for package in library.pkg_config}
        inputs = {path: description.existing(path).resolve() for path in library.inputs}
        for command in library.generate:
            inputs.update({f"{pattern}:{path.name}": path.resolve() for pattern in command.inputs
                           for path in self._matching(description, pattern)})
        tools = {tool: program_version(tool) for command in library.generate for tool in command.tools}
        table = {key: value for key, value in vars(library).items() if key not in ("generate", "product")}
        content = self._hashes.tree(inputs)
        key = digest([FORMAT, name, content, table, [vars(g) for g in library.generate],
                      sorted(description.options.items()), self._toolchain.identity, packages, tools,
                      [used.key for used in (*public, *private)]])
        for path in inputs.values():
            for file in files_below(path):
                self.owned[file] = name
        settled = all(used.settled for used in (*public, *private)) and committed(inputs.values())

        usage = Usage(includes=[str(description.existing(i).resolve()) for i in library.includes],
                      system_includes=[str(description.existing(i).resolve()) for i in library.system_includes],
                      defines=[description.options_in(d) for d in library.defines])
        for used in public:
            usage.add(used.usage)
        entry = self._store.entry(name, key) if settled else None
        if entry is None:
            entry = self._compile(description, name, library, key, settled, usage, private, packages, inputs, content)
        link = [str(entry / f"lib{name}.a")]
        link += [argument for _, _, libs in packages.values() for argument in shlex.split(libs)]
        link += library.link_libraries
        link_options = list(library.link_options)
        for used in (*public, *private):
            link, link_options = _merge(link, used.link), _merge(link_options, used.link_options)
        return Built(name, key, usage, link, link_options, settled)

    def _compile(self, description, name, library, key, settled, usage, private, packages, inputs, content) -> Path:
        """The library's incremental build. A settled result is copied into an entry; another stays where it is, and
        the lock on it is held so no other build replaces it while this one links it."""
        configuration = digest([str(description.root), sorted(description.options.items()), self._toolchain.identity])
        work = self._store.root / "work" / f"{name}-{configuration[:16]}"
        current = work / "key"
        with self._store.lock(work.name):
            work.mkdir(exist_ok=True)
            os.utime(work)
            if not current.is_file() or current.read_text() != key:
                current.unlink(missing_ok=True)
                self._write(work, description, name, library, usage, private, packages)
                self.compiled[name] = ninja.run(work, name, self._jobs)
                self._check_reads(work, description, name)
                if self._hashes.tree(inputs) == content:
                    current.write_text(key)
                else:
                    # Edited during the build: usable, but not what the key says.
                    settled = False
            if settled:
                staging = self._store.staging(name)
                subprocess.run(["cp", "--reflink=auto", str(work / f"lib{name}.a"), str(staging)], check=True)
                return self._store.publish(name, key, staging)
        self._held.enter_context(self._store.lock(work.name, shared=True))
        return work

    def _check_reads(self, work, description, name) -> None:
        """A file the compile read but no key covers would leave a stale entry in use."""
        checkouts = [description.root, *description.checkouts.values()]
        missed = sorted({str(path) for path in (read.resolve() for read in ninja.dependencies(work))
                         if path not in self.owned and not path.is_relative_to(self._store.root)
                         and any(path.is_relative_to(checkout) for checkout in checkouts)})
        if missed:
            raise Refused(f"{description.file}: library {name} reads files its inputs do not list:\n  "
                          + "\n  ".join(missed[:20]))

    def _write(self, work, description, name, library, usage, private, packages) -> None:
        generated = work / "generated"
        everything = Usage(includes=[str(generated),
                                     *(str(description.existing(i).resolve()) for i in library.private_includes)],
                           defines=[description.options_in(d) for d in library.private_defines])
        everything.add(usage)
        for used in private:
            everything.add(used.usage)
        places = {name: description.root, **{n: p for n, p in description.checkouts.items()}, "generated": generated}
        # The last matching map wins, so a checkout inside another comes after it.
        places = dict(sorted(places.items(), key=lambda place: len(str(place[1]))))
        flags = [*library.private_options, *self._prefix_maps(places), *everything.flags(),
                 *(argument for _, cflags, _ in packages.values() for argument in shlex.split(cflags))]
        file = ninja.NinjaFile(self._toolchain)
        outputs = []
        for command in library.generate:
            made = [generated / output for output in command.outputs]
            read = [path for pattern in command.inputs for path in self._matching(description, pattern)]
            arguments = [description.expand(argument, out=generated) for argument in command.command]
            file.generate(made, read, ["env", "-C", str(description.root), *arguments])
            outputs += made
        objects = []
        for source in library.sources:
            path = generated / source.removeprefix("{out}/") if source.startswith("{out}/") else (
                description.existing(source).resolve())
            own = [f"-D{define}" for define in library.source_defines.get(source, [])]
            output = f"obj/{source.replace('{', '').replace('}', '').replace('../', '')}.o"
            objects.append(file.compile(path, output, [*own, *flags], library.standard, outputs))
        file.archive(f"lib{name}.a", objects)
        file.write(work)

    @staticmethod
    def _matching(description, pattern: str) -> list[Path]:
        path = description.path(pattern)
        if "*" not in path.name:
            return [description.existing(pattern)]
        if not (found := sorted(path.parent.glob(path.name))):
            raise Refused(f"{description.file}: nothing matches {pattern}")
        return found

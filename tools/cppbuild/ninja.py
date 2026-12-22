"""Writing build.ninja files and running them."""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

from cppbuild import Refused

C_SUFFIXES = (".c",)
PROGRESS = re.compile(r"^\[(\d+)/(\d+)\] (\w+)")


def write_if_changed(path: Path, text: str) -> bool:
    if path.is_file() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def _path(value) -> str:
    return str(value).replace("$", "$$").replace(" ", "$ ").replace(":", "$:")


def _command(arguments: Iterable[str]) -> str:
    return shlex.join(map(str, arguments)).replace("$", "$$")


class NinjaFile:
    def __init__(self, toolchain):
        self._toolchain = toolchain
        self._lines = ["ninja_required_version = 1.10", ""]
        self._compiles = []
        self._rule("compile", "$compiler $flags -MD -MF $out.d -o $out -c $in", "COMPILE $out",
                   "  depfile = $out.d", "  deps = gcc")
        # An archive is replaced, so a removed source leaves it.
        self._rule("archive", f"rm -f $out && {_command([toolchain.archiver])} qc $out @$out.rsp && "
                   f"{_command([toolchain.archiver])} s $out", "ARCHIVE $out",
                   "  rspfile = $out.rsp", "  rspfile_content = $in")
        self._rule("link", f"{_command([toolchain.cxx])} $flags -o $out @$out.rsp $libraries", "LINK $out",
                   "  rspfile = $out.rsp", "  rspfile_content = $in")
        self._rule("generate", "$command", "GENERATE $out", "  restat = 1")

    def _rule(self, name, command, description, *extra):
        self._lines += [f"rule {name}", f"  command = {command}", f"  description = {description}", *extra, ""]

    def _build(self, rule, outputs, inputs, implicit=(), order_only=(), **variables):
        line = f"build {' '.join(map(_path, outputs))}: {rule} {' '.join(map(_path, inputs))}"
        if implicit:
            line += f" | {' '.join(map(_path, implicit))}"
        if order_only:
            line += f" || {' '.join(map(_path, order_only))}"
        self._lines += [line, *(f"  {name} = {value}" for name, value in variables.items()), ""]

    def compile(self, source: Path, output: str, flags: Sequence[str], standard: str, order_only=()) -> str:
        tools = self._toolchain
        c = source.suffix in C_SUFFIXES
        compiler = [*tools.launcher, tools.c if c else tools.cxx, *tools.target]
        flags = [*tools.compile_flags, *(tools.c_flags if c else [*tools.cxx_flags, f"-std={standard}"]), *flags]
        self._build("compile", [output], [source], order_only=order_only, compiler=_command(compiler),
                    flags=_command(flags))
        self._compiles.append((source, output, [*compiler[len(tools.launcher):], *flags]))
        return output

    def archive(self, output: str, objects: Sequence[str]) -> None:
        self._build("archive", [output], objects)

    def generate(self, outputs: Sequence, inputs: Sequence, command: Sequence[str]) -> None:
        self._build("generate", outputs, inputs, command=_command(command))

    def link(self, output: str, objects: Sequence[str], flags: Sequence[str], libraries: Sequence[str]) -> None:
        archives = [item for item in libraries if item.startswith("/")]
        self._build("link", [output], objects, implicit=archives, flags=_command(flags), libraries=_command(libraries))

    def write(self, directory: Path) -> None:
        write_if_changed(directory / "build.ninja", "\n".join(self._lines))
        commands = [{"directory": str(directory), "file": str(source), "output": output,
                     "arguments": [*command, "-o", output, "-c", str(source)]}
                    for source, output, command in self._compiles]
        write_if_changed(directory / "compile_commands.json", json.dumps(commands, indent=1))


def run(directory: Path, label: str, jobs: int) -> int:
    """Build everything in `directory`; returns how many sources were compiled. Quiet unless it fails."""
    process = subprocess.Popen(["ninja", "-C", str(directory), "-j", str(jobs)], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace")
    compiled, output = 0, []
    interactive = sys.stderr.isatty()
    for line in process.stdout:
        found = PROGRESS.match(line)
        if not found:
            output.append(line)
            continue
        compiled += found[3] == "COMPILE"
        if interactive:
            print(f"\r[{label}] {found[1]}/{found[2]}", end="", file=sys.stderr, flush=True)
    if interactive:
        print("\r\033[K", end="", file=sys.stderr, flush=True)
    if process.wait() != 0:
        raise Refused(f"{label} did not build:\n{''.join(output)}")
    return compiled


def dependencies(directory: Path) -> set[Path]:
    """Every file the compiles in `directory` read, from ninja's own record."""
    done = subprocess.run(["ninja", "-C", str(directory), "-t", "deps"], capture_output=True, text=True, check=True)
    return {Path(directory, line.strip()) for line in set(done.stdout.splitlines()) if line.startswith("    ")}

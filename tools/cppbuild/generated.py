"""Files a description's `generate` commands write into a build directory."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from cppbuild import Refused, ninja
from cppbuild.description import Generate

# Named relative to the build directory in every rule and flag: ccache shortens the paths a compile reports, and Ninja
# takes a file named in two ways for two files.
FOLDER = Path("generated")


def matching(description, pattern: str) -> list[Path]:
    """The files `pattern` names: a path, a `*` in the last part, or everything below a folder with `**`."""
    path = description.path(pattern)
    if path.name == "**":
        found = sorted(p for p in path.parent.rglob("*") if p.is_file())
    elif "*" in path.name:
        found = sorted(path.parent.glob(path.name))
    else:
        return [description.existing(pattern)]
    if not found:
        raise Refused(f"{description.file}: nothing matches {pattern}")
    return found


def add(file: ninja.NinjaFile, description, commands: Sequence[Generate], directory: Path) -> list[Path]:
    """Adds the commands to `file`, built in `directory`; returns what they write, which every compile has to wait for."""
    outputs = []
    for command in commands:
        made = [FOLDER / output for output in command.outputs]
        read = [path for pattern in command.inputs for path in matching(description, pattern)]
        # Ninja does not rerun a command for an input that is gone or arrived with an old date; this list changes.
        listing = made[0].with_name(f"{made[0].name}.inputs")
        ninja.write_if_changed(directory / listing, "".join(f"{path}\n" for path in read))
        arguments = [description.expand(argument, out=directory / FOLDER) for argument in command.command]
        file.generate(made, [*read, listing], ["env", "-C", str(description.root), *arguments])
        outputs += made
    return outputs


def source_path(source: str) -> Path | None:
    """The generated file `{out}/...` names, or None for a source of the checkout."""
    return FOLDER / source.removeprefix("{out}/") if source.startswith("{out}/") else None

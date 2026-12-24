"""Takes a job's results out of its folder without following anything it may have planted there."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import Callable


def _copy_file(name: str, folder: int, shown: str, target: Path, say: Callable[[str], None]) -> None:
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        say(f"result left out, a link or unreadable: {shown}")
        return
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            say(f"result left out, not a plain file of its own: {shown}")
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(descriptor, "rb", closefd=False) as reader, target.open("wb") as writer:
            shutil.copyfileobj(reader, writer)
        target.chmod(0o755 if info.st_mode & 0o100 else 0o644)
    finally:
        os.close(descriptor)


def take(base: Path, path: str, target: Path, say: Callable[[str], None]) -> None:
    """Copies the file or folder `path` of `base` to `target`; links, devices and hard-linked files are left out."""
    inside = os.path.realpath(base)
    source = os.path.join(inside, path)
    if os.path.realpath(source) != source:
        say(f"result left out, it runs through a link: {path}")
    elif os.path.isdir(source):
        for directory, folders, files, descriptor in os.fwalk(source, follow_symlinks=False):
            relative = os.path.relpath(directory, source)
            for name in folders:
                if os.path.islink(os.path.join(directory, name)):
                    say(f"result left out, a link: {os.path.join(path, relative, name)}")
            for name in files:
                shown = os.path.normpath(os.path.join(path, relative, name))
                _copy_file(name, descriptor, shown, target / relative / name, say)
    elif os.path.isfile(source):
        folder = os.open(os.path.dirname(source), os.O_RDONLY)
        try:
            _copy_file(os.path.basename(source), folder, path, target, say)
        finally:
            os.close(folder)
    else:
        say(f"result missing: {path}")

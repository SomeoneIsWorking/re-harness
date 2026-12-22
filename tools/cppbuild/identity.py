"""Content identity of source files and of the tools that build them."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from cppbuild import Refused

SKIPPED = frozenset({".git", "__pycache__"})
# A file changed this recently can change again within one timestamp, so its hash is not remembered.
SETTLED_SECONDS = 2


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def files_below(path: Path):
    if path.is_file():
        yield path
        return
    for directory, names, files in os.walk(path):
        names[:] = sorted(n for n in names if n not in SKIPPED)
        for name in sorted(files):
            file = Path(directory, name)
            if name not in SKIPPED and file.is_file():
                yield file


class FileHashes:
    """SHA-256 by path, remembered under `cache` while size, inode and modification time stay the same."""

    def __init__(self, cache: Path):
        self._cache = cache
        try:
            self._known = json.loads(cache.read_text())
        except (OSError, ValueError):
            self._known = {}
        self._changed = False

    def of(self, file: Path) -> str:
        status = file.stat()
        stamp = [status.st_size, status.st_ino, status.st_mtime_ns]
        known = self._known.get(str(file))
        if known and known[:3] == stamp:
            return known[3]
        value = hashlib.sha256(file.read_bytes()).hexdigest()
        if time.time() - status.st_mtime > SETTLED_SECONDS:
            self._known[str(file)] = [*stamp, value]
            self._changed = True
        return value

    def tree(self, inputs: dict[str, Path]) -> str:
        """The identity of named files and directories; the names, not the locations, are part of it."""
        listing = [(label, "" if file == path else file.relative_to(path).as_posix(), self.of(file))
                   for label, path in sorted(inputs.items()) for file in files_below(path)]
        return digest(listing)

    def save(self) -> None:
        if self._changed:
            self._cache.parent.mkdir(parents=True, exist_ok=True)
            partial = self._cache.with_suffix(f".{os.getpid()}")
            partial.write_text(json.dumps(self._known))
            partial.replace(self._cache)
            self._changed = False


def _repository(path: Path) -> Path | None:
    start = path if path.is_dir() else path.parent
    return next((p for p in (start, *start.parents) if (p / ".git").exists()), None)


def committed(paths) -> bool:
    """Whether every path holds what its repository's HEAD does. Files outside git (a release tarball) count as so."""
    by_repository: dict[Path, list[str]] = {}
    for path in paths:
        if (repository := _repository(path)) is not None:
            by_repository.setdefault(repository, []).append(str(path.relative_to(repository)))
    for repository, names in by_repository.items():
        done = subprocess.run(["git", "-C", str(repository), "status", "--porcelain", "--untracked-files=all", "--",
                               *names], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise Refused(f"git status in {repository}: {done.stderr.strip()}")
        if done.stdout.strip():
            return False
    return True


def describe(checkout: Path) -> str:
    """`git describe`, or UNKNOWN(reason): never something that looks like an identity."""
    done = subprocess.run(["git", "-C", str(checkout), "describe", "--always", "--dirty"], capture_output=True,
                          text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else f"UNKNOWN(git-describe-rc={done.returncode})"


def program_version(program: str) -> str:
    try:
        done = subprocess.run([program, "--version"], capture_output=True, text=True, check=False)
    except OSError as error:
        raise Refused(f"cannot run {program}: {error}") from error
    return done.stdout + done.stderr

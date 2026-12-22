"""The store's directories, locks and collection.

    entries/<library>/<key>/      a finished library; never changes once it is there
    work/<library>-<id>/          the incremental build of one checkout's library in one configuration
    sources/<dependency>/<rev>/   a restored dependency
    target-platform/              toolchains and libraries provisioned by target-platform
"""
from __future__ import annotations

import fcntl
import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from cppbuild import Refused

MARKER = "cpp-store"
DAY = 86400


class Store:
    def __init__(self, root: Path):
        self.root = root.absolute()
        if self.root.is_dir() and any(self.root.iterdir()) and not (self.root / MARKER).is_file():
            raise Refused(f"{self.root} is not empty and is not a store")
        for name in ("entries", "work", "sources", "locks"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        (self.root / MARKER).touch()

    @contextmanager
    def lock(self, name: str, shared: bool = False, wait: bool = True):
        """Yields whether the lock was taken; it is always taken when `wait`."""
        with (self.root / "locks" / name).open("w") as file:
            try:
                fcntl.flock(file, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                yield False
                return
            yield True

    def entry(self, library: str, key: str) -> Path | None:
        """The finished entry, marked as used now."""
        path = self.root / "entries" / library / key[:32]
        if not path.is_dir():
            return None
        os.utime(path)
        return path

    def publish(self, library: str, key: str, staging: Path) -> Path:
        path = self.root / "entries" / library / key[:32]
        path.parent.mkdir(parents=True, exist_ok=True)
        for file in staging.rglob("*"):
            if file.is_file() and not file.is_symlink():
                file.chmod(file.stat().st_mode & ~0o222)
        try:
            staging.rename(path)
        except OSError:
            # Another build published the same key first.
            if not path.is_dir():
                raise
            shutil.rmtree(staging)
        return path

    def staging(self, library: str) -> Path:
        path = self.root / "work" / f".staging-{library}-{os.getpid()}"
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir()
        return path

    def items(self):
        """(kind, path, lock name) of everything collection may remove."""
        for path in sorted((self.root / "entries").glob("*/*")):
            yield "entry", path, f"{path.parent.name}-{path.name}"
        for path in sorted((self.root / "work").iterdir()):
            yield "work", path, path.name
        for path in sorted((self.root / "sources").glob("*/*")):
            yield "source", path, f"source-{path.parent.name}-{path.name}"

    def collect(self, days: float, dry_run: bool) -> list[Path]:
        """Remove what no build used for `days`; something locked is in use."""
        removed = []
        for _, path, lock in self.items():
            if time.time() - path.stat().st_mtime < days * DAY:
                continue
            with self.lock(lock, wait=False) as free:
                if free:
                    removed.append(path)
                    if not dry_run:
                        shutil.rmtree(path)
        return removed

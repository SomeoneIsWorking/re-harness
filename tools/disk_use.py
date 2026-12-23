#!/usr/bin/env python3
"""Show which agent and which project holds this drive's space, biggest first.

    disk_use.py                    who holds how much, and the biggest folders
    disk_use.py --for opensu       only the folders of one owner (a project, or an agent's name)
    disk_use.py --seconds 0        only what is remembered, without measuring

An owner is a repository below ~/repo, an agent (its folder in ~/.claude/jobs), or `home` for the rest. A folder is one
child of a build/, scratch/ or env-assets/, of a job's tmp/, of ~/dev, ~/.cache and ~/.local/share, or what is left of
its parent. Each run measures for --seconds (default 45), new folders first and then those measured longest ago; sizes
and unfinished folders are remembered in ~/.cache/disk-use, so a busy machine only needs another run. It stays on the
home folder's drive and follows no link.

Sizes are what the files hold. On btrfs, copies that share their data (cp --reflink, ccache's file_clone) are counted at
each place, and compression is not taken off, so the sum can exceed the drive.

Nothing is ever deleted here: the owner of a folder removes it. Linux, standard library only.
"""
import argparse
import fcntl
import json
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

GB = 1e9
WANTED_FREE_GB = 60
WORKERS = 8
PROJECT_FOLDERS = ("build", "scratch", "env-assets")
# Folders of the home folder whose children are measured one by one.
SPLIT = (("dev", "tools"), (".cache", "cache"), (".local/share", "data"))
# What agents leave behind is measured before what the user keeps.
ORDER = ("job", "build", "scratch", "cache", "tools", "env-assets", "repo", "data", "home")


@dataclass
class Size:
    """What is known of one folder; `pending` are the folders in it still to be read."""

    size: int = 0
    newest: float = 0.0
    measured: float = 0.0
    pending: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.measured > 0


@dataclass(frozen=True)
class Folder:
    path: str
    owner: str
    kind: str


def _children(folder: Path) -> list[Path]:
    try:
        return [Path(entry.path) for entry in os.scandir(folder) if entry.is_dir(follow_symlinks=False)]
    except OSError:  # missing, or not readable
        return []


def _repositories(root: Path, depth: int = 3) -> Iterable[Path]:
    for child in _children(root):
        if (child / ".git").exists():
            yield child
        elif depth > 1:
            yield from _repositories(child, depth - 1)


def _agent(job: Path) -> str:
    try:
        return json.loads((job / "state.json").read_text()).get("name") or job.name
    except (OSError, ValueError):
        return job.name


def folders(home: Path) -> dict[str, Folder]:
    found = [Folder(str(home), "home", "home")]
    found += [Folder(str(child), "home", "home") for child in _children(home)]
    for name, kind in SPLIT:
        found += [Folder(str(child), "home", kind) for child in _children(home / name)]
    for job in _children(home / ".claude" / "jobs"):
        found += [Folder(str(path), _agent(job), "job") for path in (job, *_children(job / "tmp"))]
    for repository in _repositories(home / "repo"):
        owner = str(repository.relative_to(home / "repo"))
        found.append(Folder(str(repository), owner, "repo"))
        for name in PROJECT_FOLDERS:
            found += [Folder(str(child), owner, name) for child in _children(repository / name)]
    return {folder.path: folder for folder in found}


class Memory:
    """The sizes of earlier runs."""

    def __init__(self, file: Path):
        self._file = file

    def read(self) -> dict[str, Size]:
        try:
            return {path: Size(**size) for path, size in json.loads(self._file.read_text()).items()}
        except FileNotFoundError:
            return {}

    def write(self, sizes: dict[str, Size]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        draft = self._file.with_suffix(".new")
        draft.write_text(json.dumps({path: asdict(size) for path, size in sizes.items()}))
        draft.replace(self._file)

    def lock(self):
        """An open locked file, or None while another run measures."""
        self._file.parent.mkdir(parents=True, exist_ok=True)
        file = self._file.with_suffix(".lock").open("w")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.close()
            return None
        return file


class Measuring:
    """Reads folders with several threads until all are done or the time is up."""

    def __init__(self, known: dict[str, Folder], sizes: dict[str, Size], device: int):
        self._known = known
        self._sizes = sizes
        self._device = device
        self._lock = threading.Lock()
        self._work: deque[tuple[str, str]] = deque()
        self._started: dict[str, Size] = {}
        self._busy: dict[str, int] = {}
        self._links: set[int] = set()
        self._waiting = deque(sorted(known, key=self._turn))

    def _turn(self, path: str):
        size = self._sizes.get(path)
        return (size is not None and size.complete, size.measured if size else 0.0, ORDER.index(self._known[path].kind))

    def run(self, seconds: float) -> None:
        self._until = time.monotonic() + seconds
        workers = [threading.Thread(target=self._read_all) for _ in range(WORKERS)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        for path, folder in self._work:
            self._started[path].pending.append(folder)
        for path, size in self._started.items():
            # A second reading that did not finish leaves the first one standing.
            if size.complete or not (path in self._sizes and self._sizes[path].complete):
                self._sizes[path] = size

    def _next(self) -> tuple[str, str] | None:
        with self._lock:
            if not self._work and self._waiting:
                path = self._waiting.popleft()
                before = self._sizes.get(path)
                resumed = before is not None and before.pending and not before.complete
                self._started[path] = Size(before.size, before.newest) if resumed else Size()
                self._work.extend((path, folder) for folder in (before.pending if resumed else [path]))
                self._busy[path] = len(self._work)
            return self._work.pop() if self._work else None

    def _read_all(self) -> None:
        while time.monotonic() < self._until:
            task = self._next()
            if task is None:
                if not any(self._busy.values()):
                    return
                time.sleep(0.01)
                continue
            path, folder = task
            read = self._read(folder)
            with self._lock:
                if read is None:
                    self._work.append(task)
                    return
                size, newest, inside = read
                total = self._started[path]
                total.size += size
                total.newest = max(total.newest, newest)
                self._work.extend((path, child) for child in inside)
                self._busy[path] += len(inside) - 1
                if self._busy[path] == 0:
                    total.measured = time.time()

    def _read(self, folder: str) -> tuple[int, float, list[str]] | None:
        """None when the time ran out in the middle; the kernel keeps what was read, so the next run gets further."""
        size, newest, inside = 0, 0.0, []
        try:
            for entry in os.scandir(folder):
                if time.monotonic() >= self._until:
                    return None
                try:
                    status = entry.stat(follow_symlinks=False)
                except OSError:  # gone, or a mount that answers no one
                    continue
                if status.st_dev != self._device:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.path not in self._known:
                        inside.append(entry.path)
                    continue
                newest = max(newest, status.st_mtime)
                if status.st_nlink > 1:
                    with self._lock:
                        if status.st_ino in self._links:
                            continue
                        self._links.add(status.st_ino)
                size += status.st_blocks * 512
        except OSError:  # gone, or not readable
            pass
        return size, newest, inside


def free_gb(home: Path) -> float:
    status = os.statvfs(home)
    return status.f_bavail * status.f_frsize / GB


def age(since: float) -> str:
    seconds = max(time.time() - since, 0)
    return f"{seconds / 86400:.0f} d" if seconds >= 86400 else f"{seconds / 3600:.0f} h"


def _line(folder: Folder, size: Size, home: Path) -> str:
    about = f"last written {age(size.newest)} ago" if size.newest else "holds no files"
    return (f"{size.size / GB:7.1f} GB{' ' if size.complete else '+'} {folder.owner:<22.22} {folder.kind:<10} "
            f"~/{Path(folder.path).relative_to(home)}  {about}")


def report(known: dict[str, Folder], sizes: dict[str, Size], home: Path, owner: str | None, count: int) -> None:
    held = [(folder, sizes[path]) for path, folder in known.items()
            if path in sizes and (owner is None or folder.owner == owner or folder.owner.startswith(owner + "/"))]
    held.sort(key=lambda item: -item[1].size)
    print(f"{free_gb(home):.0f} GB free, {WANTED_FREE_GB} wanted; {sum(s.size for _, s in held) / GB:.0f} GB counted")
    unread = sum(1 for path in known if path not in sizes or not sizes[path].complete)
    if unread:
        print(f"{unread} of {len(known)} folders not finished (+): run again to go on")
    if owner is None:
        owners: dict[str, dict[str, int]] = {}
        for folder, size in held:
            kinds = owners.setdefault(folder.owner, {})
            kinds[folder.kind] = kinds.get(folder.kind, 0) + size.size
        print("\nby owner")
        for name, kinds in sorted(owners.items(), key=lambda item: -sum(item[1].values()))[:count]:
            parts = ", ".join(f"{kind} {size / GB:.1f}" for kind, size in sorted(kinds.items(), key=lambda k: -k[1])
                              if size >= GB / 10)
            print(f"{sum(kinds.values()) / GB:7.1f} GB  {name:<22} {parts}")
    print("\nbiggest folders")
    for folder, size in held[:count]:
        print(_line(folder, size, home))


def low_space(project: str, wanted: float = WANTED_FREE_GB, count: int = 3) -> list[str]:
    """What to tell the agent working on `project` when the drive runs low, from remembered sizes; else nothing."""
    home = Path.home()
    free = free_gb(home)
    if free >= wanted:
        return []
    job, here = os.environ.get("CLAUDE_JOB_DIR"), Path.cwd()

    def own(path: Path) -> bool:
        if job and path.is_relative_to(job):
            return True
        repository = path.parent.parent
        return (path.parent.name in PROJECT_FOLDERS and repository.is_relative_to(home / "repo")
                and (project in repository.relative_to(home / "repo").parts or here.is_relative_to(repository)))

    mine = [(Path(path), size) for path, size in Memory(memory_file(home)).read().items()
            if size.size >= GB and own(Path(path)) and Path(path).is_dir()]
    mine.sort(key=lambda item: -item[1].size)
    return [f"only {free:.0f} GB free on this drive, {wanted:g} wanted: remove what you no longer need (disk_use.py)",
            *(f"  {size.size / GB:.1f} GB  ~/{path.relative_to(home)}" for path, size in mine[:count])]


def memory_file(home: Path) -> Path:
    return home / ".cache" / "disk-use" / "sizes.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--for", dest="owner", help="only this owner's folders")
    parser.add_argument("--seconds", type=float, default=45, help="how long to measure (default 45)")
    parser.add_argument("--count", type=int, default=25, help="lines per list (default 25)")
    args = parser.parse_args()
    home = Path.home()
    memory = Memory(memory_file(home))
    known, sizes = folders(home), memory.read()
    if args.seconds > 0:
        lock = memory.lock()
        if lock is None:
            print("another run is measuring; this is what is remembered", file=sys.stderr)
        else:
            with lock:
                sizes = {path: size for path, size in memory.read().items() if path in known}
                Measuring(known, sizes, os.stat(home).st_dev).run(args.seconds)
                memory.write(sizes)
    report(known, sizes, home, args.owner, args.count)
    return 0


if __name__ == "__main__":
    sys.exit(main())

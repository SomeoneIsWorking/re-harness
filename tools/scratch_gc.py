#!/usr/bin/env python3
"""Scoped garbage collector for per-project ``<repo>/scratch`` trees.

Agents write logs, frame dumps, screenshots, and build caches under a project's
gitignored ``scratch/`` directory. Those artifacts are disposable but accumulate
into tens of gigabytes. This tool removes stale scratch files safely:

* A directory INSIDE a project's ``scratch`` (``scratch/<activity>``) is GC'd directly;
  that is the normal agent use. A whole ``scratch`` tree, or a search root that finds
  them, is swept only with ``--whole-tree``: several agents share one scratch, and a
  whole-tree sweep removes their run artifacts too. Everything outside ``~/repo`` is
  refused. Override the root with ``--repo-root``.
* It is dry-run by default; ``--apply`` is required to delete anything.
* It only removes regular files whose mtime is older than ``--days`` (default 14),
  then prunes directories that became empty. Symlinks are unlinked, never followed.
* ``--keep GLOB`` (repeatable) protects matching relative paths.
* A directory holding a ``.scratch-keep`` marker is protected with everything under
  it. Provisioned inputs that live in scratch (extracted discs, executables) carry
  the marker, so no sweep -- however broad its ``--days`` -- can remove them.
* A mount inside a scratch (a document portal, a container's overlay) is skipped with
  everything in it and named in the output.
* It always prints what it scanned, what matched, and what it skipped -- a run
  that deletes nothing says so explicitly rather than looking like a no-op.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

GIB = 1073741824
KEEP_MARKER = ".scratch-keep"


def human(size: int) -> str:
    return f"{size / GIB:.2f} GiB" if size >= GIB else f"{size / 1048576:.1f} MiB"


@dataclass
class Contents:
    """What lies below a directory on its own file system; links count as files."""

    files: list[Path] = field(default_factory=list)
    directories: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def contents(root: Path) -> Contents:
    found, device, unread = Contents(), root.lstat().st_dev, [root]
    while unread:
        directory = unread.pop()
        try:
            if directory.lstat().st_dev != device:
                found.skipped.append(f"{directory}: another file system")
                continue
            entries = list(os.scandir(directory))
        except OSError as error:
            found.skipped.append(f"{directory}: {error.strerror}")
            continue
        if directory != root:
            found.directories.append(directory)
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                unread.append(Path(entry.path))
            else:
                found.files.append(Path(entry.path))
    return found


def resolve_targets(raw: str, repo_root: Path, whole_tree: bool) -> list[Path]:
    target = Path(raw).resolve()
    if not target.is_dir():
        raise ValueError(f"{raw} is not a directory")
    if target != repo_root and repo_root not in target.parents:
        raise ValueError(f"{target} is not under {repo_root}; refusing")
    activity = next((a for a in target.parents if a.name == "scratch"), None)
    if target.name != "scratch" and activity is not None and activity.parent != repo_root:
        return [target]
    if not whole_tree:
        raise ValueError(
            f"{target} is a whole scratch tree or a search root; sweep your own scratch/<activity> "
            "directory, or pass --whole-tree to sweep everything every agent left there"
        )
    if target.name == "scratch":
        if target.parent == repo_root:
            raise ValueError(f"{target} has no project directory between it and {repo_root}; refusing")
        return [target]
    found = sorted(
        d for d in contents(target).directories if d.name == "scratch" and d.parent != repo_root
    )
    # Keep only the top-most scratch of each nested chain (a scratch inside a
    # scratch, or one a build tree mirrored under an absolute path, is covered
    # by its ancestor).
    top = [d for d in found if not any(a in d.parents for a in found)]
    if not top:
        raise ValueError(f"no 'scratch' directories found under {target}")
    return top


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scratch-gc", description=__doc__)
    parser.add_argument("targets", nargs="+",
                        help="scratch directories, or roots to search for scratch dirs (e.g. ~/repo)")
    parser.add_argument("--days", type=float, default=14.0, help="remove files older than N days (default 14)")
    parser.add_argument("--apply", action="store_true", help="actually delete (default: dry run)")
    parser.add_argument("--keep", action="append", default=[], metavar="GLOB",
                        help="protect relative paths matching GLOB (repeatable)")
    parser.add_argument("--whole-tree", action="store_true",
                        help="allow sweeping a whole scratch tree or a search root (shared by every agent)")
    parser.add_argument("--repo-root", default=str(Path.home() / "repo"),
                        help="directory scratch trees must live under (default ~/repo)")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    cutoff = time.time() - args.days * 86400

    try:
        seen: set[Path] = set()
        targets: list[Path] = []
        for raw in args.targets:
            for scratch in resolve_targets(raw, repo_root, args.whole_tree):
                if scratch not in seen:
                    seen.add(scratch)
                    targets.append(scratch)
    except ValueError as exc:
        print(f"scratch-gc: {exc}", file=sys.stderr)
        return 2

    grand_removed = 0
    for scratch in targets:
        scanned = scanned_bytes = matched = removed_bytes = kept_recent = protected = 0
        to_remove: list[Path] = []
        held = contents(scratch)
        marked = [path.parent for path in held.files if path.name == KEEP_MARKER]
        for path in sorted(held.files):
            scanned += 1
            rel = path.relative_to(scratch).as_posix()
            try:
                st = path.lstat()
            except OSError:
                continue
            scanned_bytes += st.st_size
            if any(root == path.parent or root in path.parents for root in marked) or any(
                fnmatch.fnmatch(rel, pat) for pat in args.keep
            ):
                protected += 1
                continue
            if st.st_mtime >= cutoff:
                kept_recent += 1
                continue
            matched += 1
            removed_bytes += st.st_size
            to_remove.append(path)

        verb = "removing" if args.apply else "would remove"
        print(f"\n{scratch}")
        print(f"  scanned  {scanned} files ({human(scanned_bytes)})")
        print(f"  kept     {kept_recent} newer than {args.days:g}d, {protected} protected by --keep or {KEEP_MARKER}")
        for skipped in held.skipped:
            print(f"  skipped  {skipped}")
        if not to_remove:
            print(f"  {verb}  nothing (no files older than {args.days:g}d)")
            continue
        print(f"  {verb}  {matched} files ({human(removed_bytes)})")

        if not args.apply:
            grand_removed += removed_bytes
            continue

        for path in to_remove:
            try:
                path.unlink()
            except OSError as exc:
                print(f"  ! {path}: {exc}", file=sys.stderr)
        for path in sorted(held.directories, key=lambda p: len(p.parts), reverse=True):
            if not any(path.iterdir()):
                path.rmdir()
        grand_removed += removed_bytes

    print(f"\nscratch-gc: {'freed' if args.apply else 'would free'} {human(grand_removed)} across {len(targets)} tree(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

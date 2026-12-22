"""Dependencies: build.lock, restoring sources into the store, and the graph of checkouts a build uses.

A build.lock beside each build.toml, recipes included, pins its own direct dependencies; the graph follows from the locks. A checkout's own
dependency replaces the same one named by anything below it, so there is one of each in a build.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tarfile
import urllib.request
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path

from cppbuild import Refused
from cppbuild.description import FILE, Dependency, Description

LOCK = "build.lock"
RECIPES = Path(__file__).resolve().parent / "recipes"
REVISION = re.compile(r"[0-9a-f]{40}")


def _git(*arguments: str) -> str:
    done = subprocess.run(["git", *arguments], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Refused(f"git {' '.join(arguments)}: {done.stderr.strip()}")
    return done.stdout


def resolve(name: str, dependency: Dependency) -> dict[str, str]:
    """The lock entry of what the dependency's source is now."""
    if dependency.git:
        if REVISION.fullmatch(dependency.ref):
            return {"git": dependency.git, "ref": dependency.ref, "revision": dependency.ref}
        listed = dict(reversed(line.split("\t")) for line in
                      _git("ls-remote", dependency.git, dependency.ref or "HEAD", f"{dependency.ref}^{{}}").splitlines())
        for candidate in (f"refs/tags/{dependency.ref}^{{}}", f"refs/tags/{dependency.ref}",
                          f"refs/heads/{dependency.ref}", dependency.ref or "HEAD"):
            if candidate in listed:
                return {"git": dependency.git, "ref": dependency.ref, "revision": listed[candidate]}
        raise Refused(f"{name}: {dependency.git} has no {dependency.ref}")
    if dependency.url:
        with urllib.request.urlopen(dependency.url) as response:
            return {"url": dependency.url, "sha256": file_digest(response, "sha256").hexdigest()}
    raise Refused(f"{name}: names neither git nor url, and none of its checkouts exists")


def read_lock(root: Path) -> dict[str, dict[str, str]]:
    file = root / LOCK
    return json.loads(file.read_text()) if file.is_file() else {}


def write_lock(root: Path, entries: dict[str, dict[str, str]]) -> None:
    (root / LOCK).write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n")


def _agrees(dependency: Dependency, entry: dict[str, str] | None) -> bool:
    if entry is None:
        return False
    if dependency.git:
        return (entry.get("git"), entry.get("ref")) == (dependency.git, dependency.ref)
    return entry.get("url") == dependency.url


def restore(store, name: str, entry: dict[str, str]) -> Path:
    """The locked source below the store, fetched when missing."""
    version = entry.get("revision") or entry["sha256"]
    target = store.root / "sources" / name / version
    with store.lock(f"source-{name}-{version}"):
        if target.is_dir():
            os.utime(target)
            return target
        staging = target.with_name(f"{version}.partial")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        print(f"[restore] {name} {version[:12]}", flush=True)
        if "git" in entry:
            _git("-C", str(staging), "init", "-q")
            _git("-C", str(staging), "fetch", "-q", "--depth", "1", entry["git"], version)
            _git("-C", str(staging), "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD")
        else:
            _extract(name, entry, staging)
        staging.rename(target)
    return target


def _extract(name: str, entry: dict[str, str], target: Path) -> None:
    archive = target.with_suffix(".download")
    with urllib.request.urlopen(entry["url"]) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    with archive.open("rb") as file:
        actual = file_digest(file, "sha256").hexdigest()
    if actual != entry["sha256"]:
        archive.unlink()
        raise Refused(f"{name}: {entry['url']} has sha256 {actual}, {LOCK} has {entry['sha256']}")
    with tarfile.open(archive) as source:
        source.extractall(target, filter="data")
    archive.unlink()
    # A release archive holds one directory named after the version.
    inside = list(target.iterdir())
    if len(inside) == 1 and inside[0].is_dir():
        for item in list(inside[0].iterdir()):
            item.rename(target / item.name)
        inside[0].rmdir()


def stand_in(root: Path, dependency: Dependency) -> Path | None:
    return next(((root / path).resolve() for path in dependency.checkout
                 if (root / path).is_dir() and any((root / path).iterdir())), None)


@dataclass(frozen=True)
class Resolved:
    """One dependency as this build uses it."""

    name: str
    checkout: Path
    options: tuple[tuple[str, str], ...]
    version: str
    requester: str


class Graph:
    """Every description a build reads, starting at the project's."""

    def __init__(self, store, root: Path, platform: str):
        self._store = store
        self._platform = platform
        self._descriptions: dict[Path, Description | None] = {}
        self.resolved: dict[str, Resolved] = {}
        self.project = Description(root, platform)
        self._descriptions[self.project.root] = self.project
        self._visit(self.project, self.project.root.name, {})

    def _resolve(self, name: str, dependency: Dependency, parent: Description, requester: str) -> Resolved:
        options = tuple(sorted((key, parent.options_in(value)) for key, value in dependency.options.items()))
        if (checkout := stand_in(parent.root, dependency)) is not None:
            return Resolved(name, checkout, options, "checkout", requester)
        entry = read_lock(parent.file.parent).get(name)
        if not _agrees(dependency, entry):
            raise Refused(f"{parent.file.parent / LOCK} does not match {FILE} for {name}; run `cpp_build.py update {name}` "
                          f"in {parent.file.parent}")
        return Resolved(name, restore(self._store, name, entry), options, entry.get("revision") or entry["sha256"],
                        requester)

    def _visit(self, description: Description, requester: str, above: dict[str, Resolved]) -> None:
        own = {name: above.get(name) or self._resolve(name, dependency, description, requester)
               for name, dependency in description.dependencies.items()}
        for name, resolved in own.items():
            known = self.resolved.setdefault(name, resolved)
            if (known.checkout, known.options) != (resolved.checkout, resolved.options):
                raise Refused(f"{name} is wanted two ways: {known.requester} has {known.version} {dict(known.options)}, "
                              f"{resolved.requester} has {resolved.version} {dict(resolved.options)}; name {name} in "
                              f"{self.project.root / FILE} to pick one")
            description.checkouts[name] = resolved.checkout
        for name, resolved in own.items():
            if resolved.checkout not in self._descriptions:
                self._descriptions[resolved.checkout] = found = self._describe(resolved)
                if found:
                    self._visit(found, name, {**own, **above})

    def _describe(self, resolved: Resolved) -> Description | None:
        """The checkout's own build.toml, else the shared recipe, else none: its files are used by path only."""
        for file in (resolved.checkout / FILE, RECIPES / resolved.name / FILE):
            if file.is_file():
                return Description(resolved.checkout, self._platform, file, dict(resolved.options))
        if resolved.options:
            raise Refused(f"{resolved.name} has no {FILE} or recipe, so it takes no options")
        return None

    def library(self, description: Description, name: str) -> tuple[Description, object]:
        """The library `name` as `description` sees it: its own, else one of a direct dependency."""
        for candidate in (description, *(self._descriptions.get(path) for path in description.checkouts.values())):
            if candidate and name in (libraries := candidate.libraries()):
                return candidate, libraries[name]
        raise Refused(f"{description.file}: no library {name} here or in a dependency "
                      f"({', '.join(description.checkouts) or 'none'})")

    def target_platform(self) -> Path | None:
        """The one target-platform checkout named in the graph."""
        found = {d.path(d.target_platform).resolve() for d in self._descriptions.values() if d and d.target_platform}
        if len(found) > 1:
            raise Refused(f"two target-platform checkouts: {', '.join(map(str, sorted(found)))}")
        return found.pop() if found else None


def update_lock(root: Path, description: Description, names) -> list[tuple[str, str, str]]:
    """Locks the named dependencies (all when none is named) as their sources are now; returns what changed."""
    if unknown := sorted(set(names) - set(description.dependencies)):
        raise Refused(f"{description.file} has no dependency {', '.join(unknown)}")
    locked, before = {}, read_lock(root)
    changes = []
    for name, dependency in description.dependencies.items():
        entry = before.get(name)
        if name in names or not names or not _agrees(dependency, entry):
            if not dependency.git and not dependency.url:
                continue
            entry = resolve(name, dependency)
        locked[name] = entry
        old, new = ((e or {}).get("revision") or (e or {}).get("sha256", "") for e in (before.get(name), entry))
        if old != new:
            changes.append((name, old[:12], new[:12]))
    if locked != before:
        write_lock(root, locked)
    return changes

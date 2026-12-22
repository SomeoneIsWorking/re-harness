"""The machine a build runs on: its compiler, libraries, flags from the environment and missing packages."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from cppbuild import Refused
from cppbuild.identity import digest, program_version

# Program: its package on Fedora and on Debian.
PACKAGES = {"git": ("git", "git"), "ninja": ("ninja-build", "ninja-build"), "cmake": ("cmake", "cmake"),
            "clang++": ("clang", "clang"), "ld.lld": ("lld", "lld")}
INSTALL = {"fedora": "sudo dnf install", "debian": "sudo apt install"}


@dataclass(frozen=True)
class Host:
    c: str
    cxx: str
    archiver: str
    clang: bool
    c_flags: list[str]
    cxx_flags: list[str]
    link_flags: list[str]
    # Its compiler, C library and flags: what sets libraries built here apart from another machine's.
    identity: str


def program(name: str) -> str:
    """`name` on PATH, past ccache's own links: the launcher is named once, in the command."""
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory, name)
        if os.access(candidate, os.X_OK) and candidate.resolve().name not in ("ccache", "sccache"):
            return str(candidate)
    raise Refused(f"no {name} on PATH")


def _family() -> str:
    release = Path("/etc/os-release")
    values = dict(line.split("=", 1) for line in release.read_text().splitlines() if "=" in line) \
        if release.is_file() else {}
    names = f"{values.get('ID', '')} {values.get('ID_LIKE', '')}".replace('"', "").split()
    return next((family for family in INSTALL if family in names), "")


def require(names) -> None:
    """Refuses with the one command that installs every missing program."""
    missing = [name for name in names if not shutil.which(name)]
    if not missing:
        return
    family = _family()
    if not family:
        raise Refused(f"not on PATH: {', '.join(missing)}; install them with the system's package manager")
    packages = [PACKAGES[name][list(INSTALL).index(family)] for name in missing]
    raise Refused(f"not on PATH: {', '.join(missing)}; install with: {INSTALL[family]} {' '.join(packages)}")


def _libraries(cxx: str) -> list[str]:
    """glibc's version and the GCC installation Clang uses."""
    done = subprocess.run([cxx, "-v", "-E", "-x", "c++", os.devnull], capture_output=True, text=True, check=False)
    return [os.confstr("CS_GNU_LIBC_VERSION") or "",
            *(line for line in done.stderr.splitlines() if line.startswith(("Selected GCC", "gcc version")))]


def compiler_version(cxx: str) -> list[str]:
    return [line for line in program_version(cxx).splitlines() if not line.startswith("InstalledDir")]


def _finds_lld(clang: str) -> bool:
    """Clang looks beside itself too, where a versioned package keeps lld off PATH."""
    done = subprocess.run([clang, "-print-prog-name=ld.lld"], capture_output=True, text=True, check=False)
    return Path(done.stdout.strip()).is_absolute()


def native() -> Host:
    """CC and CXX when both are set, else Clang, else GCC; CFLAGS, CXXFLAGS and LDFLAGS are added to every build."""
    chosen = os.environ.get("CC"), os.environ.get("CXX")
    if not all(chosen):
        if not shutil.which("clang++") and not shutil.which("g++"):
            require(["clang++", "ld.lld"])
        chosen = ("clang", "clang++") if shutil.which("clang++") else ("gcc", "g++")
    c, cxx = (program(name) for name in chosen)
    version = compiler_version(cxx)
    clang = "clang" in "\n".join(version)
    if clang and not _finds_lld(cxx):
        require(["ld.lld"])
    c_flags, cxx_flags, link_flags = (shlex.split(os.environ.get(name, ""))
                                      for name in ("CFLAGS", "CXXFLAGS", "LDFLAGS"))
    return Host(c, cxx, program("llvm-ar" if shutil.which("llvm-ar") else "ar"), clang, c_flags, cxx_flags, link_flags,
                digest([version, _libraries(cxx), c_flags, cxx_flags, link_flags]))

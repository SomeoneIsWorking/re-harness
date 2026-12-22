"""The compiler, flags and target prefix of one platform and profile."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from cppbuild import Refused
from cppbuild.identity import digest, program_version

# Line tables keep backtraces at file:line; full debug info is the debug profile's alone.
PROFILES = {"agent": ["-O2", "-gline-tables-only", "-gz=zstd", "-DNDEBUG"],
            "player": ["-O2", "-DNDEBUG"],
            "debug": ["-g"]}
CMAKE_BUILD_TYPES = {"agent": "RelWithDebInfo", "player": "Release", "debug": "Debug"}
ANDROID_RECEIPT = "android-port-dependencies.json"
ANDROID_COMPILE = ["-DANDROID", "-fdata-sections", "-ffunction-sections", "-funwind-tables",
                   "-fstack-protector-strong", "-no-canonical-prefixes", "-D_FORTIFY_SOURCE=2", "-Wformat",
                   "-Werror=format-security", "-fPIC"]
ANDROID_LINK = ["-Wl,--build-id=sha1", "-Wl,--no-rosegment", "-Wl,--no-undefined-version", "-Wl,--fatal-warnings",
                "-Wl,--no-undefined", "-Wl,--gc-sections", "-Qunused-arguments"]
ANDROID_LIBRARIES = ["-latomic", "-lm"]
WINDOWS_LIBRARIES = ["-lkernel32", "-luser32", "-lgdi32", "-lwinspool", "-lshell32", "-lole32", "-loleaut32",
                     "-luuid", "-lcomdlg32", "-ladvapi32"]


@dataclass(frozen=True)
class Toolchain:
    platform: str
    profile: str
    launcher: list[str]
    c: str
    cxx: str
    archiver: str
    resource_compiler: str
    target: list[str]
    compile_flags: list[str]
    link_flags: list[str]
    link_libraries: list[str]
    # Prefix of target-platform's pinned libraries, and the CMake arguments of a build against it.
    prefix: Path | None
    cmake: list[str]
    identity: str

    @property
    def executable_suffix(self) -> str:
        return ".exe" if self.platform == "windows" else ""


def host_platform() -> str:
    if sys.platform != "linux":
        raise Refused(f"cpp_build runs on Linux hosts only so far, not {sys.platform}")
    return "linux"


def _program(name: str) -> str:
    """`name` on PATH, past ccache's own links: the launcher is named once, in the command."""
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory, name)
        if os.access(candidate, os.X_OK) and candidate.resolve().name not in ("ccache", "sccache"):
            return str(candidate)
    raise Refused(f"no {name} on PATH")


def _provision(target_platform: Path, platform: str, store) -> list[str]:
    """target-platform's CMake definitions for `platform`; its libraries are built below the store when missing."""
    command = [sys.executable, "-m", "target_platform", "provision", platform, "--root",
               str(store.root / "target-platform")]
    done = subprocess.run(command, cwd=target_platform, stdout=subprocess.PIPE, text=True, check=False)
    if done.returncode != 0:
        raise Refused(f"target-platform could not provision {platform}")
    return [line for line in done.stdout.splitlines() if line.startswith("-D")]


def _definitions(target_platform: Path, platform: str, store, hashes) -> list[str]:
    """The definitions, remembered by the checkout's content while the directories they name exist."""
    record = store.root / "provisioned" / f"{platform}-{hashes.tree({'': target_platform / 'target_platform'})[:16]}"
    if record.is_file():
        definitions = json.loads(record.read_text())
        named = [value for value in (d.partition("=")[2] for d in definitions) if value.startswith("/")]
        if all(Path(value).exists() for value in named):
            return definitions
    with store.lock(f"provision-{platform}"):
        definitions = _provision(target_platform, platform, store)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(definitions))
    return definitions


def _host_libraries(cxx: str) -> list[str]:
    """What the host's C and C++ libraries are: glibc's version and the GCC installation Clang uses."""
    done = subprocess.run([cxx, "-v", "-E", "-x", "c++", os.devnull], capture_output=True, text=True, check=False)
    return [os.confstr("CS_GNU_LIBC_VERSION") or "",
            *(line for line in done.stderr.splitlines() if line.startswith(("Selected GCC", "gcc version")))]


def _prefix_identity(prefix: Path | None) -> str:
    """Which libraries `prefix` holds: target-platform names a desktop prefix by its content; android-port rebuilds
    its own in place and lists the revisions in a receipt."""
    if prefix is None:
        return ""
    receipt = prefix / ANDROID_RECEIPT
    return receipt.read_text() if receipt.is_file() else prefix.parent.name


def select(platform: str, profile: str, target_platform: Path | None, store, hashes) -> Toolchain:
    definitions = _definitions(target_platform, platform, store, hashes) if target_platform else []
    values = dict(item.removeprefix("-D").split("=", 1) for item in definitions)
    prefix = Path(values["CMAKE_PREFIX_PATH"]) if "CMAKE_PREFIX_PATH" in values else None
    flags, link, libraries, target, extra = list(PROFILES[profile]), [], [], [], []
    resource_compiler = ""
    if platform == "linux":
        environment = (os.environ.get("CC"), os.environ.get("CXX"))
        names = environment if all(environment) else ("clang", "clang++") if shutil.which("clang++") else ("gcc", "g++")
        c, cxx = (_program(name) for name in names)
        archiver = _program("llvm-ar" if shutil.which("llvm-ar") else "ar")
        if "clang" in program_version(cxx):
            link += ["-fuse-ld=lld"]
        else:
            flags = ["-g1" if flag == "-gline-tables-only" else flag for flag in flags]
        extra = _host_libraries(cxx)
        definitions += [f"-DCMAKE_C_COMPILER={c}", f"-DCMAKE_CXX_COMPILER={cxx}"]
    elif platform == "windows":
        if "LLVM_MINGW_ROOT" not in values:
            raise Refused("a Windows build needs a target-platform dependency")
        programs = Path(values["LLVM_MINGW_ROOT"]) / "bin"
        c, cxx = (str(programs / f"x86_64-w64-mingw32-{name}") for name in ("clang", "clang++"))
        archiver, resource_compiler = str(programs / "llvm-ar"), str(programs / "x86_64-w64-mingw32-windres")
        link += ["-static", "-fuse-ld=lld"]
        libraries += WINDOWS_LIBRARIES
    else:
        if "ANDROID_ABI" not in values:
            raise Refused("an Android build needs a target-platform dependency")
        # <ndk>/build/cmake/android.toolchain.cmake
        programs = Path(values["CMAKE_TOOLCHAIN_FILE"]).parents[2] / "toolchains/llvm/prebuilt/linux-x86_64"
        c, cxx, archiver = (str(programs / "bin" / name) for name in ("clang", "clang++", "llvm-ar"))
        target = [f"--target=aarch64-none-linux-{values['ANDROID_PLATFORM'].replace('-', '')}",
                  f"--sysroot={programs / 'sysroot'}"]
        flags = [*ANDROID_COMPILE, *flags]
        link += ANDROID_LINK
        libraries += ANDROID_LIBRARIES
    launcher = [found] if (found := shutil.which("ccache")) else []
    compiler = [line for line in program_version(cxx).splitlines() if not line.startswith("InstalledDir")]
    build_type = CMAKE_BUILD_TYPES[profile]
    # The platform's other flags are its toolchain file's.
    optimization = shlex.join(flag for flag in flags if flag not in ANDROID_COMPILE)
    definitions += [f"-DCMAKE_{language}_FLAGS_{build_type.upper()}={optimization}" for language in ("C", "CXX")]
    definitions += [f"-DCMAKE_BUILD_TYPE={build_type}",
                    *(f"-DCMAKE_{language}_COMPILER_LAUNCHER={found}" for language in ("C", "CXX") if found)]
    if link and platform == "linux":
        definitions += [f"-DCMAKE_{kind}_LINKER_FLAGS={shlex.join(link)}" for kind in ("EXE", "SHARED", "MODULE")]
    return Toolchain(platform, profile, launcher, c, cxx, archiver, resource_compiler, target, flags, link, libraries,
                     prefix, definitions,
                     digest([platform, compiler, [t for t in target if not t.startswith("--sysroot")], flags, link,
                             extra, _prefix_identity(prefix)]))

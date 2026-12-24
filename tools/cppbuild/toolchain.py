"""The compiler, flags and target prefix of one platform and profile."""
from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from cppbuild import Refused, host
from cppbuild.identity import digest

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
# target-platform's Ubuntu 22.04 sysroot and pinned Clang: a Linux build that needs nothing installed.
LINUX_RELEASE = "linux-release"
LINUX_RELEASE_LINK = ["-stdlib=libc++", "-fuse-ld=lld", "--rtlib=libgcc", "--unwindlib=libgcc", "-static-libstdc++"]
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
    # Resource script that makes file names UTF-8 in a Windows program.
    utf8_manifest: Path | None
    target: list[str]
    compile_flags: list[str]
    c_flags: list[str]
    cxx_flags: list[str]
    link_flags: list[str]
    link_libraries: list[str]
    # Prefix of target-platform's pinned libraries, and the CMake arguments of a build against it.
    prefix: Path | None
    cmake: list[str]
    # Environment under which pkg-config finds the target's packages; None where the target has none.
    pkg_config: dict[str, str] | None
    identity: str

    @property
    def executable_suffix(self) -> str:
        return ".exe" if self.platform == "windows" else ""


def host_platform() -> str:
    if sys.platform != "linux":
        raise Refused(f"cpp_build runs on Linux hosts only so far, not {sys.platform}")
    return "linux"


def _provision(target_platform: Path, platform: str, root: Path) -> list[str]:
    """target-platform's CMake definitions for `platform`; its libraries are built below `root` when missing."""
    command = [sys.executable, "-m", "target_platform", "provision", platform, "--root", str(root)]
    done = subprocess.run(command, cwd=target_platform, stdout=subprocess.PIPE, text=True, check=False)
    if done.returncode != 0:
        raise Refused(f"target-platform could not provision {platform}")
    return [line for line in done.stdout.splitlines() if line.startswith("-D")]


def _definitions(target_platform: Path, platform: str, store, hashes, machine: str) -> list[str]:
    """The definitions, remembered by the checkout's content while the directories they name exist. `machine` keeps
    libraries built by the host's own compiler apart from another host's, a container's included."""
    content = hashes.tree({"": target_platform / "target_platform"})[:16]
    record = store.root / "provisioned" / "-".join(filter(None, (platform, machine, content)))
    root = store.root / "target-platform" / machine
    if record.is_file():
        definitions = json.loads(record.read_text())
        named = [value for value in (d.partition("=")[2] for d in definitions) if value.startswith("/")]
        if all(Path(value).exists() for value in named):
            return definitions
    with store.lock(f"provision-{platform}"):
        definitions = _provision(target_platform, platform, root)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(definitions))
    return definitions


def _prefix_identity(prefix: Path | None) -> str:
    """Which libraries `prefix` holds: target-platform names a desktop prefix by its content; android-port rebuilds
    its own in place and lists the revisions in a receipt."""
    if prefix is None:
        return ""
    receipt = prefix / ANDROID_RECEIPT
    return receipt.read_text() if receipt.is_file() else prefix.parent.name


def system(platform: str) -> str:
    """The operating system a build for `platform` runs on, which a build.toml's `on` tables name."""
    return platform.removesuffix("-release")


def select(platform: str, profile: str, target_platform: Path | None, store, hashes) -> Toolchain:
    host.require(["git", "ninja", "cmake"])
    native = host.native() if platform == "linux" else None
    machine = native.identity[:16] if native else ""
    definitions = _definitions(target_platform, platform, store, hashes, machine) if target_platform else []
    values = dict(item.removeprefix("-D").split("=", 1) for item in definitions)
    prefix = Path(values["CMAKE_PREFIX_PATH"]) if "CMAKE_PREFIX_PATH" in values else None
    flags, link, libraries, target, extra = list(PROFILES[profile]), [], [], [], []
    resource_compiler, utf8_manifest, c_flags, cxx_flags, pkg_config = "", None, [], [], None
    if platform == "linux":
        c, cxx, archiver = native.c, native.cxx, native.archiver
        c_flags, cxx_flags = native.c_flags, native.cxx_flags
        if native.clang:
            link += ["-fuse-ld=lld"]
        else:
            flags = ["-g1" if flag == "-gline-tables-only" else flag for flag in flags]
        link += native.link_flags
        extra = [native.identity]
        pkg_config = {}
        definitions += [f"-DCMAKE_C_COMPILER={c}", f"-DCMAKE_CXX_COMPILER={cxx}"]
    elif platform == LINUX_RELEASE:
        if "LINUX_SYSROOT" not in values:
            raise Refused("a Linux release build needs a target-platform dependency that provisions linux-release")
        programs = Path(values["LLVM_MINGW_ROOT"]) / "bin"
        c, cxx, archiver = (str(programs / name) for name in ("clang", "clang++", "llvm-ar"))
        target = ["--target=x86_64-linux-gnu", f"--sysroot={values['LINUX_SYSROOT']}"]
        cxx_flags = ["-stdlib=libc++"]
        link += LINUX_RELEASE_LINK
        extra = [Path(values["LINUX_SYSROOT"]).parent.name]
        packages = [f"{values['LINUX_SYSROOT']}/usr/{place}/pkgconfig" for place in ("lib/x86_64-linux-gnu", "share")]
        pkg_config = {"PKG_CONFIG_SYSROOT_DIR": values["LINUX_SYSROOT"], "PKG_CONFIG_LIBDIR": ":".join(packages),
                      "PKG_CONFIG_PATH": ""}
    elif platform == "windows":
        if "LLVM_MINGW_ROOT" not in values:
            raise Refused("a Windows build needs a target-platform dependency")
        programs = Path(values["LLVM_MINGW_ROOT"]) / "bin"
        c, cxx = (str(programs / f"x86_64-w64-mingw32-{name}") for name in ("clang", "clang++"))
        archiver, resource_compiler = str(programs / "llvm-ar"), str(programs / "x86_64-w64-mingw32-windres")
        utf8_manifest = Path(values["CMAKE_TOOLCHAIN_FILE"]).parents[1] / "windows_utf8_manifest.rc"
        if not utf8_manifest.is_file():
            raise Refused("a Windows build needs a target-platform with cmake/windows_utf8_manifest.rc; update its pin")
        link += ["-static", "-fuse-ld=lld"]
        libraries += WINDOWS_LIBRARIES
    else:
        if "ANDROID_ABI" not in values:
            raise Refused("an Android build needs a target-platform dependency")
        # Without ANDROID_PORT_NDK the toolchain file is <ndk>/build/cmake/android.toolchain.cmake.
        ndk = Path(values.get("ANDROID_PORT_NDK") or Path(values["CMAKE_TOOLCHAIN_FILE"]).parents[2])
        programs = ndk / "toolchains/llvm/prebuilt/linux-x86_64"
        c, cxx, archiver = (str(programs / "bin" / name) for name in ("clang", "clang++", "llvm-ar"))
        target = [f"--target=aarch64-none-linux-{values['ANDROID_PLATFORM'].replace('-', '')}",
                  f"--sysroot={programs / 'sysroot'}"]
        flags = [*ANDROID_COMPILE, *flags]
        link += ANDROID_LINK
        libraries += ANDROID_LIBRARIES
    launcher = [found] if (found := shutil.which("ccache")) else []
    compiler = host.compiler_version(cxx)
    build_type = CMAKE_BUILD_TYPES[profile]
    # The platform's other flags are its toolchain file's.
    optimization = shlex.join(flag for flag in flags if flag not in ANDROID_COMPILE)
    definitions += [f"-DCMAKE_{language}_FLAGS_{build_type.upper()}={optimization}" for language in ("C", "CXX")]
    definitions += [f"-DCMAKE_BUILD_TYPE={build_type}",
                    *(f"-DCMAKE_{language}_COMPILER_LAUNCHER={found}" for language in ("C", "CXX") if found)]
    if link and system(platform) == "linux":
        definitions += [f"-DCMAKE_{kind}_LINKER_FLAGS={shlex.join(link)}" for kind in ("EXE", "SHARED", "MODULE")]
    return Toolchain(system(platform), profile, launcher, c, cxx, archiver, resource_compiler, utf8_manifest, target, flags,
                     c_flags, cxx_flags, link, libraries, prefix, definitions, pkg_config,
                     digest([platform, compiler, [t for t in target if not t.startswith("--sysroot")], flags, link,
                             extra, _prefix_identity(prefix)]))

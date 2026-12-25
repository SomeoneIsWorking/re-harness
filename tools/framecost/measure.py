"""Building the layer and the replayer, and running a program under the layer."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from framecost import Refused

SOURCE = Path(__file__).resolve().parent / "layer"
BUILD = SOURCE.parents[2] / "build" / "frame_cost"
ANDROID_BUILD = BUILD.with_name("frame_cost-android")
REPLAYER = "frame_cost_replay"
REPLAYER_SOURCE = SOURCE.with_name("replay")
REPLAYER_BUILD = BUILD.with_name("frame_cost-replay")
# The first release whose loader enables layers from outside an app.
ANDROID_API = 29
MANIFEST = SOURCE / "frame_cost.json"
LAYER = "VK_LAYER_reharness_frame_cost"
LIBRARY = "libframe_cost.so"
IMAGE = "frame-cost-32"
COMPILE_CACHE = Path.home() / ".cache" / IMAGE / "ccache"
UPLOADS = "uploads_on_card"
UPLOADS_LAYER = "VK_LAYER_reharness_uploads_on_card"
# Linux keeps this much of a program's name.
NAME_LENGTH = 15
NEEDS = (
    "it needs CMake, Ninja, Clang and the Vulkan headers; "
    "Fedora: sudo dnf install cmake ninja-build clang vulkan-headers, "
    "Debian/Ubuntu: sudo apt install cmake ninja-build clang libvulkan-dev"
)


def _build(
    folder: Path, options: list[str], target: str, needs: str, source: Path = SOURCE
) -> None:
    if not all(map(shutil.which, ("cmake", "ninja", "clang++"))):
        raise Refused(needs)
    configure = ["cmake", "-S", source, "-B", folder, "-G", "Ninja", *options]
    if subprocess.run(configure, stdout=sys.stderr).returncode:
        raise Refused(f"CMake could not configure it: {needs}")
    compiled = ["cmake", "--build", folder, "--target", target]
    if subprocess.run(compiled, stdout=sys.stderr).returncode:
        raise Refused(f"{target} did not compile")


def build(target: str = "frame_cost") -> Path:
    """Builds what changed of the layer; the folder that holds its libraries and their manifests.

    A 32-bit program loads a 32-bit layer; Vulkan's loader picks by the manifests' `library_arch`.
    """
    _build(BUILD, ["-DCMAKE_CXX_COMPILER=clang++"], target, NEEDS)
    manifest(BUILD / MANIFEST.name, LIBRARY, "64")
    narrow = BUILD / "frame_cost32.json"
    if build32():
        manifest(narrow, f"32/{LIBRARY}", "32")
    else:
        narrow.unlink(missing_ok=True)
    return BUILD


def build_uploads() -> dict[str, str]:
    """Builds what changed of the layer that keeps a capture's contents on the card; what loads it."""
    _build(BUILD, ["-DCMAKE_CXX_COMPILER=clang++"], UPLOADS, NEEDS)
    folder = BUILD / UPLOADS
    folder.mkdir(exist_ok=True)
    manifest(folder / f"{UPLOADS}.json", f"../lib{UPLOADS}.so", "64", UPLOADS_LAYER)
    return {"VK_LAYER_PATH": str(folder), "VK_INSTANCE_LAYERS": UPLOADS_LAYER}


def build_replayer() -> Path:
    """Builds what changed of the replayer of single passes; the program."""
    _build(REPLAYER_BUILD, ["-DCMAKE_CXX_COMPILER=clang++"], REPLAYER, NEEDS, REPLAYER_SOURCE)
    return REPLAYER_BUILD / REPLAYER


def build32() -> bool:
    """The layer for 32-bit programs, built in a container: few systems have 32-bit C++ headers."""
    library = BUILD / "32" / LIBRARY
    newest = max(file.stat().st_mtime for file in SOURCE.iterdir())
    if library.exists() and library.stat().st_mtime > newest:
        return True
    if not shutil.which("podman"):
        print("32-bit games cannot be measured: their layer needs podman", file=sys.stderr)
        return False
    image = ["podman", "build", "-q", "-t", IMAGE, "-f", SOURCE / "Containerfile", SOURCE]
    compile_it = (
        "cmake -S /source -B /build/32 -G Ninja -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_CXX_FLAGS=-m32"
        " -DCMAKE_CXX_COMPILER_LAUNCHER=ccache"
        " && cmake --build /build/32"
    )
    COMPILE_CACHE.mkdir(parents=True, exist_ok=True)
    mounts = ["-v", f"{SOURCE}:/source:ro", "-v", f"{BUILD}:/build"]
    mounts += ["-v", f"{COMPILE_CACHE}:/ccache", "-e", "CCACHE_DIR=/ccache"]
    container = ["podman", "run", "--rm", "--security-opt", "label=disable", *mounts]
    command = [*container, IMAGE, "sh", "-c", compile_it]
    if any(subprocess.run(step, stdout=sys.stderr).returncode for step in (image, command)):
        print("32-bit games cannot be measured: their layer did not build", file=sys.stderr)
        return False
    # Ninja leaves a library that did not change as old as it was.
    library.touch()
    return True


def manifest(file: Path, library: str, bits: str, name: str = LAYER) -> None:
    told = json.loads(MANIFEST.read_text())
    told["layer"] |= {"name": name, "library_path": f"./{library}", "library_arch": bits}
    file.write_text(json.dumps(told, indent=2) + "\n")


def build_android(ndk: Path) -> Path:
    """Builds what changed of the layer for 64-bit ARM Android; the folder that holds it."""
    toolchain = ndk / "build/cmake/android.toolchain.cmake"
    if not toolchain.exists():
        raise Refused(f"{ndk} is no Android NDK")
    options = [
        f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
        "-DANDROID_ABI=arm64-v8a",
        f"-DANDROID_PLATFORM=android-{ANDROID_API}",
        "-DANDROID_STL=c++_static",
    ]
    _build(ANDROID_BUILD, options, "frame_cost", "the layer needs CMake, Ninja and Clang")
    return ANDROID_BUILD


def joined(first: str, variable: str) -> str:
    return ":".join(filter(None, (first, os.environ.get(variable))))


def run(command: list[str], out: Path, program: str | None, settings: list[str]) -> int:
    """Runs `command` with the layer in it; the number of batches it wrote into `out`."""
    batches = out / "batches.jsonl"
    refused = out / "refused"
    if batches.exists():
        raise Refused(f"{out} holds a run already")
    layer = build()
    out.mkdir(parents=True, exist_ok=True)
    measured = (program or Path(command[0]).name)[:NAME_LENGTH]
    (out / "settings").write_text("\n".join([f"program={measured}", *settings]) + "\n")
    environment = os.environ | {
        "VK_LAYER_PATH": joined(str(layer), "VK_LAYER_PATH"),
        "VK_INSTANCE_LAYERS": joined(LAYER, "VK_INSTANCE_LAYERS"),
        "FRAME_COST_DIR": str(out.resolve()),
    }
    try:
        ended = subprocess.run(command, env=environment).returncode
    except FileNotFoundError:
        raise Refused(f"there is no program {command[0]}") from None
    if ended:
        print(f"{command[0]} ended with {ended}", file=sys.stderr)
    count = len(batches.read_text().splitlines()) if batches.exists() else 0
    if count:
        return count
    if refused.exists():
        raise Refused(refused.read_text().strip())
    if batches.exists():
        raise Refused(
            f"{measured!r} ran with the layer but showed no whole batch of frames; "
            "under Wine a hidden window shows none"
        )
    raise Refused(
        f"no Vulkan program whose name starts with {measured!r} was started; "
        "name the game's own process with --program"
    )

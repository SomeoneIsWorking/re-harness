"""Building the layer and running a program under it."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from framecost import Refused

SOURCE = Path(__file__).resolve().parent / "layer"
BUILD = SOURCE.parents[2] / "build" / "frame_cost"
ANDROID_BUILD = BUILD.with_name("frame_cost-android")
# The first release whose loader enables layers from outside an app.
ANDROID_API = 29
MANIFEST = SOURCE / "frame_cost.json"
LAYER = "VK_LAYER_reharness_frame_cost"
# Linux keeps this much of a program's name.
NAME_LENGTH = 15
NEEDS = (
    "the layer needs CMake, Ninja, Clang and the Vulkan headers; "
    "Fedora: sudo dnf install cmake ninja-build clang vulkan-headers, "
    "Debian/Ubuntu: sudo apt install cmake ninja-build clang libvulkan-dev"
)


def _build(folder: Path, options: list[str], target: str, needs: str) -> None:
    if not all(map(shutil.which, ("cmake", "ninja", "clang++"))):
        raise Refused(needs)
    configure = ["cmake", "-S", SOURCE, "-B", folder, "-G", "Ninja", *options]
    if subprocess.run(configure, stdout=sys.stderr).returncode:
        raise Refused(f"CMake could not configure the layer: {needs}")
    compiled = ["cmake", "--build", folder, "--target", target]
    if subprocess.run(compiled, stdout=sys.stderr).returncode:
        raise Refused("the layer did not compile")


def build(target: str = "frame_cost") -> Path:
    """Builds what changed of the layer; the folder that holds it and its manifest."""
    _build(BUILD, ["-DCMAKE_CXX_COMPILER=clang++"], target, NEEDS)
    shutil.copy(MANIFEST, BUILD)
    return BUILD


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
    if not count:
        if refused.exists():
            raise Refused(refused.read_text().strip())
        raise Refused(
            f"no Vulkan program whose name starts with {measured!r} drew a whole batch; "
            "name the game's own process with --program"
        )
    return count

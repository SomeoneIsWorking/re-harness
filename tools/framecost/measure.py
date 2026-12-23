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
MANIFEST = SOURCE / "frame_cost.json"
LAYER = "VK_LAYER_reharness_frame_cost"
# Linux keeps this much of a program's name.
NAME_LENGTH = 15
NEEDS = (
    "the layer needs CMake, Ninja, Clang and the Vulkan headers; "
    "Fedora: sudo dnf install cmake ninja-build clang vulkan-headers, "
    "Debian/Ubuntu: sudo apt install cmake ninja-build clang libvulkan-dev"
)


def build() -> Path:
    """Builds what changed of the layer; the folder that holds it and its manifest."""
    if not all(map(shutil.which, ("cmake", "ninja", "clang++"))):
        raise Refused(NEEDS)
    configure = ["cmake", "-S", SOURCE, "-B", BUILD, "-G", "Ninja"]
    if subprocess.run([*configure, "-DCMAKE_CXX_COMPILER=clang++"], stdout=sys.stderr).returncode:
        raise Refused(f"CMake could not configure the layer: {NEEDS}")
    if subprocess.run(["cmake", "--build", BUILD], stdout=sys.stderr).returncode:
        raise Refused("the layer did not compile")
    shutil.copy(MANIFEST, BUILD)
    return BUILD


def joined(first: str, variable: str) -> str:
    return ":".join(filter(None, (first, os.environ.get(variable))))


def run(command: list[str], out: Path, program: str | None, settings: list[str]) -> int:
    """Runs `command` with the layer in it; the number of batches it wrote into `out`."""
    batches = out / "batches.jsonl"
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
        raise Refused(
            f"no Vulkan program whose name starts with {measured!r} drew a whole batch; "
            "name the game's own process with --program"
        )
    return count
